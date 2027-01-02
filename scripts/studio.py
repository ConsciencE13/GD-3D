#!/usr/bin/env python3
"""Build a native studio character with a fitted figure and an original portrait."""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image

import cast
import native
import native_refs
import pair
from pair_head import _part
import studio_body
import studio_costume
import studio_hair
import studio_makeup
import studio_proportions
import studio_swim


STUDIO = cast.HOME/"assets/studio"
PORTRAITS = {
    "woman": dict(front=[80,4,375,381], left=[475,4,855,381],
                  right=[918,4,1298,381], back=[1394,4,1704,381],
                  ear=[687,235], eye_y=202, nose_y=277, mouth_y=311),
    "man": dict(front=[78,441,381,838], left=[472,441,856,838],
                right=[909,441,1302,838], back=[1392,441,1700,838],
                ear=[718,673], eye_y=633, nose_y=714, mouth_y=751),
}
NAIL = (832, 563)           # свободное место под портретом
POLISH = (236, 148, 170)
SUIT = {
    "front": [35, 4, 1053, 1015],
    "back": [1119, 4, 1467, 1015],
    "pose": "T",
    "sleeves": "short",
    "pants": "long",
    "skin": [820, 191],
    "rows": {
        "front": dict(axis=545, neck=128, shoulder=193, hem=372,
                      crotch=505, knee=700, ankle=943, cuff=750, wrist=925),
        "back": dict(axis=1294, neck=126, shoulder=168, hem=371,
                     crotch=505, knee=700, ankle=951),
    },
}


def _tones(coat, face, image):
    """Match limbs and the separate throat projection to the portrait."""
    neck = np.asarray(image.crop((195,390,264,421)), dtype=float).reshape(-1,3)
    target = np.median(neck, axis=0)
    throat = np.asarray(face.crop((8,550,103,601)), dtype=float)
    neutral = np.median(throat[10:42,25:70].reshape(-1,3), axis=0)
    ratio = np.clip((target+5)/(neutral+5), .64, 1.24)
    face.paste(Image.fromarray(np.rint(np.clip(throat*ratio,0,255)).astype("uint8")), (8,550))
    # The body palette allocates a single padded skin swatch at the lower edge.
    old = np.array(coat.getpixel((16,coat.height-16)))
    skin = tuple(np.rint(np.clip(old*ratio,0,255)).astype(int))
    coat.paste(skin, (0,coat.height-32,32,coat.height))


def _locks(trunk, coat, face, image):
    """Lay the original chestnut strands over the separate weighted locks."""
    hair = [part for part in trunk if np.max(part["positions"][:,1]) > 1.61]
    if not hair:
        return
    tile = image.crop((1430, 54, 1674, 426)).resize((440,250), Image.Resampling.LANCZOS)
    face.paste(tile, (144,550))
    uv = np.concatenate([part["uv"] for part in hair])
    low = uv.min(axis=0)
    span = np.ptp(uv, axis=0)
    for index, part in enumerate(hair):
        mapped = (part["uv"]-low)/span
        px = 147.+mapped[:,0]*434.
        py = coat.height+4+553.+mapped[:,1]*244.
        part["uv"][:] = np.column_stack((px,py))/coat.size
        if index >= 11:
            _sweep_lock(part["positions"])


def _sweep_lock(positions):
    """Curve the side ribbons behind the ear using a common outline."""
    # Fitted locks are ten-sided lofts with six columns on each UV half.
    # Two eleven-vertex caps follow the two sets of seam-split sections.
    rings = positions[:-22].reshape(2, -1, 6, 3)
    centers = rings.mean(axis=(0,2))
    y = centers[:,1]
    # Keep the roots at the temples. The forward edge between the ear and
    # the shoulders then tracks the smooth fold of the swept-back hair.
    z = np.interp(y, [1.08,1.19,1.30,1.43,1.54,1.61,1.67,1.74],
                  [-.064,-.052,-.046,-.049,-.046,-.038,-.009,.087])
    drift = np.minimum(0., z-centers[:,2])
    rings[:,:,:,2] += drift[None,:,None]
    positions[-22:-11,2] += drift[0]
    positions[-11:,2] += drift[-1]
    # Thin long front strands near their end. The two caps and both UV
    # halves use exactly the same radius transform.
    if centers[:2,2].mean() > .015:
        for index, scale in ((1, .60), (2, .84)):
            section = rings[:,index,:,:]
            center = section.mean(axis=(0,1))
            section[:] = center+(section-center)*(scale, 1., scale)
        rings[:,0,:,1] -= .013
        positions[-22:-11,1] -= .013


