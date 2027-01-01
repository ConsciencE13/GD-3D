"""Local actor registry and standalone RIG-32 validation."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import tempfile
from contextlib import contextmanager
import math

HOME = Path(__file__).resolve().parents[1]
VERSION = (HOME/"VERSION").read_text("utf-8").strip()
# Версия генератора пары листов. Она входит в report.json и заголовки его проектов.
PRODUCT_VERSION = "1.1"
PRODUCT = "GD-3D " + PRODUCT_VERSION
LIBRARY = HOME / "assets" / "cast"
REFS = ("mira","beach_girl","patrol","relay","vibeman")
CLIPS = ("Stand","Walk_In_Place","Head_Turn","Hand_Signal","Jump_Roll")

def valid_id(name):
    if not isinstance(name,str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,55}",name):
        raise ValueError(f"Invalid actor ID: {name!r}")
    return name

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def read(p):
    def unique(pairs):
        out={}
        for key,value in pairs:
            if key in out:
                raise ValueError(f"{p}: duplicate JSON key {key!r}")
            out[key]=value
        return out
    return json.loads(Path(p).read_text(encoding="utf-8-sig"),object_pairs_hook=unique)

def write(p,obj):
    p = Path(p)
    payload = json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False)+"\n"
    with tempfile.NamedTemporaryFile(dir=p.parent,mode="w",encoding="utf-8",delete=False) as fp:
        fp.write(payload)
    os.replace(fp.name,p)

def catalog():
    """Verify only the five embedded RIG-32 references. No installation search."""
    rows=read(HOME / "assets" / "cast.json")
    if set(rows)!=set(REFS):
        raise ValueError("Expected five local references in assets/cast.json")
    for key in REFS:
        path=LIBRARY/(key+".glb")
        if not path.is_file():
            raise ValueError(f"Нет эталона {path}. В пакет .skill каталог не входит, возьми полный репозиторий GD-3D")
        if path.resolve()!=path or sha(path)!=rows[key]["sha256"]:
            raise ValueError(f"Reference digest or path mismatch: {path}")
        if load_glb(path)[0]["extras"]["rigSourceSHA256"]!=rows[key]["source_sha256"]:
            raise ValueError(f"Reference provenance mismatch: {path}")
    return {key:rows[key]["source_sha256"] for key in REFS}

def references_for(bank,actors):
    return catalog() if any(bank[a["cast"]]["ref"] in REFS for a in actors) else {}

def load_glb(p):
    p=Path(p)
    raw=p.read_bytes()
    if len(raw)<20:
        raise ValueError(f"Truncated GLB header (expected at least 20 bytes): {p}")
    magic,version,total,n,kind=struct.unpack_from("<4sIII4s",raw)
    if (magic,version,total,kind)!=(b"glTF",2,len(raw),b"JSON"):
        raise ValueError(f"Invalid GLB header: {p}")
    end=20+n
    if not n or n%4 or end>total:
        raise ValueError(f"Invalid GLB JSON chunk length: {p}")
    if end+8>total:
        raise ValueError(f"Missing GLB BIN chunk: {p}")
    size,kind=struct.unpack_from("<I4s",raw,end)
    if kind!=b"BIN\0" or not size or size%4 or end+8+size!=total:
        raise ValueError(f"Invalid GLB BIN chunk or length: {p}")
    try:
        d=json.loads(raw[20:end].decode("utf-8"))
    except (ValueError,RecursionError) as exc:
        raise ValueError(f"Invalid GLB JSON: {p}") from exc
    if not isinstance(d,dict):
        raise ValueError(f"Expected a GLB JSON object: {p}")

    # RIG-32 and keys.gd use a single embedded buffer. Up to three bytes of
    # alignment padding at the end of BIN are outside its addressable range.
    buffers=d.get("buffers")
    if (not isinstance(buffers,list) or len(buffers)!=1 or not isinstance(buffers[0],dict)
            or "uri" in buffers[0]):
        raise ValueError(f"Expected one embedded GLB buffer: {p}")
    limit=buffers[0].get("byteLength")
    if type(limit) is not int or not 0<=size-limit<=3 or any(raw[end+8+limit:]):
        raise ValueError(f"Invalid embedded GLB buffer length or padding: {p}")
    views=d.get("bufferViews")
    if not isinstance(views,list) or not all(isinstance(v,dict) for v in views):
        raise ValueError(f"Invalid GLB bufferViews: {p}")
    for i,view in enumerate(views):
        index,start,length=view.get("buffer"),view.get("byteOffset",0),view.get("byteLength")
        if (type(index) is not int or index!=0 or type(start) is not int or start<0
                or type(length) is not int or length<=0 or start+length>limit):
            raise ValueError(f"GLB bufferView {i} outside embedded buffer: {p}")
    images=d.get("images",[])
    if (not isinstance(images,list) or any(not isinstance(img,dict) or "uri" in img
            or type(img.get("bufferView")) is not int or not 0<=img["bufferView"]<len(views)
            for img in images)):
        raise ValueError(f"Invalid embedded GLB image: {p}")

    if __package__:
        from .rig_schema import check_structure
    else:
        from rig_schema import check_structure
    check_structure(d)
    # Check the last addressed element of each packed or interleaved array.
    components={5120:1,5121:1,5122:2,5123:2,5125:4,5126:4}
    widths={"SCALAR":1,"VEC2":2,"VEC3":3,"VEC4":4,"MAT4":16}
    for i,a in enumerate(d["accessors"]):
        if not isinstance(a,dict) or "sparse" in a:
            raise ValueError(f"Invalid RIG-32 accessor {i}: {p}")
        index,component,kind=a.get("bufferView"),a.get("componentType"),a.get("type")
        if (type(index) is not int or not 0<=index<len(views)
                or type(component) is not int or component not in components
                or not isinstance(kind,str) or kind not in widths):
            raise ValueError(f"Invalid GLB accessor {i}: {p}")
        view=views[index]
        width=components[component]*widths[kind]
        start,count,stride=a.get("byteOffset",0),a.get("count"),view.get("byteStride",width)
        if (type(start) is not int or start<0 or type(count) is not int or count<=0
                or type(stride) is not int or stride<width
                or start+(count-1)*stride+width>view["byteLength"]):
            raise ValueError(f"GLB accessor {i} outside bufferView: {p}")
    anim=d.get("animations")
    if (not isinstance(anim,list) or not all(isinstance(a,dict) and isinstance(a.get("channels"),list)
            and a["channels"] for a in anim) or tuple(a.get("name") for a in anim)!=CLIPS):
        raise ValueError(f"Incomplete animation library: {p}")
    return d, memoryview(raw)[end+8:end+8+limit], hashlib.sha256(raw).hexdigest()

def inspect(p, *, require_all=False):
    d, buf, digest = load_glb(p)
    if __package__:
        from .rig import check_data
    else:
        from rig import check_data
    check_data(d,buf,require_all=require_all)
    return {"sha256":digest,"joints":32,"clips":list(CLIPS)}

@contextmanager
def cast_lock(project):
    lock=project/".cast-writer"
    try:
        lock.mkdir()
    except FileExistsError:
        raise ValueError(f"Another cast update is in progress. Retry after the writer exits. "
                         f"If no writer is running, remove the empty folder {lock}") from None
    try:
        yield
    finally:
        lock.rmdir()

def add_actor(project,alias,ref,refs,model=None):
    """Register a verified bundled actor or the current production's own RIG-32."""
    valid_id(alias)
    with cast_lock(project):
        registry=project/"cast.json"
        bank=read(registry)
        target=project/"cast"/(alias+".glb")
        if alias in bank or target.exists() or target.is_symlink():
            raise ValueError(f"Cast ID in use. Select another name: {alias}")
        if target.parent.resolve()!=target.parent or registry.resolve()!=registry:
            raise ValueError("Expected local cast files in project")
        if model is None:
            if ref not in refs:
                raise ValueError("Choose a verified cast reference")
            model=LIBRARY/(ref+".glb")
        else:
            if ref:
                raise ValueError("Use either a project GLB or a reference")
            ref="project"
        entry=dict(inspect(model,require_all=True),ref=ref,reference_sha256=refs.get(ref))
        bank[alias]=entry
        target.parent.mkdir(exist_ok=True)
        with model.open("rb") as f, target.open("xb") as dst:
            try:
                shutil.copyfileobj(f,dst)
            except BaseException:
                dst.close()
                target.unlink()
                raise
        try:
            if sha(target)!=entry["sha256"]:
                raise ValueError("GLB changed during import")
            write(registry,bank)
        except BaseException:
            target.unlink()
            raise
    return entry

