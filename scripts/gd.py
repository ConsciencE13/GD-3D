#!/usr/bin/env python3
"""Godot studio and two-sheet RIG-32 character builder."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from datetime import datetime
from uuid import uuid4
import json
import math
import os
from pathlib import Path
import re
import shutil
import site
import subprocess
import sys
import tempfile
import time
sys.dont_write_bytecode=True
import quiet
from cast import HOME, VERSION, REFS, references_for, add_actor, add_native, catalog, read, verify, write
from timeline import board, need, review, validate

TEMPLATE=HOME/"assets"/"template"
STUDIO5=HOME/"assets"/"studio5"
WIN=os.name=="nt"

def writable_dir(path):
    try:
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=path) as probe:
            probe.write(b"ok")
            probe.flush()
    except OSError as err:
        raise OSError(f"Godot cannot write to {path}: {err}") from err


def profile_env(root):
    """Isolate only this invocation. Never edit Windows or user profile settings."""
    env=os.environ.copy()
    if WIN:
        # Preserve the active Python environment for the editor's worker.
        # On Windows the user site is normally derived from APPDATA.
        user_site=site.getusersitepackages()
        if site.ENABLE_USER_SITE and user_site and user_site in sys.path:
            env["PYTHONPATH"]=os.pathsep.join(filter(None,(env.get("PYTHONPATH"),user_site)))
        for key in ("APPDATA","LOCALAPPDATA","TMP","TEMP"):
            directory=root/key
            writable_dir(directory)
            env[key]=str(directory.resolve())
        for key in ("APPDATA","LOCALAPPDATA"):
            writable_dir(root/key/"Godot"/"app_userdata")
    return env

def _kept_root(binary):
    """Постоянный профиль съёмки: свой на каждую сборку Godot, вне проекта и навыка. GD3D_PROFILE=off выключает."""
    chosen=os.getenv("GD3D_PROFILE") or ""
    if not WIN or chosen.lower()=="off":
        return None                                 # Не в Windows профиль и так сохраняется между запусками.
    base=Path(chosen) if chosen else Path(os.environ["LOCALAPPDATA"])/"gd-3d"/"godot"
    exe=Path(binary).resolve()
    info=exe.stat()
    root=(base/f"{exe.stem}-{info.st_size}-{info.st_mtime_ns}").resolve()
    return None if root.is_relative_to(HOME) else root

def _claim(binary):
    """Занять профиль: (папка, открытый замок) или None. Замок файловый, система снимает его и после обрыва."""
    try:
        root=_kept_root(binary)
        if root is None:
            return None
        import msvcrt
        for key in ("APPDATA","LOCALAPPDATA"):
            writable_dir(root/key/"Godot"/"app_userdata")
        lock=(root/"lock").open("a+b")
        try:
            lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            lock.close()
            raise
        return root,lock
    except (OSError,KeyError):
        return None                                 # Занят другой съёмкой или недоступен: молча временный.

def rendering(tmp,binary,work):
    """Съёмка по очереди: два чата не тормозят компьютер, третий ждёт."""
    with quiet.turn():
        return _rendering(tmp,binary,work)

def _rendering(tmp,binary,work):
    """work(env) со съёмкой. Кэш шейдеров переживает запуск, TMP и журналы свои у каждого прогона.

    Godot не переживает испорченный кэш, поэтому отказ на сохранённом профиле сбрасывает его
    и один раз повторяет съёмку на временном. work сам убирает то, что осталось от первой попытки."""
    env=profile_env(tmp)
    claim=_claim(binary)
    if claim is None:
        return work(env)
    root,lock=claim
    try:
        return work(dict(env,APPDATA=str(root/"APPDATA"),LOCALAPPDATA=str(root/"LOCALAPPDATA")))
    except Refusal:
        raise
    except ValueError as err:
        shutil.rmtree(root/"APPDATA",ignore_errors=True)
        print(f"Съёмка не началась ({str(err).strip()[:300]}). Сбрасываю сохранённый кэш шейдеров и повторяю один раз",file=sys.stderr,flush=True)
    finally:
        lock.close()
    return work(env)

class Refusal(ValueError):
    """Отказ не из-за кэша шейдеров: ошибка постановки или сценария, обрыв посреди кадров. Повтор его не исправит."""

def _spawn(cmd,**kwargs):
    # Don't leave a blocking native error dialog after a failed background job.
    # Only the child inherits this flag. Always propagate a nonzero exit and log.
    if not WIN:
        return subprocess.Popen(cmd,**kwargs)
    import ctypes
    kernel=ctypes.windll.kernel32
    old=kernel.GetErrorMode()
    kernel.SetErrorMode(old | 0x0002)
    try:
        return subprocess.Popen(cmd,**kwargs)
    finally:
        kernel.SetErrorMode(old)

def _finish(p,timeout,progress):
    """Общий лимит, а при счётчике кадров — лимит тишины после последнего готового кадра."""
    if progress is None:
        return p.communicate(timeout=timeout)
    done,since=progress(),time.monotonic()
    while True:
        try:
            return p.communicate(timeout=min(1,timeout/4))
        except subprocess.TimeoutExpired:
            current=progress()
            if current!=done:
                done,since=current,time.monotonic()
            elif time.monotonic()-since>timeout:
                raise (Refusal if done else ValueError)(f"Godot PID {p.pid} остановлен: нет нового кадра {timeout:g} с, готово {done}. "
                                 "На медленной машине задай больше секунд в GDPSX_STALL") from None

hidden=quiet.plain

def stop(p):
    """Завершить и движок под консольной обёрткой Windows, иначе он остаётся висеть и держит журнал."""
    if hasattr(p,"job"):
        p.kill()
        time.sleep(.4)
        return
    if WIN and p.poll() is None:
        subprocess.run(["taskkill","/PID",str(p.pid),"/T","/F"],stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL,**hidden())
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            pass
        time.sleep(.4)      # дочерний процесс отдаёт файлы чуть позже обёртки
    if p.poll() is None:
        p.kill()

def run(cmd,root,timeout=90,env=None,progress=None):
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        with quiet.start(cmd,root,env,out,err,_spawn) as p:
            try:
                _finish(p,timeout,progress)
            except BaseException:
                stop(p)
                raise
        streams=[]
        for f in (out,err):
            f.seek(0)
            streams.append(f.read().decode("utf-8","replace").replace("\r\n","\n"))
    text=re.sub(r"\x1b\[[0-9;]*m","","\n".join(streams)).strip()
    if p.returncode:
        report=""
        if "--log-file" in cmd:
            log=Path(cmd[cmd.index("--log-file")+1])
            if log.is_file():
                report=log.read_text(encoding="utf8",errors="replace")[-1600:]
        raise (Refusal if progress and progress() else ValueError)(f"Godot PID {p.pid} exited {p.returncode} (0x{p.returncode & 0xffffffff:08X}): {text[-1700:]} {report}")
    return text

def open_project(project):
    need((project/"project.godot").is_file(), "Missing project.godot")
    binary=find_binary()
    runtime=project/".godot"/"gd-3d-runtime"
    env=profile_env(runtime)
    started=datetime.now().astimezone()
    folder=runtime/"runs"/f"{started:%Y%m%d-%H%M%S}-{uuid4().hex[:8]}"
    writable_dir(folder)
    log=folder/"godot.log"
    console=folder/"console.log"
    cmd=[binary,"--editor","--path",str(project),"--log-file",str(log)]
    if WIN:
        cmd+=["--rendering-method","gl_compatibility",
              "--rendering-driver",os.getenv("GDPSX_DRIVER","opengl3_angle")]
    run_info=dict(start=started.isoformat(),command=cmd)
    with console.open("wb") as stream:
        with _spawn(cmd,cwd=project,env=env,stdout=stream,stderr=subprocess.STDOUT) as proc:
            run_info["pid"]=proc.pid
            write(folder/"run.json",run_info)
            print(f"Godot PID {proc.pid}; console: {console}",file=sys.stderr,flush=True)
            code=proc.wait()
    run_info.update(end=datetime.now().astimezone().isoformat(),exit_code=code)
    write(folder/"run.json",run_info)
    need(not code,f"Godot PID {proc.pid} exited 0x{code & 0xffffffff:08X}; see {console} and {log}")
    return dict(project=str(project),log=str(log),console=str(console))


def find_binary():
    binary=os.getenv("GODOT4") or os.getenv("GODOT")
    portable=Path(os.getenv("LOCALAPPDATA") or ".")/"Programs/Godot/4.6.3/Godot_v4.6.3-stable_win64_console.exe"
    binary=binary or (str(portable) if portable.is_file() else None) or shutil.which("godot4") or shutil.which("godot")
    need(binary,"Set GODOT4 (or GODOT) to the Godot 4 console executable")
    need(Path(binary).is_file() or shutil.which(binary),f"Godot не найден: {binary}. Проверь путь в переменной GODOT4 (или GODOT)")
    return binary

def check_version(version):
    m=re.match(r"4\.(\d+)\.",version)
    need(m and int(m[1])>=5,"Use Godot 4.5 or newer, tested on 4.6.3")

def engine():
    binary=find_binary()
    with tempfile.TemporaryDirectory(prefix="gdpsx-probe-") as scratch:
        root=Path(scratch).resolve()
        env=profile_env(root)
        lines=run([binary,"--headless","--log-file",root/"engine.log","--version"],root,20,env).splitlines()
        version=next((s.strip() for s in lines if re.match(r"4\.\d+\.",s.strip())),"")
    check_version(version)
    return binary,version

def empty_dir(p):
    need(not p.exists() and not p.is_symlink(),f"Use a new path, already exists: {p}")
    p.parent.mkdir(parents=True,exist_ok=True)

@contextmanager
def publish_dir(parent,prefix):
    # On Windows Python 3.13 mkdtemp applies an owner-only ACL that survives
    # rename. Inherit project permissions so the editor and the agent can share it.
    parent=parent.resolve()
    tmp=parent/(prefix+uuid4().hex)
    tmp.mkdir(mode=0o777 if WIN else 0o700)
    try:
        yield tmp
    finally:
        if tmp.resolve()==tmp and tmp.parent==parent and not tmp.is_symlink():
            shutil.rmtree(tmp)

MARK="gd-3d.json"
CORE=("rig.gd","skin.gd","drive.gd","skin.gdshader","grade.gdshader")

def stamp(project,**values):
    """Which skill version made the project and its take player."""
    path=project/MARK
    write(path,{**(read(path) if path.is_file() else {}),**values})

def outdated(project):
    """Shared scripts are never replaced in an existing project, so say when they are not from this version."""
    clean=lambda f: f.read_bytes().replace(b"\r\n",b"\n")
    other=[n for n in CORE if (project/n).is_file() and clean(project/n)!=clean(TEMPLATE/n)]
    made=read(project/MARK).get("created") if (project/MARK).is_file() else None
    return [f"Проект собран {'навыком '+made if made else 'другой версией навыка'}, сейчас {VERSION}: отличаются {', '.join(other)}. "
            "Они остаются прежними, обновляется только reference/. Нужен новый риг или шейдер кожи: собери проект заново"] if other else []

def need_loose_hair(project,source,key):
    """Свободные волосы рисует skin.gd проекта. Старый о них не знает и молча покажет прежние жёсткие пряди."""
    import zipfile
    seed=source/"source"/key/"base.gdseed"
    if not zipfile.is_zipfile(seed) or "hair_style" in (project/"skin.gd").read_text("utf-8-sig"):
        return
    with zipfile.ZipFile(seed) as pack:
        info=json.loads(pack.read("info")) if "info" in pack.namelist() else {}
    need("hair_style" not in info,f"У {key} свободные волосы ({info.get('hair_style',[''])[0]}), а skin.gd этого проекта их не умеет: он собран до 0.61. "
         "Собери проект заново (gd.py init или action.py) либо героя с --hair locks")

def init_project(path,args,refs):
    import scenery
    folder,site=scenery.sites().get(args.set,(None,{}))
    need(site.get("actors",True) or not args.ref,f"{args.set} is an environment. Register actors with cast after init")
    if args.set=="studio5":
        need(not (args.ref),
             "studio5 uses all five verified actors. Omit --ref")
    empty_dir(path)
    with publish_dir(path.parent,".gd-") as tmp:
        project=Path(tmp)/"project"
        shutil.copytree(TEMPLATE, project, ignore=shutil.ignore_patterns(".godot","*.uid","*.import"))
        (project/"cast").mkdir()
        (project/"audio").mkdir()
        write(project/"cast.json",{})
        stamp(project,created=VERSION)
        if args.set=="studio5":
            shutil.copytree(STUDIO5,project,dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns(".godot","*.uid","*.import"))
            shutil.copyfile(project/"takes"/"group.json",project/"take.json")
            for key in REFS:
                add_actor(project, "lead" if key=="mira" else key, key, refs)
            for take in ("group","portraits"):
                spec=read(project/"takes"/(take+".json"))
                count=validate(spec,project)
                control_times(spec,count)
                verify(project,refs,spec["actors"])
            bank=read(project/"cast.json")
            project.rename(path)
            return {"project":str(path),"lead":bank["lead"],"actors":len(bank),
                    "takes":["group","portraits"]}
        if args.ref:
            add_actor(project,"lead",args.ref,refs)
        if site:
            scenery.install(args.set,project)
        if site.get("take"):
            spec=read(folder/site["take"])
        else:
            spec=dict(version="0.1",width=1280,height=720,fps=24,title="Studio",set="studio",duration=4.0,look=dict(skin="source",msaa=4,grade=0,dither=0,pixel=1),
                        actors=[dict(id="lead",cast="lead",path=[[0,0,0,0,0]],clips=[dict(at=0,clip="Stand")])],
                        shots=[dict(at=0,eye=[0,1,3.5],aim=[0,.9,0],fov=35,focus="lead")])
        patch=dict(site.get("patch",{}))
        spec["look"].update(patch.pop("look",{}))
        spec.update(patch)
        if not args.ref:
            spec.update(site.get("bare",{}))
            spec["actors"]=[]
            for shot in spec["shots"]:
                shot.pop("focus",None)
        validate(spec,project)
        write(project/"take.json",spec)
        settings=project/"project.godot"
        settings.write_text(settings.read_text("utf8").replace("GD-3D • Marea","GD-3D / "+args.set)
                             .replace("width=1280",f"width={spec['width']}").replace("height=720",f"height={spec['height']}"),"utf8")
        project.rename(path)
    return {"project":str(path),"set":args.set,"actors":len(spec["actors"])}

def control_times(spec,count):
    frames=spec.get("control_frames")
    need(isinstance(frames,list) and frames and
         all(type(i) is int and 0<=i<count for i in frames) and frames==sorted(set(frames)),
         "Expected unique, increasing control_frames inside the take. Use --at for custom times")
    return [i/spec["fps"] for i in frames]

def take_path(project,selected):
    if selected is None:
        return project/"take.json"
    path=project/"takes"/(selected+".json")
    need(path.is_file() and path.resolve()==path, "Expected a local studio5 take: "+str(path))
    need("GDPSX_SAVED_TAKES" in (project/"film.gd").read_text(encoding="utf-8-sig"),
         "This player reads take.json only. Use --take only with the studio5 player")
    return path

def staged(project):
    """take.json of a take staged over a reference is only the actor's demo scene."""
    return ["Проверена сцена из take.json, а не дубль по референсу. Дубль проверяет take.py check, снимает take.py render"] \
        if (project/"reference/blocking.json").is_file() else []

