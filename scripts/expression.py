"""Compile artist-directed facial beats and a local Godot layer, without changing the source."""
from __future__ import annotations

import argparse
from bisect import bisect_left
from fractions import Fraction
import json
import math
from pathlib import Path
import shutil
import sys
from zipfile import ZipFile

from PIL import Image

from cast import HOME, read, sha, valid_id
from timeline import frame_count

ASSETS = HOME / "assets" / "expression"
# Brow height, slope, one-sided lift, narrowing, cheek lift, nose, corners, lip pressure.
POSES = {
    "rest":    (0,     0,     0,     .04, 0,    0,    0,    0),
    "listen":  (.13,   .06,   .15,   .09, .06,  .02,  .02,  .15),
    "notice":  (.61,   .13,   .19,  -.14, .04,  .12,  .03,  .03),
    "doubt":   (-.12,  .37,   .56,   .30, .21,  .31, -.12,  .69),
    "warm":    (.17,  -.06,   .14,   .24, .69,  .07,  .58,  .04),
    "concern": (.10,  -.52,  -.18,   .10, .09,  .12, -.28,  .37),
    "resolve": (-.31,  .30,   .08,   .21, .16,  .22, -.08,  .49),
}
FIELDS = ("gx", "gy", "brow", "tilt", "bias", "squint", "cheek", "nose", "smile", "press")
# Normalized onset and landing times within a beat. Gaze, reaction, then release.
WINDOWS = [(0, .30)] * 2 + [(.15, .70)] * 3 + [(.10, .77), (.35, .95), (.29, .78),
                                                    (.47, 1.), (.39, .90)]


def need(ok, message):
    if not ok:
        raise ValueError(message)


def number(x, lo, hi):
    return type(x) in (int, float) and math.isfinite(x) and lo <= x <= hi


def ease(v):
    t = min(1., max(0., v))
    return t*t*(3.-2.*t)


def timeline(project, take, ledger):
    if ledger:
        meta = read(ledger / "timing.json")
        need(meta["cut_source"] == "manual", "Confirm cuts before compiling expressions")
        times = [float(Fraction(t)) for t in meta["pts"]]
        cuts = meta["cuts"]
        need(len(times) == meta["count"] and meta["size"] == [take["width"], take["height"]],
             "Ledger count or size mismatch")
        need(abs(float(Fraction(meta["duration"])) - take["duration"]) < 1e-6, "Duration mismatch")
    elif (project / "exposure.json").is_file():
        times = read(project / "exposure.json")["pts"]
        cuts = [s["first"] for s in take["shots"]][1:]
    else:
        fps = take["fps"]
        times = [i/fps for i in range(frame_count(take["duration"],fps))]
        cuts = [bisect_left(times, s["at"]) for s in take["shots"][1:]]
    need(times and times[0] == 0 and all(number(t, 0, take["duration"]) for t in times)
         and times[-1] < take["duration"] and all(a < b for a,b in zip(times,times[1:])),
         "Expected increasing relative PTS starting at zero")
    need(all(type(i) is int and 0 < i < len(times) for i in cuts) and cuts == sorted(set(cuts)),
         "Expected distinct ordered cuts within the clip")
    shots = take["shots"]
    if shots and "first" in shots[0]:
        need([s["first"] for s in shots] == [0, *cuts], "Shot starts do not match")
    if ledger and (project / "exposure.json").is_file():
        check = read(project / "exposure.json")["pts"]
        need(len(check) == len(times) and all(abs(a-b)<1e-7 for a,b in zip(times,check)),
             "Player and ledger use different timestamps")
    return times, [0, *cuts, len(times)]


def between(start, end, dt, length):
    if length <= 0:
        return list(end)
    return [a + (b-a) * ease((dt/length-lo)/(hi-lo))
            for a, b, (lo,hi) in zip(start, end, WINDOWS)]


def target(beat, side, strength, prev):
    need(set(beat) <= {"frame", "pose", "gaze", "ms", "set"}, "Unknown beat field")
    pose = beat["pose"]
    need(pose in POSES, "Unknown pose: " + str(pose))
    gaze = beat.get("gaze", prev[:2])
    need(isinstance(gaze, list) and len(gaze) == 2 and all(number(x,-1,1) for x in gaze),
         "Gaze must be [x, y] in -1..1")
    dst = list(gaze) + [max(-1.,min(1.,strength * x)) for x in POSES[pose]]
    dst[4] *= side
    for key, v in beat.get("set", {}).items():
        need(key in FIELDS and number(v, 0 if key in ("cheek","nose","press") else -1, 1),
             f"Invalid override {key}")
        dst[FIELDS.index(key)] = v
    return dst


