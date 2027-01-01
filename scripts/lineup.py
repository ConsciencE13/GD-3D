"""Снять зарегистрированные модели в одной студии, не изменяя проект."""
from __future__ import annotations

import argparse
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageFont

import cast
import gd
import rig
from timeline import need, validate


NAMES = {"mira": "Мира", "beach_girl": "Бичгерл", "patrol": "Патрульный",
         "relay": "Релей", "vibeman": "Вайбмен", "kate": "Кейт"}
WIDTH, HEIGHT, FACE = 432, 856, 400
LEFT, TOP, GAP = 154, 194, 14
VIEWS = ("front", "profile", "portrait")


def measure(path, digest):
    """Fit the orthographic cameras to the actual bind mesh in metres."""
    doc, buf, sha = cast.load_glb(path)
    need(sha == digest, f"GLB changed: {path}")
    bounds = []
    for part in doc["meshes"][0]["primitives"]:
        p = rig._array(doc, buf, part["attributes"]["POSITION"], "POSITION", "VEC3")
        if "indices" in part:
            p = p[rig._array(doc, buf, part["indices"], "indices", "SCALAR",
                             (5121, 5123, 5125)).ravel()]
        bounds.extend((float(p[:, 1].min()), float(p[:, 1].max())))
    bottom, top = min(bounds), max(bounds)
    need(top > bottom, "Flat actor")
    return dict(top_m=top, bottom_m=bottom, height_m=top-bottom)


def select(project, ids, refs, labels):
    need(all((project/n).is_file() and (project/n).resolve() == project/n
             for n in ("cast.json", "project.godot", "take.json")), "Expected a local GD-3D project")
    need(len(ids) == len(set(ids)) and len(refs) == len(set(refs)), "Duplicate ID in selection")
    need(ids and (labels is None or len(ids) == len(labels)), "Use one label per project ID")
    bank = cast.read(project/"cast.json")
    for key in ids:
        need(cast.valid_id(key) in bank, f"Unknown cast ID: {key}")
    cast.need_glb(bank, ids, "lineup.py снимает только GLB. Собери нативных героев на одной площадке "
                             "(gd.py cast --native) и сними их командой gd.py stills")
    actors = [dict(cast=k) for k in ids]
    if refs:
        catalog = cast.catalog()
        for key in catalog:
            rig.inspect(cast.LIBRARY/(key+".glb"))
    else:
        catalog = cast.references_for(bank, actors)
    cast.verify(project, catalog, actors)
    items = []
    for i, key in enumerate(ids):
        label = labels[i].strip() if labels else NAMES.get(key, key)
        need(label and label.isprintable() and len(label) <= 64, "Use 1–64 printable characters per label")
        items.append((project/"cast"/(key+".glb"), dict(
            id=key, label=label, source="project", sha256=bank[key]["sha256"])))
    for key in refs:
        if key == "kate":
            from pair import KATE, verify_kate
            path = KATE/"kate.glb"
            digest = verify_kate()["model"]["sha256"]
            need(path.resolve() == path and rig.inspect(path)["sha256"] == digest, "Kate GLB mismatch")
        else:
            need(key in catalog, f"Unknown reference: {key}")
            path = cast.LIBRARY/(key+".glb")
            digest = cast.read(cast.HOME/"assets/cast.json")[key]["sha256"]
        items.append((path, dict(id=key, label=NAMES[key], source="reference", sha256=digest)))
    for path, entry in items:
        entry.update(measure(path, entry["sha256"]))
    return items


def framing(items):
    # One common scale per view across ALL pages, including the last partial page.
    top = max(item["top_m"] for _, item in items)
    low = min(0., min(item["bottom_m"] for _, item in items))
    full = math.ceil((top-low)*110)/100
    face = max(.43, math.ceil((top-low)*25)/100)
    return dict(full_m=full, portrait_m=face, center_m=(top+low)/2,
                full_px_per_m=HEIGHT/full, portrait_px_per_m=FACE/face)


