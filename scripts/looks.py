"""Стили картинки, субтитры, слои 2.5D, толпа и лампы: установка в проект и проверка дубля."""
import argparse
import json
import math
from pathlib import Path
import re
import shutil
import sys

from timeline import need, number

HOME=Path(__file__).resolve().parents[1]
LOOKS=HOME/"assets"/"looks"
HEX=re.compile(r"#[0-9a-fA-F]{6}\Z")
IDS=re.compile(r"[A-Za-z0-9_-]{1,40}\Z")
FIELDS=("lights","plates","crowd","captions")
LOOK_ONLY=("preset","surface","objects","texel_mm","finish","finish_keys","env")
MOTIONS=("idle","walk","cheer")
LAMP_LIMIT=8    # Compatibility: предел ламп на одну сетку по умолчанию
MOUNT='''    if not headless and FileAccess.file_exists("res://looks/look.gd"):
        looks = load("res://looks/look.gd").mount(world, spec)
        if looks.problem != "":
            return _fail(looks.problem)
        for note in looks.notes:
            print("LOOK_NOTE ", note)
'''

def read(path):
    from captions import read as load
    return load(path)

def presets():
    return {p.stem:read(p) for p in sorted(LOOKS.glob("*.json")) if p.stem!="captions"}

def uniforms(name):
    """Имена настроек прямо из шейдера: опечатка в JSON не пройдёт молча."""
    text=(LOOKS/name).read_text("utf8")
    return set(re.findall(r"^uniform \w+ (\w+)",text,re.M))

SURFACE={x.removeprefix("look_") for x in uniforms("surface.gdshaderinc")}-{"cells","neck","patch","seed"}
FINISH=uniforms("finish.gdshader")-{"frame_tex","frame_id"}

def value(v,where):
    need(number(v) or isinstance(v,str) and HEX.match(v) or isinstance(v,list) and len(v) in (2,3) and all(map(number,v)),
         f"{where}: нужно число, [x,y,z] или #rrggbb")

def track(rows,where,size=None,low=-math.inf,high=math.inf):
    """Ключи [[t, значение...]] или одно постоянное значение."""
    if not (isinstance(rows,list) and rows and isinstance(rows[0],list)):
        rows=[[0,*(rows if isinstance(rows,list) else [rows])]]
    prev=-1
    for r in rows:
        need(isinstance(r,list) and number(r[0]) and r[0]>=0 and r[0]>prev,f"{where}: время ключей растёт от нуля")
        prev=r[0]
        if size=="color":
            need(len(r)==2 and isinstance(r[1],str) and HEX.match(r[1]),f"{where}: цвет вида #rrggbb")
        else:
            need(len(r)==size+1 and all(number(v) and low<=v<=high for v in r[1:]),f"{where}: нужно чисел: {size}, в пределах {low}..{high}")

def style(look,where="look"):
    table=presets()
    name=look.get("preset")
    if name is not None:
        need(name in table,f"{where}: нет стиля «{name}». Есть: {', '.join(table)}")
    for part,known in (("surface",SURFACE),("finish",FINISH)):
        for k,v in look.get(part,{}).items():
            need(k in known,f"{where}.{part}: нет настройки «{k}». Есть: {', '.join(sorted(known))}")
            value(v,f"{where}.{part}.{k}")
    for k,v in look.get("objects",{}).items():
        need(k in SURFACE|{"off","texture_texels"},f"{where}.objects: нет настройки «{k}»")
    for k,v in look.get("texel_mm",{}).items():
        need(k in ("face","body","objects") and number(v) and 0<=v<=200,f"{where}.texel_mm: face, body, objects в мм 0..200")
    for k,v in look.get("finish_keys",{}).items():
        need(k in FINISH,f"{where}.finish_keys: нет настройки «{k}»")
        track(v,f"{where}.finish_keys.{k}",1)

def unique(rows,where):
    need(isinstance(rows,list) and rows,where+": нужен непустой список")
    seen=set()
    for r in rows:
        need(isinstance(r,dict) and IDS.match(str(r.get("id",""))) and r["id"] not in seen,f"{where}: нужен свой id из латиницы, цифр, _ и -")
        seen.add(r["id"])
        for k in ("in","out"):
            need(k not in r or number(r[k]) and r[k]>=0,f"{where}.{r['id']}: {k} в секундах")
        yield r,f"{where}.{r['id']}"