def bake(cue, times, bounds, acting=None):
    """Bake each shot independently. Empty or occluded actor rows stay empty."""
    need(set(cue) <= {"profile","strength","side","beats","blinks","acting","curves","at","protect"},
         "Unknown role field")
    side, strength = cue.get("side", 1), cue.get("strength", 1)
    need(type(side) is int and side in (-1,1) and number(strength,0,1.5), "Check side or strength")
    beats = cue.get("beats", [])
    blinks = cue.get("blinks", [])
    for marks in ([b["frame"] for b in beats], blinks):
        need(all(type(i) is int and 0 <= i < len(times) for i in marks)
             and marks == sorted(set(marks)), "Use distinct, ordered frame indices")
    by_frame = {b["frame"]:b for b in beats}
    columns, data = acting if acting else ([], None)
    if data is not None:
        need(len(data) == len(times) and len(set(columns)) == len(columns),
             "Acting row count or column names do not match")
    result = []
    for lo, hi in zip(bounds, bounds[1:]):
        initial = goal = [0.,0.] + list(POSES["rest"])
        start, duration = times[lo], 0
        blink_times = [times[i] for i in blinks if lo <= i < hi]
        for i in range(lo, hi):
            t = times[i]
            if i in by_frame:
                beat = by_frame[i]
                initial = between(initial, goal, t-start, duration)
                goal = target(beat, side, strength, initial)
                ms = beat.get("ms", 0 if i == lo else 310)
                need(number(ms,0,60000), "Invalid transition in milliseconds")
                start, duration = t, ms/1000
            values = between(initial, goal, t-start, duration)
            now = dict(zip(FIELDS, values))
            # The register is additive only where the actor has no authored channel.
            blink = 0.
            if data is not None:
                if data[i] == []:
                    result.append([])
                    continue
                need(len(data[i]) == len(columns), f"Incomplete pose at frame {i}")
                row = dict(zip(columns, data[i]))
                for key, name in (("gx","gaze_x"),("gy","gaze_y"),("brow","brow_up"),
                                  ("tilt","brow_slant"),("smile","smile")):
                    if name in row:
                        need(number(row[name],-1,1), f"Invalid {name} at frame {i}")
                        now[key] = row[name]
                blink = row.get("blink",0.)
                need(number(blink,0,1), f"Invalid blink at frame {i}")
            # Close faster than opening. Both eyes fully cover the pupil at the mark.
            k = bisect_left(blink_times,t)
            lids = []
            for sign in (-1,1):
                lid = blink
                for at in blink_times[max(0,k-1):k+1]:
                    span = .068 if t < at else .124
                    lid = max(lid, 1.-ease(abs(t-at)/(span*(1+sign*side*.055))))
                lids.append(lid)
            result.append([round(x,6) for x in [*now.values(), *lids]])
    return result


def shader(text):
    """Patch a generated variant only. Preserve jaw, body, shading and local texture work."""
    need("uniform vec4 ex_eyes;" not in text, "Expression layer already present on this shader")
    def inject(line, addition):
        nonlocal text
        need(text.count(line)==1, f"Unsupported skin shader near {line!r}")
        text = text.replace(line, addition)
    vertex = "void vertex() {"
    slot = "ivec2 rest_index = index + ivec2(0, size.y / 2);"
    base = "vec3 base = sample_linear(UV) * vertex_color;"
    inject(vertex, (ASSETS/"muscles.gdshaderinc").read_text("utf8") + "\n" + vertex)
    inject(slot, slot + "\n        VERTEX += expression_offset(UV);")
    inject("void fragment() {", (ASSETS/"eyes.gdshaderinc").read_text("utf8") + "\nvoid fragment() {")
    if "base = eyes(base,relay_bite,UV);" in text:
        inject("base = eyes(base,relay_bite,UV);", "// Superseded for this material only.")
    inject(base,base + "\n    base = expression_eyes(base, UV);")
    return text


def profile(row):
    need(set(row)=={"atlas","eyes","shape","iris"}, "Expected atlas, eyes, shape and iris")
    for name, length in (("atlas",2),("eyes",4),("shape",4),("iris",3)):
        need(len(row[name]) == length and all(number(v,-32768,32768) for v in row[name]),
             f"Invalid profile field {name}")
    w,h = row["atlas"]
    cx,cy,d,r = row["eyes"]
    height,slant,brow,iris = row["shape"]
    need(type(w) is int and type(h) is int and d>r>0 and cx>d+r and cx+d+r<w
         and 0 < height < brow < cy and cy + height*2 < h and abs(slant) < height
         and .1 <= iris <= 1 and all(0 <= v <= 1 for v in row["iris"]), "Invalid facial landmarks")
    return row