def take(entries, frame):
    actors, shots = [], []
    for i, row in enumerate(entries):
        key = f"slot{i}"
        x = (i-(len(entries)-1)/2)*3.5
        t = i*3
        # Hold exactly 0° through the front exposure, even for later columns.
        path = [[0,x,0,0,0]]
        if t:
            path.append([t,x,0,0,0])
        path.extend([[t+1,x,0,0,-90],[t+2,x,0,0,0]])
        actors.append(dict(id=key, cast=key, clips=[dict(at=0, clip="Stand", speed=0)],
                           path=path))
        for j in range(3):
            y, size = frame["center_m"], frame["full_m"]
            if j == 2:
                y = row["top_m"]-.41*frame["portrait_m"]
                size = frame["portrait_m"]*HEIGHT/FACE
            shots.append(dict(at=t+j, eye=[x,y,3.5], aim=[x,y,0], ortho=size, focus=key))
    return dict(version="0.1", title="Сравнение персонажей", set="studio",
                width=WIDTH, height=HEIGHT, fps=24, duration=len(shots),
                look=dict(skin="source", msaa=4, grade=0, dither=0, pixel=1),
                actors=actors, shots=shots)


@lru_cache(maxsize=64)
def font(size, bold=False):
    windows = Path(os.environ.get("WINDIR", "C:/Windows"))/"Fonts"
    for name in (windows/("segoeuib.ttf" if bold else "segoeui.ttf"),
                 "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
                 "Arial Bold.ttf" if bold else "Arial.ttf"):
        try:
            return ImageFont.truetype(str(name), size)
        except OSError:
            pass
    raise ValueError("Install Segoe UI, DejaVu Sans or Arial with Cyrillic glyphs")


