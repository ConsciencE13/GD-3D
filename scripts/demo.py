"""Build a reproducible four-second portrait example outside this installation."""
import argparse
import json
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace
import cast, gd, cut, atelier

def example(out):
    root=cast.HOME
    out=out.resolve()
    if out.is_relative_to(root):
        raise ValueError("Choose a new project outside GD-3D")
    gd.empty_dir(out)
    with gd.publish_dir(out.parent,".sample-") as scratch:
        base=scratch/"base"
        gd.init_project(base,SimpleNamespace(set="headland",ref=None),{})
        cast.catalog()
        path=scratch/"lead.glb"
        book=cast.read(atelier.BOOK)
        source=atelier.export(path,"woman",book["woman"])
        cast.add_actor(base,"lead",None,{},path)
        bank=cast.read(base/"cast.json")
        bank["lead"]["mouth_mm"]=atelier.MOUTHS[source["base"]]
        cast.write(base/"cast.json",bank)
        cast.write(base/"atelier.json",book)
        cast.write(base/"sources.json",{"lead":source})
        shutil.copyfile(root/"recipes/firefly.gd",base/"firefly.gd")
        spec=cast.read(base/"take.json")
        spec["set"]="firefly"
        cast.write(base/"take.json",spec)
        return cut.draft(base,root/"recipes/short.json",out)

if __name__=="__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project",type=Path)
    try:
        print(json.dumps(example(parser.parse_args().project)))
    except (OSError,KeyError,ValueError) as exc:
        sys.exit(f"demo: {exc}")