def lights(rows):
    for r,w in unique(rows,"lights"):
        need("node" in r or "pos" in r or r.get("kind")=="sun",w+": нужен pos или node существующей лампы")
        need(r.get("kind","omni") in ("omni","spot","sun"),w+": kind omni, spot или sun")
        need(r.get("kind") not in ("spot","sun") or "aim" in r or "node" in r,w+": для spot и sun нужен aim")
        need(r.get("ease","linear") in ("linear","smooth","step"),w+": ease linear, smooth или step")
        track(r.get("energy",1),w+".energy",1,0,1000)
        track(r.get("color","#ffffff"),w+".color","color")
        for k in ("pos","aim"):
            if k in r:
                track(r[k],f"{w}.{k}",3)
        for p in r.get("pulses",[]):
            need(all(number(p.get(k)) and p[k]>=0 for k in ("at","peak")) and all(number(p.get(k,1)) and p.get(k,1)>0 for k in ("rise","fall")),
                 w+".pulses: нужны at и peak, rise и fall больше нуля")
        if "blink" in r:
            b=r["blink"]
            need(number(b.get("period")) and b["period"]>0 and number(b.get("peak")) and b["peak"]>=0 and 0<b.get("duty",.5)<1,w+".blink: period, peak, duty 0..1")
    return [] if len(rows)<=LAMP_LIMIT else [f"Ламп {len(rows)}: на одну сетку Compatibility берёт не больше {LAMP_LIMIT}, лишние пропадут"]

def plates(rows,spec,project):
    notes=[]
    shots=spec.get("shots",[])
    for r,w in unique(rows,"plates"):
        file=(project/str(r.get("file",""))).resolve()
        need(file.is_file() and file.is_relative_to(project) and file.suffix.lower() in (".png",".jpg",".jpeg"),f"{w}: нет картинки PNG или JPG в проекте: {r.get('file')}")
        need(number(r.get("depth")) and .05<=r["depth"]<=240,w+": depth 0.05..240 м")
        for k,low,high in (("scale",.001,50),("haze",0,1),("opacity",0,1),("blur",0,6),("parallax",0,3)):
            need(k not in r or number(r[k]) and low<=r[k]<=high,f"{w}: {k} вне {low}..{high}")
        need(r.get("fit","height") in ("height","cover"),w+": fit height или cover")
        for s in r.get("shots",[]):
            need(type(s) is int and 0<=s<len(shots),f"{w}: план {s} вне дубля, счёт с нуля")
        if "camera" in r:
            c=r["camera"]
            need(len(c.get("eye",[]))==len(c.get("aim",[]))==3 and number(c.get("fov")) and 1<c["fov"]<175,w+".camera: eye, aim, fov")
        else:
            need(shots and "eye" in shots[0],w+": в дубле нет камер планов, задай camera")
        if r.get("fit")=="cover" and .95<=r.get("scale",1)<1.02:
            notes.append(f"{w}: scale {r.get('scale',1)}: при движении камеры край слоя войдёт в кадр, обычно хватает 1.1-1.25")
    return notes

def crowd(rows):
    for r,w in unique(rows,"crowd"):
        need(type(r.get("count")) is int and 1<=r["count"]<=5000,w+": count 1..5000")
        need(type(r.get("seed",1)) is int,w+": seed целый")
        a=r.get("area",[])
        need(len(a)==4 and all(map(number,a)) and a[2]>a[0] and a[3]>a[1],w+": area [x0,z0,x1,z1], x1>x0, z1>z0")
        need(r.get("motion","idle") in MOTIONS,f"{w}: motion из {MOTIONS}")
        need("shots" not in r,w+": у толпы нет shots, задай in и out в секундах")
        need(number(r.get("route",24)) and r.get("route",24)>0,w+": route больше нуля")
        for k in ("shirts","skins","hairs","pants"):
            need(k not in r or r[k] and all(isinstance(c,str) and HEX.match(c) for c in r[k]),f"{w}.{k}: список #rrggbb")
        for k in r.get("keep_out",[]):
            need(len(k)==3 and all(map(number,k)),w+".keep_out: [x,z,радиус]")
    return []

def validate_spec(spec,project):
    """Вызывается из timeline.validate. Возвращает предупреждения."""
    project=Path(project).resolve()
    look=spec.get("look",{})
    style(look)
    notes=[]
    used=[k for k in FIELDS if k in spec]
    if used or any(k in look for k in ("preset","finish","finish_keys")):
        missing=[f.name for f in LOOKS.iterdir() if f.is_file() and not (project/"looks"/f.name).is_file()]
        need(not missing,"Стили не установлены в проект: looks.py install PROJECT")
        need("looks/look.gd" in (project/"film.gd").read_text("utf-8-sig"),"film.gd не подключён к стилям: looks.py install PROJECT --connect")
    if "preset" in look and any(look.get(k,0) for k in ("grade","dither")):
        notes.append("look: grade и dither действуют поверх стиля, обычно со стилем их ставят в 0")
    if "air" in spec:
        need(number(spec["air"].get("density")) and spec["air"]["density"]>=0,"air: нужна density")
    if "lights" in spec:
        notes+=lights(spec["lights"])
    if "plates" in spec:
        notes+=plates(spec["plates"],spec,project)
    if "crowd" in spec:
        notes+=crowd(spec["crowd"])
    if "captions" in spec:
        from captions import check
        book=spec["captions"]
        if isinstance(book,str):
            file=(project/book).resolve()
            need(file.is_relative_to(project) and file.is_file(),f"captions: нет файла {book}")
            book=read(file)
        check(book)
    return notes