NATIVE_FILES = ("actor.tscn", "mesh.res", "skin.tres", "motion.res", "atlas.res")

def need_glb(bank,ids,advice):
    """Инструменты для GLB называют причину вместо «No such file»."""
    for key in ids:
        if bank[key].get("ref")=="native":
            raise ValueError(f"{key}: это нативный актёр, файла cast/{key}.glb у него нет. {advice}")

def add_native(project,source,key):
    """Скопировать нативного актёра из другого проекта. Ни исходник, ни дубль площадки не меняются."""
    valid_id(key)
    if source==project:
        raise ValueError("Для --native укажи другой проект")
    entry=read(source/"cast.json").get(key,{})
    if entry.get("ref")!="native":
        raise ValueError(f"Нет нативного актёра {key} в {source/'cast.json'}. Для GLB используй --model")
    verify_native(source,key,entry)
    if "actor.tscn" not in (project/"film.gd").read_text("utf-8-sig"):
        raise ValueError("Плеер film.gd этой площадки читает только GLB. Создай площадку заново через gd.py init")
    base,origin=source/"cast"/key,source/"source"/key
    names=[*NATIVE_FILES,"profile.tres",*entry.get("wardrobe",{})]
    scripts=["actor.gd","profile.gd"]+["wardrobe.gd"]*("wardrobe" in entry)
    allowed={"res://native/"+n for n in scripts}|{f"res://cast/{key}/{n}" for n in names}
    for name in names:
        if name.endswith((".tscn",".tres")):
            text=(base/name).read_text("utf8")
            alien=set(re.findall(r'res://[^"]+',text))-allowed
            if alien or 'type="GDScript"' in text:
                raise ValueError(f"Чужая зависимость в {base/name}: {', '.join(sorted(alien)) or 'встроенный сценарий'}")
    missing=[]
    for name in scripts:
        ours,theirs=project/"native"/name,source/"native"/name
        if not ours.exists():
            missing.append(name)
        elif sha(ours) not in {sha(HOME/"assets/native"/name)}|({sha(theirs)} if theirs.is_file() else set()):
            raise ValueError(f"На площадке другая версия native/{name}. Собери площадку и актёра одной версией навыка")
    sources=[*entry["source"]]
    if "refs_sha256" in entry:
        sources+=["refs.json",*(row["file"] for row in read(origin/"refs.json")["entries"])]
    with cast_lock(project):
        registry=project/"cast.json"
        bank=read(registry)
        places=project/"cast"/key,project/"source"/key
        if key in bank or any(os.path.lexists(p) for p in (*places,project/"cast"/(key+".glb"))):
            raise ValueError(f"Cast ID in use: {key}")
        if registry.resolve()!=registry or any(p.parent.exists() and p.parent.resolve()!=p.parent for p in places):
            raise ValueError("Expected local cast files in project")
        added=[]
        try:
            for folder,start,files in ((places[0],base,names),(places[1],origin,sources)):
                for name in files:
                    (folder/name).parent.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(start/name,folder/name)
            for name in missing:
                added.append(project/"native"/name)
                added[-1].parent.mkdir(exist_ok=True)
                shutil.copyfile(HOME/"assets/native"/name,added[-1])
            verify_native(project,key,entry)
            write(registry,{**bank,key:entry})
        except BaseException:
            for folder in places:
                shutil.rmtree(folder,ignore_errors=True)
            for path in added:
                path.unlink(missing_ok=True)
            raise
    return entry

