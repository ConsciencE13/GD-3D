#!/usr/bin/env python3
"""Play a take staged over a video reference: blocking.json channels in, exact RGB frames out."""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
sys.dont_write_bytecode = True

import cast
import gd
from rig_schema import NAMES
import scenery as sites
import shotmap
from looks import LOOK_ONLY, unseen
from timeline import need, number
try:
    import rig_levels  # Optional: actors with phalanges, twist and face bones.
except ImportError:
    rig_levels = None

SOURCE = cast.HOME/"assets/reference"
FILES = ("take_player.gd", "take_player.tscn", "take_ik.gd", "take_text.gd", "shot_clock.gd", "focus.gdshader")
FOLDER = "reference"
STALL = 240  # Seconds without a new frame. The total length of a take is not limited.
CAMERA = {"pos": (3,), "quat": (4,), "aim": (3,), "roll": (1,), "fov": (1,)}
REACH = {"": (3,), "_xy": (3,), "_rot": (3, 4), "_pole": (3,), "_mix": (1,)}
PROP = {"pos": (3,), "rot": (3, 4), "parent": (1,), "visible": (1,)}


def actor_bones(entry):
    """Bones of this actor's own rig. A record without the rig field is plain RIG-32."""
    if entry.get("rig") is None:
        return NAMES
    need(rig_levels, "У актёра расширенный риг, а в этой копии навыка нет scripts/rig_levels.py")
    return rig_levels.record_names(entry)


def channel(name):
    """(kind, owner, detail, allowed widths), or None for a channel the player does not read."""
    head, _, tail = name.partition(".")
    if head == "camera" and tail in CAMERA:
        return "camera", None, tail, CAMERA[tail]
    if name == "focus.depth":
        return "focus", None, "depth", (1,)
    if head == "text" and tail and not tail.endswith("_xy"):
        return "text", tail, "", (1, 3)
    if head in ("camera", "text", "focus"):
        return None
    if tail == "root":
        return "actor", head, "root", (3, 4)
    if tail.startswith("bone."):
        bone = tail[5:]
        return "actor", head, "bone", (3,) if bone.endswith(".pos") else (3, 4)
    if tail in ("hand.L", "hand.R"):
        return "actor", head, "hand", (1,)
    if row := re.fullmatch(r"reach\.([LR])(|_xy|_rot|_pole|_mix)", tail):
        return "actor", head, "reach", REACH[row[2]]
    if row := re.fullmatch(r"step\.([LR])(|_rot|_pole|_mix)", tail):
        return "actor", head, "step", REACH[row[2]]
    if tail in PROP:
        return "prop", head, tail, PROP[tail]
    return None


def names(doc):
    """Group the tracks by owner. Everything unknown is listed, never silently dropped."""
    out = dict(actor=[], prop=[], text=[], unused=[], anchors=[])
    for name, rows in doc["tracks"].items():
        row = channel(name)
        if name.endswith("_xy"):
            out["anchors"].append(name)
        elif row is None:
            out["unused"].append(name)
        if row and row[0] in out and row[1] not in out[row[0]]:
            out[row[0]].append(row[1])
        if row:
            sizes = {len(v) for v in rows if v is not None}
            need(sizes <= set(row[3]), f"{name}: чисел в ключе {sorted(sizes)}, нужно {' или '.join(map(str, row[3]))}")
    both = set(out["actor"]) & set(out["prop"])
    need(not both, f"Одно имя у актёра и предмета: {', '.join(sorted(both))}")
    return out


