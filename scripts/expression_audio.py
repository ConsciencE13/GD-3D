"""Local Rhubarb analysis and import of Rhubarb JSON or timecoded ARKit blendshape CSV."""
import argparse
import bisect
import csv
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import wave
from cast import read, sha

# opening, width, compression, contact, closest legacy cue.
VISEMES = {
    "X": (0.,0.,0.,0.,"closed"), "A": (0.,0.,.96,1.,"closed"),
    "B": (.13,.44,.14,0.,"wide"), "C": (.45,.10,.04,0.,"open"),
    "D": (.86,.03,0.,0.,"open"), "E": (.52,-.49,.12,0.,"round"),
    "F": (.26,-.93,.27,0.,"round"), "G": (.095,.14,.61,0.,"wide"),
    "H": (.33,.25,.16,0.,"open"),
}


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def convert_rhubarb(doc):
    rows, end = [], 0.
    for cue in doc["mouthCues"]:
        lo, hi, key = cue["start"], cue["end"], cue["value"]
        check(all(type(v) in (float,int) and math.isfinite(v) for v in (lo, hi))
              and 0 <= lo < hi and abs(lo-end)<1e-6 and key in VISEMES, "Invalid or gapped Rhubarb cue")
        a,s,p,c,_ = VISEMES[key]
        rows.append([lo, dict(opening=a,shape=s,press=p,seal=c)])
        end = hi
    check(rows, "No mouth cues")
    return dict(source="rhubarb", end=end, keys=rows)


