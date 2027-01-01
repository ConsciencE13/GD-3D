"""Build a new Godot take from explicit blocking, a checked storyboard or reviewed PTS."""
import argparse
import bisect
from fractions import Fraction
import json
import math
from pathlib import Path
import re
import shutil
import sys

import board
import cast
from gd import empty_dir, publish_dir
from timeline import need, validate
from transfer import members, MANIFEST
from validate import structure, project_report


def exact(given, expected, label):
    expected = set(expected)
    missing, extra = expected - set(given), set(given) - expected
    need(not missing and not extra, f"{label}: missing {sorted(missing)}, extra {sorted(extra)}")


def remap(timing, fps):
    """Map source cuts to first CFR exposure at/after source PTS, never round backwards."""
    from reel import check_cuts
    pts = [Fraction(v) for v in timing["pts"]]
    end = Fraction(timing["duration"])
    need(len(pts) == timing["count"] and pts and pts[0] == 0 and pts[-1] < end
         and all(a < b for a, b in zip(pts, pts[1:])), "Expected ordered PTS starting at zero")
    need(timing["cut_source"] == "manual", "Review reel.py cuts, then scan again with --cuts")
    check_cuts(timing["cuts"], len(pts))
    frames = math.ceil(end * fps)
    starts = [math.ceil(pts[i] * fps) for i in [0, *timing["cuts"]]]
    need(all(a < b for a, b in zip(starts, starts[1:] + [frames])),
         "Shot has no exposure. Choose a higher fps")
    mapping = [bisect.bisect_right(pts, Fraction(i, fps)) - 1 for i in range(frames)]
    first = timing.get("start", 0)
    return frames, starts, {"source_pts": timing["pts"], "source_duration": str(end),
                             "first_source_frame": first, "source_frames": [first+i for i in mapping],
                             "unexposed_source_frames": len(pts)-len(set(mapping)),
                             "repeated_frames": frames-len(set(mapping))}


def positive(n):
    need(type(n) is int and n > 0, "Expected a positive integer frame count or fps")
    return n


def compose(project, plan, story=None, timing=None):
    need(not (story and timing), "Choose one clock")
    fields = {"title","size","look","roles","cameras","audio","beats","fps","total_frames","starts"}
    need(not set(plan)-fields, f"Unknown plan fields: {sorted(set(plan)-fields)}")
    roles, cameras = plan["roles"], plan["cameras"]
    original = board.load(project/"take.json")
    receipt = {"source_take_sha256": board.digest(project/"take.json")}
    if story:
        data, rows, _ = board.validate(story)
        fps, frames = data["fps"], data["total_frames"]
        shots = [(row["shot_id"], row["start"]) for row in rows]
        cast_ids = {a["role"] for scene in data["scenes"] for s in scene["shots"] for a in s["actors"]}
        exact(roles, cast_ids, "Board roles")
        receipt.update(board_sha256=board.digest(story), revision=data["revision"],
                       dialogue=[cue for sc in data["scenes"] for sh in sc["shots"] for cue in sh["sound"]["dialogue"]])
        need("fps" not in plan, "FPS is owned by the storyboard")
    else:
        fps = positive(plan["fps"])
        if timing:
            frames, starts, meta = remap(board.load(timing), fps)
            shots = [(f"shot-{i:03}", v) for i,v in enumerate(starts,1)]
            receipt.update(timing_sha256=board.digest(timing), **meta)
        else:
            frames = positive(plan["total_frames"])
            shots = list(plan["starts"].items())
            need(all(type(t) is int for _,t in shots),"Use integer frames")
            shots.sort(key=lambda item:item[1])
    if story or timing:
        need(not {"starts","total_frames"}.intersection(plan), "Duplicate clock fields in plan")
    need(shots and shots[0][1] == 0 and all(a[1]<b[1] for a,b in zip(shots,shots[1:]))
         and shots[-1][1] < frames, "Shots must start at frame zero and have positive lengths")
    exact(cameras, (sid for sid,_ in shots), "Camera IDs")
    bank = board.load(project/"cast.json")
    actors = []
    for name, row in roles.items():
        need("id" not in row and "cast" in row and "path" in row, f"{name}: specify cast and path, ID comes from role")
        need(row["cast"] in bank, f"{name}: unregistered cast {row['cast']}")
        actors.append(dict(row,id=name))
    tracks, controls = [], {0,frames-1}
    for sid,frame in shots:
        cam = cameras[sid]
        missing = [k for k in ("eye","aim") if k not in cam]
        if not ({"fov","ortho"} & set(cam)):
            missing.append("fov or ortho")
        need(not missing, f"{sid}: missing coordinates or lens {missing}")
        need(not {"id","at"}.intersection(cam), f"{sid}: ID and time come from edit")
        tracks.append(dict(cam,id=sid,at=frame/fps))
        controls.update(range(max(0,frame-2),min(frames,frame+2)))
    for label, frame in plan.get("beats",{}).items():
        need(type(frame) is int and 0<=frame<frames, f"{label}: beat outside edit")
        controls.add(frame)
    w,h = plan.get("size",[original["width"],original["height"]])
    take = dict(original, title=plan.get("title",data["title"] if story else original.get("title","Film")),
                width=w,height=h,duration=frames/fps,fps=fps,shots=tracks,actors=actors,
                look={**original["look"],**plan.get("look",{})},control_frames=sorted(controls))
    if "audio" in plan:
        take["audio"]=plan["audio"]
    elif take.get("audio"):
        raise ValueError("Specify audio tracks explicitly for this edit, or [] for silence")
    structure("scene",take)
    need(validate(take,project)==frames,"Frame count mismatch")
    cast.verify(project,cast.references_for(bank,actors),actors)
    receipt.update(frames=frames, fps=fps, cuts=dict(shots), beats=plan.get("beats",{}),
                   bindings={k:{"cast":v["cast"],"sha256":bank[v["cast"]]["sha256"]} for k,v in roles.items()})
    return take,receipt


