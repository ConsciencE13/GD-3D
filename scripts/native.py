"""Prepare reusable design inputs. Godot creates and verifies the native character."""
from __future__ import annotations

import io
import json
import shutil
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

import numpy as np

import cast
import gd
import pair
import pair_rig as rig
import rig_levels
from design_mesh import body, portrait
from timeline import need, validate


def write_seed(path: Path, spec, rig_level="core"):
    trunk, coat, fit = body(spec)
    skull, face, head = portrait(spec["face"], spec["palette"], spec.get("figure"))
    return write_geometry(path, spec, trunk, coat, fit, skull, face, head, rig_level=rig_level)


def write_geometry(path: Path, spec, trunk, coat, fit, skull, face, head, *, rig_level="core", finish=None, form=None):
    """Pack either a parametric design or a fitted pair of sheets for build.gd."""
    skeleton = chosen = None
    source = skull
    if rig_level != "core":
        skeleton, trunk, skull, chosen = rig_levels.choose(
            rig_level, trunk, skull, fit, head, face, coat)
    marks = {}
    if skeleton and "face" in skeleton.groups:
        # Высоты глаз, носа и подбородка прежней сетки: после уплотнения их не посчитать по строкам.
        rows = np.unique(source[0]["positions"][:, 1])
        marks["landmarks_mm"] = [float(rows[k]*1000) for k in (22, 16, 0)]
    if finish:                  # макияж рисуется после разметки глаз и губ
        face = finish(trunk, skull, coat, face)
    atlas = pair._atlas(trunk, skull, coat, face)
    scale = spec["cm"] / 176.9
    mouth, shape = head["mouth_mm"], trunk + skull
    if form:                    # studio_proportions: сетка, кости и клипы сдвигаются одной функцией
        form.contact(shape, skeleton.joint if skeleton else rig.JOINT)
        shape, mouth = form.parts(shape)[0], form.mouth(mouth)
        if marks:
            marks["landmarks_mm"] = form.heights(marks["landmarks_mm"])
    arrays, dropped = rig._geometry(shape, scale / form.unit if form else scale, skeleton and skeleton.joint)
    need(not dropped, "Degenerate triangles")
    arm = fit.get("arm_scale", 1.0)
    ranges = []
    offset = 0
    for part in trunk:
        stop = offset + len(np.unique(part["faces"]))
        if np.max(np.asarray(part["positions"])[:,1]) > 1.61:
            ranges.append([offset,stop])
        offset = stop
    meta = pack_geometry(path, arrays, atlas, scale, arm, mouth, dict(
                head_start=offset, face_count=len(np.unique(skull[0]["faces"])),
                hair_ranges=ranges, pendant=bool(spec["body"].get("pendant",False)), **marks,
                # Свободные пряди: имя причёски и номер первой группы тонких волосков без тени.
                **({"hair_style": [spec["hair"]["style"], len(ranges)-sum(bool(p.get("fine")) for p in trunk)]}
                   if spec.get("hair") else {}),
                ), skeleton, form)
    return dict(meta, rig_report=chosen) if chosen else meta


def pack_geometry(path, arrays, atlas, scale, arm, mouth, regions, skeleton=None, form=None):
    """Share one seed writer between sheet builds and calibrated existing meshes."""
    p, n, uv, rgb, ids, weights, tris = arrays
    count = len(skeleton.names) if skeleton else 32
    live = set(np.unique(ids[weights > 0]).tolist())
    need(len(live) == count, "Incomplete RIG-32" if count == 32 else
         "Кости без весов: "+", ".join(n for i, n in enumerate(skeleton.names) if i not in live))
    size = scale / form.unit if form else scale
    meta = dict(version=1, scale=size, vertices=len(p), triangles=len(tris),
                **regions, arm_scale=form.reach() if form else arm,
                names=rig.schema.NAMES, parents=[rig.JOINT.get(v, -1) for v in rig.schema.PARENT.values()],
                rig_sha256=rig.RIG_SHA256, clips=list(cast.CLIPS), tracks=[],
                mouth_mm=[round(float(v)*size, 3) for v in mouth])
    if skeleton:
        meta.update(names=list(skeleton.names), parents=skeleton.parents, rig_level=skeleton.level,
                    rig_groups=skeleton.groups, rig_drive=skeleton.rules())
    if form:
        meta.update(proportions=form.values, body_heights=form.body_heights())
    with ZipFile(path, "x") as z, rig._library() as keys:
        def put(key, value):
            z.writestr(ZipInfo(key), value, compress_type=ZIP_DEFLATED, compresslevel=6)
        for name, data in zip(("p", "n", "uv", "color", "joints", "weights", "tri"),
                              (p, n, uv, rgb, ids.astype("<i4"), weights, tris), strict=True):
            put(name, data.tobytes())
        # Local offsets correspond to the RIG-32 joint table, not a GLTF importer permutation.
        rest = keys["rest"] * scale
        for side in rig.schema.SIDES:
            for bone in ("Forearm", "Hand", *rig.schema.FINGERS):
                rest[rig.JOINT[bone + side], 0] *= arm
        if skeleton:
            rest = skeleton.rest * scale
        if form:
            base, rest = rest / scale, form.rest(rest / scale, meta["parents"]) * size
            turns = {key: keys[key] for key in keys.files if ".rotation." in key}
        put("rest", rest.astype("<f4").tobytes())
        for key in keys.files:
            if key == "rest":
                continue
            data = keys[key].copy()
            if ".translation." in key:
                if form:
                    data = form.settle(key.split(".")[0], data, turns, meta["names"], meta["parents"], base, scale)
                else:
                    data[:,1:] = (data[:,1:].astype(float)*scale).astype("<f4")
            put(key, data.tobytes())
            meta["tracks"].append(key)
        for key, data in (skeleton.tracks(keys) if skeleton else {}).items():
            put(key, data.tobytes())
            meta["tracks"].append(key)
        buf = io.BytesIO()
        atlas.save(buf, "PNG")
        put("atlas", buf.getvalue())
        put("info", json.dumps(meta, allow_nan=False).encode())
    return meta


