"""Проверить раскадровку и подготовить список планов и заданий."""
import argparse
import hashlib
import json
from pathlib import Path, PureWindowsPath
import sys

from jsonschema import Draft202012Validator, validators


def need(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    data = {}
    for name, value in pairs:
        need(name not in data, f"Повтор поля JSON: {name}")
        data[name] = value
    return data


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


# Шкала времени допускает только целые кадры, включая запись числа в JSON.
SCHEMA = load(Path(__file__).resolve().parents[1] / "schemas/storyboard.schema.json")
VALIDATOR = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine("integer", lambda _, v: type(v) is int),
)(SCHEMA)


def read_board(path):
    board = load(path)
    error = next(VALIDATOR.iter_errors(board), None)
    if error:
        raise ValueError(f"{path.name} {error.json_path}: {error.message}")
    return board


def local(base, name):
    rel = PureWindowsPath(name)
    need(not rel.anchor and ":" not in name and ".." not in rel.parts, f"Внешний путь: {name}")
    path = base.joinpath(*rel.parts).resolve()
    need(path.is_relative_to(base) and path.is_file(), f"Нет локального файла: {name}")
    return path


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def identities(board):
    result = set()
    for scene in board["scenes"]:
        result.add(scene["scene_id"])
        result.update(shot["shot_id"] for shot in scene["shots"])
    return result


def check_panel(base, panel, pictures):
    from PIL import Image

    path = local(base, panel["file"])
    region = panel["region"]
    with Image.open(path) as image:
        image.load()
        need(min(image.size) > 1, f"Пустая панель: {path.name}")
        if region != "full":
            need(not (image.width % 2 or image.height % 2), f"Неровная сетка 2×2: {path.name}")
    regions = pictures.setdefault(digest(path), set())
    need(not regions or (region != "full" and "full" not in regions and region not in regions),
         f"Повтор панели: {path.name} {region}")
    regions.add(region)


def validate(path, visual=False, previous=None):
    base = path.resolve().parent
    board = read_board(path)
    src = board["source"]
    need(digest(local(base, src["file"])) == src["sha256"], "Изменился SHA-256 сценария")
    lines = {line["id"] for line in src["lines"]}
    need(len(lines) == len(src["lines"]), "Повтор ID реплики")
    retired = set(board["retired"])
    if previous:
        old = read_board(previous)
        need(old["revision"] < board["revision"], "Увеличьте revision")
        removed = (set(old["retired"]) | identities(old)) - identities(board)
        need(set(old["retired"]) <= retired and removed <= retired, "Потеряны ID в retired")

    used, spoken, pictures, rows = set(), set(), {}, []
    seen = retired.copy()
    cursor = 0
    for scene in board["scenes"]:
        parent = scene["scene_id"]
        need(parent not in seen, f"{parent}: повтор или выбывшая сцена")
        seen.add(parent)
        for shot in scene["shots"]:
            sid = shot["shot_id"]
            need(sid not in seen and shot["scene_id"] == parent and sid.startswith(parent + "_SHOT_"),
                 f"{sid}: повтор, выбывший ID или неверная сцена")
            seen.add(sid)
            need(shot["order"] == len(rows) + 1 and shot["start"] == cursor,
                 f"{sid}: нарушены порядок или непрерывность монтажа")
            end = cursor + shot["duration"]
            used.update(shot["events"])
            roles = [actor["role"] for actor in shot["actors"]]
            need(len(set(roles)) == len(roles), f"{sid}: повтор роли")
            for cue in shot["sound"]["dialogue"]:
                line = cue["line"]
                need(line in lines and line not in spoken and cursor <= cue["start"] < end
                     and cue["start"] < cue["end"] <= board["total_frames"],
                     f"{sid}: проверьте ID и время реплики {line}")
                spoken.add(line)
            need(not visual or shot["panels"], f"{sid}: нет панели")
            for panel in shot["panels"]:
                need(cursor <= panel["frame"] < end, f"{sid}: панель вне плана")
                check_panel(base, panel, pictures)
            task = shot["production"]
            need(task["status"] == "VERIFIED" or task["limits"], f"{sid}: опишите ограничения")
            keys = ("scene_id", "shot_id", "order", "title", "start", "duration",
                    "events", "camera", "panels", "production")
            rows.append({key: shot[key] for key in keys})
            cursor = end

    need(cursor == board["total_frames"], "Неверная длительность монтажа")
    need(used == set(src["events"]), f"Расхождение событий: {used ^ set(src['events'])}")
    need(spoken == lines, f"Пропущены реплики: {lines - spoken}")
    return board, rows, sum(map(len, pictures.values()))


def export(path, board, rows, out):
    header = {key: board[key] for key in ("version", "revision", "fps", "total_frames", "title")}
    header.update(board=path.name, board_sha256=digest(path))
    tasks = [{"shot_id": row["shot_id"], **row["production"]} for row in rows]
    handoff = dict(board["handoff"], tasks=tasks, visual_complete=all(row["panels"] for row in rows))
    out.mkdir(parents=True, exist_ok=False)
    for name, data in (("shot-list", {"shots": rows}), ("production-handoff", handoff)):
        with (out / f"{name}.json").open("x", encoding="utf-8") as f:
            json.dump({**header, **data}, f, ensure_ascii=False, indent=2)
            f.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path)
    parser.add_argument("--visual", action="store_true", help="Требовать панели во всех планах")
    parser.add_argument("--previous", type=Path, help="Сравнить ID с предыдущей редакцией")
    parser.add_argument("--export", type=Path, help="Новая папка для заданий и списка планов")
    args = parser.parse_args()
    board, rows, count = validate(args.board, args.visual, args.previous)
    if args.export:
        export(args.board, board, rows, args.export)
    print(f"OK | сцен {len(board['scenes'])} | планов {len(rows)} | панелей {count}"
          f" | {board['total_frames']} кадров при {board['fps']} кадр/с")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        main()
    except (OSError, ValueError, ImportError) as exc:
        sys.exit(f"Ошибка: {exc}")