def inspect(doc, stage, bank=None, shapes=(), seats=None):
    """Everything that can be refused before the engine starts."""
    tracks, count = doc["tracks"], len(doc["pts"])
    need(doc["version"] == 1 and count and all(len(v) == count for v in tracks.values()),
         "blocking.json повреждён: длина каналов не совпадает с числом кадров")
    found = names(doc)
    def at(name, i):
        return tracks[name][i] if name in tracks else None
    for i in range(count):
        need(at("camera.pos", i) and at("camera.fov", i), f"Кадр {i}: нужны camera.pos и camera.fov")
        quat, aim = at("camera.quat", i), at("camera.aim", i)
        need(quat or aim, f"Кадр {i}: нужен camera.quat или camera.aim")
        need(not (quat and aim), f"Кадр {i}: заданы сразу camera.quat и camera.aim")
        need(not aim or math.dist(aim, at("camera.pos", i)) > 1e-5, f"Кадр {i}: камера совпала с целью")
        need(1 < at("camera.fov", i)[0] < 175, f"Кадр {i}: camera.fov вне 1..175")
        depth = at("focus.depth", i)
        need(not depth or depth[0] > 0, f"Кадр {i}: focus.depth должен быть больше 0")
        for who in found["actor"]:
            for side in "LR":
                key = f"{who}.reach.{side}"
                seen = at(key+"_xy", i)
                need(not (at(key, i) and seen), f"Кадр {i}: заданы сразу {key} и {key}_xy")
                need(not seen or seen[2] > 0, f"Кадр {i}: глубина {key}_xy должна быть больше 0")
    need(stage.get("version") == 1, "stage.json: нужна version 1")
    actors, props, texts = (stage.get(k, {}) for k in ("actors", "props", "text"))
    need(all(all(s in "LR" and len(s) == 1 for s in v.get("reach", {})) for v in actors.values()),
         "stage.json: стороны reach это L и R")
    for group, have, title in (("actor", actors, "actors"), ("prop", props, "props"), ("text", texts, "text")):
        for key in found[group]:
            need(key in have, f"stage.json: нет записи {title}.{key}. Запусти take.py init --update")
    for key, row in actors.items():
        need(row.get("cast"), f"stage.json: укажи actors.{key}.cast, актёра из cast.json")
    for key, row in actors.items():
        need(all(s in ("L", "R") for s in row.get("step", {})), "stage.json: стороны step это L и R")
        for side, foot in row.get("step", {}).items():
            on = foot.get("on", "world")
            need(on == "world" or on in props, f"actors.{key}.step.{side}.on: world или предмет из props")
            need(on == "world" or not any(v and v[0] for v in tracks.get(on+".parent", [])),
                 f"{on}: опора для стоп не может лежать в руке")
    bones = {k: actor_bones((bank or {}).get(v["cast"], {})) for k, v in actors.items()}
    for name, rows in tracks.items():
        row = channel(name)
        if row and row[2] == "bone":
            bone = name.partition(".bone.")[2].removesuffix(".pos")
            need(bone in bones[row[1]], f"{name}: у актёра {row[1]} нет кости {bone}, всего костей {len(bones[row[1]])}")
        if row and row[2] == "hand":
            side, listed = name[-1], actors[row[1]].get("hands", [])
            need("Index2."+side in bones[row[1]], f"{name}: риг актёра без фаланг, именованных поз нет. Ставь кости пальцев каналами bone")
            need(listed and listed[0] == "clip" and all(k in shapes for k in listed[1:]),
                 f"actors.{row[1]}.hands: первым идёт clip, дальше {', '.join(shapes)}")
            need(all(v is None or 0 <= v[0] <= len(listed)-1 for v in rows), f"{name}: номер позы вне 0..{len(listed)-1}")
    for key, row in props.items():
        parents = row.get("parents", ["world"])
        need(parents and parents[0] == "world", f"{key}.parents: первым должен быть world")
        for on in parents[1:]:
            who, _, bone = on.partition(".")
            need(who in actors and bone in bones[who], f"{key}.parents: ожидается АКТЁР.КОСТЬ, получено {on}")
        for on, grip in row.get("grip", {}).items():
            need(on in parents[1:], f"{key}.grip.{on}: такого родителя нет в {key}.parents")
            if isinstance(grip, str):
                need(on[-7:] in (".Hand.L", ".Hand.R"), f"{key}.grip.{on}: имя формы годится только для Hand.L и Hand.R")
                need(seats is None or grip in seats, f"{key}.grip.{on}: формы {grip} нет в hands.json проекта, место предмета неизвестно. "
                     f"Есть: {', '.join(seats or ())}. "
                     "Готовую форму навыка добавит take.py init --update, свою запиши через rig_grasp.py --save PROJECT")
        need(number(row.get("settle", 0)) and row.get("settle", 0) >= 0, f"{key}.settle: нужно число от 0")
        for v in tracks.get(key+".parent", []):
            need(v is None or (v[0] == int(v[0]) and 0 <= v[0] < len(parents)),
                 f"{key}.parent: значение {v} вне списка parents. Используй mode hold")
    for key in stage.get("points", {}):
        need(key.endswith("_xy"), f"points.{key}: опоры бывают только у каналов _xy")
    for key, row in texts.items():
        need(row.get("anchor", "center") in ("left", "center", "right", "top_left"), f"text.{key}: неизвестный anchor")
    return found


FIELDS = {"": "version set look actors props points text focus hook note",
          "actors": "cast scale clip skin reach step hands rig_follow note", "props": "node parents settle grip note",
          "points": "on at note", "text": "text font size color at anchor outline outline_color sharp note",
          "focus": "aperture clear_m note", "reach": "tip pole note", "step": "on tip note", "grip": "at rot note",
          "look": "skin msaa grade dither pixel "+" ".join(LOOK_ONLY)}


def strangers(stage):
    """Misspelled fields would be ignored by the player without a word."""
    rows = [("", "", stage), *((k, k, stage.get(k) or {}) for k in ("look", "focus"))]
    for group in ("actors", "props", "points", "text"):
        rows += [(group, f"{group}.{key}", row) for key, row in (stage.get(group) or {}).items()]
    for group, parent in (("reach", "actors"), ("step", "actors"), ("grip", "props")):
        rows += [(group, f"{parent}.{key}.{group}.{k}", v) for key, row in (stage.get(parent) or {}).items()
                 for k, v in row.get(group, {}).items() if isinstance(v, dict)]
    return [f"stage.json: плеер не знает поле {'.'.join(filter(None, (path, k)))}"
            for group, path, row in rows for k in row if k not in FIELDS[group].split()]