def _ear_shells(skull, face, image):
    """Use the side views for visible auricles and their attachment points."""
    for index, (sign, crop) in enumerate(((1,(664,188,721,279)), (-1,(1047,187,1118,281)))):
        tile = image.crop(crop).resize((88,120),Image.Resampling.LANCZOS)
        tx, ty = 608+98*index, 551
        face.paste(tile,(tx,ty))
        vertices, uv, faces = [], [], []
        sides = 18
        a = np.arange(sides)*2*np.pi/sides
        for radius, outer in ((.14,.074),(.41,.078),(.72,.087),(1.,.069)):
            vert = np.column_stack((sign*(outer+.003*np.cos(a)),
                                    1.605+.029*radius*np.cos(a),
                                    .015+.016*radius*np.sin(a)))
            vertices.extend(vert)
            uv.extend(np.column_stack(((tx+44+sign*41*radius*np.sin(a))/face.width,
                                       (ty+60-55*radius*np.cos(a))/face.height)))
        for ring in range(3):
            for i in range(sides):
                j = (i+1)%sides
                a, b, c, d = ring*sides+i, (ring+1)*sides+i, (ring+1)*sides+j, ring*sides+j
                faces.extend(((a,b,c),(a,c,d)))
        vertices.append((sign*.074,1.605,.015))
        uv.append(((tx+44)/face.width,(ty+60)/face.height))
        faces.extend((len(vertices)-1,i,(i+1)%sides) for i in range(sides))
        faces = np.asarray(faces)
        skull.append(_part(vertices,uv,faces if sign>0 else faces[:,::-1]))


def _kate_marks():
    entries = [dict(role=role, file=role+".png", sha256=cast.sha(pair.KATE/(role+".png")))
               for role in ("body", "head")]
    return native_refs.measure(pair.KATE, entries)


def _portrait_source(source, female):
    sheet = STUDIO/"heads.png"
    image = pair.load_image(sheet)
    top, bottom = (0,434) if female else (438,image.height)
    crop = (0,top,image.width,bottom)
    path = source/"head.png"
    image = image.crop(crop)
    image.save(path)
    marks = deepcopy(PORTRAITS["woman" if female else "man"])
    for name in ("front", "left", "right", "back"):
        marks[name][1] -= top
        marks[name][3] -= top
    marks["ear"][1] -= top
    for name in ("eye_y", "nose_y", "mouth_y"):
        marks[name] -= top
    entry = dict(role="head", file=path.name, sha256=cast.sha(path), px=list(image.size),
                 source_sha256=cast.sha(sheet), crop_px=list(crop))
    return entry, marks