def linear(channel):
    """sRGB 0..255 в линейный свет, в котором записан цвет радужки профиля."""
    v = channel/255
    return v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4


def fitted(name, layout, project, alias, entry):
    """Готовый профиль героя studio.py под атлас и макияж его сборки.

    Лист лица приклеен к низу атласа, а одежда над ним у нарядов разной высоты: глаза
    сдвигаются на эту разницу. Цвет радужки берётся из макияжа героя: слой перерисовывает
    глаза и иначе делает зелёные карими. Профиль, записанный в score.json числами, не трогается.
    """
    seed = project/"source"/alias/"base.gdseed"
    if name not in ("woman", "man") or entry.get("ref") != "native" or not seed.is_file():
        return layout
    recipe = seed.with_name("design.json")
    look = read(recipe).get("look") if recipe.is_file() else None
    if look and look != "natural":          # natural и есть цвет готового профиля
        from studio_makeup import LOOKS
        if look in LOOKS:
            layout = dict(layout, iris=[round(linear(v), 3) for v in LOOKS[look]["iris"][0]])
    with ZipFile(seed) as archive, archive.open("atlas") as stream:
        width, height = Image.open(stream).size
    if width != layout["atlas"][0] or height == layout["atlas"][1]:
        return layout
    x, y, d, r = layout["eyes"]
    return profile(dict(layout, atlas=[width, height], eyes=[x, y+height-layout["atlas"][1], d, r]))


def basis(take):
    """Поля дубля, от которых зависят строки слоя."""
    return dict(fps=take["fps"], duration=take["duration"],
                shots=[s.get("first", s.get("at")) for s in take["shots"]])


def stale(project):
    """Чем текущий дубль отличается от того, под который собран слой лица. Пусто, если слой подходит."""
    path = project/"expression"/"performance.json"
    if not path.is_file():
        return []
    book = read(path)
    source = book.get("source")
    if not source:
        return ["слой лица собран старой версией, его дубль неизвестен: пересобери expression.py"]
    take, bank = read(project/"take.json"), read(project/"cast.json")
    now, then = basis(take), source["take"]
    names = dict(fps="fps", duration="длительность", shots="границы планов")
    found = [f"{names[k]} {then[k]} → {now[k]}" for k in names if now[k] != then[k]]
    roster = {a["id"]: a["cast"] for a in take["actors"]}
    for role, old in source["models"].items():
        if roster.get(role) != book["roles"][role]["cast"]:
            found.append(f"роль {role} снята или отдана другому актёру")
        elif bank.get(roster[role], {}).get("sha256") != old:
            found.append(f"модель роли {role} заменена")
    for name, digest in source["files"].items():
        file = project/name
        if not found and (not file.is_file() or sha(file) != digest):
            found.append("дубль правили после сборки, сверь позы и свет" if name == "take.json" else f"{name} изменён")
    return ["слой лица устарел (" + "; ".join(found) + "): пересобери expression.py"] if found else []


