"""Create fitted characters from the local detailed catalogue and an editable costume recipe."""
import io
import json
import argparse
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from PIL import Image, ImageColor
import numpy as np
import gd,cast,rig,pair_rig,rig_schema
import atelier_body,atelier_head,atelier_gear,atelier_cloth
from timeline import need,validate

BOOK=cast.HOME/"recipes/atelier.json"
BASES=dict(woman="mira",woman_slim="beach_girl",woman_athletic="mira",woman_full="kate",
           man="relay",man_muscular="relay",man_broad="patrol",man_full="vibeman")
MOUTHS=dict(mira=[1558.5,103.1,25,0],beach_girl=[1594,109,26,-1.5],
            kate=[1504.918,116.77,30.358,-.961],patrol=[1583.5,136.7,27.5,-3],
            relay=[1532,135.5,33,9.5],vibeman=[1635.5,119.7,21,-2.7])

def inputs(base):
    if base=="kate":
        from pair import KATE,verify_kate
        verify_kate()
        path=KATE/"kate.glb"
    else:
        path=cast.LIBRARY/(base+".glb")
    d,b,digest=cast.load_glb(path)
    rig.check_data(d,b,require_all=True)
    v=d["bufferViews"][d["images"][0]["bufferView"]]
    atlas=Image.open(io.BytesIO(b[v["byteOffset"]:v["byteOffset"]+v["byteLength"]])).convert("RGB")
    p=d["meshes"][0]["primitives"][0]
    a=p["attributes"]
    attrs=[]
    for name,kind in [("POSITION","VEC3"),("NORMAL","VEC3"),("TEXCOORD_0","VEC2"),
                      ("COLOR_0","VEC3"),("JOINTS_0","VEC4"),("WEIGHTS_0","VEC4")]:
        codes=(5121,5123) if name=="JOINTS_0" else (5126,)
        attrs.append(rig._array(d,b,a[name],name,kind,codes).copy())
    idx=rig._array(d,b,p["indices"],"indices","SCALAR",(5121,5123,5125))
    attrs.append(idx.reshape(-1,3).astype("i4"))
    return d,b,digest,atlas,attrs

def unit(v):
    return v/np.maximum(1.e-12,np.linalg.norm(v,axis=1,keepdims=True))

def normals(pos,faces):
    a,b,c=pos[faces].transpose(1,0,2)
    raw=np.cross(b-a,c-a)
    n=np.zeros_like(pos)
    for i in range(3):
        np.add.at(n,faces[:,i],raw)
    return unit(n)