def resets(doc, stage):
    """A prop moved earlier returns to its place in the set when a later shot does not stage it."""
    out, starts = [], [i for i, s in enumerate(doc["shot"]) if not i or s != doc["shot"][i-1]]
    for key in stage["props"]:
        rows = [doc["tracks"].get(f"{key}.{k}", [None]*len(doc["pts"])) for k in ("pos", "parent")]
        for i in starts:
            if any(v is not None for row in rows for v in row[:i]) and all(row[i] is None for row in rows):
                out.append(f"{key}: план с кадра {i} не ставит предмет, он вернётся на исходное место площадки")
    return out


def point_names(doc, stage):
    return [n for n in names(doc)["anchors"]
            if n not in stage.get("points", {}) and ".reach." not in n]


def turned(row, v):
    """Rotate v by a channel value: quaternion xyzw or Euler degrees in the engine order YXZ."""
    if len(row) == 4:
        x, y, z, w = (c/math.hypot(*row) for c in row)
        t = [2*(y*v[2]-z*v[1]), 2*(z*v[0]-x*v[2]), 2*(x*v[1]-y*v[0])]
        return [v[0]+w*t[0]+y*t[2]-z*t[1], v[1]+w*t[1]+z*t[0]-x*t[2], v[2]+w*t[2]+x*t[1]-y*t[0]]
    a, b, c = map(math.radians, row)
    x, y, z = v[0]*math.cos(c)-v[1]*math.sin(c), v[0]*math.sin(c)+v[1]*math.cos(c), v[2]
    y, z = y*math.cos(a)-z*math.sin(a), y*math.sin(a)+z*math.cos(a)
    return [x*math.cos(b)+z*math.sin(b), y, z*math.cos(b)-x*math.sin(b)]


def leg_gap(doc, project, who, row, on):
    """How far the ankles lie beyond a straight leg if they stand on `on`, metres. None: cannot be told."""
    tracks, scale = doc["tracks"], row.get("scale", 1)
    seed = project/"source"/str(row.get("cast"))/"base.gdseed"
    hips = tracks.get(f"{who}.bone.Hips.pos")
    if not hips or not seed.is_file():
        return None
    from pose_fit import skeleton
    rest, _ = skeleton(project, row["cast"])
    worst, blank = None, [None]*len(doc["pts"])
    for side in "LR":
        length = scale*sum(math.hypot(*map(float, rest[b+side])) for b in ("Leg.", "Shin.", "Boot."))
        for i, foot in enumerate(tracks.get(f"{who}.step.{side}", [])):
            mix = tracks.get(f"{who}.step.{side}_mix", blank)[i]
            if not foot or not hips[i] or (mix and mix[0] < 1):
                continue
            root = tracks.get(f"{who}.root", blank)[i] or [0, 0, 0]
            pelvis = [scale*v for v in hips[i]]
            if len(root) == 4:
                pelvis = turned([0, root[3], 0], pelvis)
            if on != "world":
                at, turn = (tracks.get(f"{on}.{k}", blank)[i] for k in ("pos", "rot"))
                if not at:
                    continue
                foot = [a+b for a, b in zip(at, turned(turn, foot) if turn else foot)]
            gap = math.dist(foot, [a+b for a, b in zip(pelvis, root)])-length
            worst = gap if worst is None else max(worst, gap)
    return worst


def supports(doc):
    """Props that move by themselves. Only these can carry feet."""
    return [k for k in names(doc)["prop"] if k+".pos" in doc["tracks"]
            and not any(v and v[0] for v in doc["tracks"].get(k+".parent", []))]


def footing(doc, project, stage, deck=(), fresh=()):
    """Decide what the feet stand on. step.on comes from --deck, or from leg length when only one answer is possible."""
    todo, notes = [], []
    walkers = [w for w in names(doc)["actor"] if any(f"{w}.step.{s}" in doc["tracks"] for s in "LR")]
    chosen = {}
    for item in deck or ():
        who, _, on = item.rpartition("=")
        need(on == "world" or on in supports(doc), f"--deck {item}: нет предмета {on} со своим каналом pos. Есть: {', '.join(supports(doc)) or 'ничего'}")
        need(not who or who in walkers, f"--deck {item}: у {who} нет каналов step")
        need(walkers, "--deck: в карте нет каналов step")
        chosen.update({w: on for w in ([who] if who else walkers)})
    for who in walkers:
        step = stage["actors"][who].setdefault("step", {})
        for side in "LR":
            step.setdefault(side, dict(on="world", tip=[0, 0, 0]))
        if who in chosen:
            for side in "LR":
                step[side]["on"] = chosen[who]
            continue
        if any(v.get("on", "world") != "world" for v in step.values()):
            continue
        gap = {on: leg_gap(doc, project, who, stage["actors"][who], on) for on in ["world", *supports(doc)]}
        able = [k for k in gap if k != "world" and (gap[k] is None or gap[k] <= .03)]
        if who in fresh and len(able) == 1 and gap[able[0]] is not None and gap["world"] is not None and gap["world"] > .05:
            for side in "LR":
                step[side]["on"] = able[0]
            notes.append(f"Стопы {who} поставлены на {able[0]}: от пола до них нога не дотянулась бы {gap['world']*1000:.0f} мм")
        elif able:
            todo.append(f"проверь actors.{who}.step: сейчас стопы стоят на world, а предмет {', '.join(able)} едет сам. "
                        f"Стоят на нём: take.py init --update --deck {able[0]}; на полу: --deck world")
    return todo, notes


