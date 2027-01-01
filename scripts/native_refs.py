#!/usr/bin/env python3
"""Build a native Godot actor from body and head sheets, with optional visual references."""
from __future__ import annotations

import argparse
from copy import deepcopy
from dataclasses import dataclass
import json
from pathlib import Path
import shutil
import subprocess
import sys
import numpy as np

from PIL import Image

import cast
import native
import pair
from timeline import need


def snapshot(source, path, role, number=""):
    """Keep the supplied bytes, including metadata. Use the decoded format for the suffix."""
    extensions = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}
    with Image.open(path, formats=tuple(extensions)) as image:
        filename = role + str(number) + extensions[image.format]
    local = source / filename
    shutil.copyfile(path, local)
    with pair.load_image(local) as image:
        return dict(role=role, file=filename, sha256=cast.sha(local), px=list(image.size))


def measure(source, entries):
    # Look up the calibration using only the two supplied sheet hashes. The full
    # Kate preset validator also opens the reference model, which is not an input.
    manifest = pair.KATE / "manifest.json"
    if manifest.is_file():
        hashes = cast.read(manifest)
        if all(item["sha256"] == hashes.get(item["role"] + ".png") for item in entries[:2]):
            marks = pair.KATE / "marks.json"
            need(cast.sha(marks) == hashes.get("marks.json"), "Kate calibration changed")
            return cast.read(marks)
    # Always measure the local snapshots. They remain available for a rebuild
    # even if the source paths are temporary or the supplied files change.
    return pair.measure(source / entries[0]["file"], source / entries[1]["file"])


@dataclass(frozen=True)
class References:
    body: Path
    head: Path
    photos: tuple[Path, ...] = ()

    rig: str | None = "core"

    def build(self, source, alias, spec):
        need(len(self.photos) <= 4, "Use at most four --photo images")
        entries = [snapshot(source, self.body, "body"), snapshot(source, self.head, "head")]
        entries.extend(snapshot(source, path, "photo", i) for i, path in enumerate(self.photos, 1))
        hashes = cast.read(pair.KATE/"manifest.json") if (pair.KATE/"manifest.json").is_file() else {}
        matched = all(e["sha256"]==hashes.get(e["role"]+".png") for e in entries[:2])
        if matched:
            entries[0]["views"] = {"stand":[1130,90,1440,842],"quarter":[2602,90,2853,842]}
            entries[1]["views"] = {"quarter":[726,139,961,398],"quarter_r":[2142,139,2377,398]}
        cast.write(source / "refs.json", {"entries": entries})
        if spec is None:
            spec = measure(source, entries)
        need(isinstance(spec, dict) and "side_view" not in spec, "Expected two-sheet marks")
        body, head = (source / entry["file"] for entry in entries[:2])
        # Crop validation rounds coordinates. Preserve the original marks for editing.
        fit = deepcopy(spec)
        if fit["body"].get("long_hair"):
            fit["head"]["separate_locks"]=True
        if matched and fit["body"].get("cut")=="dress":
            fit["head"]["sheet_relief"]=True
        report, trunk, coat, skull, face = pair.sheet_geometry(alias, body, head, fit)
        if matched and fit["body"].get("cut")=="dress":
            finish_portrait(trunk,coat,face,head)
        meta = native.write_geometry(source / "base.gdseed", spec, trunk, coat,
                                     report["body_fit"], skull, face, report["head_fit"], rig_level=self.rig)
        return spec, meta


