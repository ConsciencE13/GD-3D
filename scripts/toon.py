#!/usr/bin/env python3
"""Персонаж семейства toon (глина или мягкий пластик) с живым лицом для проекта GD-3D."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

import cast
import rig_schema as schema
import toon_body
import toon_mesh as m

ASSETS = cast.HOME/"assets/toon"
STYLES = ("clay", "plastic")
FILES = ("driver.gd", "toon.gdshader", "eye.gdshader", "mouth.gdshader", "backdrop.gdshader")
HOOK = "        for pair in rec.feet:"
CALL = "        toon_layer.at_time(e, a, t)\n"
FIELD = 'var toon_layer = preload("res://toon/driver.gd").new()\n\n'
LOOK = {"clay": dict(clay=1., grain=.62, grain_scale=3.4, wrap=.34, gloss=.16, gloss_power=11., scatter="#ff6a45",
                     scatter_amount=.16, rim=.07),
        "plastic": dict(clay=0., grain=0., grain_scale=1., wrap=.46, gloss=.34, gloss_power=24., scatter="#ff5a38",
                        scatter_amount=.34, rim=.20)}
# Пальцы в градусах для правой руки: сгиб вокруг Z. Левая зеркалится.
HANDS = {"open": dict(Thumb=(0, 12, 0), Index=(0, -6, -4), Middle=(0, 0, -4), Ring=(0, 7, -4), Little=(0, 7, -4)),
         "relax": dict(Thumb=(0, -10, 14), Index=(0, 0, 18), Middle=(0, 0, 24), Ring=(0, 0, 30), Little=(0, 0, 30)),
         "fist": dict(Thumb=(0, -38, 46), Index=(0, 0, 92), Middle=(0, 0, 96), Ring=(0, 0, 98), Little=(0, 0, 98)),
         "point": dict(Thumb=(0, -30, 40), Index=(0, 0, 2), Middle=(0, 0, 92), Ring=(0, 0, 96), Little=(0, 0, 96))}


def need(ok, message):
    if not ok:
        raise ValueError(message)


def number(v):
    return type(v) in (int, float) and math.isfinite(v)


def merge(base, own, path="рецепт"):
    """Рецепт меняет только известные поля. Число не уходит от образца дальше чем в 2,5 раза."""
    need(isinstance(own, dict), f"{path}: ожидается объект")
    out = dict(base)
    for key, v in own.items():
        name = f"{path}.{key}"
        need(key in base, f"{name}: неизвестное поле. Есть: {', '.join(base)}")
        old = base[key]
        if isinstance(old, dict):
            # Вид волос задаёт свой набор полей.
            if key == "hair" and v.get("kind", old["kind"]) != old["kind"]:
                need(v["kind"] in ("balls", "locks"), f"{name}.kind: balls или locks")
                old = cast.read(ASSETS/("clay.json" if v["kind"] == "locks" else "plastic.json"))["hair"]
            out[key] = merge(old, v, name)
        elif key == "buns":
            need(isinstance(v, list) and len(v) <= 6 and all(isinstance(b, list) and len(b) == 4 and all(map(number, b))
                 and abs(b[0]) <= 1.4 and abs(b[1]) <= 1.6 and abs(b[2]) <= 1.4 and .03 <= b[3] <= .14 for b in v),
                 f"{name}: до шести [x, y, z, радиус 0.03..0.14] в долях головы")
            out[key] = v
        elif isinstance(old, bool):
            need(isinstance(v, bool), f"{name}: true или false")
            out[key] = v
        elif path.endswith(".colors"):
            need(isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v), f"{name}: цвет вида #a1b2c3")
            out[key] = v
        elif isinstance(old, str):
            need(isinstance(v, str) and v and (key != "format" or v == old), f"{name}: ожидается {old!r}")
            out[key] = v
        elif isinstance(old, list):
            need(isinstance(v, list) and len(v) == len(old), f"{name}: ожидается {len(old)} чисел")
            out[key] = [_near(a, b, name) for a, b in zip(v, old)]
        elif key in ("seed", "count", "lashes", "grooves"):
            limit = {"seed": 100000, "count": 140, "lashes": 6, "grooves": 6}[key]
            need(type(v) is int and (10 if key == "count" else 0) <= v <= limit, f"{name}: целое до {limit}")
            out[key] = v
        else:
            out[key] = _near(v, old, name)
    return out


def _near(v, old, name):
    need(number(v), f"{name}: ожидается число")
    low, high = (-1., 1.) if abs(old) < .5 and ("sweep" in name or "mood" in name or old == 0) else sorted((old*.4, old*2.5))
    if "stripes" in name:
        low, high = 0., 60.
    need(low <= v <= high, f"{name}: {v} вне {low:.3g}..{high:.3g}")
    return float(v)


def recipe(style, own=None):
    need(style in STYLES, f"Стиль: {' или '.join(STYLES)}")
    base = cast.read(ASSETS/(style+".json"))
    return merge(base, own) if own else base


def rgb(text):
    return np.array([int(text[i:i+2], 16) for i in (1, 3, 5)])/255.


class Pack:
    """Сетки лица одним двоичным файлом. Порядок обхода Godot, по часовой."""

    def __init__(self):
        self.raw, self.book = bytearray(), {}

    def _put(self, arr, kind="<f4"):
        data = np.ascontiguousarray(arr).astype(kind).tobytes()
        self.raw += data
        return [len(self.raw)-len(data), len(data)]

    def add(self, name, p, n, faces, color, ao=1., uv2=None, rest=None, morphs=None):
        count = len(p)
        need(faces.max() < count and np.isfinite(p).all() and np.isfinite(n).all(), f"Испорченная сетка {name}")
        tint = np.column_stack([np.broadcast_to(color, (count, 3)), np.broadcast_to(ao, count)])
        row = dict(p=self._put(p), n=self._put(n), index=self._put(faces[:, ::-1], "<i4"),
                   color=self._put(np.clip(tint, 0, 1)), uv2=self._put(np.zeros((count, 2)) if uv2 is None else uv2),
                   rest=self._put(p if rest is None else rest))
        for key, (q, k) in (morphs or {}).items():
            row["p_"+key], row["n_"+key] = self._put(q), self._put(k)
        self.book[name] = row


def head_pack(r, clay, step):
    """Живая голова: кожа, рот, глаза, веки, брови, волосы."""
    face, colors, seed = r["face"], {k: rgb(v) for k, v in r["colors"].items()}, r["seed"]
    head, pack = m.Head(face, clay, seed), Pack()
    p, n, faces = m.surface(head.field, (-.36, -.14, -.28), (.36, .54, .36), step)
    q = np.column_stack([np.abs(p[:, 0]), p[:, 1:]])
    def near(at, size):
        return np.exp(-(((q-at)/size)**2).sum(1))
    w, h, d = face["size"]
    tip = [0, head.c[1]-face["nose_y"]*h, head.c[2]+d*1.1]
    red = (.62*near(head.c+[.60*w, -.34*h, .72*d], [.30*w, .24*h, .5*d])+.60*near(tip, [face["nose"][0]*w*1.1]*3)
           + .55*near(head.c+[w*(.97+face["ear"]*.42), -.04*h, 0], [face["ear"]*w*.8]*3))
    skin = colors["skin"]+np.clip(red, 0, .8)[:, None]*(colors["blush"]-colors["skin"])
    pack.add("head", p, n, faces, skin, m.occlusion(head.field, p, n), head.drop(p))

    lip = m.lips(head, clay)
    a = np.repeat(np.sin(np.arange(m.RING)*2*np.pi/m.RING), lip["lip_sides"])
    b = np.tile(np.arange(lip["lip_sides"])*2*np.pi/lip["lip_sides"], m.RING)
    inner = np.clip(-np.cos(b), 0, 1)
    mix = (1-.75*np.clip(np.cos(b), 0, 1)**1.5)[:, None] if clay else (.35+.65*inner)[:, None]
    tint = colors["skin"]*(1-mix)+colors["lip"]*mix
    tint = tint*(1-.08*(a > 0))[:, None]
    for name, key, order in (("lips", "lip_faces", 0), ("bag", "bag_faces", 1)):
        rows = {s: (lip["shapes"][s][order], m.normals(lip["shapes"][s][order], lip[key])) for s in m.SHAPES}
        p0, n0 = rows.pop("closed")
        uv2 = None
        if order:
            uv2 = np.column_stack([np.repeat(np.linspace(0, 1, lip["bag_rows"]), m.RING), np.zeros(len(p0))])
        pack.add(name, p0, n0, lip[key], tint if not order else colors["gum"],
                 1-.75*inner**2 if not order else 1., uv2, morphs=rows)
    for name, up in (("upper", True), ("lower", False)):
        p, n, faces = m.teeth(head, clay, seed, up)
        pack.add(name, p, n, faces, colors["teeth"])
    p, n, faces = m.ball(16, 24)
    size = np.array([lip["width"]*.62, .012, .026])
    pack.add("tongue", p*size+[0, -.004, -.012], n/size/np.linalg.norm(n/size, axis=1, keepdims=True), faces, colors["tongue"])

    p, n, faces = m.ball()
    pack.add("ball", p, n, faces, colors["white"])
    scale = head.eyes[1][1]
    for name, outer in (("lid", 1.12 if clay else 1.10), ("under", 1.11 if clay else 1.085)):
        p, n, faces, edge = m.shell(outer=outer)
        if name == "under":
            p, n, faces = p*[1, -1, 1], n*[1, -1, 1], faces[:, ::-1]
        line = np.clip(edge*1.6-.5, 0, 1)[:, None]*(.25 if clay else (.85 if name == "lid" else .25))
        pack.add(name, p, n, faces, colors["lid"]*(1-line)+colors["lash"]*line, 1., None, p*scale+[.3, 0, 0])
    for i, side in enumerate((-1, 1)):
        rows, base = [], 0
        for k in range(r["eye"]["lashes"]):
            a = np.deg2rad(38+19*k)*side
            t = np.linspace(0, 1, 7)[:, None]
            root = np.array([np.sin(a)*1.05, 0, np.cos(a)*1.05])
            out = np.array([np.sin(a)*1.0, .38, np.cos(a)*.55])
            path = root+out*t*(.26+.05*k)+np.array([0, .20, 0])*t*t*.8
            p, n, faces, _ = m.tube(path, .040*np.sqrt(1-t[:, 0]*.96), 8)
            rows.append((p, n, faces+base))
            base += len(p)
        if rows:
            pack.add(f"lash{i}", *[np.concatenate(x) for x in zip(*rows)], colors["lash"])
    brow, spots = r["brow"], []
    for i, side in enumerate((-1, 1)):
        e, s = head.eyes[i]
        t = np.linspace(-1, 1, 17)
        x = e[0]+t*brow["length"]*w
        y = e[1]+s[1]+brow["gap"]*s[1]+brow["arch"]*s[1]*(1-t*t)-t*side*.10*s[1]
        rad = brow["radius"]*np.sqrt(np.clip(1-np.abs(t*.97)**2.5, 0, 1))*(1-.18*t*side)
        # Опора без глазной выемки: бровь лежит на своде и не падает в глазницу.
        head.sockets = []
        z = head.depth(np.column_stack([x, y]))+brow["radius"]*.35
        head.sockets = head.eyes
        p, n, faces, _ = m.tube(np.column_stack([x, y, z]), np.maximum(rad, .001), 14, brow["grooves"], 7., .8)
        pack.add(f"brow{i}", p, n, faces, colors["brow"])
        spots.append([float(x[8]), float(y[8]), float(z[8])])

    spec = r["hair"]
    if spec["kind"] == "balls":
        p, n, faces, share, ao = m.hair_balls(head, spec, seed, step*1.15)
        shade = np.ones(len(p))
    else:
        p, n, faces, share, shade = m.hair_locks(head, spec, seed)
        ao = np.clip(.35+.9*share+.35*m.occlusion(head.field, p, n), 0, 1)
    tip = m.smooth(.15, 1., share)[:, None]
    pack.add("hair", p, n, faces, (colors["hair"]*(1-tip)+colors["hair_tip"]*tip)*shade[:, None], ao,
             np.column_stack([share, shade]))
    eyes = [[*map(float, e), *map(float, s)] for e, s in head.eyes]
    info = dict(eyes=eyes, brows=spots, centre=head.c.tolist(), mouth=lip["info"],
                hole={s: np.round(c, 6).tolist() for s, c in zip(m.SHAPES, lip["curves"])})
    return head, pack, info, (p, n, faces)


def build(project, key, style, own=None, step=.0062):
    """Собрать модель, зарегистрировать её и подключить слой. Дубль проекта не меняется."""
    project = Path(project).resolve()
    cast.valid_id(key)
    need((project/"film.gd").is_file() and (project/"cast.json").is_file(), "Нужен проект, созданный gd.py init")
    need(not project.is_relative_to(cast.HOME), "Проект должен лежать вне навыка")
    folder = project/"toon"
    need(not (folder/(key+".json")).exists() and key not in cast.read(project/"cast.json"), f"ID занят: {key}")
    player = wired((project/"film.gd").read_text("utf-8-sig"))
    r, clay = recipe(style, own), style == "clay"
    head, pack, info, hair = head_pack(r, clay, step)
    J, parts = toon_body.build(r["body"], clay, r["seed"], step*1.25)
    parts += toon_body.still_head(J, head, hair, step*2.2)
    palette = {c: (rgb(r["colors"][{"sleeve": "shirt", "eye": "white", "pupil": "lash"}.get(c, c)])*255).round().astype(int).tolist()
               for c in toon_body.CELLS}
    with tempfile.TemporaryDirectory(dir=project, prefix=".toon-") as tmp:
        tmp = Path(tmp)
        report = toon_body.export(tmp/"model.glb", key, J, parts, palette)
        data = dict(format=r["format"], style=style, seed=r["seed"], look=LOOK[style], colors=r["colors"], stripes=r["stripes"],
                    cells=[r["colors"][{"sleeve": "shirt", "eye": "white", "pupil": "lash"}.get(c, c)] for c in toon_body.CELLS],
                    upper=r["eye"]["upper"], lower=r["eye"]["lower"], iris=r["eye"]["iris"], pupil=r["eye"]["pupil"],
                    carry=14., lag=.85 if r["hair"]["kind"] == "locks" else .30, meshes=pack.book, **info)
        (tmp/"face.bin").write_bytes(pack.raw)
        if clay and not (folder/"clay.png").exists():
            Image.fromarray(m.clay_detail()).save(tmp/"clay.png")
        folder.mkdir(exist_ok=True)
        (folder/".gdignore").unlink(missing_ok=True)
        for name in FILES:
            shutil.copyfile(ASSETS/name, folder/name)
        if (tmp/"clay.png").exists():
            shutil.move(tmp/"clay.png", folder/"clay.png")
        cast.add_actor(project, key, None, {}, tmp/"model.glb")
        shutil.move(tmp/"face.bin", folder/(key+".bin"))
        (folder/(key+".json")).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False), "utf8")
        cast.write(folder/(key+".recipe.json"), r)
        (project/"film.gd").write_text(player, "utf8")
    return dict(id=key, style=style, name=r["name"], cast=f"cast/{key}.glb", face_vertices=sum(v["p"][1]//12 for v in pack.book.values()), **report)


def wired(text):
    """Вставить вызов слоя в film.gd. Повторный вызов ничего не меняет."""
    if CALL in text:
        need(text.count(CALL) == 1 and FIELD in text, "film.gd: слой toon подключён не полностью")
        return text
    need(text.count(HOOK) == 1 and text.count("func sample(t:float):") == 1,
         "film.gd этой площадки нестандартный: вставь вызов toon_layer.at_time(e, a, t) вручную перед тенями стоп")
    return text.replace("func sample(t:float):", FIELD+"func sample(t:float):").replace(HOOK, CALL+HOOK)


def snap(u):
    """Та же кривая рывка, что в driver.gd."""
    if u <= 0:
        return 0.
    v = 1.25*u*u/(u+.25)
    return 1-math.exp(-4.5*v)*(math.cos(5.5*v)+4.5/5.5*math.sin(5.5*v))*(1-float(m.smooth(1., 1.5, u)))


def compile_play(score, take):
    """Проверить мимику и разложить её на ступени [время, длительность, вид, значения]."""
    need(isinstance(score, dict) and score.get("version") == 1 and set(score) == {"version", "roles"}, "Ожидается version 1 и roles")
    ids, end, fps, out = {a["id"] for a in take["actors"]}, take["duration"], take["fps"], {}
    sizes = {"gaze": (2, .066, 90), "lids": (3, .10, 1), "brow": (3, .13, 1.5), "squash": (1, .15, 2)}
    for role, p in score["roles"].items():
        need(role in ids, f"Нет роли {role} в take.json")
        need(isinstance(p, dict) and set(p) <= {*sizes, "blink", "mouth", "snap"}, f"{role}: лишние поля")
        row = {"bones": {}, "move": [], "blink": list(p.get("blink", []))}
        def rising(times, name):
            need(all(number(t) and 0 <= t < end for t in times) and all(a < b for a, b in zip(times, times[1:])),
                 f"{role}.{name}: время должно расти внутри дубля 0..{end}")
        rising(row["blink"], "blink")
        need(all(b-a >= .15 for a, b in zip(row["blink"], row["blink"][1:])), f"{role}.blink: между морганиями не меньше 0.15 с")
        for name, (size, dur, limit) in sizes.items():
            keys = p.get(name, [])
            need(all(isinstance(k, list) and len(k) == size+1 and all(map(number, k)) and all(abs(v) <= limit for v in k[1:]) for k in keys),
                 f"{role}.{name}: ожидается [время, {size} знач. до {limit}]")
            rising([k[0] for k in keys], name)
            need(name != "squash" or all(.6 <= k[1] <= 1.5 for k in keys), f"{role}.squash: от 0.6 до 1.5")
            row[name] = [[k[0], dur, int(name in ("brow", "squash")), *k[1:]] for k in keys]
        keys = p.get("mouth", [])
        need(all(isinstance(k, list) and len(k) in (2, 3) and k[1] in m.SHAPES and (len(k) == 2 or number(k[2]) and 0 <= k[2] <= 1)
                 for k in keys), f"{role}.mouth: [время, форма, доля 0..1]. Формы: {', '.join(m.SHAPES)}")
        rising([k[0] for k in keys], "mouth")
        row["mouth"] = []
        for k in keys:
            v, amount = [0.]*6, float(k[2]) if len(k) == 3 else 1.
            v[0] += 1-amount
            v[m.SHAPES.index(k[1])] += amount
            row["mouth"].append([k[0], .058, 0, *v])
        beats = p.get("snap", [])
        rising([b.get("at") for b in beats], "snap")
        for b in beats:
            need(set(b) <= {"at", "frames", "bones", "hands", "move"}, f"{role}.snap: лишние поля в {b}")
            frames = b.get("frames", 6)
            need(number(frames) and 3 <= frames <= 20, f"{role}.snap.frames: от 3 до 20 кадров при 30 к/с")
            pose = dict(b.get("bones", {}))
            for side, hand in b.get("hands", {}).items():
                need(side in ("R", "L") and hand in HANDS, f"{role}.snap.hands: R или L и {', '.join(HANDS)}")
                flip = 1 if side == "R" else -1
                pose.update({f"{f}.{side}": [x, y*flip, z*flip] for f, (x, y, z) in HANDS[hand].items()})
            for bone, v in pose.items():
                need(bone in schema.NAMES and isinstance(v, list) and len(v) == 3 and all(map(number, v)),
                     f"{role}.snap: неизвестная кость или не три угла: {bone}")
                track = row["bones"].setdefault(bone, [])
                if not track and b["at"] > 0:
                    track.append([0., 1., 1, 0., 0., 0.])
                track.append([b["at"], frames/30, 1, *v])
            if "move" in b:
                need(isinstance(b["move"], list) and len(b["move"]) == 3 and all(number(v) and abs(v) <= 3 for v in b["move"]),
                     f"{role}.snap.move: три числа в метрах")
                if not row["move"] and b["at"] > 0:
                    row["move"].append([0., 1., 1, 0., 0., 0.])
                row["move"].append([b["at"], frames/30, 1, *b["move"]])
        out[role] = row
    return dict(version=1, fps=fps, roles=out)


def perform(project, path):
    project = Path(project).resolve(strict=True)
    need((project/"toon/driver.gd").is_file(), "Сначала собери персонажа: toon.py PROJECT --id ID --style clay")
    score, take = cast.read(path), cast.read(project/"take.json")
    data = compile_play(score, take)
    bank = {a["id"]: a["cast"] for a in take["actors"]}
    for role in data["roles"]:
        need((project/"toon"/(bank[role]+".json")).is_file(), f"Роль {role} играет модель {bank[role]} без слоя toon")
    cast.write(project/"toon/play.json", data)
    return dict(play=str(project/"toon/play.json"), roles=list(data["roles"]))


def stage(project, style):
    project = Path(project).resolve(strict=True)
    need((project/"environment.gd").is_file() and cast.read(project/"take.json")["set"] == "environment",
         "Фон ставится только на площадку gd.py init --set empty")
    shutil.copyfile(ASSETS/f"stage_{style}.tscn", project/"environment.tscn")
    return dict(stage=style)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("--id", help="Новый ID модели в cast.json")
    cli.add_argument("--style", choices=STYLES)
    cli.add_argument("--recipe", type=Path, help="Правки к образцу стиля. Без файла собирается сам образец")
    cli.add_argument("--play", type=Path, help="Мимика и рывки по абсолютному времени")
    cli.add_argument("--stage", action="store_true", help="Заменить пустую площадку мягким фоном и светом стиля")
    a = cli.parse_args(argv)
    need(a.id or a.play or a.stage, "Укажи --id и --style, --play или --stage")
    need(not (a.id or a.stage or a.recipe) or a.style, "Укажи --style clay или plastic")
    need(not a.recipe or a.id, "--recipe нужен вместе с --id")
    out = {}
    if a.id:
        out.update(build(a.project, a.id, a.style, cast.read(a.recipe) if a.recipe else None))
    if a.stage:
        out.update(stage(a.project, a.style))
    if a.play:
        out.update(perform(a.project, a.play))
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return out


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        main()
    except subprocess.TimeoutExpired as exc:
        sys.exit(f"toon: Godot не ответил за {exc.timeout:.0f} с. Проверь, не занята ли машина, и повтори")
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        sys.exit(f"toon: {exc}")
