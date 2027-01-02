#!/usr/bin/env python3
"""Сцена движения одной командой: герой, разметка и площадка -> поза, карта, проверка, кадры, MP4 и пары.

  python -B scripts/action.py NEW --hero PROJECT --actor lina --marks marks.json --ledger LEDGER --set surf \\
      --clip SOURCE.mp4 [--extra board.png] [--frames 0 12 30]

NEW это новая папка: staging.json, fit.json, blocking.json, scene/, check/, png/, take.mp4, pairs.mp4.
Проект героя не меняется. С --frames снимаются только пробы, без MP4. Порядок работы: subskills/action/SKILL.md.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import reel
import scenery

ROOT = Path(__file__).resolve().parents[1]
#        поле отчёта, порог, что делать при превышении
LIMITS = [("body_px", 12, "тело дальше 12 px: смотри by_point и worst, проверь разметку и стороны L/R"),
          ("face_miss_deg", 10, "лицо спорит с подсказкой: сверь head_yaw и yaw, возможно шея в пределе"),
          ("foot_gap_mm", 15, "лодыжка не достаёт до опоры: проверь высоту deck.feet и длину ног")]


def call(script, *args, accept=(0,)):
    """Запустить команду навыка без окна, вернуть её JSON или последнюю строку."""
    flags = dict(creationflags=subprocess.CREATE_NO_WINDOW) if os.name == "nt" else {}
    done = subprocess.run([sys.executable, "-B", str(ROOT/"scripts"/script), *map(str, args)], cwd=ROOT, capture_output=True,
                          text=True, encoding="utf8", errors="replace", env=dict(os.environ, PYTHONUTF8="1"), **flags)
    if done.returncode not in accept:
        raise ValueError(f"{script}: {(done.stderr or done.stdout).strip()[-1500:]}")
    text = done.stdout.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text.splitlines()[-1] if text else ""


def encodes(ledger, out, clip):
    """take.mp4 и, если есть исходник, pairs.mp4 разом: это два независимых процесса."""
    jobs = [(out/"take.mp4",)] + ([(out/"pairs.mp4", "--pair", clip)] if clip else [])
    with ThreadPoolExecutor(len(jobs)) as pool:
        list(pool.map(lambda job: call("reel_export.py", "encode", ledger, out/"take.rgb", *job), jobs))


def advice(fit, deck):
    """Что поправить до полного рендера. Пустой список: числа в норме, кадры всё равно открыть."""
    top = lambda v: max(v) if isinstance(v, list) else v
    out = [text for key, limit, text in LIMITS if fit.get(key) is not None and top(fit[key]) > limit]
    props = (deck or {}).get("points", {})
    far = [f"{name} на кадре {frame} ({px:.0f} px)" for frame, name, px in fit.get("worst", []) if px > (150 if name in props else 60)]
    if far:
        out.append(f"точки далеко от разметки, проверь их первыми: {', '.join(far[:4])}")
    off = {k: v for k, v in fit.get("limb_ratio", {}).items() if v is not None and not .87 <= v <= 1.15}
    if off:
        out.append(f"пропорции не те, собери героя с --proportions: {off}")
    points = (deck or {}).get("points", {})
    rails = [k for k in points if k.startswith("rail")]
    if deck and not rails:
        out.append("у опоры нет точек края rail*: её крен почти произволен")
    elif lost := [k for k in rails if k not in (fit.get("edges") or [])]:
        out.append(f"точки {lost} не стали краем: добавь в deck.points точки впереди и позади них")
    return out


def support(marks, name):
    """Опора для решателя: чего нет в разметке, берётся из описания площадки."""
    if marks.get("deck") is None:
        return None
    own = scenery.deck(name)
    deck = {**{k: own[k] for k in ("points", "feet") if k in own}, **marks["deck"]}
    if not deck.get("points") or not deck.get("feet"):
        raise ValueError(f"В deck нужны points и feet: у площадки {name} своих размеров нет")
    return deck


def slab(deck):
    """Габарит опоры по точкам разметки: площадка с fit_deck строит плиту под него."""
    return {k: [f(v[i] for v in deck["points"].values()) for i in range(3)] for k, f in (("min", min), ("max", max))}


def dress(stage, actor, skin, role="lead", deck=None, node=None):
    """Настройки плеера, которые в каждом проекте вписывали руками. Стопы ставит take.py init --deck."""
    stage["actors"][role]["cast"] = actor
    stage.setdefault("look", {})["skin"] = skin
    if deck:
        stage["props"][deck]["node"] = node
    return stage


def parts(hero):
    """Что из проекта героя не едет в сцену: кэш движка и прежний дубль."""
    return lambda folder, names: [n for n in names if n == ".godot" or n.startswith(".take-") or n == "reference" and Path(folder) == hero]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--hero", type=Path, required=True, help="проект героя из studio.py или native_refs.py")
    parser.add_argument("--actor", default="lead", help="ID героя в проекте")
    parser.add_argument("--marks", type=Path, required=True, help="разметка, формат в references/pose_fit.md")
    parser.add_argument("--ledger", type=Path, required=True, help="папка ledger из ingest.py")
    parser.add_argument("--set", dest="scenery", default="", help="площадка навыка (scenery.py list) или NAME.gd из проекта героя; пусто при опоре в разметке: platform")
    parser.add_argument("--role", default="lead", help="имя роли в каналах")
    parser.add_argument("--deck", default="board", help="имя опоры в каналах, если в разметке есть deck")
    parser.add_argument("--deck-node", help="узел опоры в площадке, по умолчанию из её описания или Props/Board")
    parser.add_argument("--clip", type=Path, help="исходник этого плана, для pairs.mp4")
    parser.add_argument("--extra", type=Path, nargs="+", default=[], help="файлы в корень сцены, например board.png")
    parser.add_argument("--skin", choices=("cinema", "source"), default="cinema")
    parser.add_argument("--frames", nargs="+", help="только пробы, например 0 12 40-52")
    args = parser.parse_args(argv)
    out = args.out.resolve()
    if out.is_relative_to(ROOT):
        raise ValueError(f"Результат нельзя класть внутрь навыка: {out}")
    if out.exists():
        raise ValueError(f"Нужна новая папка, эта уже есть: {out}. Осталась от прерванного запуска и не нужна: удали её или назови другую")
    if out.is_relative_to(args.hero.resolve()):
        raise ValueError(f"Папка результата лежит внутри проекта героя, он скопировал бы сам себя. Выбери место рядом: {args.hero.resolve().parent}")
    for path in (args.hero, args.marks, args.ledger, *args.extra, *([args.clip] if args.clip else [])):
        if not path.exists():
            raise ValueError(f"Не найдено: {path}")
    heroes = sorted(p.parent.name for p in (args.hero/"source").glob("*/base.gdseed"))
    if args.actor not in heroes:
        raise ValueError(f"Нет героя {args.actor} в {args.hero}. Есть: {', '.join(heroes) or 'ни одного, собери его через studio.py или native_refs.py'}")
    if args.clip and reel.digest(args.clip) != json.loads((args.ledger/"timing.json").read_text("utf8"))["sha256"]:
        raise ValueError(f"--clip не тот ролик, по которому сделана разметка: {args.clip}. Нужен файл этого же плана, из которого ingest.py собрал {args.ledger}")
    marks = json.loads(args.marks.read_text("utf8"))
    site = args.scenery or ("platform" if marks.get("deck") is not None else "")      # Стопам нужен узел опоры.
    if site and site not in scenery.sites() and not (args.hero/f"{site}.gd").is_file() \
            and f"{site}.gd" not in [p.name for p in args.extra]:
        raise ValueError(f"Нет площадки {site}: ни в навыке ({', '.join(scenery.sites())}), ни в проекте героя")
    deck = support(marks, site)
    node = args.deck_node or scenery.deck(site).get("node", "Props/Board")
    out.mkdir(parents=True)
    (out/"marks.json").write_text(json.dumps({**marks, "deck": deck} if deck else marks, ensure_ascii=False, indent=1)+"\n", "utf8")
    scene = out/"scene"
    fit = call("pose_fit.py", out/"marks.json", out/"staging.json", "--project", args.hero.resolve(), "--actor", args.actor,
               "--role", args.role, "--deck", args.deck,
               "--report", out/"fit.json")
    call("shotmap.py", "bake", args.ledger.resolve(), out/"staging.json", out/"blocking.json")
    shutil.copytree(args.hero.resolve(), scene, ignore=parts(args.hero.resolve()))
    for file in args.extra:
        shutil.copyfile(file, scene/file.name)
    if deck and scenery.sites().get(site, (None, {}))[1].get("fit_deck"):
        spec = json.loads((scene/"take.json").read_text("utf8"))
        (scene/"take.json").write_text(json.dumps({**spec, site: slab(deck)}, ensure_ascii=False, indent=1)+"\n", "utf8")
    made = call("take.py", "init", scene, out/"blocking.json", "--set", site, *(["--deck", args.deck] if deck else []))
    sheet = scene/"reference/stage.json"
    stage = dress(json.loads(sheet.read_text("utf8")), args.actor, args.skin, args.role, deck and args.deck, node)
    sheet.write_text(json.dumps(stage, ensure_ascii=False, indent=1)+"\n", "utf8")
    check = call("take.py", "check", scene, "--out", out/"check", accept=(0, 2))
    report = dict(out=str(out), set=site, init={k: made[k] for k in ("notes", "warnings")},
                  fit={k: fit.get(k) for k in ("median_px", "body_px", "by_point", "limb_ratio", "foot_gap_mm", "face_miss_deg", "edges")},
                  check={k: check.get(k) for k in ("ok", "problems", "warnings", "order_drift", "reach", "soles")}, advice=advice(fit, deck))
    if not check["ok"]:
        return dict(report, stopped="take.py check нашёл ошибки, кадры не сняты"), 2
    film = call("take.py", "render", scene, out/"take.rgb", "--png", out/"png", *(["--frames", *args.frames] if args.frames else []))
    report["frames"] = film["frames"]
    if film["ready_for_encode"]:
        encodes(args.ledger.resolve(), out, args.clip and args.clip.resolve())
    return dict(report, visual_review="pending"), 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        result, code = main()
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit(f"action: {error}") from None
    print(json.dumps(result, ensure_ascii=False, indent=1))
    raise SystemExit(code)
