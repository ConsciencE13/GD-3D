"""Convert one verified RIG-32 asset to an independent, editable Godot scene."""
import argparse
from pathlib import Path
import json
import re
import shutil
import subprocess
import sys

import numpy as np
import gd, cast, rig
from timeline import need

SCENE="Он уже сцена Godot: открой cast/ID/actor.tscn. На другую площадку его переносит gd.py cast --native"

def compare(original, saved):
    left, right = dict(original),dict(saved)
    a,b=(np.asarray(data.pop("poses"),dtype=float) for data in (left,right))
    need(left==right,"Mesh, skin, texture, rig or clip structure changed during save")
    need(len(left["skeleton"])==32 and left["bind_count"]==32 and left["surfaces"],"Incomplete rig")
    need(a.shape==b.shape==(25,32*12) and set(left["clips"])==set(cast.CLIPS),"Missing poses")
    need(np.isfinite(a).all() and np.isfinite(b).all(),"Non-finite poses")
    movement=np.ptp(a.reshape(5,5,-1),axis=1).max(axis=1)
    # Stand is intentionally static. Motion must survive for the other four clips.
    need((movement[1:]>1e-6).all(),"A sampled motion clip is static")
    delta=np.abs(a-b).reshape(25,32,12)
    distance=float(np.linalg.norm(delta[:,:,:3],axis=2).max())*1000
    rotation=float(delta[:,:,3:].max())
    need(distance<0.05 and rotation<0.0001, f"Pose mismatch {distance} mm, {rotation} basis")
    return dict(left,poses_sampled=25,max_joint_mm=distance,max_basis_error=rotation)

def build(source,dest,*,folder=""):
    source=source.resolve()
    need(not dest.is_symlink(),"Use a fresh path")
    dest=dest.resolve()
    need(not dest.is_relative_to(cast.HOME),"Choose a path outside the skill")
    gd.empty_dir(dest)
    if not source.exists() and (source.with_suffix("")/"actor.tscn").is_file():
        cast.need_glb({source.stem:dict(ref="native")},[source.stem],SCENE)
    digest=rig.inspect(source)["sha256"]
    binary,version=gd.engine()
    with gd.publish_dir(dest.parent,".actor-") as tmp:
        project=tmp/"project"
        project.mkdir()
        (project/folder).mkdir(exist_ok=True,parents=True)
        shutil.copyfile(gd.TEMPLATE/"project.godot",project/"project.godot")
        shutil.copyfile(gd.TEMPLATE/"keys.gd",project/"keys.gd")
        shutil.copyfile(Path(__file__).with_suffix(".gd"),project/"unpack_actor.gd")
        shutil.copyfile(source,tmp/"input.glb")
        need(digest==cast.sha(tmp/"input.glb"),"Input changed")
        env=gd.profile_env(tmp)
        env["GD_ACTOR_FOLDER"]=folder
        def job(phase, inputs):
            log=gd.run([binary,"--headless","--path",project,"--log-file",tmp/(phase+".log"),
                        "--script","res://unpack_actor.gd","--",*inputs],project,35,env)
            log=log.replace("ERROR: Failed to read the root certificate store.","")
            need("GD-3D_ACTOR_OK" in log and not re.search(r"(?mi)^(SCRIPT ERROR|SHADER ERROR|ERROR):",log),log[-1600:])
            return cast.read(project/"result.json")
        first=job("export",[(tmp/"input.glb").as_posix()])
        (tmp/"input.glb").unlink()
        second=job("reload",[])
        result=dict(compare(first,second),engine=version,source_sha256=digest)
        out=tmp/"result"
        out.mkdir()
        for name in ("*.tscn","*.res","*.tres"):
            for item in (project/folder).glob(name):
                if item.suffix!=".res":
                    need(".glb" not in item.read_text(encoding="utf8").lower(),"GLB dependency retained")
                shutil.copyfile(item,out/item.name)
        if not folder:
            shutil.copytree(cast.HOME/"assets/inspection",out,dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns(".godot","*.uid","*.import"))
            (out/"source.gdshader").write_text("#define GDPSX_SOURCE\n"+(gd.TEMPLATE/"skin.gdshader").read_text("utf8"),"utf8")
        cast.write(out/"verification.json",result)
        out.rename(dest)
        return dict(out=str(dest),engine=version,bones=len(result["skeleton"]),clips=len(result["clips"]),
                    poses=result["poses_sampled"],max_joint_mm=result["max_joint_mm"],
                    max_basis_error=result["max_basis_error"])

def gallery(project,dest):
    project=project.resolve()
    need(not dest.is_symlink(),"Use a fresh path")
    dest=dest.resolve()
    need(not dest.is_relative_to(project) and not dest.is_relative_to(cast.HOME),"Use a separate folder")
    gd.empty_dir(dest)
    bank=cast.read(project/"cast.json")
    need(0<len(bank)<=48,"Choose a cast of 1 to 48 actors")
    cast.need_glb(bank,bank,SCENE)
    actors=[dict(cast=cast.valid_id(name)) for name in bank]
    cast.verify(project,cast.references_for(bank,actors),actors)
    with gd.publish_dir(dest.parent,".gallery-") as tmp:
        result=tmp/"result"
        slots=[]
        for i,alias in enumerate(bank):
            folder=f"actors/{alias}/" if i else ""
            location=result/folder
            build(project/"cast"/(alias+".glb"),location,folder=folder)
            report=cast.read(location/"verification.json")
            need(report["source_sha256"]==bank[alias]["sha256"],"Model changed during export")
            slots.append(dict(id=alias,path=f"res://{folder}Actor.tscn",max_joint_mm=report["max_joint_mm"]))
        cast.write(result/"gallery.json",slots)
        result.rename(dest)
    return dict(out=str(dest),models=len(slots),poses=len(slots)*25,max_joint_mm=max(s["max_joint_mm"] for s in slots))

if __name__=="__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model",type=Path)
    parser.add_argument("dest",type=Path)
    parser.add_argument("--gallery",action="store_true",help="Input is a GD-3D project. Export its entire cast.")
    args=parser.parse_args()
    try:
        print(json.dumps((gallery if args.gallery else build)(args.model,args.dest),allow_nan=False))
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError) as exc:
        sys.exit(f"unpack_actor: {exc}")