def draft(doc, project, old, scenery):
    """Add entries for new channel names. Values already edited by hand stay intact."""
    found = names(doc)
    bank = cast.read(project/"cast.json") if (project/"cast.json").is_file() else {}
    take = cast.read(project/"take.json") if (project/"take.json").is_file() else {}
    stage = dict(version=1, set=take.get("set", ""), look={**take.get("look", {}), "skin": "cinema"}, actors={}, props={}, points={},
                 text={}, focus=dict(aperture=2.4, clear_m=.285), hook="")
    stage.update(old or {})
    if scenery is not None:
        need(not scenery or (project/(scenery+".gd")).is_file(), f"Нет площадки {scenery}.gd в проекте")
        stage["set"] = scenery
    for who in found["actor"]:
        role = next((a for a in take.get("actors", []) if a["id"] == who), {})
        row = role.get("cast") or (who if who in bank else next(iter(bank)) if len(bank) == 1 else "")
        known = stage["actors"].setdefault(who, dict(cast=row, scale=role.get("scale", 1), clip="Stand",
                                             reach={s: dict(tip=[0, 0, 0]) for s in "LR"}))
        known["cast"] = known.get("cast") or row        # Героя могли добавить после первого init.
        if f"{who}.hand.L" in doc["tracks"] or f"{who}.hand.R" in doc["tracks"]:
            stage["actors"][who].setdefault("hands", ["clip", "relaxed", "grip", "pinch", "point", "fist"])
    hands = [f"{who}.Hand.{s}" for who in stage["actors"] for s in "LR"]
    for key in found["prop"]:
        stage["props"].setdefault(key, dict(node=key, parents=["world", *hands], settle=.12))
    for key in found["text"]:
        stage["text"].setdefault(key, dict(text=key, font="", size=.03, color="#ffffff", at=[.5, .5]))
    return stage


def hand_shapes(project):
    """Finger poses of the project first: the player takes the seat of a held object from the same file. The skill adds the rest."""
    path = project/"hands.json"
    own, skill = shotmap.read(path) if path.is_file() else {}, rig_levels.hand_book()
    book = skill | own
    changed = [k for k in own if k != "note" and k in skill and own[k] != skill[k]]
    for name, item in book.items():
        need(name == "note" or isinstance(item, dict) and ("bones" in item or "steps" in item),
             f"{path}: у формы {name} нет bones. Собери её заново: rig_grasp.py")
    shapes = {k: rig_levels.hand_shape(k, ".R", book=book) | rig_levels.hand_shape(k, ".L", book=book)
              for k in book if k != "note"}
    return shapes, [f"Формы кисти {', '.join(changed)} взяты из hands.json проекта, в навыке они другие. "
                    "Нужны новые: перенеси эти записи из assets/template/hands.json, повтори init --update и сверь предмет в руке"] if changed else []


def add_seats(project, stage):
    """Названные в grip готовые формы, которых в старом проекте ещё не было. Свои записи проекта не меняются."""
    path = project/"hands.json"
    own, skill = shotmap.read(path) if path.is_file() else {}, rig_levels.hand_book()
    asked = {g for row in stage["props"].values() for g in row.get("grip", {}).values() if isinstance(g, str)}
    fresh = {k: skill[k] for k in sorted(asked) if k != "note" and k in skill and k not in own}
    if fresh:
        cast.write(path, {**own, **fresh})
    return [f"Формы кисти добавлены в hands.json проекта: {', '.join(fresh)}"] if fresh else []


