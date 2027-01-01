"""Clean-room CLI test with real Godot. Use a new directory outside the repository."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1]


def run(target,*args):
    cmd=[sys.executable, "-B", str(ROOT/"scripts"/target), *map(str,args)]
    proc=subprocess.run(cmd,cwd=work,env=dict(os.environ,CODEX_HOME=str(work/"absent"),PYTHONUTF8="1"),
                        capture_output=True,encoding="utf-8")
    if proc.returncode:
        raise SystemExit(proc.stderr[-1600:])
    return json.loads(proc.stdout)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination",type=Path)
    parser.add_argument("--stills",action="store_true")
    parser.add_argument("--movie",action="store_true")
    args=parser.parse_args()
    work=args.destination.resolve()
    if work.is_relative_to(ROOT) or work.exists():
        parser.error("Use a new path outside the repository")
    work.mkdir(parents=True)
    project=work/"coast"
    run("gd.py","init",project,"--set","headland")
    data=run("validate.py",project)
    poses=run("gd.py","check",project)
    if poses["frames"]!=24 or data["models"] or poses["actors"]:
        sys.exit("Expected one second without an actor")
    run("checkpoint.py",project,"--revision",0,"--modules","environment","--done","Timing verified",
        "--next","Look at PNG","--track","headland.gd")
    archive=work/"portable.zip"
    run("gd.py","pack",project,"--out",archive)
    run("gd.py","verify-pack",archive)
    dest=work/"restored"
    with zipfile.ZipFile(archive) as z:
        z.extractall(dest)
    if run("checkpoint.py",dest)["changed"] or run("gd.py","check",dest)["frames"]!=24:
        sys.exit("Changed data after archive round-trip")
    if args.stills:
        for i,p in enumerate([project,dest]):
            run("gd.py","stills",p,"--at",0,"--width",800,"--out",work/f"view-{i}")
        from PIL import Image, ImageChops
        with Image.open(work/"view-0/0000.png") as a, Image.open(work/"view-1/0000.png") as b:
            if ImageChops.difference(a.convert("RGB"),b.convert("RGB")).getbbox():
                sys.exit("Inconsistent pixels after restoring project")
    if args.movie:
        video=run("gd.py","render",dest,"--out",work/"film.mp4")["video"]
        if not video["verified"] or video["frames"]!=24:
            sys.exit("Invalid video")
    print(json.dumps(dict(engine=poses["engine"],frames=24,restored=True,
                          pixels_checked=args.stills,video_checked=args.movie,warnings=poses["warnings"])))
