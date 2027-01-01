"""Render two trusted RIG-32 atelier projects using the same head-turn clip."""
import argparse
import os
import shutil
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]/"scripts"))
import gd
import movie

def compare(before, after, output):
    before, after, output = before.resolve(), after.resolve(), output.resolve()
    if output.is_relative_to(before) or output.is_relative_to(after):
        raise ValueError("Write review outside both projects")
    gd.empty_dir(output)
    output.mkdir()
    binary, version = gd.engine()
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        folder=Path(temp)
        for mode,root in (("before",before),("after",after)):
            cmd=[binary,"--path",root,"--log-file",folder/(mode+".log"),"--audio-driver","Dummy",
                 "--quit-after","250","--rendering-method","gl_compatibility","--disable-vsync",
                 "--resolution","1280x720","--position","-8192,-8192",
                 "--rendering-driver",os.getenv("GDPSX_DRIVER","opengl3_angle" if gd.WIN else "opengl3"),
                 "--script",HERE.with_suffix(".gd").as_posix(),"--",folder.as_posix(),mode]
            log=gd.run(cmd,root,timeout=200,env=gd.profile_env(folder))
            log=log.replace("ERROR: Failed to read the root certificate store.","")
            if "COMPARISON_OK" not in log or "ERROR:" in log:
                sys.exit(log[-2500:])
        print(version,movie.encode(folder/"review.rgb",output/"Turn.mp4",1280,720,30,96,after,[]))
        for entry in folder.glob("frame_*.png"):
            shutil.copyfile(entry,output/entry.name)

def board(before,after,project,png):
    """Compose the two --relief captures with Godot labels."""
    if png.exists() or not all((p/name).is_file() for p in (before,after)
                               for name in ("clay-35.png","skin-35.png")):
        raise ValueError("Use two completed --relief folders and a free PNG name")
    binary,_=gd.engine()
    with tempfile.TemporaryDirectory(dir=png.parent) as tmp:
        folder=Path(tmp)
        cmd=[binary,"--path",project,"--log-file",folder/"board.log","--audio-driver","Dummy",
             "--quit-after","30","--rendering-method","gl_compatibility","--disable-vsync",
             "--resolution","1280x720","--position","-8192,-8192",
             "--rendering-driver",os.getenv("GDPSX_DRIVER","opengl3_angle" if gd.WIN else "opengl3"),
             "--script",HERE.with_name("board.gd").as_posix(),"--",
             before.as_posix(),after.as_posix(),png.as_posix()]
        log=gd.run(cmd,project,timeout=90,env=gd.profile_env(folder))
        if "BOARD_OK" not in log:
            sys.exit(log[-2400:])

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("before","after","output"):
        parser.add_argument(name,type=Path)
    parser.add_argument("--board",type=Path,help="For two --relief folders provide a trusted atelier project")
    args=parser.parse_args()
    if args.board:
        board(args.before.resolve(),args.after.resolve(),args.board.resolve(),args.output.resolve())
    else:
        compare(args.before,args.after,args.output)