def draft(project, plan_path, out, story=None, timing=None, recast=None):
    project, out = project.resolve(strict=True), out.resolve()
    need(not (out.is_relative_to(project) or out.is_relative_to(cast.HOME) or project.is_relative_to(cast.HOME)),
         "Use separate project and destination paths outside the skill")
    empty_dir(out)
    project_report(project)
    if recast:
        need(not any((plan_path,story,timing)), "Recast only preserves the existing clock")
        name,alias=recast
        take=cast.read(project/"take.json")
        actor=next((a for a in take["actors"] if a["id"]==name),None)
        need(actor, f"Unknown role: {name}")
        bank=cast.read(project/"cast.json")
        need(alias in bank and alias!=actor["cast"],"Register a different cast ID first")
        receipt=dict(source_take_sha256=board.digest(project/"take.json"),role=name,
                     previous=actor["cast"],cast=alias,model_sha256=bank[alias]["sha256"])
        actor["cast"]=alias
        cast.verify(project,cast.references_for(bank,[actor]),[actor])
    else:
        take, receipt = compose(project,board.load(plan_path),story,timing)
        receipt["plan_sha256"]=board.digest(plan_path)
    with publish_dir(out.parent,".draft-") as tmp:
        root=tmp/"project"
        for f in members(project):
            rel=f.relative_to(project)
            if str(rel)==MANIFEST:
                continue
            dst=root/rel
            dst.parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(f,dst)
        for sub in ("audio","cast"):
            (root/sub).mkdir(exist_ok=True)
        archive=root/"edits"/receipt["source_take_sha256"]
        index = 0
        while archive.exists():
            index += 1
            archive = root/"edits"/(receipt["source_take_sha256"]+f"-{index}")
        archive.mkdir(parents=True,exist_ok=False)
        need(board.digest(root/"take.json")==receipt["source_take_sha256"], "Source take changed")
        (root/"take.json").rename(archive/"before.json")
        if not recast:
            shutil.copyfile(plan_path,archive/"plan.json")
            need(board.digest(archive/"plan.json")==receipt["plan_sha256"],"Plan changed during copy")
        cast.write(archive/"edit.json",receipt)
        cast.write(root/"take.json",take)
        config=root/"project.godot"
        text=config.read_text(encoding="utf-8")
        for k in ("width","height"):
            text=re.sub(rf"(?m)^window/size/viewport_{k}=\d+$",f"window/size/viewport_{k}={take[k]}",text)
        if not recast and text!=config.read_text(encoding="utf-8"):
            config.write_text(text,encoding="utf-8",newline="\n")
        result=project_report(root)
        root.rename(out)
    return dict(result,project=str(out), edit=f"edits/{archive.name}/edit.json",rendered=False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("project",type=Path)
    p.add_argument("plan",type=Path,nargs="?")
    p.add_argument("out",type=Path)
    group=p.add_mutually_exclusive_group()
    group.add_argument("--board",type=Path)
    group.add_argument("--timing",type=Path)
    group.add_argument("--recast",nargs=2,metavar=("ROLE","CAST_ID"))
    a=p.parse_args()
    if bool(a.plan)==bool(a.recast):
        p.error("Provide a plan or use PROJECT OUT --recast ROLE CAST_ID")
    return draft(a.project,a.plan,a.out,a.board,a.timing,a.recast)


if __name__=="__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        print(json.dumps(main(),indent=2))
    except (OSError,ValueError,KeyError,IndexError,TypeError,AttributeError,ZeroDivisionError) as exc:
        sys.exit(f"cut: {exc}")