def compile_score(project, score, ledger=None, folder=None):
    take, cast = read(project/"take.json"), read(project/"cast.json")
    need(score.get("version")==1 and set(score)=={"version","roles"} and score["roles"],
         "Expected version 1 and nonempty roles")
    times, bounds = timeline(project, take, ledger)
    roster = {a["id"]:a["cast"] for a in take["actors"]}
    profiles = read(ASSETS/"profiles.json")
    roles = {}
    files = ["take.json"]
    for key, cue in score["roles"].items():
        need(valid_id(key) in roster and roster[key] in cast, f"Unknown role {key}")
        need("curves" in cue or not {"at","protect"} & set(cue), "at и protect действуют только вместе с curves")
        spec = cue["profile"]
        layout = profile(profiles[spec] if isinstance(spec,str) else spec)
        if isinstance(spec,str):
            layout = fitted(spec, layout, project, roster[key], cast[roster[key]])
        acting = None
        if cue.get("acting"):
            path = (project / take["animation_file"]).resolve(strict=True)
            need(path.is_relative_to(project.resolve()), "Expected a project animation")
            data = read(path)
            files.append(path.relative_to(project.resolve()).as_posix())
            acting = (data["columns"], data[cue["acting"]])
        frames = bake(cue, times, bounds, acting)
        role = {"profile":layout, "cast":roster[key], "frames":frames}
        if "curves" in cue:
            from expression_audio import overlay
            need(folder is not None, "Set the score directory for audio imports")
            file = (folder/cue["curves"]).resolve(strict=True)
            need(file.is_relative_to(folder.resolve()) and file.suffix==".json","Expected local curves.json")
            actor = next(a for a in take["actors"] if a["id"]==key)
            authored = {"opening"} if actor.get("mouth") else set()
            if acting:
                authored.update(dst for dst,src in [("opening","mouth"),("smile","smile"),
                    ("brow","brow_up"),("tilt","brow_slant"),("lid_a","blink"),("lid_b","blink")]
                    if src in acting[0])
            role["curve_frames"] = overlay(read(file), frames, [*FIELDS,"lid_a","lid_b"], times, bounds,
                                           cue.get("at",0.),cue.get("protect",[]),authored)
            role["preserved"] = sorted(authored)
        for frame in frames:
            if len(frame)==12:
                frame.extend([None,None,None])
        roles[key] = role
    return dict(version=1, columns=[*FIELDS,"lid_a","lid_b","opening","shape","seal"],
                pts=times, cuts=bounds[1:-1], roles=roles,
                source=dict(take=basis(take), files={name: sha(project/name) for name in files},
                            models={key: cast[role["cast"]].get("sha256") for key, role in roles.items()}))


def build(project, score, out, ledger=None, copy=False):
    project, out = project.resolve(strict=True), out.resolve()
    need(not out.exists() and not out.is_relative_to(HOME), "Choose a new destination outside the skill")
    need((project/"project.godot").is_file(), "Missing project.godot")
    original = read(score)
    bundle = compile_score(project, original, ledger, score.resolve().parent)
    native = shader((project/"skin.gdshader").read_text("utf-8-sig"))
    if copy:
        need(not out.is_relative_to(project) and not (project/"expression").exists(),
             "Choose a sibling destination and a clean source player")
        player = (project/"film.gd").read_text("utf-8-sig")
        marker = "        for pair in rec.feet:"
        need(player.count(marker) == 1 and player.count("func sample(t:float):") == 1
             and "animation_file" not in read(project/"take.json")
             and ledger is None and not (project/"exposure.json").exists(),
             "Use manual integration for this player or a VFR timeline")
        player = player.replace("func sample(t:float):",
            'var expression_layer = preload("res://expression/driver.gd").new()\n\nfunc sample(t:float):')
        player = player.replace(marker, "        if backdrop != null:\n"
            "            var fx = expression_layer.at_time(e.id, a.model, a.skeleton, t)\n"
            "            if not fx.is_empty() and not e.has(\"mouth\"):\n"
            "                SkinBridge.speak(a.model, a.skeleton, fx.get(\"opening\", 0.), rec.ref, fx.get(\"shape\", 0.), fx.get(\"seal\", 0.))\n" + marker)
        for path in project.rglob("*"):
            need(not path.is_symlink() and path.resolve().is_relative_to(project),
                 "Do not copy linked resources")
        shutil.copytree(project, out, ignore=shutil.ignore_patterns(".godot",".git","__pycache__","*.rgb"))
        (out/"film.gd").write_text(player, encoding="utf8")
        out = out/"expression"
    out.mkdir(exist_ok=False,parents=True)
    shutil.copyfile(ASSETS/"driver.gd",out/"driver.gd")
    (out/"face.gdshader").write_text(native,encoding="utf8")
    (out/"performance.json").write_text(json.dumps(bundle,allow_nan=False,separators=(",",":")),encoding="utf8")
    for name,role in original["roles"].items():
        if "curves" in role:
            dest = name+"-curves.json"
            shutil.copyfile(score.resolve().parent/role["curves"],out/dest)
            role["curves"] = dest
    (out/"score.json").write_text(json.dumps(original,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
    return {"directory": str(out), "roles": list(bundle["roles"]), "frames": len(bundle["pts"]),
            "cuts": bundle["cuts"], "visual_review": "pending"}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("score", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--ledger",type=Path,help="Confirmed reel.py timing directory")
    cli.add_argument("--copy", action="store_true",help="Wire a new standard fixed-rate project copy")
    print(json.dumps(build(**vars(cli.parse_args())),ensure_ascii=False,indent=2))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        main()
    except (ValueError, KeyError, TypeError, AttributeError, OSError, ZeroDivisionError, OverflowError) as exc:
        sys.exit(f"expression: {exc}")
