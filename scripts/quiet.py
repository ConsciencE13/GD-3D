"""Тихий запуск Godot в Windows: окно живёт на отдельном невидимом рабочем столе, поэтому его нет ни на экране,
ни в панели задач, и фокус оно не забирает. Процессор и видеокарта сначала обслуживают пользователя.
Прервался Python — закрывается и Godot. GD3D_QUIET=off возвращает обычный запуск.
Очередь: одновременно снимают не больше двух, остальные ждут. Число задаёт GD3D_PARALLEL, 0 выключает."""
import ctypes
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import time

WIN = os.name == "nt"
DESKTOP = "gd-3d"


def plain():
    """Ключи Popen для служебного запуска: без консоли поверх работы пользователя."""
    if not WIN:
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return dict(creationflags=subprocess.CREATE_NO_WINDOW, startupinfo=si)


if WIN:
    from ctypes import wintypes as W
    import msvcrt
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    u32 = ctypes.WinDLL("user32", use_last_error=True)

    class STARTUP(ctypes.Structure):
        _fields_ = [("cb", W.DWORD), ("r1", W.LPWSTR), ("desktop", W.LPWSTR), ("title", W.LPWSTR), ("place", W.DWORD*7),
                    ("flags", W.DWORD), ("show", W.WORD), ("r2", W.WORD), ("r3", ctypes.c_void_p),
                    ("stdin", W.HANDLE), ("stdout", W.HANDLE), ("stderr", W.HANDLE)]

    class PROCESS(ctypes.Structure):
        _fields_ = [("process", W.HANDLE), ("thread", W.HANDLE), ("pid", W.DWORD), ("tid", W.DWORD)]

    class LIMITS(ctypes.Structure):                 # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("times", ctypes.c_int64*2), ("flags", W.DWORD), ("sets", ctypes.c_size_t*2), ("active", W.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", W.DWORD), ("sched", W.DWORD),
                    ("io", ctypes.c_uint64*6), ("memory", ctypes.c_size_t*4)]

    class PIDS(ctypes.Structure):
        _fields_ = [("assigned", W.DWORD), ("count", W.DWORD), ("ids", ctypes.c_size_t*64)]

    for call, back, take in (
            (k32.CreateJobObjectW, W.HANDLE, [ctypes.c_void_p, W.LPCWSTR]),
            (k32.SetInformationJobObject, W.BOOL, [W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD]),
            (k32.QueryInformationJobObject, W.BOOL, [W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD, ctypes.c_void_p]),
            (k32.AssignProcessToJobObject, W.BOOL, [W.HANDLE, W.HANDLE]),
            (k32.TerminateJobObject, W.BOOL, [W.HANDLE, W.UINT]), (k32.TerminateProcess, W.BOOL, [W.HANDLE, W.UINT]),
            (k32.OpenProcess, W.HANDLE, [W.DWORD, W.BOOL, W.DWORD]),
            (k32.ResumeThread, W.DWORD, [W.HANDLE]), (k32.CloseHandle, W.BOOL, [W.HANDLE]),
            (k32.WaitForSingleObject, W.DWORD, [W.HANDLE, W.DWORD]),
            (k32.GetExitCodeProcess, W.BOOL, [W.HANDLE, ctypes.POINTER(W.DWORD)]),
            (k32.CreateProcessW, W.BOOL, [W.LPCWSTR, W.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, W.BOOL, W.DWORD, ctypes.c_void_p,
                                          W.LPCWSTR, ctypes.POINTER(STARTUP), ctypes.POINTER(PROCESS)]),
            (u32.CreateDesktopW, W.HANDLE, [W.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, W.DWORD, W.DWORD, ctypes.c_void_p]),
            (u32.CloseDesktop, W.BOOL, [W.HANDLE])):
        call.restype, call.argtypes = back, take

    def _last():
        return ctypes.WinError(ctypes.get_last_error())

    class Hidden:
        """Часть Popen, нужная навыку. stdout и stderr: открытые файлы или subprocess.STDOUT."""

        def __init__(self, cmd, cwd, env, stdout, stderr):
            self.args, self.returncode, self._slow = cmd, None, set()
            self.job = self.process = None
            # Без отдельного стола (служба, удалённый вход) остаются приоритет и закрытие вместе с нами.
            self.desk = u32.CreateDesktopW(DESKTOP, None, None, 0, 0x10000000, None)
            try:
                self._start(cmd, cwd, env, stdout, stderr)
            except BaseException:
                self._close()
                raise

        def _start(self, cmd, cwd, env, stdout, stderr):
            self.job = k32.CreateJobObjectW(None, None)
            # Приоритет ниже обычного, без окна об ошибке, закрытие вместе с последней ссылкой на задание.
            limits = LIMITS(flags=0x20 | 0x400 | 0x2000, priority=0x4000)
            if not self.job or not k32.SetInformationJobObject(self.job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
                raise _last()
            made = PROCESS()
            with open(os.devnull, "rb") as null:
                streams = [null, stdout, stdout if stderr == subprocess.STDOUT else stderr]
                handles = [msvcrt.get_osfhandle(f.fileno()) for f in streams]
                si = STARTUP(desktop=DESKTOP if self.desk else None, flags=0x100 | 0x1, show=0,
                             stdin=handles[0], stdout=handles[1], stderr=handles[2])
                si.cb = ctypes.sizeof(si)
                block = None
                if env is not None:
                    rows = sorted(env.items(), key=lambda row: row[0].upper())
                    block = ctypes.create_unicode_buffer("".join(f"{k}={v}\0" for k, v in rows)+"\0")
                line = ctypes.create_unicode_buffer(subprocess.list2cmdline(cmd))
                try:
                    for h in handles:
                        os.set_handle_inheritable(h, True)
                    # Приостановлен, без консоли, среда в Unicode: сначала в задание, потом пуск.
                    if not k32.CreateProcessW(None, line, None, None, True, 0x4 | 0x08000000 | 0x400, block, str(cwd),
                                              ctypes.byref(si), ctypes.byref(made)):
                        raise _last()
                finally:
                    for h in handles:
                        os.set_handle_inheritable(h, False)
            self.process, self.pid = made.process, made.pid
            try:
                if not k32.AssignProcessToJobObject(self.job, made.process):
                    error = _last()
                    k32.TerminateProcess(made.process, 1)
                    raise error
                k32.ResumeThread(made.thread)
            finally:
                k32.CloseHandle(made.thread)

        def _alive(self):
            rows = PIDS()
            k32.QueryInformationJobObject(self.job, 3, ctypes.byref(rows), ctypes.sizeof(rows), None)
            return set(rows.ids[:min(rows.count, 64)])

        def _yield_gpu(self):
            """Видеокарта сначала рисует экран пользователя, потом нас. Не вышло, снимаем как есть."""
            for pid in self._alive()-self._slow:
                handle = k32.OpenProcess(0x0200, False, pid)
                if handle:
                    try:
                        call = ctypes.WinDLL("gdi32").D3DKMTSetProcessSchedulingPriorityClass
                        call.argtypes = [W.HANDLE, ctypes.c_int]
                        if call(handle, 0) == 0:
                            self._slow.add(pid)
                    except (AttributeError, OSError):
                        self._slow.add(pid)
                    finally:
                        k32.CloseHandle(handle)

        def poll(self):
            if self.returncode is None:
                if k32.WaitForSingleObject(self.process, 0):
                    self._yield_gpu()
                else:
                    code = W.DWORD()
                    k32.GetExitCodeProcess(self.process, ctypes.byref(code))
                    self.returncode = code.value
            return self.returncode

        def wait(self, timeout=None):
            end = None if timeout is None else time.monotonic()+timeout
            while self.poll() is None:
                left = .25 if end is None else min(.25, end-time.monotonic())
                if left <= 0:
                    raise subprocess.TimeoutExpired(self.args, timeout)
                k32.WaitForSingleObject(self.process, max(1, int(left*1000)))
            return self.returncode

        def communicate(self, timeout=None):
            self.wait(timeout)
            return None, None

        def kill(self):
            """Вместе с движком под консольной обёрткой. Ждём всех: живой процесс держит журнал и рабочую папку."""
            k32.TerminateJobObject(self.job, 1)
            self.wait(5)
            end = time.monotonic()+5
            while self._alive() and time.monotonic() < end:
                time.sleep(.02)

        def _close(self):
            for handle in (self.process, self.job):
                if handle:
                    k32.CloseHandle(handle)
            if self.desk:
                u32.CloseDesktop(self.desk)
            self.process = self.job = self.desk = None

        def __enter__(self):
            return self

        def __exit__(self, failed, *_):
            try:
                if failed:
                    self.kill()
                self.wait()
            finally:
                self._close()


def start(cmd, cwd, env, stdout, stderr, usual=subprocess.Popen):
    """Запуск движка. usual: чем запускать там, где тихий способ не нужен или недоступен."""
    cmd = [str(x) for x in cmd]
    if WIN and (os.getenv("GD3D_QUIET") or "").lower() != "off":
        try:
            return Hidden(cmd, cwd, env, stdout, stderr)
        except FileNotFoundError:
            raise
        except OSError as err:
            print(f"Тихий запуск недоступен ({err}), окно Godot может появиться в панели задач", file=sys.stderr, flush=True)
    return usual(cmd, cwd=cwd, env=env, stdout=stdout, stderr=stderr, **plain())


@contextmanager
def turn(folder=None, limit=3600):
    """Место на съёмку, общее для всех проектов и чатов. Замок файловый, после обрыва его снимает система."""
    try:
        places = int(os.getenv("GD3D_PARALLEL") or 2)
    except ValueError:
        raise ValueError("GD3D_PARALLEL: нужно целое число, 0 выключает очередь") from None
    if not WIN or places < 1:
        yield
        return
    try:
        folder = Path(folder or Path(os.environ["LOCALAPPDATA"])/"gd-3d"/"queue")
        folder.mkdir(parents=True, exist_ok=True)
        (folder/"place0").open("a+b").close()
    except (OSError, KeyError):
        yield                                       # Папка недоступна: снимаем без очереди.
        return
    began = said = time.monotonic()
    mine = None
    while mine is None:
        for n in range(places):
            row = (folder/f"place{n}").open("a+b")
            try:
                row.seek(0)
                msvcrt.locking(row.fileno(), msvcrt.LK_NBLCK, 1)
                mine = row
                break
            except OSError:
                row.close()
        else:
            now = time.monotonic()
            if now-began > limit:
                raise ValueError(f"Очередь съёмки: {limit:g} с не освободилось ни одно место из {places}")
            if said == began or now-said > 30:
                said = now
                print(f"Жду очереди: уже идёт съёмок {places}", file=sys.stderr, flush=True)
            time.sleep(.5)
    try:
        yield
    finally:
        mine.close()