def init(project, blocking, scenery=None, font=None, update=False, deck=None):
    doc = shotmap.read(blocking)
    names(doc)
    need(not project.is_relative_to(cast.HOME), "Проект должен лежать вне навыка")
    made = not project.exists()
    if made:
        gd.init_project(project, argparse.Namespace(set="empty", ref=None), {})
    need((project/"project.godot").is_file(), f"Это не проект Godot: {project}")
    place = []
    dest = project/FOLDER
    need(dest.is_dir() if update else not dest.exists(),
         f"Сначала init без --update: нет {dest}" if update else f"Уже есть {dest}. Для новой карты добавь --update")
    if scenery:
        scenery, place = sites.install(scenery, project)        # Площадка навыка ставится сама, своя уже лежит в проекте.
    # Прерванный init мог оставить папку без stage.json: тогда собираем её с начала.
    old = shotmap.read(dest/"stage.json") if update and (dest/"stage.json").is_file() else None
    stage = draft(doc, project, old, scenery)
    fresh = [k for k, v in stage["actors"].items() if not (old or {}).get("actors", {}).get(k, {}).get("step")]
    feet, notes = footing(doc, project, stage, deck, fresh)
    # Студия снимает героя без света (skin source), чтобы сверять атлас с листом. В ролике он вышел бы плоским.
    if stage["look"].get("skin") == "source":
        notes.append("look.skin = source: свет сцены на героя не действует, он плоский. Для ролика поставь cinema")
    site = sites.sites().get(stage["set"], (None, {}))[1]
    if site.get("fit_deck") and stage["set"] not in shotmap.read(project/"take.json"):
        place.append(f"Опора {stage['set']} будет стандартного размера: в take.json нет блока {stage['set']} {{min, max}}. "
                     "Впиши в него крайние значения deck.points")
    if font:
        need(font.suffix.lower() in (".ttf", ".otf", ".woff", ".woff2", ".fnt") and font.is_file(), f"Не шрифт: {font}")
    if rig_levels:
        notes += add_seats(project, stage)
    shapes, hands = hand_shapes(project) if rig_levels else (None, [])
    dest.mkdir(exist_ok=update)
    for name in FILES:
        shutil.copyfile(SOURCE/name, dest/name)
    if font:
        if not (dest/font.name).exists() or not (dest/font.name).samefile(font):
            shutil.copyfile(font, dest/font.name)
        for row in stage["text"].values():
            row["font"] = row.get("font") or font.name
    if shapes:
        (dest/"hands.json").write_text(json.dumps(shapes)+"\n", "utf-8")
    for name, value in (("blocking.json", doc), ("stage.json", stage)):
        (dest/name).write_text(json.dumps(value, ensure_ascii=False, indent=1 if value is stage else None,
                                          allow_nan=False)+"\n", "utf-8")
    gd.stamp(project, player=cast.VERSION)
    todo = [f"укажи actors.{k}.cast" for k, v in stage["actors"].items() if not v.get("cast")]
    todo += [f"укажи points.{k}: {{on, at}}" for k in point_names(doc, stage)]
    todo += [f"впиши текст text.{k}.text" for k, v in stage["text"].items() if v.get("text") == k]
    todo += feet
    return dict(project=str(project), created=made, stage=str(dest/"stage.json"), frames=len(doc["pts"]),
                unused=names(doc)["unused"], todo=todo, notes=notes, warnings=[*place, *gd.outdated(project), *hands, *unseen(project, stage)])


def same_grips(project, stage, shapes, seats):
    """Место предмета плеер берёт из файла проекта, углы пальцев из reference: после смены хвата они расходятся."""
    asked = {g for row in stage["props"].values() for g in row.get("grip", {}).values() if isinstance(g, str) and g in seats}
    now = hand_shapes(project)[0] if asked else {}
    stale = [g for g in sorted(asked) if set(now[g]) != set(shapes.get(g, {}))
             or any(abs(a-b) > .5 for bone, turn in now[g].items() for a, b in zip(turn, shapes[g][bone]))]
    need(not stale, f"Хват {', '.join(stale)} в hands.json проекта изменился, а пальцы дубля прежние. Повтори take.py init --update")


def load(project):
    folder = project/FOLDER
    need((folder/"stage.json").is_file(), f"Нет {folder}. Сначала take.py init")
    doc, stage = shotmap.read(folder/"blocking.json"), shotmap.read(folder/"stage.json")
    bank = cast.read(project/"cast.json") if stage.get("actors") else {}
    for row in stage.get("actors", {}).values():
        need(row.get("cast") in bank, f"Нет актёра {row.get('cast')!r} в cast.json")
    shapes = shotmap.read(folder/"hands.json") if (folder/"hands.json").is_file() else {}
    seats = [k for k in shotmap.read(project/"hands.json") if k != "note"] if (project/"hands.json").is_file() else []
    found = inspect(doc, stage, bank, shapes, seats)
    if rig_levels:
        same_grips(project, stage, shapes, seats)
    need(not stage.get("set") or (project/(stage["set"]+".gd")).is_file(), f"Нет площадки {stage['set']}.gd")
    need(not stage["props"] or stage.get("set"), "Для предметов укажи set в stage.json")
    for key, row in stage["text"].items():
        need(not row.get("font") or (folder/row["font"]).is_file(), f"text.{key}: нет шрифта {folder/row['font']}")
    actors = list(stage["actors"].values())
    if actors:
        cast.verify(project, gd.references_for(bank, actors), actors)
    return doc, stage, found