def reel(alias, scale):
    take = pair._take(alias, scale)
    def shot(t, y, size, z=0):
        return dict(at=t, eye=[0, y*scale, (3+z)*scale], aim=[0, y*scale, z*scale],
                    ortho=size*scale, focus="lead")
    take.update(fps=30, duration=12, title="GD-3D / RIG-32",
                shots=[shot(0,1.586,.51), shot(1.5,.91,2.04), shot(3.8,1.57,.58),
                       shot(6.4,1.19,1.63),shot(10,.95,2.44)])
    role = take["actors"][0]
    role["path"] = [[0,0,0,0,0],[1.3,0,0,0,0],[1.5,0,0,0,-28],[3.6,0,0,0,-62],
                    [3.8,0,0,0,0],[6.4,0,0,0,0],[9.8,0,0,0,0],[10,0,0,0,-54]]
    role["clips"] = [dict(at=t, clip=clip, fade=0 if not t else .13, loop=i < 2)
                     for i,(t,clip) in enumerate(zip((0,1.5,3.8,6.4,10),cast.CLIPS))]
    return take


def invoke(root, tmp, script, *args):
    binary, _ = gd.engine()
    log=gd.run([binary, "--headless", "--quit-after", "20", "--path", root, "--log-file", tmp/"godot.log",
                "--script", "res://native/"+script, "--", *args], root, 100, gd.profile_env(tmp))
    log = log.replace("ERROR: Failed to read the root certificate store.","")
    need("NATIVE_OK" in log and "ERROR:" not in log, log[-3200:])
    return json.loads(next(line[10:] for line in log.splitlines() if line.startswith("NATIVE_OK ")))


def create(project, alias, spec, *, references=None, rig_level="core"):
    cast.valid_id(alias)
    need(not project.is_relative_to(cast.HOME.resolve()), "Use a project outside the skill")
    gd.empty_dir(project)
    with gd.publish_dir(project.parent, ".native-") as tmp:
        root=tmp/"scene"
        omit=shutil.ignore_patterns(".godot","*.uid","*.import")
        shutil.copytree(gd.TEMPLATE,root,ignore=omit)
        shutil.copytree(cast.HOME/"assets/native",root/"native",ignore=omit)
        settings=root/"project.godot"
        text=settings.read_text(encoding="utf8").replace("GD-3D • Marea","GD-3D • Atelier")
        settings.write_text(text.replace("res://stage.tscn","res://native/atelier.tscn"),encoding="utf8")
        (root/"audio").mkdir()
        source=root/"source"/alias
        source.mkdir(parents=True)
        if references is None:
            meta=write_seed(source/"base.gdseed",spec,rig_level)
        else:
            spec,meta=references.build(source,alias,spec)
            if spec["body"].get("cut")=="dress":
                shutil.copyfile(pair.KATE/"studio_cyc.gdshader",root/"studio_cyc.gdshader")
        level=meta.get("rig_level","core")
        if level!="core":
            spec["rig"]=level
        else:
            spec.pop("rig",None)
        cast.write(source/"design.json",spec)
        take=reel(alias,meta["scale"])
        validate(take,root)
        cast.write(root/"take.json",take)
        report=invoke(root,tmp,"build.gd",alias)
        base=root/"cast"/alias
        entry=dict(ref="native",format="gd-3d-native/1",reference_sha256=None,
                   sha256=cast.sha(base/"actor.tscn"),files={f:cast.sha(base/f) for f in cast.NATIVE_FILES},
                   joints=32,clips=list(cast.CLIPS),mouth_mm=meta["mouth_mm"],
                   source={f:cast.sha(source/f) for f in ("base.gdseed","design.json")})
        if level!="core":
            entry.update(joints=len(meta["names"]),rig=dict(level=level,groups=meta["rig_groups"]))
        if "rig_report" in meta:
            report["rig"]=meta["rig_report"]
        if (source/"refs.json").is_file():
            entry["refs_sha256"]=cast.sha(source/"refs.json")
        cast.write(root/"cast.json",{alias:entry})
        gd.stamp(root, created=cast.VERSION)
        cast.verify(root,{},take["actors"])
        if meta.get("parts"):
            report["wardrobe"]=invoke(root,tmp,"split.gd",alias)
            paths = ["wardrobe.tscn"]+["parts/"+row["key"]+".res" for row in meta["parts"]]
            entry["wardrobe"]={k:cast.sha(base/k) for k in paths}
            cast.write(root/"cast.json",{alias:entry})
            cast.verify_native(root,alias,entry)
        # An offline editor accompanies every new native model. The file
        # includes mesh/atlas data, never the original sheets or photos.
        from web_profile import export_html
        export_html(root,alias,root/(alias+".html"))
        root.rename(project)
        return dict(project=str(project),id=alias,model=report,
                    html=str(project/(alias+".html")),
                    scene=str(project/"cast"/alias/"actor.tscn"),
                    recipe=str(project/"source"/alias/"design.json"))