def render_stage(args,p,s,count):
    from cast import sha
    selected=take_path(p,args.take)
    initial=sha(selected)
    need(read(selected)==s,"Take changed during preparation")
    mode=args.command
    binary=find_binary()
    w,h=s["width"],s["height"]
    if mode=="stills":
        if args.width:
            need(args.width>=16,"Minimum preview width is 16")
            w=args.width
            h=2*round((s["height"]/s["width"])*w/2)
        times=args.at or (control_times(s,count) if args.controls else board(s,count))
        need(all(math.isfinite(t) and 0<=t<s["duration"] for t in times),"Frame outside take")
    else:
        times=[i/s["fps"] for i in range(count)]
    need(16<=w<=16384 and 16<=h<=16384 and w*h<=33554432,"Unsupported viewport size")
    dest=args.out.resolve() if getattr(args,"out",None) else None
    if dest:
        empty_dir(dest)
    if mode=="render":
        need(dest.suffix.lower()==".mp4","Output must be MP4")
        need(shutil.disk_usage(p).free > w*h*3*count + 32*1024**2,"Insufficient scratch space for RGB frames")
    with tempfile.TemporaryDirectory(dir=p,prefix=".gdpsx-") as folder:
        tmp=Path(folder)
        (tmp/".gdignore").touch()
        job=tmp/"job.json"
        task=dict(mode=mode,width=w,height=h,dir=tmp.as_posix(),times=times)
        if args.take:
            task["take"]=args.take
        write(job,task)
        cmd=[binary,"--path",p,"--log-file",tmp/"godot.log","--audio-driver","Dummy","--quit-after",str(len(times)+24)]
        if mode=="check":
            cmd+=["--headless"]
        else:
            cmd+=["--rendering-method","gl_compatibility","--disable-vsync","--resolution","64x64","--position","-8192,-8192"]
            driver=os.getenv("GDPSX_DRIVER","opengl3_angle" if WIN else "opengl3")
            cmd+=["--rendering-driver",driver]
        def shoot(env):
            for old in [tmp/"movie.rgb",tmp/"poses.json",*tmp.glob("[0-9]*.png")]:
                old.unlink(missing_ok=True)
            limit,progress=100+3*len(times),None
            if mode!="check":
                # Долгий рендер допустим, пока кадры идут. Первый кадр ждёт ещё и шейдеры.
                limit=float(os.getenv("GDPSX_STALL") or 180)
                need(limit>0,"GDPSX_STALL: нужно положительное число секунд")
                movie=tmp/"movie.rgb"
                def progress():
                    if mode=="render":
                        return movie.stat().st_size//(w*h*3) if movie.exists() else 0
                    return sum(1 for _ in tmp.glob("[0-9]*.png"))
            log=run(cmd+["--","--gd-job",job.as_posix()],p,timeout=limit,env=env,progress=progress)
            # Windows restricted tokens may not expose the OS certificate store.
            # This project uses embedded GLBs and local files for all three offline jobs.
            note="ERROR: Failed to read the root certificate store."
            checked=log.replace(note,"")
            if not any(token in log for token in ("GD-PSX_OK ", "GD-3D_OK ")) or re.search(r"(?mi)^(SCRIPT ERROR|SHADER ERROR|ERROR):",checked):
                raise (Refusal if "SCRIPT ERROR" in log else ValueError)("Godot failed: "+log[-2600:])
            return log
        log=shoot(profile_env(tmp)) if mode=="check" else rendering(tmp,binary,shoot)
        note="ERROR: Failed to read the root certificate store."
        rows=read(tmp/"poses.json")
        need(sha(selected)==initial,"Take changed during Godot sampling")
        rows["take_sha256"]=initial
        version=rows["engine"]
        check_version(version)
        if args.take:
            need(rows.get("take")==args.take,"Godot did not open the selected take")
        from expression import stale
        notices=review(s,rows["frames"],times)+stale(p)
        notices+=staged(p)
        if note in log:
            notices.append("Offline Godot job: Windows certificate store unavailable")
        result=dict(engine=version,gpu=rows["gpu"],frames=len(times),shots=len(s["shots"]),
                    actors=len(s["actors"]),warnings=notices)
        if mode=="stills":
            from PIL import Image,ImageStat
            with publish_dir(dest.parent,".stills-") as d:
                saved=Path(d)/"frames"
                saved.mkdir()
                for i in range(len(times)):
                    f=tmp/f"{i:04d}.png"
                    with Image.open(f) as im:
                        need(im.size==(w,h) and max(ImageStat.Stat(im).stddev)>1,"Blank or invalid preview")
                    shutil.copyfile(f,saved/f.name)
                write(saved/"poses.json",rows)
                saved.rename(dest)
            result.update(out=str(dest),times=[round(t,5) for t in times])
        if mode=="render":
            from movie import encode
            result.update(out=str(dest),video=encode(tmp/"movie.rgb",dest,w,h,s["fps"],count,p,s.get("audio",[])))
        if mode=="check" and dest:
            with publish_dir(dest.parent,".report-") as scratch:
                new_report=Path(scratch)/"check.json"
                write(new_report,rows)
                if WIN:
                    new_report.rename(dest)
                else:
                    os.link(new_report,dest)
            result.update(report=str(dest))
        return result

