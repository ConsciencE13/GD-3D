"""Resolve local modules, without probing tools, loading manuals or running project code."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
MODULES = ROOT / "modules"
NAME = re.compile(r"[a-z][a-z0-9_-]*")
SEMVER = re.compile(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)")


def omitted():
    """Large presets left out of a .skill build. A Git checkout has no PACK.json."""
    record = ROOT / "PACK.json"
    return json.loads(record.read_text("utf-8"))["omitted"] if record.is_file() else []


def missing(row):
    if (ROOT / "payload.tar.xz").is_file():
        raise ValueError("Это установленный пакет. Сначала создай рабочую копию: release.py --setup НОВАЯ_ПАПКА")
    left_out = omitted()
    return [p for p in row["owns"] if not any(f.is_file() for f in ROOT.glob(p))
            and not any(Path(name).match(p) for name in left_out)]


def names():
    return sorted(path.stem for path in MODULES.glob("*.json"))


def read(name):
    if not NAME.fullmatch(name):
        raise ValueError(f"Invalid module id: {name!r}")
    path = MODULES / f"{name}.json"
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Unknown module: {name}")
    try:
        def distinct(pairs):
            record = {}
            for key,value in pairs:
                if key in record:
                    raise ValueError(f"Duplicate key {key}")
                record[key] = value
            return record
        row = json.loads(path.read_text("utf-8"), object_pairs_hook=distinct)
        assert_fields(row)
    except (ValueError, KeyError, TypeError, re.error) as exc:
        raise ValueError(f"{path.name}: {exc}") from exc
    return row


def assert_fields(row):
    if not isinstance(row, dict) or not SEMVER.fullmatch(row["version"]) or not row["goal"]:
        raise ValueError("Invalid version or goal")
    deps = row["requires"]
    if not isinstance(deps, dict) or any(not NAME.fullmatch(n) or type(v) is not int or v < 1
                                         for n, v in deps.items()):
        raise ValueError("Expected {dependency: major}")
    for key in ("owns", "match"):
        if not isinstance(row[key], list) or any(not isinstance(s, str) or not s for s in row[key]):
            raise ValueError(f"Invalid {key}")
    for pattern in row["match"]:
        re.compile(pattern)
    if not row["owns"] or any(".." in p or ":" in p or p.startswith("/") or "\\" in p for p in row["owns"]):
        raise ValueError("Expected local file patterns")


def resolve(requested):
    result = {}
    def visit(key, trail):
        if key in trail:
            raise ValueError("Dependency cycle: " + " -> ".join([*trail, key]))
        if key in result:
            return
        row = read(key)
        for dep, major in row["requires"].items():
            visit(dep, [*trail, key])
            version = result[dep]["version"]
            if int(version.split(".")[0]) != major:
                raise ValueError(f"{key} requires {dep} {major}.x, found {version}")
        result[key] = row
    for name in requested:
        visit(name, [])
    return result


def suggest(task):
    text = task.casefold().replace("ё", "е")
    matched = []
    for name in names():
        try:
            patterns = read(name)["match"]
        except (ValueError, OSError) as err:
            print(f"route: {err}", file=sys.stderr)
            continue
        if any(re.search(pattern, text) for pattern in patterns):
            matched.append(name)
    return matched


def describe(requested):
    return [{"module": k, "version": row["version"], "goal": row["goal"],
             "read": ("SKILL.md" if k == "core" else f"references/{k}.md") if k in requested else None}
            for k, row in resolve(requested).items()]


def brief(rows):
    """One line per manual to open. Dependencies have nothing to read."""
    return "\n".join(f"{row['module']} → {row.get('read') or 'ошибка: '+row['error']}: {row.get('goal', '')}".rstrip(": ")
                     for row in rows if row.get("read") or "error" in row)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modules", nargs="*")
    parser.add_argument("--task", help="Suggest a route from a phrase. Explicit modules override heuristics.")
    parser.add_argument("--check", action="store_true", help="Run diagnostics for selected modules only")
    parser.add_argument("--json", action="store_true", help="Full records: versions, goals and dependencies")
    args = parser.parse_args()
    if args.task and args.modules:
        parser.error("Choose explicit IDs or --task")
    requested = suggest(args.task) if args.task else args.modules
    if args.task and not requested:
        print("route: Маршрут по словам не найден. Выбери модули из списка: route.py ID ID", file=sys.stderr)
    if args.check:
        if not requested:
            parser.error("Choose modules to check, or use doctor.py --all")
        from doctor import diagnose
        return diagnose(requested)
    if requested:
        rows = describe(requested)
        return rows if args.json else brief(rows)
    rows=[]
    for key in names():
        try:
            rows.append(describe([key])[-1])
        except (ValueError, OSError) as err:
            rows.append({"module":key,"error":str(err)})
    return rows if args.json else brief(rows)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        result = main()
        print(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, ImportError, KeyError, TypeError) as exc:
        sys.exit(f"route: {exc}")
