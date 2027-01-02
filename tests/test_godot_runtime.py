"""Godot startup profile and diagnostics, without launching an editor."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import gd


class GodotRuntimeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name)/"Проект с пробелами"
        self.project.mkdir()
        (self.project/"project.godot").write_text("config_version=5\n", encoding="utf8")
        self.runtime = self.project/".godot"/"gd-3d-runtime"

    def test_profile_only_changes_child_environment(self):
        original = os.environ.get("APPDATA")
        with patch.object(gd, "WIN", True):
            env = gd.profile_env(self.runtime)
        self.assertEqual(os.environ.get("APPDATA"), original)
        for key in ("APPDATA", "LOCALAPPDATA", "TMP", "TEMP"):
            self.assertEqual(Path(env[key]), (self.runtime/key).resolve())
        self.assertTrue((Path(env["APPDATA"])/"Godot"/"app_userdata").is_dir())

    def test_engine_variable_order(self):
        four, other = str(self.project/"four"), str(self.project/"any")
        for path in (four, other):
            Path(path).touch()
        with patch.dict(os.environ, {"GODOT4": four, "GODOT": other}):
            self.assertEqual(gd.find_binary(), four)
            os.environ["GODOT4"] = ""
            self.assertEqual(gd.find_binary(), other)
            del os.environ["GODOT4"]
            self.assertEqual(gd.find_binary(), other)
            os.environ["GODOT"] = str(self.project/"нет.exe")
            with self.assertRaisesRegex(ValueError, "Godot не найден.*GODOT4"):
                gd.find_binary()
            del os.environ["GODOT"]
            with patch.object(gd.shutil, "which", return_value=None), \
                 patch.dict(os.environ, {"LOCALAPPDATA": str(self.project)}), \
                 self.assertRaisesRegex(ValueError, "GODOT4.*GODOT"):
                gd.find_binary()

    def test_limit_counts_from_last_frame(self):
        frames = self.project/"frames"
        frames.mkdir()
        code = ("import sys,time,pathlib\nfor i in range(int(sys.argv[2])):\n"
                " time.sleep(float(sys.argv[3])); (pathlib.Path(sys.argv[1])/str(i)).touch()\n"
                "print('done',flush=True)\nif sys.argv[4]=='hang': time.sleep(60)")
        def job(count, pause, end):
            return [sys.executable, "-c", code, str(frames), str(count), str(pause), end]
        ready = lambda: len(list(frames.iterdir()))
        # Вся работа дольше лимита, но каждый кадр успевает: рендер доходит до конца.
        started = time.monotonic()
        self.assertEqual(gd.run(job(8, .5, "end"), self.project, 2.5, progress=ready), "done")
        self.assertGreater(time.monotonic()-started, 4)
        for p in frames.iterdir():
            p.unlink()
        with self.assertRaisesRegex(ValueError, "нет нового кадра 2 с, готово 3"):
            gd.run(job(3, .01, "hang"), self.project, 2, progress=ready)
        # Без счётчика кадров остаётся общий лимит.
        with self.assertRaises(gd.subprocess.TimeoutExpired):
            gd.run(job(0, 0, "hang"), self.project, 1)

    def test_invalid_profile_stops_before_launch(self):
        self.runtime.mkdir(parents=True)
        (self.runtime/"APPDATA").write_text("file instead of directory", encoding="utf8")
        with patch.object(gd,"WIN",True), patch.object(gd,"find_binary",return_value="godot"), \
             patch.object(gd,"_spawn") as spawn:
            with self.assertRaisesRegex(OSError, "Godot cannot write to .*APPDATA"):
                gd.open_project(self.project)
        spawn.assert_not_called()

    def test_editor_saves_process_diagnostics(self):
        proc = MagicMock()
        proc.__enter__.return_value = proc
        proc.pid = 123
        with patch.object(gd,"WIN",True), patch.object(gd,"find_binary",return_value="godot"), \
             patch.object(gd,"_spawn",return_value=proc) as spawn:
            proc.wait.return_value = 0
            result = gd.open_project(self.project)
            proc.wait.return_value = 0xC0000005
            with self.assertRaisesRegex(ValueError,"0xC0000005"):
                gd.open_project(self.project)
        cmd = spawn.call_args.args[0]
        self.assertIn("--editor", cmd)
        self.assertEqual(cmd[cmd.index("--path")+1], str(self.project))
        folders = list((self.runtime/"runs").iterdir())
        self.assertEqual(len(folders), 2)
        reports = [json.loads((folder/"run.json").read_text(encoding="utf8")) for folder in folders]
        self.assertEqual({report["exit_code"] for report in reports},{0, 0xC0000005})
        self.assertTrue(all(report["pid"]==123 and "end" in report for report in reports))
        self.assertTrue(Path(result["console"]).is_file())


@unittest.skipUnless(os.name == "nt", "постоянный профиль нужен только Windows")
class KeptProfile(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.binary = self.root/"Godot_test_console.exe"
        self.binary.write_bytes(b"x")
        patcher = patch.dict(os.environ, {"GD3D_PROFILE": str(self.root/"kept"), "GD3D_PARALLEL": "0"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def env(self, name):
        return gd.rendering(self.root/name, self.binary, dict)

    def test_survives_runs_and_keeps_temp_per_run(self):
        first, second = self.env("a"), self.env("b")
        self.assertEqual(first["APPDATA"], second["APPDATA"])
        self.assertTrue(Path(first["APPDATA"]).is_relative_to(self.root/"kept"))
        self.assertNotEqual(first["TMP"], second["TMP"])

    def test_busy_profile_gives_a_temporary_one(self):
        inner = []
        outer = gd.rendering(self.root/"a", self.binary, lambda env: (inner.append(self.env("b")), env)[1])
        self.assertNotEqual(outer["APPDATA"], inner[0]["APPDATA"])
        self.assertEqual(Path(inner[0]["APPDATA"]), self.root/"b"/"APPDATA")
        self.assertEqual(self.env("c")["APPDATA"], outer["APPDATA"])       # замок снят

    def test_failure_drops_the_cache_and_repeats_once(self):
        tries = []

        def work(env):
            tries.append(env["APPDATA"])
            cache = Path(env["APPDATA"])/"Godot"/"shader.bin"
            if len(tries) == 1:
                cache.write_bytes(b"broken")
                raise ValueError("сбой")
            return "ok"

        self.assertEqual(gd.rendering(self.root/"a", self.binary, work), "ok")
        self.assertEqual(Path(tries[1]), self.root/"a"/"APPDATA")
        self.assertFalse((Path(tries[0])/"Godot"/"shader.bin").exists())
        self.assertEqual(self.env("b")["APPDATA"], tries[0])

    def test_scene_error_is_not_repeated_and_keeps_the_cache(self):
        tries = []

        def work(env):
            tries.append(Path(env["APPDATA"])/"Godot"/"shader.bin")
            tries[-1].write_bytes(b"good")
            raise gd.Refusal("предмет не в руке")
        with self.assertRaisesRegex(ValueError, "предмет не в руке"):
            gd.rendering(self.root/"a", self.binary, work)
        self.assertEqual(len(tries), 1)
        self.assertTrue(tries[0].is_file())

    def test_second_failure_is_reported(self):
        def work(env):
            raise ValueError("сбой")
        with self.assertRaisesRegex(ValueError, "сбой"):
            gd.rendering(self.root/"a", self.binary, work)

    def test_can_be_switched_off(self):
        with patch.dict(os.environ, {"GD3D_PROFILE": "off"}):
            self.assertEqual(Path(self.env("a")["APPDATA"]), self.root/"a"/"APPDATA")


@unittest.skipUnless(os.name == "nt", "невидимый рабочий стол есть только в Windows")
class QuietRun(unittest.TestCase):
    LOOK = ("import ctypes,sys;u=ctypes.WinDLL('user32');k=ctypes.WinDLL('kernel32');b=ctypes.create_unicode_buffer(99);"
            "u.GetThreadDesktop.restype=ctypes.c_void_p;k.GetCurrentProcess.restype=ctypes.c_void_p;"
            "u.GetUserObjectInformationW(ctypes.c_void_p(u.GetThreadDesktop(k.GetCurrentThreadId())),2,b,198,None);"
            "print(b.value,hex(k.GetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess()))));print('ошибка',file=sys.stderr)")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)/"Папка с пробелом"
        self.root.mkdir()

    def look(self, **env):
        return gd.run([sys.executable, "-c", self.LOOK], self.root, 30, dict(os.environ, PYTHONIOENCODING="utf-8", **env))

    def test_window_lives_on_its_own_desktop_with_low_priority(self):
        with patch.dict(os.environ, {"GD3D_QUIET": ""}):
            self.assertEqual(self.look(), "gd-3d 0x4000\n\nошибка")

    def test_can_be_switched_off(self):
        with patch.dict(os.environ, {"GD3D_QUIET": "off"}):
            self.assertNotIn("gd-3d 0x4000", self.look())

    def test_falls_back_to_the_usual_way(self):
        with patch.object(gd.quiet.k32, "CreateJobObjectW", return_value=None), patch("sys.stderr"):
            self.assertNotIn("gd-3d 0x4000", self.look())

    def test_wrong_program_and_exit_code_are_reported(self):
        with self.assertRaises(FileNotFoundError):
            gd.run([self.root/"нет.exe"], self.root)
        with self.assertRaisesRegex(ValueError, "exited 7"):
            gd.run([sys.executable, "-c", "raise SystemExit(7)"], self.root, 30)

    def test_child_of_the_wrapper_stops_too(self):
        beat = self.root/"beat"
        child = "import sys,time\nwhile True: open(sys.argv[1],'a').write('.'); time.sleep(.05)"
        wrap = "import subprocess,sys; subprocess.run([sys.executable,'-c',sys.argv[1],sys.argv[2]])"
        with self.assertRaises(gd.subprocess.TimeoutExpired):
            gd.run([sys.executable, "-c", wrap, child, beat], self.root, 3)
        size = beat.stat().st_size
        self.assertGreater(size, 0)
        time.sleep(.5)
        self.assertEqual(beat.stat().st_size, size)

    def test_third_render_waits_for_a_place(self):
        with patch.dict(os.environ, {"GD3D_PARALLEL": "2"}), patch("sys.stderr"):
            with gd.quiet.turn(self.root), gd.quiet.turn(self.root):
                with self.assertRaisesRegex(ValueError, "не освободилось"), gd.quiet.turn(self.root, limit=.6):
                    self.fail("третья съёмка пошла без очереди")
            with gd.quiet.turn(self.root, limit=.6):
                pass
        with patch.dict(os.environ, {"GD3D_PARALLEL": "много"}), self.assertRaisesRegex(ValueError, "целое число"), \
             gd.quiet.turn(self.root):
            pass