def parser():
    import scenery
    ap=argparse.ArgumentParser(description=f"GD-3D {VERSION} · {__doc__}")
    ap.add_argument("--version",action="version",version="GD-3D "+VERSION)
    sub=ap.add_subparsers(dest="command",required=True)
    pack=sub.add_parser("pack",help="Create and verify a portable project ZIP")
    pack.add_argument("project",type=Path)
    pack.add_argument("--out",type=Path,required=True)
    check_zip=sub.add_parser("verify-pack",help="Check ZIP inventory and SHA-256 without running project code")
    check_zip.add_argument("archive",type=Path)
    editor=sub.add_parser("open",help="Open a Godot project with isolated Windows profile and diagnostics")
    editor.add_argument("project",type=Path)
    studio=sub.add_parser("studio",help="Native Godot two-sheet editor")
    studio.add_argument("project",type=Path,help="Folder for new projects")
    kate=sub.add_parser("kate",help="Build the independent Kate reference from the two calibrated sheets")
    kate.add_argument("project",type=Path)
    kate.add_argument("--add",action="store_true",help="Register Kate without changing the current take")
    kate.add_argument("--id",default="kate",help="Use a new cast alias")
    for mode in ("measure","pair"):
        c=sub.add_parser(mode)
        if mode=="pair":
            c.add_argument("project",type=Path)
            c.add_argument("alias")
            c.add_argument("--spec",type=Path)
            c.add_argument("--add",action="store_true",help="Register a new ID, leave the take intact")
        else:
            c.add_argument("--out",type=Path,required=True)
        c.add_argument("--body",type=Path,required=True)
        c.add_argument("--head",type=Path,required=True)
    for mode in ("init","cast","check","stills","render"):
        c=sub.add_parser(mode)
        c.add_argument("project",type=Path)
        if mode=="init":
            c.add_argument("--ref",choices=REFS,help="Optional lead. Omit to create scenery alone.")
            c.add_argument("--set",choices=sorted({"studio","studio5",*scenery.sites()}),default="empty")
        if mode=="cast":
            c.add_argument("alias",nargs="?",help="New cast ID. --native keeps the ID of the source project")
            group=c.add_mutually_exclusive_group(required=True)
            group.add_argument("--native",nargs=2,metavar=("PROJECT","ID"),
                               help="Copy a verified native actor from another GD-3D project")
            group.add_argument("--ref",choices=REFS)
            group.add_argument("--model",type=Path,help="Own embedded RIG-32 GLB with the five standard clips")
        if mode in ("check","stills","render"):
            c.add_argument("--out",type=Path,required=mode!="check")
            c.add_argument("--demo",action="store_true",help="В проекте дубля по референсу всё равно взять сцену из take.json")
            c.add_argument("--take",choices=("group","portraits"),help="Open a saved studio5 take without changing take.json")
        if mode=="stills":
            selection=c.add_mutually_exclusive_group()
            selection.add_argument("--at",type=float,nargs="+")
            selection.add_argument("--controls",action="store_true",help="Render the selected take’s control_frames")
            c.add_argument("--width",type=int)
    return ap

