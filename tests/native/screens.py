"""Take real UI snapshots into a fresh external directory."""
import argparse
import os
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]/"scripts"))
import gd

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project",type=Path)
    parser.add_argument("frames",type=Path)
    parser.add_argument("--relief",action="store_true",help="Inspect facial profiles in neutral lighting")
    args=parser.parse_args()
    root=args.project.resolve(strict=True)
    out=args.frames.resolve()
    gd.empty_dir(out)
    out.mkdir()
    binary,version=gd.engine()
    with tempfile.TemporaryDirectory(dir=out.parent) as d:
        tmp=Path(d)
        cmd=[binary,"--path",root,"--log-file",tmp/"screens.log","--audio-driver","Dummy",
             "--quit-after","130","--rendering-method","gl_compatibility","--disable-vsync",
             "--resolution","1280x720","--position","-8192,-8192",
             "--rendering-driver",os.getenv("GDPSX_DRIVER","opengl3_angle" if gd.WIN else "opengl3"),
             "--script",(HERE.with_name("relief.gd") if args.relief else HERE.with_suffix(".gd")).as_posix(),"--",out.as_posix()]
        log=gd.run(cmd,root,timeout=90,env=gd.profile_env(tmp))
        log=log.replace("ERROR: Failed to read the root certificate store.","")
        if "SCREENS_OK" not in log or "ERROR:" in log:
            sys.exit(log[:2400])
        print(version,out,len(list(out.glob("*.png"))))