def launch(project, tmp, job, frames=0, size=0):
    """Run one job. A render fails only when frames stop arriving, so length is not limited."""
    binary = gd.find_binary()
    (tmp/".gdignore").touch()
    path = tmp/"job.json"
    path.write_text(json.dumps(job), "utf-8")
    cmd = [binary, "--path", project, "--log-file", tmp/"godot.log", "--audio-driver", "Dummy", f"res://{FOLDER}/take_player.tscn"]
    if job["mode"] == "check":
        cmd += ["--headless"]
    else:
        need(os.name == "nt" or sys.platform == "darwin" or os.getenv("DISPLAY"),
             "Съёмке нужен экран: xvfb-run -a python3 -B scripts/take.py render ...")
        cmd += ["--rendering-method", "gl_compatibility", "--disable-vsync", "--resolution", "64x64",
                "--position", "-8192,-8192", "--rendering-driver",
                os.getenv("GDPSX_DRIVER", "opengl3_angle" if gd.WIN else "opengl3")]
    cmd += ["--", "--take-job", path.as_posix()]
    # Съёмке нужен кэш шейдеров от прошлых запусков, расчёт поз их не компилирует.
    shoot = lambda env: watch(project, tmp, job, cmd, env, frames, size)
    return shoot(gd.profile_env(tmp)) if job["mode"] == "check" else gd.rendering(tmp, binary, shoot)


def watch(project, tmp, job, cmd, env, frames, size):
    """Дождаться движка и разобрать журнал. Повтор начинает с чистого места."""
    for old in (job.get("rgb"), job.get("report")):
        if old:
            Path(old).unlink(missing_ok=True)
    with (tmp/"console.log").open("wb") as stream, \
            gd.quiet.start(cmd, project, env, stream, subprocess.STDOUT, gd._spawn) as proc:
        done, moved, shown = 0, time.monotonic(), time.monotonic()
        try:
            while proc.poll() is None:
                time.sleep(.1)
                clock = time.monotonic()
                # A script error leaves the scene running without a job. Do not wait for the limit.
                if re.search(rb"(?m)^SCRIPT ERROR:", (tmp/"console.log").read_bytes()):
                    time.sleep(.5)
                    gd.stop(proc)
                    break
                raw = Path(job["rgb"]) if frames else None
                ready = raw.stat().st_size//size if raw and raw.exists() else 0
                if ready > done:
                    done, moved = ready, clock
                if frames and done and clock-shown > 15:
                    shown = clock
                    print(f"{done}/{frames}", file=sys.stderr, flush=True)
                if clock-moved >= STALL + (0 if frames else .2*job["count"]):
                    raise (gd.Refusal if done else ValueError)(f"Godot не отвечает, готово кадров: {done}")
        except BaseException:
            gd.stop(proc)
            raise
    log = (tmp/"console.log").read_text("utf-8", errors="replace")
    log = re.sub(r"\x1b\[[0-9;]*m", "", log).replace("ERROR: Failed to read the root certificate store.", "")
    if own := re.search(r"TAKE_ERROR (.*)", log):
        raise gd.Refusal(own[1])
    if proc.returncode or "TAKE_OK" not in log or re.search(r"(?m)^(SCRIPT ERROR|SHADER ERROR|ERROR):", log):
        raise (gd.Refusal if done or "SCRIPT ERROR" in log else ValueError)(f"Ошибка Godot, код {proc.returncode}: {log[-2600:]}")
    return shotmap.read(Path(job["report"]))


def over(faces, x, z, high):
    """Upper and lower height of the support under a point. The upper one ignores anything far above the foot, like a roof."""
    hits = []
    for ax, ay, az, bx, by, bz, cx, cy, cz in faces:
        whole = (bx-ax)*(cz-az)-(cx-ax)*(bz-az)
        if abs(whole) < 1e-12:
            continue
        v, w = ((x-ax)*(cz-az)-(cx-ax)*(z-az))/whole, ((bx-ax)*(z-az)-(x-ax)*(bz-az))/whole
        if v >= -1e-6 and w >= -1e-6 and v+w <= 1+1e-6:
            hits.append(ay+v*(by-ay)+w*(cy-ay))
    hits = [h for h in hits if h <= high+.15]
    return (max(hits), min(hits)) if hits else None


def soles(doc, rows):
    """Do the shoes touch the support? step.* cannot tell: its target is the height written in the marks.
    The limit is a third of the support thickness, 10 to 20 mm: less is hidden by the curve of a board and the softness of a sole."""
    report, problems, notes = {}, [], []
    for key, row in rows.items():
        on, side, worst, seen, bare = row["on"], key[-1], None, {}, []
        if not row["mesh"] or not all(row["points"]):
            notes.append(f"{key}: высота стопы над {on} не проверена, у {'опоры' if not row['mesh'] else 'стопы'} нет сетки. Посмотри кадры крупно")
            continue
        for frame, spots in zip(row["frames"], row["points"]):
            same = tuple(round(v, 3) for spot in spots for v in spot)
            if same not in seen:
                found = [(y, over(row["faces"], x, z, y)) for x, y, z in spots]
                found = [(y-top, top-low) for y, hit in found if hit for top, low in [hit]]
                seen[same] = min(found) if found else None
            if seen[same] is None:
                bare.append(frame)
            elif worst is None or abs(seen[same][0]) > abs(worst[0][0]):
                worst = seen[same], frame
        if bare:
            problems.append(f"{key}: стопа за краем {on}, кадр {bare[0]}: под ней нет опоры. Проверь x и z в deck.feet и размер опоры")
        if worst is None:
            continue
        (gap, thick), frame = worst
        limit = min(.02, max(.01, thick/3))
        report[key] = dict(on=on, mm=round(gap*1000, 1), frame=frame, limit_mm=round(limit*1000, 1))
        if abs(gap) > limit:
            now = doc["tracks"][key][frame][1]
            problems.append(f"{key}: стопа {'висит над' if gap > 0 else 'утоплена в'} {on} на {abs(gap)*1000:.0f} мм, кадр {frame}. "
                            f"Высота лодыжки {now:.3f} м, нужно около {now-gap:.3f}: исправь deck.feet.{side} в разметке и найди позу заново")
    return report, problems, notes


