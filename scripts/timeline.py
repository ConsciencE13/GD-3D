"""Timing contract for Godot stage, camera and motion data."""
from bisect import bisect_left, bisect_right
import json
import math
import wave
from cast import CLIPS, valid_id
from rig_levels import record_names

def need(ok, what):
    if not ok:
        raise ValueError(what)

def number(x):
    return type(x) in (int,float) and math.isfinite(x)

def keys(rows,n,what):
    need(isinstance(rows,list) and rows,what+": empty track")
    prev=-1
    for r in rows:
        need(isinstance(r,list) and len(r)==n and all(map(number,r)),f"{what}: expected {n} numbers per key")
        need(r[0]>=0 and r[0]>prev,what+": times must increase from zero or later")
        prev=r[0]

def events(rows,d,what):
    need(isinstance(rows,list) and rows and rows[0].get("at")==0,what+": must start at 0")
    prev=-1
    for r in rows:
        t=r["at"]
        need(number(t) and prev<t<d,what+": times must increase within duration")
        prev=t
        yield r

def frame_count(duration,fps):
    """Единый счёт кадров: неполный последний шаг тоже получает экспозицию."""
    return max(1,math.ceil(duration*fps-1e-7))

def validate(s,project):
    need(s["version"]=="0.1","Expected take.json format 0.1")
    need(valid_id(s["set"]) and (project/(s["set"]+".gd")).is_file(),"Unknown set")
    if "set_scene" in s:
        name = s["set"]+".tscn"
        need(s["set_scene"]==name and (project/name).resolve()==project/name
             and (project/name).is_file(), f"Missing local set scene: {name}")
    for k in ("width","height"):
        need(type(s[k]) is int and s[k]>=16 and not s[k]%2,k+" must be even")
    d=s["duration"]
    need(number(d) and d>0 and type(s["fps"]) is int and s["fps"]>0,"Duration and integer fps must be positive")
    look=s["look"]
    need(type(look.get("msaa",4)) is int and look.get("msaa",4) in (1,2,4,8),"Invalid MSAA")
    for k in ("dither","grade"):
        need(number(look.get(k,0)) and 0<=look.get(k,0)<=1,"Expected 0..1 for "+k)
    need(type(look.get("pixel",1)) is int and look.get("pixel",1)>0,"Invalid pixel size")
    registry=project/"cast.json"
    bank=json.loads(registry.read_text(encoding="utf8")) if registry.is_file() else {}
    ids=set()
    for a in s["actors"]:
        key=valid_id(a["id"])
        need(key not in ids,"Repeated actor ID: "+key)
        ids.add(key)
        valid_id(a["cast"])
        need(a.get("skin",look.get("skin","cinema")) in ("source","cinema"),"Unknown skin mode")
        need(number(a.get("scale",1)) and a.get("scale",1)>0,"Invalid actor scale")
        keys(a["path"],5,key+".path")
        need(a["path"][0][0]==0,"Each actor path must start at 0")
        if "mouth" in a:
            keys(a["mouth"],2,key+".mouth")
            need(all(0<=v<=1 for _,v in a["mouth"]),"Mouth opening outside 0..1")
        if "lip_shape" in a:
            keys(a["lip_shape"],2,key+".lip_shape")
            need("mouth" in a and all(-1<=v<=1 for _,v in a["lip_shape"]), "Expected mouth and lip shapes within -1..1")
        if "lip_seal" in a:
            keys(a["lip_seal"],2,key+".lip_seal")
            need("mouth" in a and all(0<=v<=1 for _,v in a["lip_seal"]), "Expected lip contact in 0..1")
        need(number(a.get("rig_follow",1)) and 0<=a.get("rig_follow",1)<=1,"Expected 0..1 for rig_follow")
        known=record_names(bank.get(a["cast"],{}))
        for bone,k in a.get("bones",{}).items():
            need(bone in known, f"Unknown RIG-32 bone: {bone}" if len(known)==32 else f"Нет кости {bone} на уровне рига этого героя")
            keys(k,4,key+"."+bone)
        if a.get("clips"):
            for c in events(a["clips"],d,key+".clips"):
                need(c["clip"] in CLIPS,"Unknown clip "+str(c["clip"]))
                need(all(number(c.get(i,0)) for i in ("speed","fade","offset","offset_sec")) and c.get("fade",0)>=0,"Invalid clip timing")
                need(type(c.get("loop",True)) is bool,"loop must be a boolean")
    for x in events(s["shots"],d,"shots"):
        need("focus" not in x or x["focus"] in ids,"Unknown shot focus")
        if "ortho" in x:
            for q in ("ortho","ortho_to"):
                z=x.get(q,x["ortho"])
                need(number(z) and z>0,"Invalid orthographic size")
        else:
            for q in ("fov","fov_to"):
                f=x.get(q,x["fov"])
                need(number(f) and 1<f<175,"Invalid vertical FOV")
        for q in ("roll","roll_to"):
            need(number(x.get(q,0)),"Invalid roll")
        for e,r in ((x["eye"],x["aim"]),(x.get("to",x["eye"]),x.get("aim_to",x["aim"]))):
            need(len(e)==len(r)==3 and all(map(number,e+r)),"Camera expects XYZ")
            need(math.dist(e,r)>1e-5,"Degenerate camera direction")
        v=[a-b for a,b in zip(x["eye"],x["aim"])]
        dv=[a-b-c for a,b,c in zip(x.get("to",x["eye"]),x.get("aim_to",x["aim"]),v)]
        k=max(0,min(1,-sum(a*b for a,b in zip(v,dv))/max(1e-16,sum(q*q for q in dv))))
        need(math.hypot(*(a+k*b for a,b in zip(v,dv)))>1e-5,"Camera crosses its own target")
    for a in s.get("audio",[]):
        filename=a["file"]
        path=(project/filename).resolve()
        need(filename.startswith("audio/") and path.is_relative_to(project/"audio") and path.suffix.lower()==".wav" and path.is_file(),"Expected local audio/*.wav")
        need(number(a.get("at",0)) and 0<=a.get("at",0)<d and number(a.get("gain",1)) and a.get("gain",1)>=0,"Audio start or gain out of range")
        try:
            with wave.open(str(path),"rb") as clip:
                need(clip.getframerate()==48000 and clip.getsampwidth()==2 and clip.getnchannels() in (1,2)
                     and clip.getnframes()>0 and clip.getcomptype()=="NONE","Expected PCM16 WAV at 48 kHz")
        except (EOFError,wave.Error) as err:
            raise ValueError("Invalid WAV: "+filename) from err
    if any(k in s for k in ("lights","plates","crowd","captions")) or any(k in look for k in ("preset","finish","finish_keys","surface")):
        from looks import validate_spec
        validate_spec(s,project)
    count=frame_count(d,s["fps"])
    board(s,count)
    return count