def costume(figure,info,atlas,arrays):
    base=BASES[figure]
    pos,n,uv,rgb,joints,weights,idx=arrays
    old=normals(pos,idx)
    original=pos.copy()
    atelier_head.sculpt(base,figure,pos,joints,weights,uv,rgb,atlas,info.get("face"))
    pos+=atelier_body.sculpt(base,figure,original,joints,weights,info.get("body"))-original
    pos[:]=original+(pos-original)*info["fit"]
    if base=="kate":
        # Separate the turned hem from the thigh where the forward leg
        # meets fabric stretched across both hips. Feet and knees stay fixed.
        height=original[:,1]
        leg=(uv[:,0]<.03)&(height>.53)&(height<.88)
        cloth=(uv[:,0]>.23)&(height>.68)&(height<.90)
        fade=np.interp(height,[.53,.65,.70,.76,.885],[0,.44,1,.72,0])
        pos[leg,2]*=1.-.28*fade[leg]
        pos[cloth,2]*=1.+.24*fade[cloth]
        pos[cloth,0]*=1.+.025*fade[cloth]
    new=normals(pos,idx)
    # Rotate imported split normals by the change of each local tangent plane.
    cross=np.cross(old,new)
    nn=unit(n+np.cross(cross,n)+np.cross(cross,np.cross(cross,n))/np.maximum(.001,1+(old*new).sum(1,keepdims=True)))
    atelier_cloth.tint(base,figure,atlas,*[ImageColor.getrgb(info[k]) for k in ("fabric","trim")])
    if base=="relay":
        # Separately modelled placket, collar and buttons use the neutral UV swatch.
        x,y,z=pos.T
        cloth=(np.max(uv,axis=1)<.005)&(rgb[:,0]>rgb[:,1]*3.5)&(y>1.18)&(y<1.51)
        color=np.asarray(ImageColor.getrgb(info["trim"]))/255.
        rgb[cloth]=np.clip(rgb[cloth,0:1]*color**2,0,1)
    parts=atelier_gear.gear(base,figure,pos,joints,weights) if info["gear"] else []
    if info["gear"] and figure=="woman_athletic":
        parts.append(atelier_gear.sports_glasses())
    if info["gear"] and figure=="man_muscular":
        parts.append(atelier_gear.headband())
    if base=="relay" and figure=="man_muscular":
        # The verified relay topology has a separate nine-part headset.
        # Strip that complete island for the athlete, keeping ears and sideburns.
        mask=(idx>=12159)&(idx<12781)
        need(len(pos)==24511 and not (mask.any(1)^mask.all(1)).any(),"Headset topology changed")
        idx=idx[~mask.all(1)]
        keep=np.ones(len(pos),bool)
        keep[12159:12781]=False
        idx=np.cumsum(keep)[idx]-1
        pos,nn,uv,rgb,joints,weights=[a[keep] for a in (pos,nn,uv,rgb,joints,weights)]
    result=[[item] for item in [pos,nn,uv,rgb,joints,weights,idx]]
    count=len(pos)
    if parts:
        w,h=atlas.size
        enlarged=Image.new("RGB",(w,h+10),"white")
        enlarged.paste(atlas)
        enlarged.paste(atlas.crop((0,h-1,w,h)).resize((w,2)),(0,h))
        uv[:,1]*=h/(h+10)
        atlas=enlarged
    for part in parts:
        coord=np.asarray(part["positions"],dtype="f")
        faces=np.asarray(part["faces"],dtype="i4")
        m=len(coord)
        ids=np.zeros((m,4),dtype="u2")
        ids[:,0]=rig_schema.NAMES.index(part["bone"])
        ww=np.zeros((m,4),dtype="f")
        ww[:,0]=1
        attrs=[coord,normals(coord,faces),np.tile([.5,(h+6)/(h+10)],(m,1)),part["rgb"],ids,ww,faces+count]
        for values,attr in zip(result,attrs,strict=True):
            values.append(attr)
        count+=m
    result=[np.concatenate(a).astype(t) for a,t in zip(result,["<f4"]*4+["<u2","<f4","<u4"],strict=True)]
    need(all(np.isfinite(a).all() for a in result),"Non-finite geometry")
    return result,atlas,count-len(pos)

def export(model,figure,info):
    base=BASES[figure]
    d,b,digest,atlas,arrays=inputs(base)
    geometry,atlas,added=costume(figure,info,atlas,arrays)
    png=io.BytesIO()
    atlas.save(png,format="PNG",compress_level=3)
    out=pair_rig._Glb(model.stem)
    # Preserve the exact original bind offsets, channels and times.
    mesh=d["meshes"][0]["primitives"][0]
    attr=mesh["attributes"]
    replace={}
    attrs=[attr[k] for k in ("POSITION","NORMAL","TEXCOORD_0","COLOR_0","JOINTS_0","WEIGHTS_0")]+[mesh["indices"]]
    for i,arr in zip(attrs,geometry,strict=True):
        ac=d["accessors"][i]
        view=ac["bufferView"]
        need(not ac.get("byteOffset") and view not in replace and "byteStride" not in d["bufferViews"][view],
             "Expected separate packed attributes")
        ac.update(count=arr.size if i==mesh["indices"] else len(arr),
                  componentType={"<f4":5126,"<u2":5123,"<u4":5125}[arr.dtype.str])
        for field,fn in [("min",np.min),("max",np.max)]:
            if field in ac:
                ac[field]=fn(arr.reshape(-1,1) if i==mesh["indices"] else arr,axis=0).tolist()
        replace[view]=arr.tobytes()
    replace[d["images"][0]["bufferView"]]=png.getvalue()
    for i,v in enumerate(d["bufferViews"]):
        start=v.get("byteOffset",0)
        data=replace[i] if i in replace else b[start:start+v["byteLength"]]
        out.view(data,v.get("target"))
    d["bufferViews"]=out.doc["bufferViews"]
    d["extras"].update(id=model.stem,atelierBase=base,atelierSourceSHA256=digest)
    d["meshes"][0]["name"]=model.stem+"_mesh"
    out.doc=d
    with model.open("xb") as f:
        f.write(out.pack())
    verdict=rig.inspect(model)
    return dict(figure=figure,base=base,base_sha256=digest,controls=info,gear_vertices=added,
                model_sha256=verdict["sha256"],vertices=verdict["vertices"],triangles=len(geometry[-1]))