def verify_native(project, alias, entry):
    base=project/"cast"/valid_id(alias)
    if __package__:
        from .rig_levels import record_names
    else:
        from rig_levels import record_names
    if (entry.get("format")!="gd-3d-native/1" or entry.get("joints")!=len(record_names(entry))
            or entry.get("clips")!=list(CLIPS) or entry.get("reference_sha256") is not None
            or set(entry.get("files",{}))!=set(NATIVE_FILES)
            or entry["files"]["actor.tscn"]!=entry.get("sha256")
            or set(entry.get("source",{}))!={"design.json","base.gdseed"}):
        raise ValueError(f"Invalid native RIG-32 record: {alias}")
    for directory, items in [(base,entry["files"]),(project/"source"/alias,entry["source"])]:
        for filename, digest in items.items():
            path=directory/filename
            if path.resolve()!=path or not path.is_file() or sha(path)!=digest:
                raise ValueError(f"Changed native resource: {path}")
    profile=base/"profile.tres"
    if "wardrobe" in entry:
        pieces=entry["wardrobe"]
        if not isinstance(pieces,dict) or "wardrobe.tscn" not in pieces or len(pieces)<2:
            raise ValueError("Invalid wardrobe inventory")
        for key,digest in pieces.items():
            if key!="wardrobe.tscn" and not re.fullmatch(r"parts/[a-z][a-z0-9_]*\.res",key):
                raise ValueError("Invalid wardrobe filename")
            path=base/key
            if path.resolve()!=path or not path.is_file() or sha(path)!=digest:
                raise ValueError(f"Changed wardrobe resource: {path}")
    if "refs_sha256" in entry:
        source=project/"source"/alias
        index=source/"refs.json"
        if index.resolve()!=index or sha(index)!=entry["refs_sha256"]:
            raise ValueError(f"Changed reference manifest: {index}")
        entries=read(index)["entries"]
        if not 2<=len(entries)<=6 or [r["role"] for r in entries]!=["body","head"]+["photo"]*(len(entries)-2):
            raise ValueError("Expected body, head and up to four photos")
        for row in entries:
            name=row["file"]
            if not re.fullmatch(r"(?:body|head|photo[1-4])\.(?:png|webp|jpe?g)",name,re.I):
                raise ValueError(f"Invalid reference filename: {name}")
            path=source/name
            if path.resolve()!=path or sha(path)!=row["sha256"]:
                raise ValueError(f"Changed reference: {path}")
    if profile.resolve()!=profile or not profile.is_file() or not profile.stat().st_size:
        raise ValueError(f"Missing local profile: {profile}")
    mouth=entry.get("mouth_mm")
    if (not isinstance(mouth,list) or len(mouth)!=4 or
        not all(type(v) in (float,int) and math.isfinite(v) for v in mouth) or mouth[2]<=0):
        raise ValueError(f"Invalid speech landmarks: {alias}")

