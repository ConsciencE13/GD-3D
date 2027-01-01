"""Inspect or change a local selection on a new RIG-32 GLB. No in-place edits."""
import argparse
import json
import math
from pathlib import Path
import sys
import tempfile

import numpy as np

import cast
import rig
from rig_schema import NAMES
from timeline import need


def selected(doc, data, bone, box=None):
    need(bone in NAMES,"Unknown bone")
    parts=doc["meshes"][0]["primitives"]
    need(len(parts)==1,"Select a single-surface actor")
    attr=parts[0]["attributes"]
    pos=rig._array(doc,data,attr["POSITION"],"POSITION","VEC3")
    ids=rig._array(doc,data,attr["JOINTS_0"],"JOINTS_0","VEC4",(5121,5123))
    w=rig._array(doc,data,attr["WEIGHTS_0"],"WEIGHTS_0","VEC4")
    mask=((ids==NAMES.index(bone))&(w>0)).any(axis=1)
    if box is not None:
        low,high=np.array(box,dtype=float).reshape(2,3)
        need(np.isfinite([low,high]).all() and (high>=low).all(),"Expected ordered XYZ bounds in metres")
        mask &= ((pos>=low)&(pos<=high)).all(axis=1)
    hit=np.flatnonzero(mask)
    need(len(hit)>0,"Empty bone selection, check side and bind-space bounds")
    return attr,pos,ids,w,hit


def writable(doc, attr, name):
    """Do not patch shared or partially overlapping buffer views."""
    index=attr[name]
    block=doc["accessors"][index]["bufferView"]
    views=doc["bufferViews"]
    offset=views[block].get("byteOffset",0)
    end=offset+views[block]["byteLength"]
    for idx,v in enumerate(views):
        start=v.get("byteOffset",0)
        need(idx==block or end<=start or offset>=start+v["byteLength"],"Overlapping GLB views")
    need(sum(a["bufferView"]==block for a in doc["accessors"])==1 and
         list(attr.values()).count(index)==1 and
         not any(im.get("bufferView")==block for im in doc.get("images",[])) and
         not any(index in (s["input"],s["output"]) for c in doc["animations"] for s in c["samplers"]),
         f"Expected a separate {name} accessor")


def adjust(model, bone, *, box=None, target=None, amount=None, tint=None, out=None, expected=None):
    doc,buf,digest=cast.load_glb(model)
    rig.check_data(doc,buf,require_all=True)
    raw=bytearray(buf.obj)
    data=memoryview(raw)[len(raw)-len(buf):]
    attr,pos,ids,w,hit=selected(doc,data,bone,box)
    report=dict(source_sha256=digest,bone=bone,box=box,vertices=len(hit),part_bounds=[
        pos[hit].min(axis=0).tolist(),pos[hit].max(axis=0).tolist()])
    change=bool(target is not None or tint is not None or amount is not None)
    need(bool(out)==change,"Provide --out with --to and --fraction, or with --tint")
    if not change:
        return report
    need(expected==digest,"Pass --sha256 from the inspected source GLB")
    out=Path(out)
    need(out.suffix.lower()==".glb" and not out.resolve().is_relative_to(cast.HOME)
         and not out.exists() and not out.is_symlink(),"Choose a new GLB outside the installation")
    if target is not None or amount is not None:
        need(target in NAMES and target!=bone and type(amount) in (float,int) and 0<amount<=1,
             "Specify a different target and fraction in (0,1]")
        for name in ("WEIGHTS_0","JOINTS_0"):
            writable(doc,attr,name)
        src,dst=NAMES.index(bone),NAMES.index(target)
        for i in hit:
            values={int(k):float(v) for k,v in zip(ids[i],w[i]) if v>0}
            delta=values[src]*amount
            values[src]-=delta
            values[dst]=values.get(dst,0)+delta
            influences=sorted(((v,k) for k,v in values.items() if v>0),reverse=True)
            need(len(influences)<=4,f"Vertex {i} would require a fifth influence")
            ids[i]=0
            w[i]=0
            total=sum(v for v,k in influences)
            for j,(v,k) in enumerate(influences):
                ids[i,j]=k
                w[i,j]=v/total
        report.update(target=target,fraction=amount)
    if tint is not None:
        need(len(tint)==3 and all(math.isfinite(c) and 0<=c<=4 for c in tint),"Expected RGB factors 0..4")
        writable(doc,attr,"COLOR_0")
        rgb=rig._array(doc,data,attr["COLOR_0"],"COLOR_0","VEC3")
        rgb[hit]=np.clip(rgb[hit]*tint,0,1)
        report.update(tint=tint)
    with tempfile.TemporaryDirectory() as temp:
        candidate=Path(temp)/"test.glb"
        candidate.write_bytes(raw)
        report["model"]=rig.inspect(candidate)
        need(report["model"]["sha256"]!=digest,"No changes in selected vertices")
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open("xb") as f:
        f.write(raw)
    return report


if __name__=="__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("model",type=Path)
    p.add_argument("--bone",required=True,choices=NAMES)
    p.add_argument("--box",nargs=6,type=float,help="min XYZ max XYZ in T-pose metres")
    p.add_argument("--to",choices=NAMES,dest="target")
    p.add_argument("--fraction",type=float,dest="amount")
    p.add_argument("--tint",nargs=3,type=float,help="Multiply selected linear RGB values")
    p.add_argument("--sha256",dest="expected")
    p.add_argument("--out",type=Path)
    try:
        print(json.dumps(adjust(**vars(p.parse_args())),indent=2,allow_nan=False))
    except (KeyError,TypeError,ValueError,OSError,IndexError) as exc:
        sys.exit(f"rig edit: {exc}")