def validate_info(info):
    fields={"title","fabric","trim","gear","fit"}
    need(isinstance(info,dict) and fields<=set(info)<=fields|{"body","face"},"Bad wardrobe fields")
    for group in ("body","face"):
        need(isinstance(info.get(group,{}),dict),"Expected object for "+group)
        for k,v in info.get(group,{}).items():
            if group=="face" and k in ("hair","accent"):
                need(isinstance(v,str) and len(v)==7 and v.startswith("#"),"Use #RRGGBB")
                ImageColor.getrgb(v)
                continue
            need(type(v) in (float,int),"Expected numeric control")
            if group=="body":
                need(k in atelier_body._Fit._fields and .9<=v<=1.1,"Invalid body multiplier "+k)
            else:
                lo,hi={"width":(.91,1.1),"eye":(.91,1.1),"jaw":(.9,1.13),
                       "crown":(-34,15),"sweep":(-31,26)}.get(k,(-6,6))
                need(k in atelier_head.Profile._fields and lo<=v<=hi,"Invalid face control "+k)
    need(type(info["fit"]) in (float,int) and 0<=info["fit"]<=1.15,"Expected fit from 0 to 1.15")
    need(type(info["gear"])==bool and isinstance(info["title"],str),"Bad title or gear")
    for k in ("fabric","trim"):
        need(isinstance(info[k],str) and len(info[k])==7 and info[k].startswith("#"),"Use #RRGGBB")
        ImageColor.getrgb(info[k])

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("project",type=Path)
    p.add_argument("--recipe",type=Path,default=BOOK)
    p.add_argument("--figure",choices=tuple(BASES))
    p.add_argument("--id")
    p.add_argument("--set",action="append",default=[],metavar="FIELD=VALUE")
    args=p.parse_args(argv)
    need(not args.id or args.figure,"Choose one --figure for a custom ID")
    project=args.project.resolve()
    need(not project.is_relative_to(cast.HOME) and not args.project.is_symlink(),"Choose a new project outside this skill")
    gd.empty_dir(project)
    choices=cast.read(args.recipe)
    names=[args.figure] if args.figure else list(BASES)
    need(not args.set or args.figure,"Select one --figure to edit its controls")
    for flag in args.set:
        k,sep,value=flag.partition("=")
        path=k.split(".")
        need(sep and value and (len(path)==1 or (len(path)==2 and path[0] in ("face","body"))),"Expected field=value")
        group=choices[args.figure]
        if len(path)==2:
            group=group.setdefault(path[0],{})
        group[path[-1]]=value if path[-1] in ("hair","accent","fabric","trim","title") else json.loads(value)
    for key in names:
        validate_info(choices[key])
    cast.catalog()
    with gd.publish_dir(project.parent,".atelier-") as scratch:
        stage=scratch/"studio"
        gd.init_project(stage,SimpleNamespace(set="studio",ref=None),{})
        logs={}
        seconds={}
        for key in names:
            start=time.perf_counter()
            name=cast.valid_id(args.id or key)
            model=scratch/(name+".glb")
            logs[name]=export(model,key,choices[key])
            cast.add_actor(stage,name,None,{},model)
            seconds[name]=round(time.perf_counter()-start,3)
        bank=cast.read(stage/"cast.json")
        for alias,receipt in logs.items():
            bank[alias]["mouth_mm"]=MOUTHS[receipt["base"]]
        cast.write(stage/"cast.json",bank)
        cast.write(stage/"atelier.json",choices)
        cast.write(stage/"sources.json",logs)
        spec=cast.read(stage/"take.json")
        actors=[]
        shots=[]
        for i,name in enumerate(logs):
            x=i*5
            actors.append(dict(id=name,cast=name,path=[[0,x,0,0,0]],clips=[dict(at=0,clip="Stand")]))
            shots.append(dict(at=2*i,eye=[x,.94,4],aim=[x,.94,0],ortho=2.08,focus=name))
            shots.append(dict(at=2*i+1.25,eye=[x+.44,1.55,3],aim=[x,1.54,0],ortho=.74,focus=name))
        spec.update(title="GD-3D · Atelier",fps=24,width=960,height=960,duration=2*len(actors),actors=actors,shots=shots)
        cast.write(stage/"take.json",spec)
        validate(spec,stage)
        cast.verify(stage,{},actors)
        stage.rename(project)
    return dict(project=str(project),seconds=seconds)

if __name__=="__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        print(json.dumps(main(),allow_nan=False))
    except (ValueError,KeyError,TypeError,OSError) as e:
        sys.exit(f"atelier: {e}")