def unseen(project,stage):
    """Что из стиля не увидит плеер дубля по референсу: он берёт из look только skin, msaa, grade, dither и pixel."""
    project=Path(project)
    take=read(project/"take.json") if (project/"take.json").is_file() else {}
    own=[project/(stage.get("set","")+".gd")] if stage.get("set") else []
    if stage.get("hook"):
        own.append(project/stage["hook"].removeprefix("res://"))
    if any(p.is_file() and "looks/look.gd" in p.read_text("utf-8-sig") for p in own):
        return []       # Площадка или hook подключили стиль сами.
    both=(take.get("look") or {},stage.get("look") or {})
    lost=["look."+k for k in LOOK_ONLY if any(look.get(k) for look in both)]+[k for k in FIELDS if take.get(k)]
    return [f"Стиль не попадёт в дубль по референсу: плеер не читает {', '.join(lost)}. Подключи его через hook, см. references/looks.md"] if lost else []

def connect(text):
    """Три вставки в копию film.gd проекта. Оригинал шаблона не трогаем."""
    if "looks/look.gd" in text:
        return text
    spots=(("var shot_index := 0\n","var shot_index := 0\nvar looks\n"),
           ("    if job.is_empty():\n        $Screen.texture",MOUNT+"    if job.is_empty():\n        $Screen.texture"),
           ("    if backdrop != null:\n        backdrop.sample(t)\n","    if backdrop != null:\n        backdrop.sample(t)\n    if looks:\n        looks.sample(t)\n"))
    for old,new in spots:
        need(text.count(old)==1,f"film.gd отличается от шаблона, подключи вручную по references/looks.md: {old.strip()[:50]!r}")
        text=text.replace(old,new)
    return text

def install(project,join=False,name=None,refresh=False):
    project=project.resolve(strict=True)
    need((project/"project.godot").is_file() and not project.is_relative_to(HOME),"Нужен проект GD-3D вне каталога навыка")
    target=project/"looks"
    need(refresh or not target.exists(),"looks/ уже есть. Обновить файлы навыка: --refresh")
    film=project/"film.gd"
    before=film.read_text("utf-8-sig")
    text=connect(before) if join else before
    skin=project/"skin.gdshader"
    fresh=(HOME/"assets"/"template"/"skin.gdshader").read_text("utf8")
    need("GD_LOOK" in skin.read_text("utf-8-sig") or refresh,"skin.gdshader проекта старый. --refresh заменит его шейдером навыка")
    shutil.copytree(LOOKS,target,dirs_exist_ok=True,ignore=shutil.ignore_patterns("*.import","*.uid"))
    if "GD_LOOK" not in skin.read_text("utf-8-sig"):
        skin.write_text(fresh,"utf8",newline="\n")
    if text!=before:
        film.write_text(text,"utf8",newline="\n")
    if name:
        need(name in presets(),f"Нет стиля «{name}». Есть: {', '.join(presets())}")
        take=read(project/"take.json")
        take["look"].update(preset=name,grade=0,dither=0,pixel=1)
        (project/"take.json").write_text(json.dumps(take,ensure_ascii=False,indent=2),"utf8")
    sheet=project/"reference"/"stage.json"
    return dict(project=str(project),files=sum(1 for p in target.rglob("*") if p.is_file()),connected="looks/look.gd" in text,look=name,
                warnings=unseen(project,read(sheet)) if sheet.is_file() else [])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    sub.add_parser("list",help="готовые стили")
    i=sub.add_parser("install",help="положить looks/ в проект")
    i.add_argument("project",type=Path)
    i.add_argument("--connect",action="store_true",help="подключить film.gd проекта")
    i.add_argument("--look",help="сразу выбрать стиль в take.json")
    i.add_argument("--refresh",action="store_true",help="обновить уже установленные файлы")
    c=sub.add_parser("check",help="проверить поля стиля в дубле")
    c.add_argument("project",type=Path)
    a=p.parse_args()
    if a.command=="list":
        return {k:v["label"] for k,v in presets().items()}
    if a.command=="install":
        return install(a.project,a.connect,a.look,a.refresh)
    return dict(ok=True,warnings=validate_spec(read(a.project/"take.json"),a.project))

if __name__=="__main__":
    for stream in (sys.stdout,sys.stderr):
        stream.reconfigure(encoding="utf-8",errors="backslashreplace")
    try:
        print(json.dumps(main(),ensure_ascii=False,allow_nan=False))
    except (ValueError,TypeError,KeyError,AttributeError,OSError,UnicodeDecodeError) as err:
        raise SystemExit(f"GD-3D: {err}") from None
