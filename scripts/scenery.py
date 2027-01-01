#!/usr/bin/env python3
"""Площадки навыка. Каждая описывает себя в site.json рядом со своими файлами, общий код о них не знает.

  python -B scripts/scenery.py                      список площадок
  python -B scripts/scenery.py install NAME PROJECT положить площадку в готовый проект

Новая площадка это папка assets/NAME с site.json. Поля: references/environment.md, раздел «Своя площадка в навыке».
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys
sys.dont_write_bytecode = True

HOME = Path(__file__).resolve().parents[1]
FIELDS = {"version", "about", "set", "base", "files", "take", "patch", "bare", "actors", "deck", "fit_deck"}


def read(path):
    return json.loads(Path(path).read_text("utf-8-sig"))


def sites():
    """{имя: (папка, описание)}. Имя это имя папки."""
    out = {}
    for path in sorted([*HOME.glob("assets/*/site.json"), *HOME.glob("examples/*/site.json")]):
        doc, name = read(path), path.parent.name
        if name in out or doc.get("version") != 1 or set(doc)-FIELDS:
            raise ValueError(f"{path}: нужна version 1, своё имя папки и только поля {', '.join(sorted(FIELDS))}")
        out[name] = (path.parent, {"set": name, **doc})
    return out


def files(name):
    """{имя в проекте: файл навыка}. Основа base идёт первой, свои файлы её заменяют."""
    folder, doc = sites()[name]
    out = files(doc["base"]) if doc.get("base") else {}
    for item in doc["files"]:
        if not (folder/item).is_file():
            raise ValueError(f"Площадка {name}: нет файла {item} из site.json")
        out[item] = folder/item
    return out


def clean(path):
    return path.read_bytes().replace(b"\r\n", b"\n")


def install(name, project):
    """Положить площадку в проект. Вернуть (имя для set, предупреждения). Файлы проекта не затираются."""
    known = sites()
    if name not in known:
        if name and not (project/f"{name}.gd").is_file():
            raise ValueError(f"Нет площадки {name}: ни в навыке ({', '.join(known)}), ни в проекте")
        return name, []
    target, parts = known[name][1]["set"], files(name)
    changed = [n for n, source in parts.items() if (project/n).exists() and clean(project/n) != clean(source)]
    if changed and target != name:
        raise ValueError(f"Площадка {name} ставит {', '.join(changed)}, а в проекте уже свои. Своя площадка: --set {target}; "
                         "для другой возьми новый проект")
    present = (project/f"{target}.gd").is_file()
    if changed and not present:
        raise ValueError(f"В проекте уже есть другие файлы с именами площадки {name}: {', '.join(changed)}")
    for n, source in parts.items():
        if not (project/n).exists():
            shutil.copyfile(source, project/n)
    return target, [f"Площадка {name} взята из проекта, от навыка отличаются: {', '.join(changed)}"] if changed else []


def deck(name):
    """Опора площадки: node, points, feet в её осях. Пусто, если стоять не на чем."""
    row = sites().get(name)
    return dict(row[1].get("deck", {})) if row else {}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("list")
    a = sub.add_parser("install")
    a.add_argument("name")
    a.add_argument("project", type=Path)
    args = parser.parse_args(argv)
    if args.command == "install":
        project = args.project.resolve()
        if not (project/"project.godot").is_file() or project.is_relative_to(HOME):
            raise ValueError(f"Это не проект Godot вне навыка: {project}")
        name, notes = install(args.name, project)
        return dict(project=str(project), set=name, warnings=notes)
    return {k: doc.get("about", "") for k, (_, doc) in sites().items()}


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        sys.exit(f"scenery: {exc}")