def _clean_suit(coat, body):
    """Continue fabric across projected edges of the costume silhouette."""
    atlas = np.asarray(coat).copy()
    panel = 8
    for name in ("front", "back"):
        left, top, right, bottom = body[name]
        width = right-left
        rows = body["rows"][name]
        # The generated sheet has a uniform grey background. Continue the
        # nearest visible fibre so UVs near the shoulder and hip see cloth.
        view = atlas[8:8+bottom-top,panel:panel+width]
        for first, last, fabric in ((rows["neck"]-4, rows["hem"], "shirt"),
                                    (rows["hem"], rows["crotch"]+62, "pants")):
            for y in range(first-top,last-top):
                line = view[y].astype(int)
                lum = line.mean(axis=1)
                background = (np.ptp(line,axis=1) < 9) & (lum > 95) & (lum < 142)
                if fabric == "shirt":
                    donor = np.flatnonzero((line[:,2] > 107) & (line[:,0]-line[:,2] > 11)
                                           & (line[:,0]-line[:,1] < 25))
                    fallback = (201,185,155)
                else:
                    donor = np.flatnonzero((lum < 78) & (line[:,2] > line[:,0]))
                    fallback = (35,38,53)
                if not donor.size:
                    view[y,background] = fallback
                    continue
                cols = np.flatnonzero(background)
                at = np.searchsorted(donor,cols).clip(1,donor.size-1) if donor.size > 1 else np.zeros(len(cols),int)
                upper = donor[at]
                lower = donor[np.maximum(at-1,0)]
                view[y,cols] = line[np.where(abs(cols-lower) < abs(cols-upper),lower,upper)]
        panel += width+16
    return Image.fromarray(atlas)


def _male_crown(skull, head):
    lift = 1.769-max(float(part["positions"][:,1].max()) for part in skull)
    for part in skull:
        x, y, z = part["positions"].T
        y += lift
        jaw = np.exp(-((y-1.56)/.051)**2)
        x *= 1.+.085*jaw
        front = np.clip((z-.035)/.065,0.,1.)
        z += .004*jaw*front
    head["mouth_mm"][0] += lift*1000
    head["mouth_mm"][1] += 4*np.exp(-((head["mouth_mm"][0]/1000-1.56)/.051)**2)
    head["lift_m"] = lift


