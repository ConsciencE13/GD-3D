"""Pair decoded face details at the same exposure. Keep lip and eye crops at 1:1."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import sys

import av
from PIL import Image, ImageDraw

from cast import read
from expression import need, number
from reel import matrix
from timeline import frame_count


def marks(project, role, indices, table):
    if table:
        rows = read(table)
        points = {}
        for i, x, y, ex, ey in rows:
            need(type(i) is int and i >= 0 and i not in points, "Invalid or duplicate detail frame")
            points[i]=[x,y,ex,ey]
        return points
    take = read(project/"take.json")
    path = (project/take["animation_file"]).resolve(strict=True)
    need(path.is_relative_to(project.resolve()),"Expected local acting data")
    data=read(path)
    cols=data["columns"]
    need(indices and len(indices)==len(set(indices)), "Choose distinct review frames or a marks file")
    points = {}
    for i in indices:
        need(0<=i<len(data[role]), "Frame out of bounds")
        row=data[role][i]
        points[i]=[row[cols.index(c)] for c in ("mouth_x","mouth_y","eye_x","eye_y")] if row else []
    return points


def decode(movie, points):
    pts, images = [], {}
    with av.open(str(movie)) as container:
        need(bool(container.streams.video), "No video stream")
        for i,frame in enumerate(container.decode(video=0)):
            need(frame.pts is not None and not frame.is_corrupt and not frame.rotation,
                 "Need unrotated, timed, intact video")
            t=frame.pts*Fraction(frame.time_base)
            if i==0:
                origin=t
                size=frame.width,frame.height
            need((frame.width,frame.height)==size and (not pts or t-origin>pts[-1]), "Frame order or size")
            pts.append(t-origin)
            if i not in points or not points[i]:
                continue
            x,y,ex,ey=points[i]
            need(all(number(v,-100000,100000) for v in (x,y,ex,ey)), "Invalid coordinates")
            if (ex,ey)==(0,0) or not (0<=x<size[0] and 0<=y<size[1] and 0<=ex<size[0] and 0<=ey<size[1]):
                continue
            rgb=frame.to_image(src_colorspace=matrix(frame))
            # The left panel shows both landmarks, the right panels are unscaled.
            h=max(80, round(1.24*((x-ex)**2+(y-ey)**2)**.5))
            cx,cy=round((ex+x)/2),round((ey+y)/2)
            face=rgb.crop((cx-h,cy-h,cx+h,cy+h)).resize((304,304),Image.Resampling.LANCZOS)
            detail=Image.new("RGB",(704,304),"#181e24")
            detail.paste(face,(0,0))
            for a,b,top in ((ex,ey,0),(x,y,154)):
                a,b=round(a),round(b)
                detail.paste(rgb.crop((a-198,b-75,a+198,b+75)),(308,top))
            images[i]=detail
    need(pts and all(0<=k<len(pts) for k in points),"Missing requested exposure")
    return pts,size,images


def review(project,movie,out,role=None,frames=None,table=None,before=None,ledger=None):
    need(not out.exists(),"Choose a fresh QA directory")
    samples=marks(project,role,frames,table)
    need(0<len(samples)<=120,"Choose 1 to 120 frames per review")
    pts,size,current=decode(movie,samples)
    need(current,"No on-screen facial landmarks in selection")
    if ledger:
        meta=read(ledger/"timing.json")
        need([Fraction(x) for x in meta["pts"]]==pts and tuple(meta["size"])==size,
             "Timing or dimensions differ from reference")
    else:
        take=read(project/"take.json")
        need([take["width"],take["height"]]==list(size),"Take resolution differs")
        if (project/"exposure.json").exists():
            actual=read(project/"exposure.json")["pts"]
            need(len(actual)==len(pts) and all(abs(float(a)-b)<1e-7 for a,b in zip(pts,actual)),
                 "Player PTS differ")
        else:
            need(len(pts)==frame_count(take["duration"],take["fps"]) and
                 all(t*take["fps"]==i for i,t in enumerate(pts)), "Take PTS differ")
    columns=[("AFTER",current)]
    if before:
        old,dimensions,previous=decode(before,samples)
        need((old,dimensions)==(pts,size),"Baseline size or PTS differ")
        columns.insert(0,("BEFORE",previous))
    out.mkdir(parents=True)
    ids=sorted(current)
    for first in range(0,len(ids),4):
        page=ids[first:first+4]
        panel=Image.new("RGB",(716*len(columns),342*len(page)),"#10151b")
        draw=ImageDraw.Draw(panel)
        for j,i in enumerate(page):
            for c,(name,images) in enumerate(columns):
                x,y=716*c+6,342*j
                draw.text((x,y+8),f"{name}   #{i}   {float(pts[i]):.4f} s    |    EYES / LIPS   1:1",
                          fill="#d4efea")
                panel.paste(images[i],(x,y+30))
        panel.save(out / f"faces-{page[0]:05d}.png")
    report={"frames":len(pts),"points":samples,"shown":ids,"hidden_or_offscreen":sorted(set(samples)-set(ids)),
            "pts":[str(pts[i]) for i in ids],"visual_review":"pending"}
    (out/"report.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")
    return report


if __name__=="__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("project","movie","out"):
        p.add_argument(key,type=Path)
    p.add_argument("--role")
    p.add_argument("--frames",type=int,nargs="+")
    for key in ("table","before","ledger"):
        p.add_argument("--"+key,type=Path)
    args=p.parse_args()
    if bool(args.table)==bool(args.role or args.frames) or bool(args.role)!=bool(args.frames):
        p.error("Use --role and --frames together or --table marks.json")
    try:
        print(json.dumps(review(**vars(args))))
    except (ValueError, KeyError, TypeError, IndexError, OSError, av.FFmpegError) as exc:
        sys.exit(f"expression review: {exc}")