def check(project, px=5., reach_mm=5., settle_mm=20., out=None, skip=()):
    doc, stage, found = load(project)
    if out:
        gd.empty_dir(out)
    with tempfile.TemporaryDirectory(dir=project, prefix=".take-") as folder:
        tmp = Path(folder)
        data = launch(project, tmp, dict(mode="check", report=(tmp/"report.json").as_posix(), count=len(doc["pts"])))
    # Only anchors with a point on the model can be measured. The rest are reported by name.
    loose = [n for n in found["anchors"] if n not in data["points"]]
    target = dict(doc, tracks={k: v for k, v in doc["tracks"].items() if k not in loose})
    anchors = shotmap.compare(target, data["projected"], px)
    reach = {k: dict(mm=round(v[0]*1000, 3), frame=int(v[1])) for k, v in data["misses"].items()}
    need(set(skip) <= set(found["anchors"]), f"--skip: нет опоры {', '.join(sorted(set(skip)-set(found['anchors'])))} в карте")
    problems = [f"{k}: опора не измерена, нет points.{k}: {{on, at}} в stage.json. Не нужна: check --skip {k}"
                for k in loose if k not in skip]
    problems += [f"{k}: {'нога' if '.step.' in k else 'рука'} не достаёт {v['mm']} мм, кадр {v['frame']}" for k, v in reach.items() if v["mm"] > reach_mm]
    touch, trouble, unseen_soles = soles(doc, data.get("soles", {}))
    if "soles" not in data and any(v.get("on", "world") != "world" for a in stage["actors"].values() for v in a.get("step", {}).values()):
        unseen_soles.append("Высота стоп над опорой не проверена: плеер в проекте старый, обнови его take.py init --update")
    problems += trouble
    lost = sorted({k.split(".")[0] for k, v in reach.items() if ".step." in k and v["mm"] > reach_mm
                   and stage["actors"][k.split(".")[0]].get("step", {}).get(k[-1], {}).get("on", "world") == "world"})
    if lost and supports(doc):
        problems.append(f"Стопы {', '.join(lost)} стоят на world, а {', '.join(supports(doc))} едет сам. "
                        f"Стоят на нём: take.py init PROJECT blocking.json --update --deck {supports(doc)[0]}")
    for key, runs in data["runs"].items():
        for run in runs:
            if run["settle_m"]*1000 > settle_mm:
                problems.append(f"{key}: отпущен в {run['settle_m']*1000:.0f} мм от места, заданного на кадре {int(run['from'])}")
    if anchors["outside"]:
        problems.append(f"Опоры вне {px:g} px: {len(anchors['outside'])}")
    if anchors["missing"]:
        problems.append(f"Опоры без проекции: {len(anchors['missing'])}")
    if data["order_drift"] > 1e-5:
        problems.append(f"Кадр зависит от порядка: {data['order_drift']}")
    notes, warnings = [*resets(doc, stage), *unseen_soles], [*strangers(stage), *unseen(project, stage)]
    if not found["anchors"]:
        notes.append("В карте нет опор _xy: попадание в референс не измерялось, сверяй кадры")
    report = dict(ok=not problems, problems=problems, frames=len(doc["pts"]), anchors_checked=anchors["checked"],
                  worst=anchors["worst"], reach=reach, soles=touch, runs=data["runs"], order_drift=data["order_drift"],
                  unmeasured=loose, unused=found["unused"], notes=notes, warnings=warnings, visual_review="pending")
    if out:
        out.mkdir()
        for name, value in (("check.json", report), ("anchors.json", anchors),
                            ("projected.json", data["projected"]), ("trace.json", data["trace"])):
            shotmap.write(out/name, value)
        report["out"] = str(out)
    return report


def frame_list(items, count):
    """12 40-52 means frame 12 and every frame from 40 to 52."""
    if not items:
        return list(range(count))
    out = []
    for item in items:
        row = re.fullmatch(r"(\d+)(?:-(\d+))?", item)
        need(row, f"Кадры: число или диапазон 40-52, получено {item}")
        a, b = int(row[1]), int(row[2] or row[1])
        need(a <= b < count, f"Кадры {item} вне ролика 0..{count-1}")
        out += range(a, b+1)
    need(out == sorted(set(out)), "Кадры перечисляют по возрастанию без повторов")
    return out