def board(s,count):
    # Match film.gd: a cut is visible at the first actual sample t >= at.
    # Rounding at*fps with an epsilon can shift a cut to the preceding frame.
    fps=s["fps"]
    def first(at):
        return bisect_left(range(count), at, key=lambda i: i/fps)
    starts=[first(x["at"]) for x in s["shots"]]+[count]
    out=set()
    for a,b in zip(starts,starts[1:]):
        need(a<b,"Shot shorter than one exposure")
        out.update([a,(a+b)//2,b-1])
    for a in s["actors"]:
        previous=-1
        for c in a.get("clips",[]):
            start=first(c["at"])
            need(previous < start < count, "Clip has no visible exposure")
            if start:
                out.add(start-1)
            out.add(start)
            previous=start
    return [n/s["fps"] for n in sorted(out)]

def review(s,rows,times):
    need(len(rows)==len(times),"Incomplete frame report")
    warnings=[]
    starts=[sh["at"] for sh in s["shots"]]
    for row,t in zip(rows,times):
        need(abs(row["t"]-t)<1e-5,"Frame time drift")
        # Use the requested timestamp, even for sparse or unsorted stills.
        expected=bisect_right(starts,t)-1
        reported=row.get("shot")
        need(expected>=0 and number(reported) and reported==expected,
             f"Unexpected shot at {t!r}s: expected {expected}, got {reported!r}")
        sh=s["shots"][expected]
        need({a["id"] for a in s["actors"]}==set(row["actors"]),"Incomplete cast")
        for key,a in row["actors"].items():
            for n in ("Head","Boot.L","Boot.R","Hand.L","Hand.R","Hips"):
                need(len(a[n])==6 and all(map(number,a[n][:5])),f"Invalid joint {key}.{n}")
            _,_,_,u,v,behind=a["Head"]
            if key==sh.get("focus") and (behind or not (.025<u<.975 and .025<v<.975)):
                msg=f"shot {expected+1}: head anchor near edge or offscreen: {key}"
                if msg not in warnings:
                    warnings.append(msg)
    return warnings