def sheet(dest, entries, frame, page, total):
    paper, ink, muted, accent = "#f5f6f3", "#122837", "#475e70", "#007366"
    W = LEFT + (WIDTH+GAP)*len(entries) + 16
    H = TOP + HEIGHT*2 + FACE + 2*GAP + 74
    im = Image.new("RGB", (W,H), paper)
    d = ImageDraw.Draw(im)
    def text(x, y, value, size, color=ink, bold=False, anchor="lm"):
        d.text((x,y), value, font=font(size,bold), fill=color, anchor=anchor)
    d.rectangle((0,0,W,82), fill=ink)
    text(28,40,"Сравнение персонажей",32,"white",True)
    text(W-30,41,f"ЛИСТ   {page:02d} / {total:02d}",18,"#b9e5db",True,"rm")
    for j, title in enumerate(("Анфас", "Профиль", "Портрет")):
        y = TOP+j*(HEIGHT+GAP)
        text(23,y+12,title,23,ink,True)
        if j == 2:
            text(23,y+51,"Крупный",18,muted)
            text(23,y+77,"план",18,muted)
            continue
        unit = frame["full_px_per_m"]
        floor = y+HEIGHT/2+unit*frame["center_m"]
        text(23,y+49,"см",18,muted)
        for cm in range(0, int(100*(frame["center_m"]+frame["full_m"]/2))+1, 5):
            v = round(floor-unit*cm/100)
            if v < y+32:
                continue
            major = cm%25 == 0
            d.line((LEFT-(32 if major else 19),v,LEFT-6,v),fill=muted if major else "#b6c4ca",width=2)
            if major:
                text(LEFT-40,v,str(cm),17,muted,False,"rm")
    for i, entry in enumerate(entries):
        x = LEFT+i*(WIDTH+GAP)
        ref = entry["source"] == "reference"
        color = accent if ref else ink
        tag = "ЭТАЛОН" if ref else "ПРОЕКТ"
        d.line((x,TOP-9,x+WIDTH-1,TOP-9),fill=color,width=4)
        text(x,109,tag,17,color,True)
        height = f'{100*entry["height_m"]:.1f}'.removesuffix(".0").replace(".",",")
        text(x+WIDTH-1,109,height+" см",19,muted,False,"rm")
        label = entry["label"]
        size = 30
        while size > 17 and font(size,True).getlength(label) > WIDTH-4:
            size -= 1
        if font(size,True).getlength(label) <= WIDTH-4:
            text(x,152,label,size,color,True)
        else:
            n = int(math.ceil(len(label)/2))
            for line, chunk in enumerate((label[:n], label[n:])):
                while font(size,True).getlength(chunk) > WIDTH-4:
                    size -= 1
                text(x,141+line*21,chunk,size,color,True)
        for j, view in enumerate(VIEWS):
            with Image.open(dest/entry["frames"][view]) as pic:
                need(pic.size == (WIDTH,HEIGHT), "Unexpected frame size")
                if view == "portrait":
                    pic = pic.crop((0,(HEIGHT-FACE)//2,WIDTH,(HEIGHT+FACE)//2))
                im.paste(pic,(x,TOP+j*(HEIGHT+GAP)))
    text(24,H-39,"GD-3D",19,accent,True)
    text(LEFT,H-39,"Высота модели с учётом волос и обуви",18,muted)
    im.save(dest/f"lineup-{page:02d}.png")
    return list(im.size)


def render(items, output):
    frame = framing(items)
    pages = []
    with gd.publish_dir(output.parent, ".lineup-") as tmp:
        dest = tmp/"results"
        dest.mkdir()
        total = math.ceil(len(items)/5)
        for page in range(1,total+1):
            chunk = items[(page-1)*5:page*5]
            studio = tmp/f"studio-{page}"
            gd.init_project(studio, SimpleNamespace(set="studio", ref=None), {})
            folder = f"frames-{page:02d}"
            entries = []
            for i,(path,item) in enumerate(chunk):
                copied = cast.add_actor(studio,f"slot{i}",None,{},path)
                need(copied["sha256"] == item["sha256"], f"Model changed: {item['id']}")
                files = {view:f"{folder}/{3*i+j:04d}.png" for j,view in enumerate(VIEWS)}
                entries.append(dict(item,frames=files))
            spec = take(entries,frame)
            cast.write(studio/"take.json",spec)
            count = validate(spec,studio)
            cast.verify(studio,{},spec["actors"])
            job = SimpleNamespace(command="stills", take=None, width=None, controls=False,
                                  at=[sh["at"] for sh in spec["shots"]],out=dest/folder)
            result = gd.render_stage(job,studio,spec,count)
            size = sheet(dest,entries,frame,page,total)
            pages.append(dict(file=f"lineup-{page:02d}.png",size=size,models=entries,
                              engine=result["engine"],warnings=result["warnings"]))
        cast.write(dest/"manifest.json",dict(version=1,pose="Stand",skin="source",scale=frame,pages=pages))
        gd.empty_dir(output)
        dest.rename(output)
    return dict(out=str(output),models=len(items),pages=[p["file"] for p in pages],
                warnings=sorted({w for p in pages for w in p["warnings"]}))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("project",type=Path)
    parser.add_argument("--ids",nargs="+",required=True,metavar="ID")
    parser.add_argument("--labels",nargs="+",metavar="NAME",help="Names for project IDs, in order")
    parser.add_argument("--refs",nargs="+",choices=tuple(NAMES),default=[])
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args(argv)
    project, output = args.project.resolve(), args.out.resolve()
    need(not args.out.is_symlink() and not output.is_relative_to(project)
         and not output.is_relative_to(cast.HOME), "Choose a new folder outside the project and skill")
    items = select(project,args.ids,args.refs,args.labels)
    font(18)
    gd.empty_dir(output)
    return render(items,output)


if __name__ == "__main__":
    for stream in (sys.stdout,sys.stderr):
        stream.reconfigure(encoding="utf-8",errors="backslashreplace")
    try:
        print(json.dumps(main(), ensure_ascii=False, allow_nan=False))
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, OSError,
            ImportError, OverflowError, subprocess.SubprocessError) as err:
        raise SystemExit(f"GD-3D: {err}") from None