class References:
    def __init__(self, figure, rig="core", outfit="evening", fabric="hibiscus", look=None,
                 proportions=None, hair=None, hair_color=None):
        self.figure = figure
        self.outfit, self.fabric = outfit, fabric
        self.look = look or ("island" if outfit == "surf" else "natural")
        self.hair = hair or ("beach" if self.look == "island" else "locks")
        self.hair_color = hair_color
        self.rig = rig
        self.proportions = studio_proportions.check(proportions) if proportions else None
        self.female = isinstance(studio_body.FIGURES[figure], studio_body.Female)

    def build(self, source, alias, spec):
        body_sheet = pair.KATE/"body.png" if self.female else STUDIO/"suit.png"
        portrait, portrait_marks = _portrait_source(source, self.female)
        entries = [native_refs.snapshot(source, body_sheet, "body"), portrait]
        body, head = (source/entry["file"] for entry in entries)
        if spec is None:
            spec = _kate_marks() if self.female else {"body": deepcopy(SUIT)}
            spec["head"] = portrait_marks
        studio_body.prepare(spec, self.figure)
        spec["figure"] = self.figure
        spec["head"].update(sheet_relief=True, separate_locks=self.female)
        spec["body"]["pendant"] = False
        if self.female:
            spec["body"]["long_hair"] = True
            entries[0]["views"] = {"stand":[1130,90,1440,842], "quarter":[2602,90,2853,842]}
        cast.write(source/"refs.json", dict(entries=entries))
        report, trunk, coat, skull, face = pair.sheet_geometry(alias, body, head, deepcopy(spec))
        if self.female:
            native_refs.finish_portrait(trunk, coat, face, pair.KATE/"head.png")
            portrait = pair.load_image(head)
            _tones(coat, face, portrait)
            _locks(trunk, coat, face, portrait)
            _ear_shells(skull, face, portrait)
            report["body_fit"]["hand_style"] = dict(slim=1., polish=NAIL)
            face.paste(POLISH, (NAIL[0]-12, NAIL[1]-12, NAIL[0]+12, NAIL[1]+12))
        else:
            _male_crown(skull, report["head_fit"])
            coat = _clean_suit(coat, spec["body"])
        studio_body.shape(trunk, self.figure)
        finish = None
        if self.female and self.look != "classic":
            colors = None
            if self.hair != "locks":
                colors = studio_hair.palette(self.hair_color or "sun")
                spec["hair"] = dict(style=self.hair, color=colors)
            finish = studio_makeup.Finish(self.look, colors)
            coat = studio_makeup.tan(coat, self.look)
            spec["look"] = self.look
            if colors:
                studio_hair.style(trunk, skull, self.hair, colors)
            else:
                studio_makeup.comb(trunk, face, coat, self.look)
        if self.outfit == "surf":
            coat = studio_swim.wear(trunk, coat, self.fabric)
            spec["outfit"] = dict(kind="surf", fabric=self.fabric)
        else:
            coat = studio_costume.dress(trunk, coat, self.figure)
        form = None
        if self.proportions:
            form = studio_proportions.Form(self.proportions, report["body_fit"].get("arm_scale", 1.))
        meta = native.write_geometry(source/"base.gdseed", spec, trunk, coat,
                                     report["body_fit"], skull, face, report["head_fit"],
                                     rig_level=self.rig, finish=finish, form=form)
        if form:
            spec.update(proportions=form.values, cm=studio_proportions.stature(form.values, spec["cm"]))
        return spec, meta


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--figure", choices=studio_body.FIGURES, required=True)
    parser.add_argument("--id")
    parser.add_argument("--rig", choices=("core", "hands", "full"),
                        help="Уровень рига. Без ключа лучший возможный для этой сетки")
    parser.add_argument("--outfit", choices=("evening", "surf"), default="evening",
                        help="Наряд героини: вечернее платье или спортивный купальник")
    parser.add_argument("--fabric", choices=tuple(studio_swim.PRINTS), help="Принт купальника, без ключа hibiscus")
    parser.add_argument("--look", choices=("classic", *studio_makeup.LOOKS),
                        help="Макияж и волосы: natural к платью, island к купальнику, classic прежний портрет")
    parser.add_argument("--hair", choices=studio_hair.STYLES,
                        help="Причёска: beach длинные волнистые пряди (так и есть при макияже island), locks прежние пряди с листа")
    parser.add_argument("--hair-color", metavar="NAME|FILE.json",
                        help="Цвет причёски beach: "+", ".join(studio_hair.COLORS)
                             + " или JSON с ключами "+", ".join(studio_hair.KEYS)+" вида #rrggbb")
    parser.add_argument("--proportions", metavar="NAME|FILE.json",
                        help="Длины звеньев относительно обычных: набор "+", ".join(studio_proportions.PRESETS)
                             + " или JSON с ключами "+", ".join(studio_proportions.LIMITS))
    args = parser.parse_args()
    female = isinstance(studio_body.FIGURES[args.figure], studio_body.Female)
    if args.outfit == "surf" and not female:
        raise ValueError("Купальник есть только у женских фигур")
    if args.fabric and args.outfit != "surf":
        raise ValueError("--fabric это принт купальника: добавь --outfit surf или убери ключ")
    if args.look not in (None, "classic") and not female:
        raise ValueError(f"--look {args.look} есть только у женских фигур, у мужских убери ключ")
    look = args.look or ("island" if args.outfit == "surf" else "natural")
    if args.hair == "beach" and (not female or look == "classic"):
        raise ValueError("--hair beach есть только у женских фигур с --look natural или island")
    if args.hair_color:
        if not female or look == "classic" or (args.hair or ("beach" if look == "island" else "locks")) != "beach":
            raise ValueError("--hair-color красит причёску beach: добавь --hair beach или убери ключ")
        studio_hair.palette(args.hair_color)
    return native.create(args.project.resolve(), args.id or args.figure, None,
                         references=References(args.figure, args.rig, args.outfit, args.fabric or "hibiscus", args.look,
                                               studio_proportions.load(args.proportions), args.hair, args.hair_color))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        print(json.dumps(main(), ensure_ascii=False, allow_nan=False))
    except subprocess.TimeoutExpired as error:
        raise SystemExit(f"studio: Godot не ответил за {error.timeout:.0f} с. Проверь, не занята ли машина, и повтори") from None
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
        raise SystemExit(f"studio: {error}") from None