def finish_portrait(trunk, coat, face, sheet):
    """Kate calibration only. Keep vertex order, animation weights, height and pivots."""
    # Reuse an unused island of the head atlas for the exposed throat,
    # excluding the hair and necklace. UVs below project the same island.
    original=pair.load_image(sheet)
    face.paste(original.crop((300,398,395,449)),(8,550))
    # Map into body atlas coordinates before pair._atlas combines the islands.
    # Match both sides of the split seam in linear light. The body uses
    # a single skin texel while the next strip uses the projected throat.
    def linear(rgb):
        return ((np.asarray(rgb,dtype=float)/255+.055)/1.055)**2.4
    for part in trunk:
        p=part["positions"]
        x,y,z=p.T
        if y.max()>1.61:
            # Retreat the locks from the hinge of the mandible and move
            # front tips outside the near shoulder during a head turn.
            side=np.clip((abs(x)-.040)/.026,0,1)
            swing=np.exp(-((y-1.546)/.072)**2)*side*np.clip((z+.032)/.066,0,1)
            x+=np.sign(x)*swing*.002
            z+=swing*.008
            # Keep eye and cheek visible in profile. Gradually sweep the
            # front layer back at the temple, leaving the ends loose.
            z-=.022*side*np.exp(-((y-1.625)/.080)**2)*np.clip((z-.036)/.056,0,1)
            # Tuck side roots beneath the round crown.
            x*=1-.04*np.clip((y-1.703)/.052,0,1)
            continue
        # The sheet's shoulder line is 202/951 of the height below
        # the crown. Compensate the high arm contour, clearing the neck.
        lower=y.min()
        shoulder=np.clip((abs(x)-.039)/.113,0,1)
        y-=.011*shoulder*np.clip((y-1.30)/.072,0,1)*np.clip((1.475-y)/.041,0,1)
        if len(p)!=84 or lower<1.396 or y.max()>1.591:
            continue
        # The skin has coincident, UV-split rings. Apply the same profile to
        # every copy, with a wider root and a taper below the mandible.
        x*=np.interp(y,[1.397,1.44,1.455,1.469,1.485,1.512,1.55,1.59],
                         [1.,1.,.97,.935,.963,.995,1.16,1.28])
        z+=np.interp(y,[1.397,1.44,1.47,1.51,1.55,1.59],[0,0,.002,.004,.01,.012])
        front=np.clip((z+.014)/.059,0,1)
        a=np.abs(x)
        # Sternomastoid and collarbone relief with a small suprasternal notch.
        ridge=np.exp(-((a-.021-.36*(y-1.445))/.012)**2)
        root=np.exp(-((y-1.456-.09*a)/.009)**2)*np.clip(a/.05,0,1)
        dip=np.exp(-(x/.016)**2-((y-1.446)/.016)**2)
        z+=front*(.0038*ridge+.0028*root-.005*dip)*np.clip((y-1.398)/.045,0,1)
        # Keep entire strips on one UV island, including the border ring.
        neck=np.full(len(y),bool(lower>=1.469-.00001))
        part["uv"][neck,0]=(55+np.clip(x[neck]/.059,-1,1)*45)/coat.width
        part["uv"][neck,1]=(coat.height+4+552+np.clip((1.516-y[neck])/.047,0,1)*46)/coat.height
        shade=(.68+.32*front)*(1.+.17*ridge+.11*root-.2*dip)*np.interp(y,[1.469,1.508,1.554],[.96,.88,.64])
        part["colors"][neck]=np.clip(shade[neck,None],.22,1)
        if not neck.any():
            # Continue the V-shaped shadow to the hollow above the sternum.
            ramp=np.clip((y-1.432-.013*np.clip(a/.048,0,1))/(.037-.013*np.clip(a/.048,0,1)),0,1)
            c=part["colors"]
            c*=np.clip(1.+.12*root-.12*dip,0,1)[:,None]
            u,v=(part["uv"][0]*coat.size).astype(int)
            texel=linear(coat.getpixel((u,v)))
            col=np.clip((54.5+x/.059*45).round().astype(int),10,100)
            target=linear(np.asarray(face)[597,col])/np.maximum(texel,.001)
            c[:]=np.clip(c*(1-ramp[:,None])+target*(ramp*np.minimum(shade,1))[:,None],0,1)
        # The shared edge dips slightly between the collarbones.
        y-=.010*np.exp(-(x/.029)**2-((y-1.469)/.020)**2)*front


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", metavar="PROJECT", type=Path)
    parser.add_argument("actor_id", metavar="ID")
    parser.add_argument("--body", required=True, type=Path, help="Full-body reference sheet")
    parser.add_argument("--head", required=True, type=Path, help="Portrait reference sheet")
    parser.add_argument("--photo", action="append", type=Path, default=[],
                        help="Optional visual comparison only, repeat up to four times")
    parser.add_argument("--marks", type=Path, help="Override calibration with two-sheet marks JSON")
    parser.add_argument("--rig", choices=("core", "hands", "full"),
                        help="Уровень рига. Без ключа: из --marks, иначе лучший возможный")
    args = parser.parse_args(argv)
    spec = None
    if args.marks is not None:
        spec = cast.read(args.marks)
        need(isinstance(spec, dict), "Expected marks JSON object")
    refs = References(args.body, args.head, tuple(args.photo), args.rig or (spec or {}).get("rig"))
    return native.create(args.project.resolve(), args.actor_id, spec, references=refs)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        print(json.dumps(main(), ensure_ascii=False, allow_nan=False))
    except subprocess.TimeoutExpired as error:
        raise SystemExit(f"native_refs: Godot не ответил за {error.timeout:.0f} с. Проверь, не занята ли машина, и повтори") from None
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
        raise SystemExit(f"native_refs: {error}") from None