def main():
    a=parser().parse_args()
    if a.command=="verify-pack":
        from transfer import verify_pack
        return verify_pack(a.archive)
    if a.command=="pack":
        from transfer import pack
        need(not a.out.resolve().is_relative_to(HOME),
             "Use an output outside the skill installations")
        return pack(a.project,a.out)
    if a.command=="kate":
        from pair import create,KATE,verify_kate
        p=a.project.resolve()
        need(not p.is_relative_to(HOME),"Use a project outside the skill installations")
        verify_kate()
        return create(p,a.id,KATE/'body.png',KATE/'head.png',read(KATE/'marks.json'),a.add)
    if a.command in ("measure","pair"):
        from pair import measure,create
        if a.command=="measure":
            marks=measure(a.body,a.head)
            empty_dir(a.out)
            with a.out.open("x",encoding="utf8") as fp:
                json.dump(marks,fp,indent=2,ensure_ascii=False,allow_nan=False)
            return dict(out=str(a.out),marks=marks)
        p=a.project.resolve()
        need(not p.is_relative_to(HOME),"Use a project outside the skill installations")
        spec=read(a.spec) if a.spec else measure(a.body,a.head)
        return create(p,a.alias,a.body,a.head,spec,a.add)
    if a.command=="studio":
        p=a.project.resolve()
        need(not p.is_relative_to(HOME),"Use a folder outside the skill installations")
        p.mkdir(parents=True,exist_ok=True)
        binary=find_binary()
        cmd=[binary,"--path",str(HOME/"assets/pair/editor"),"--rendering-method","gl_compatibility",
             "--rendering-driver",os.getenv("GDPSX_DRIVER","opengl3_angle" if WIN else "opengl3"),
             "--","--python",sys.executable,"--skill",str(HOME),"--out",str(p)]
        # Give the editor a known writable location before Godot even loads
        # project.godot. This avoids startup crashes with restricted profiles.
        with tempfile.TemporaryDirectory(prefix="gdpsx-studio-",dir=p) as folder:
            profile=Path(folder)
            env=profile_env(profile)
            cmd[1:1]=["--log-file",str(profile/"studio.log")]
            with _spawn(cmd,cwd=profile,env=env) as proc:
                proc.wait()
            if proc.returncode:
                log=profile/"studio.log"
                detail=log.read_text(encoding="utf8",errors="replace")[-1500:] if log.exists() else ""
                raise ValueError(f"Studio PID {proc.pid} exited 0x{proc.returncode & 0xffffffff:08X} {detail}")
        return dict(projects=str(p),godot=str(binary))
    p=a.project.resolve()
    need(not p.is_relative_to(HOME),"Use a project outside the skill installations")
    if a.command=="open":
        return open_project(p)
    if a.command=="init":
        return init_project(p,a,catalog() if a.ref or a.set=="studio5" else {})
    need((p/"project.godot").is_file() and (p/"take.json").is_file(),"Missing GD-3D project")
    if a.command=="cast":
        if a.native:
            source,key=Path(a.native[0]).resolve(strict=True),a.native[1]
            need(a.alias in (None,key),f"Нативный актёр переносится только под своим ID {key}: к нему привязан атлас "
                                       "внутри mesh.res. Роль в дубле назови как угодно")
            if (p/"skin.gd").is_file():
                need_loose_hair(p,source,key)
            return dict(add_native(p,source,key),warnings=outdated(p))
        need(a.alias,"Укажи новый ID актёра: gd.py cast PROJECT ID")
        return add_actor(p,a.alias,a.ref,catalog() if a.ref else {},a.model)
    need(a.demo or not staged(p),f"В проекте дубль по референсу, а {a.command} смотрит на сцену из take.json. Дубль: take.py "
         f"{'check PROJECT' if a.command=='check' else 'render PROJECT OUT.rgb --png DIR'}. Нужна именно сцена из take.json: добавь --demo")
    s=read(take_path(p,a.take))
    count=validate(s,p)
    bank=read(p/"cast.json")
    refs=references_for(bank,s["actors"])
    verify(p,refs,s["actors"])
    return render_stage(a,p,s,count)

if __name__=="__main__":
    for stream in (sys.stdout,sys.stderr):
        stream.reconfigure(encoding="utf-8",errors="backslashreplace")
    try:
        print(json.dumps(main(),ensure_ascii=False,allow_nan=False))
    except (ValueError,TypeError,KeyError,AttributeError,IndexError,OSError,ImportError,OverflowError,subprocess.SubprocessError) as err:
        raise SystemExit(f"GD-3D: {err}") from None