def verify(project,refs,actors):
    bank=read(project/"cast.json")
    for alias in sorted(set(a["cast"] for a in actors)):
        entry=bank[valid_id(alias)]
        ref=entry["ref"]
        if ref=="native":
            verify_native(project,alias,entry)
            continue
        if ref=="pair":
            folder=project/"pair"/alias
            for key in ("report","marks"):
                local=folder/(key+".json")
                if local.resolve()!=local or sha(local)!=entry.get(key+"_sha256"):
                    raise ValueError("Modified pair metadata: "+str(local))
            report=read(folder/"report.json")
            mouth=entry.get("mouth_mm")
            if (not isinstance(mouth,list) or len(mouth)!=4 or
                not all(type(v) in (float,int) and math.isfinite(v) for v in mouth) or mouth[2]<=0 or
                mouth!=[round(v*report["model"]["height_scale"],3) for v in report["head_fit"]["mouth_mm"]]):
                raise ValueError("Invalid speech landmarks: "+alias)
            if (entry.get("format")!="gd-psx-pair/0.9" or report.get("format")!=entry["format"]
                    or report["id"]!=alias or report["model"]["sha256"]!=entry["sha256"]):
                raise ValueError("Invalid pair receipt: "+alias)
        elif ref not in refs and ref!="project" and not (ref=="generated" and entry.get("generator_id")):
            raise ValueError(f"Unregistered generator source: {alias}")
        if entry["reference_sha256"]!=refs.get(ref):
            raise ValueError(f"Current reference differs from {alias}")
        path=project/"cast"/(alias+".glb")
        if path.resolve()!=path or sha(path)!=entry["sha256"]:
            raise ValueError(f"Unexpected cast digest or path: {path}")
        actual=inspect(path,require_all=True)
        if any(entry.get(k)!=v for k,v in actual.items()):
            raise ValueError(f"Registry disagrees with RIG-32 data: {alias}")