def export_png(raw, folder, chosen, w, h):
    """Кадры RGB8 в PNG теми же байтами, что по одному: сжатие идёт в нескольких потоках."""
    from PIL import Image
    workers = min(8, os.cpu_count() or 1)
    def save(row):
        Image.frombytes("RGB", (w, h), row[1]).save(folder/f"{row[0]:05d}.png")
    with raw.open("rb") as stream, ThreadPoolExecutor(workers) as pool:
        for start in range(0, len(chosen), workers):        # В памяти не больше одного кадра на поток.
            list(pool.map(save, [(i, stream.read(w*h*3)) for i in chosen[start:start+workers]]))


def render(project, dest, frames=None, width=None, png=None):
    doc, stage, _ = load(project)
    chosen = frame_list(frames, len(doc["pts"]))
    w, h = doc["size"]
    if width:
        need(width >= 16 and width % 2 == 0, "Ширина: чётное число от 16")
        w, h = width, 2*round(h*width/w/2)
    note = dest.with_name(dest.name+".json")
    for path in (dest, note, *([png] if png else [])):
        gd.empty_dir(path)
    size = w*h*3
    need(shutil.disk_usage(dest.parent).free > size*len(chosen)+32*1024**2, "Мало места для кадров RGB")
    start = time.monotonic()
    with tempfile.TemporaryDirectory(dir=project, prefix=".take-") as folder, \
            tempfile.TemporaryDirectory(dir=dest.parent, prefix=".take-") as near:
        tmp, raw = Path(folder), Path(near)/"frames.rgb"
        job = dict(mode="render", rgb=raw.resolve().as_posix(), report=(tmp/"report.json").as_posix(), frames=chosen, size=[w, h])
        data = launch(project, tmp, job, len(chosen), size)
        need(raw.stat().st_size == size*len(chosen), "Неполный файл RGB")
        if png:
            png.mkdir()
            export_png(raw, png, chosen, w, h)
        raw.rename(dest)
    full = len(chosen) == len(doc["pts"]) and [w, h] == doc["size"]
    report = dict(frames=chosen, size=[w, h], pts=[doc["pts"][i] for i in chosen], source_sha256=doc["source_sha256"],
                  ready_for_encode=full, draws=data["draws"], engine=data["engine"], gpu=data["gpu"])
    shotmap.write(note, report)
    return dict(out=str(dest), frames=len(chosen), size=[w, h], ready_for_encode=full, draws=data["draws"],
                warnings=unseen(project, stage), seconds=round(time.monotonic()-start, 1), **({"png": str(png)} if png else {}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("init", help="положить плеер и карту в проект, составить stage.json")
    a.add_argument("project", type=Path)
    a.add_argument("blocking", type=Path)
    a.add_argument("--set", dest="scenery", help="площадка навыка (scenery.py list) или NAME.gd из проекта, пустая строка: без площадки")
    a.add_argument("--font", type=Path, help="шрифт надписей, копируется в проект")
    a.add_argument("--update", action="store_true", help="заменить карту и плеер, сохранить правки stage.json")
    a.add_argument("--deck", nargs="+", metavar="ИМЯ", help="на чём стоят стопы: предмет карты или world; для разных ролей РОЛЬ=ИМЯ")
    a = sub.add_parser("check", help="все кадры без рендера: опоры, руки, хват")
    a.add_argument("project", type=Path)
    a.add_argument("--px", type=float, default=5.)
    a.add_argument("--reach-mm", type=float, default=5.)
    a.add_argument("--settle-mm", type=float, default=20.)
    a.add_argument("--skip", nargs="+", default=[], metavar="ОПОРА", help="каналы _xy, которые мерить не нужно")
    a.add_argument("--out", type=Path, help="новая папка для отчётов")
    a = sub.add_parser("render", help="точные кадры RGB8 для reel_export.py encode")
    a.add_argument("project", type=Path)
    a.add_argument("out", type=Path)
    a.add_argument("--frames", nargs="+", help="например 0 12 40-52")
    a.add_argument("--width", type=int)
    a.add_argument("--png", type=Path, help="новая папка с теми же кадрами в PNG")
    args = parser.parse_args()
    project = args.project.resolve()
    if args.cmd == "init":
        return init(project, args.blocking.resolve(), args.scenery, args.font, args.update, args.deck), 0
    if args.cmd == "check":
        report = check(project, args.px, args.reach_mm, args.settle_mm, args.out and args.out.resolve(), args.skip)
        return report, 0 if report["ok"] else 2
    return render(project, args.out.resolve(), args.frames, args.width, args.png and args.png.resolve()), 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        result, code = main()
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        sys.exit(code)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OSError, OverflowError, subprocess.SubprocessError) as exc:
        sys.exit(f"take: {exc}")