def find_accents(doc, pcm, rate):
    """Sparse acting suggestions at sustained, audible vowels. No emotion inference."""
    import numpy as np
    window = max(1, rate // 50)
    power = np.square(np.asarray(pcm,dtype=np.float64) / 32768.)
    scale = np.arange(0,len(power),window)
    if not len(scale):
        return []
    rms = np.sqrt(np.add.reduceat(power,scale)/np.minimum(window,len(power)-scale))
    audible = rms[rms > .006]
    if not len(audible):
        return []
    high = max(.025,float(np.percentile(audible,90)))
    candidates = []
    for cue in doc["mouthCues"]:
        a, b = cue["start"], cue["end"]
        if cue["value"] not in ("C","D","E") or b-a < .085:
            continue
        start, end = math.ceil(a*rate/window), math.floor(b*rate/window)
        levels = rms[start:end]
        if len(levels)<3:
            continue
        # Three consecutive windows suppress isolated percussive peaks.
        energy = np.convolve(levels,[.25,.50,.25],"valid")
        offset = int(energy.argmax())
        weight = min(1.,float(energy[offset])/high) * min(1.,(b-a)/.15)
        if weight >= .45:
            center = (start+offset+1.5)*window/rate
            candidates.append([round(center,6),round(weight,6)])
    chosen = []
    for t, w in sorted(candidates,key=lambda x:-x[1]):
        if all(abs(t-s) >= .62 for s,_ in chosen):
            chosen.append([t,w])
    return sorted(chosen)


def accent_frame(frame, columns, authored, accents, t, lo, hi):
    """Lift the brow a little before the vowel, then settle the lower lid and cheek."""
    j=bisect.bisect_left(accents,t-.240,key=lambda row:row[0])
    if j==len(accents):
        return
    center,weight=accents[j]
    if not (lo<=center<hi and -.15<=t-center<=.24):
        return
    for name,shift,amp in (("brow",-.035,.145),("squint",.020,.055),
                           ("cheek",.044,.085),("nose",.030,.039)):
        if name in authored or name not in columns:
            continue
        dt=t-center-shift
        phase=min(1.,abs(dt)/(.110 if dt<0 else .190))
        strength=.5+.5*math.cos(math.pi*phase)
        idx=columns.index(name)
        frame[idx]=round(min(1.,frame[idx]+amp*strength*weight),6)


def convert_csv(path):
    """Wide CSV in seconds, normalized 0..1. Deliberately avoid inferring the time unit."""
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        table = csv.reader(stream)
        raw = next(table, [])
        columns = [re.sub("[^a-z0-9]","",v.lower()) for v in raw]
        times = [i for i,c in enumerate(columns) if c in ("timecode","time","seconds","timeseconds","timecodes")]
        check(len(times)==1 and len(columns)==len(set(columns)) and "jawopen" in columns,
              "Expected unique TimeCode (seconds) and JawOpen columns")
        for row in table:
            check(len(row)==len(columns), "Incomplete CSV row")
            values = dict(zip(columns,row))
            t = float(row[times[0]])
            check(math.isfinite(t) and t>=0 and (not rows or t>rows[-1][0]), "Non-increasing CSV time")
            def get(name):
                val=float(values.get(name,0))
                check(math.isfinite(val) and 0<=val<=1, f"Expected normalized {name} at {t}")
                return val
            def pair(name):
                return (get(name+"left")+get(name+"right"))*.5
            close, jaw = get("mouthclose"), get("jawopen")
            # MouthClose can coexist with jaw excursion. Preserve outer-lip contact.
            shut = close >= .72
            opening = 0. if shut else jaw*(1.-close)
            shape = max(-1.,pair("mouthstretch") - max(get("mouthfunnel"),get("mouthpucker")))
            channels = dict(opening=opening, shape=shape, seal=float(shut),
                            press=max(close,pair("mouthpress")))
            # Omitted and permanently zero eye channels must leave the score intact.
            optional = dict(
                smile=pair("mouthsmile")-pair("mouthfrown"),
                cheek=max(pair("cheeksquint"),.55*pair("mouthsmile"),.48*get("cheekpuff")),
                nose=pair("nosesneer"), squint=pair("eyesquint")-pair("eyewide")*.28,
                lid_a=get("eyeblinkright"),lid_b=get("eyeblinkleft"),
                brow=.56*get("browinnerup")+.44*pair("browouterup")-pair("browdown"),
                bias=(get("browouterupleft")-get("browouterupright")
                      +get("browdownright")-get("browdownleft"))*.5,
                tilt=(pair("browouterup")-get("browinnerup"))*.57)
            channels.update(optional)
            rows.append([t,channels])
    check(len(rows)>=2,"Need at least two timecoded frames")
    for key in optional:
        if not any(abs(r[key])>1e-6 for _,r in rows):
            for _,r in rows:
                del r[key]
    return dict(source="blendshapes",end=rows[-1][0]+rows[-1][0]-rows[-2][0],keys=rows)


def at(keys, t, lo, hi, stepped):
    j = bisect.bisect_right(keys,t,key=lambda item:item[0])-1
    if j < 0:
        return {}
    a,prev = keys[j]
    if j+1>=len(keys):
        return prev
    b,nxt = keys[j+1]
    # No blending across edits. A full seal or pause must survive short syllables.
    if a<lo or b>=hi or (stepped and prev["opening"]==0):
        return prev
    begin = max(a+(b-a)*.55,b-.040) if stepped else a
    u = max(0.,(t-begin)/(b-begin))
    # Sealed lips must stay together while eyes and brows continue interpolating.
    held = {"seal","opening","press"} if prev["seal"] else {"seal"}
    return {k:(v if k in held else v+(nxt[k]-v)*u) for k,v in prev.items()}


def overlay(clip, base, columns, times, bounds, start, excluded, authored):
    keys = clip["keys"]
    check(clip["source"] in ("rhubarb","blendshapes") and keys, "Expected expression_audio.py curves")
    check(type(clip["end"]) in (int,float) and math.isfinite(clip["end"]) and clip["end"]>0,
          "Invalid curve duration")
    check(all(type(k[0]) in (float,int) and math.isfinite(k[0]) and 0<=k[0]<clip["end"]
              and (j==0 or keys[j-1][0]<k[0]) for j,k in enumerate(keys)), "Bad curve times")
    allowed = set(columns)|{"opening","shape","seal"}
    for _, channels in keys:
        check({"opening","shape","seal"} <= set(channels) <= allowed and set(channels)==set(keys[0][1])
              and all(type(v) in (int,float) and math.isfinite(v)
                      and (-1 if k in ("smile","bias","shape","brow","tilt","squint") else 0)<=v<=1
                      for k,v in channels.items()),"Invalid curve values or names")
    check(type(start) in (int,float) and math.isfinite(start) and start>=0, "Invalid offset")
    check(all(type(a) is int and type(b) is int and 0<=a<b<=len(times) for a,b in excluded),
          "Invalid protected interval")
    accents=clip.get("accents",[])
    check(all(type(t) in (int,float) and 0<=t<clip["end"] and type(w) in (int,float) and 0<=w<=1
              and (j==0 or t>accents[j-1][0]) for j,(t,w) in enumerate(accents)),
          "Expected ordered accents in seconds and weights in 0..1")
    # Never anticipate an accent from a protected bite, even on the preceding frames.
    blocked=[(times[a]-start,times[b]-start if b<len(times) else math.inf) for a,b in excluded]
    accents=[(t,w) for t,w in accents if not any(a<=t<b for a,b in blocked)]
    count=0
    for lo,hi in zip(bounds,bounds[1:]):
        for i in range(lo,hi):
            t=times[i]-start
            if not base[i] or not (0<=t<clip["end"]) or any(a<=i<b for a,b in excluded):
                continue
            values=at(keys,t,times[lo]-start,times[hi]-start if hi<len(times) else math.inf,
                      clip["source"]=="rhubarb")
            if not values:
                continue
            count+=1
            for key,v in values.items():
                if key in columns and key not in authored:
                    j=columns.index(key)
                    base[i][j]=max(base[i][j],v) if key.startswith("lid_") else round(v,6)
            if accents and (values["opening"]>0 or values["seal"]):
                accent_frame(base[i],columns,authored,accents,t,times[lo]-start,
                             times[hi]-start if hi<len(times) else math.inf)
            if "opening" not in authored:
                base[i].extend(round(values[k],6) for k in ("opening","shape","seal"))
    check(count, "No visible frames in curve range")
    return count


def run(args):
    source = args.source.resolve(strict=True)
    dest = args.out.resolve()
    check(not dest.exists(),"Use a new output directory")
    is_wav = source.suffix.lower()==".wav"
    is_csv = source.suffix.lower()==".csv"
    check(is_wav or is_csv or source.suffix.lower()==".json", "Expected WAV, Rhubarb JSON or ARKit CSV")
    check(is_wav or not args.accents, "--accents requires a WAV with the original speech")
    if is_wav:
        executable = args.exe or os.environ.get("RHUBARB") or shutil.which("rhubarb")
        check(executable, "Set RHUBARB or pass --exe with the official Rhubarb executable")
        cmd = [str(Path(executable).resolve(strict=True)), "--threads","2","-r",
               "pocketSphinx" if args.language=="en" else "phonetic","-f","json","--extendedShapes","GHX"]
        if args.dialog:
            cmd.extend(["--dialogFile",str(args.dialog.resolve(strict=True))])
        cmd.append(str(source))
        proc=subprocess.run(cmd,capture_output=True,timeout=600)
        check(proc.returncode==0,proc.stderr.decode("utf8","replace")[-800:])
        doc=json.loads(proc.stdout)
        with wave.open(str(source),"rb") as f:
            check(abs(doc["metadata"]["duration"]-f.getnframes()/f.getframerate())<.03,
                  "Speech duration mismatch")
    if is_csv:
        curves=convert_csv(source)
    else:
        if not is_wav:
            doc=read(source)
        curves=convert_rhubarb(doc)
        if args.accents:
            from voice import RATE, decode
            pcm=decode(source,math.ceil((curves["end"]+.1)*RATE))
            curves["accents"]=find_accents(doc,pcm,RATE)
    dest.mkdir(parents=True)
    def write(name,data):
        (dest/name).write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2)+"\n",encoding="utf8")
    write("curves.json",curves)
    if not is_csv:
        write("mouth.json",{"mouthCues":doc["mouthCues"]})
        for name,seal in [("shapes.json",False),("shapes-relay.json",True)]:
            labels=[]
            for cue in doc["mouthCues"]:
                code=cue["value"]
                tag="sealed" if seal and code=="A" else VISEMES[code][-1]
                if not labels or tag!=labels[-1][1]:
                    labels.append([cue["start"],tag])
            write(name,labels)
    report=dict(input_sha256=sha(source),source=curves["source"],keys=len(curves["keys"]),
                seconds=curves["end"],review="pending")
    if is_wav:
        report.update(recognizer=cmd[4],dialog_sha256=sha(args.dialog) if args.dialog else None,
                      executable_sha256=sha(cmd[0]))
        if args.accents:
            report["accents"]=curves["accents"]
    write("report.json",report)
    print(json.dumps(report))


if __name__=="__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--exe",type=Path)
    p.add_argument("--language",choices=["en","other"],default="other")
    p.add_argument("--dialog",type=Path)
    p.add_argument("--accents",action="store_true",help="Suggest sparse upper-face accents from an isolated WAV")
    try:
        run(p.parse_args())
    except (ValueError, OSError, TypeError, KeyError, wave.Error, subprocess.SubprocessError) as exc:
        sys.exit(f"expression audio: {exc}")
