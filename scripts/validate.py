"""Validate data locally, without running the project's scripts or the engine."""
import argparse
import json
from pathlib import Path
import sys

import cast
from timeline import board, need, validate

SCHEMAS = ("scene", "character", "shot")


def validators():
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
    documents = {}
    registry = Registry()
    for kind in SCHEMAS:
        data = cast.read(cast.HOME / "schemas" / f"{kind}.schema.json")
        Draft202012Validator.check_schema(data)
        registry = registry.with_resource(data["$id"], Resource.from_contents(data))
        documents[kind] = data
    return {k: Draft202012Validator(v, registry=registry) for k, v in documents.items()}


def structure(kind, data):
    # Reject NaN even in extension fields, which Python's JSON reader accepts.
    json.dumps(data, allow_nan=False)
    error = next(validators()[kind].iter_errors(data), None)
    if error:
        raise ValueError(f"{kind} {error.json_path}: {error.message[:280]}")


def project_report(project, take=None, all_cast=False):
    from expression import stale
    from gd import control_times, staged, take_path
    project = project.resolve(strict=True)
    for name in ("project.godot", "stage.tscn", "film.gd", "cast.json", "take.json"):
        path = project / name
        need(path.is_file() and path.resolve() == path, f"Missing or linked file: {name}")
    spec = cast.read(take_path(project, take))
    structure("scene", spec)
    count = validate(spec, project)
    if "control_frames" in spec:
        control_times(spec, count)
    bank = cast.read(project / "cast.json")
    need(isinstance(bank, dict), "Invalid cast.json")
    roles = spec["actors"]
    need(all(a["cast"] in bank for a in roles), "Actor missing from cast.json")
    chosen = [{"cast": name} for name in bank] if all_cast else roles
    cast.verify(project, cast.references_for(bank, chosen), chosen)
    return dict(checked="data", take=take or "take.json", frames=count, fps=spec["fps"],
                actors=len(roles), models=len(set(a["cast"] for a in chosen)),
                shots=len(spec["shots"]), warnings=stale(project)+staged(project), controls=[round(t * spec["fps"]) for t in board(spec, count)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--take", choices=("group", "portraits"))
    parser.add_argument("--all-cast", action="store_true")
    parser.add_argument("--schema", choices=SCHEMAS, help="Check an isolated JSON fragment")
    args = parser.parse_args()
    if args.schema:
        if args.take or args.all_cast:
            parser.error("Pass a project directory for --take or --all-cast")
        structure(args.schema, cast.read(args.path))
        return {"checked": "schema", "kind": args.schema}
    return project_report(args.path, args.take, args.all_cast)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (ImportError, ValueError, KeyError, OSError, TypeError, IndexError, AttributeError) as exc:
        sys.exit(f"validate: {exc}")
