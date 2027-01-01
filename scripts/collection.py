"""Build all eight RIG-32 figures once in a single Python process."""
import argparse
import json
from pathlib import Path
import sys
import time
import cast, design, gd
from timeline import need

# Keep the clothes constant so changes in the torso remain visible.
GROUPS = [
    ("woman", "Базовая", "face.hair=bob"),
    ("woman_slim", "Стройная", "face.hair=bob palette.hair=#b27642 face.jaw=0.94 face.spacing=0.97 face.smile=0.6"),
    ("woman_athletic", "Спортивная", "face.hair=bun palette.hair=#321e1b face.brow=0.26 face.eyes=0.97 face.width=1.04"),
    ("woman_full", "Полная", "palette.hair=#913e22 face.width=1.08 face.jaw=1.06 face.freckles=true"),
    ("man", "Обычный", "face.hair=crop"),
    ("man_muscular", "Мускулистый", "face.hair=bald face.jaw=1.09 face.brow=0.23 face.beard=true"),
    ("man_broad", "Плечистый", "face.hair=crop palette.hair=#b08053 face.width=1.04 face.nose=1.1"),
    ("man_full", "Полный", "face.hair=crop face.beard=true palette.hair=#282024 face.width=1.12 face.smile=0.38"),
]

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project",type=Path)
    args=parser.parse_args(argv)
    project=args.project.resolve()
    need(not args.project.is_symlink() and not project.is_relative_to(cast.HOME),
         "Choose a new folder outside GD-3D")
    gd.empty_dir(project)
    durations={}
    with gd.publish_dir(project.parent,".fig-") as tmp:
        studio=tmp/"studio"
        for figure,_,fields in GROUPS:
            start=time.perf_counter()
            command=[str(studio),figure,"--figure",figure]
            if durations:
                command+=["--add"]
            for change in fields.split():
                command+=["--set",change]
            design.main(command)
            durations[figure]=round(time.perf_counter()-start,3)
        cast.verify(studio,{},[{"cast":key} for key in durations])
        studio.rename(project)
    return dict(project=str(project),seconds=durations)

if __name__=="__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        print(json.dumps(main(),allow_nan=False))
    except (OSError,ValueError,TypeError,KeyError) as error:
        sys.exit(f"collection: {error}")
