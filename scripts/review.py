"""Inspect a finished MP4 on the take's frame grid and extract contact sheets."""
import argparse
from bisect import bisect_left
from fractions import Fraction
import json
from pathlib import Path
import sys

import av
import numpy as np
from PIL import Image, ImageDraw
import cast
import movie
from timeline import board, validate, need
from gd import take_path, empty_dir, publish_dir
from validate import project_report


def review(project, video, dest, take=None):
    project = project.resolve()
    project_report(project,take)
    path=take_path(project,take)
    s=cast.read(path)
    n=validate(s,project)
    fps=s["fps"]
    samples=round(Fraction(n*movie.RATE,fps)) if s.get("audio") else 0
    metrics=movie._verify(video,s["width"],s["height"],fps,n,samples)
    keys=set(s.get("control_frames",[]))
    keys.update(round(t*fps) for t in board(s,n))
    for shot in s["shots"]:
        f=bisect_left(range(n),shot["at"],key=lambda i:i/fps)
        keys.update(range(max(0,f-2),min(n,f+2)))
    metrics.update(review_frames=sorted(keys),take_sha256=cast.sha(path),mp4_sha256=cast.sha(video),
                   verification_scope="technical stream and timing checks only",
                   visual_review="pending",audio_review="pending" if samples else "silent take")
    dest=dest.resolve()
    need(not dest.is_relative_to(cast.HOME),"Write outside installation")
    empty_dir(dest)
    with publish_dir(dest.parent,".review-") as tmp:
        target=tmp/"review"
        target.mkdir()
        peak=0.0
        frame_id=placed=0
        width=210 if s["height"]>s["width"] else 320
        height=min(380,round(width*s["height"]/s["width"]))
        cells=12
        with av.open(str(video)) as container:
            for frame in container.decode():
                if isinstance(frame,av.AudioFrame):
                    peak=max(peak,float(np.max(np.abs(frame.to_ndarray()))))
                    continue
                if frame_id in keys:
                    if placed%cells==0:
                        sheet=Image.new("RGB",((width+8)*4,(height+30)*3),"#111720")
                        draw=ImageDraw.Draw(sheet)
                    x=(placed%4)*(width+8)+4
                    y=(placed%cells//4)*(height+30)+4
                    im=frame.to_image()
                    im.thumbnail((width,height),Image.Resampling.LANCZOS)
                    sheet.paste(im,(x+(width-im.width)//2,y))
                    draw.text((x+4,y+height+3),f"{frame_id:05d}    {frame_id/fps:.3f} s",fill="#f4db95")
                    placed+=1
                    if placed%cells==0 or placed==len(keys):
                        sheet.save(target/f"cuts-{(placed-1)//cells+1:02}.jpg",quality=95)
                frame_id+=1
        need(placed==len(keys),"Missing review exposures")
        if samples:
            metrics["decoded_peak"]=peak
            metrics["audio_warning"]="Check for silence" if peak<.001 else None
        cast.write(target/"review.json",metrics)
        target.rename(dest)
    return metrics


if __name__=="__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("project",type=Path)
    p.add_argument("video",type=Path)
    p.add_argument("dest",type=Path)
    p.add_argument("--take",choices=["group","portraits"])
    a=p.parse_args()
    try:
        print(json.dumps(review(a.project,a.video,a.dest,a.take),indent=2))
    except (KeyError,OSError,ValueError,TypeError,EOFError,av.error.FFmpegError) as e:
        sys.exit(f"review: {e}")
