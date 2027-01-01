"""Check requirements for a chosen route. No download, scene writes or rendering."""
import argparse
import importlib
import json
import subprocess
import sys

from route import ROOT, missing, names, omitted, resolve

# Нужны только трекингу (track.py). Без них всё остальное работает, поэтому это не отказ.
OPTIONAL = {"cv2": "pip install opencv-python-headless", "mediapipe": "pip install mediapipe"}


def optional():
    found = {}
    for package, how in OPTIONAL.items():
        try:
            importlib.import_module(package)
            found[package] = "есть"
        except Exception as exc:  # Сломанная установка падает не только ImportError.
            state = "не установлен" if isinstance(exc, ModuleNotFoundError) else f"не загружается ({exc})"
            found[package] = f"{state}; нужен для track.py: {how}"
    return found


def diagnose(requested, offline=False):
    if sys.version_info < (3, 11):
        raise ValueError("Use Python 3.11+")
    rows = resolve(requested)
    report = {"modules": {k: r["version"] for k, r in rows.items()}, "python": sys.version.split()[0]}
    for name, row in rows.items():
        if absent := missing(row):
            raise ValueError(f"{name}: missing {', '.join(absent)}")
    imports = {"numpy": {"character","rig","video","render"},
               "PIL": {"character","video","render","directing","rig"},
               "jsonschema": {"quality","directing","animation","character","video"},
               "av": {"video","render"}}
    for package, users in imports.items():
        if users.intersection(rows):
            importlib.import_module(package)
    if "video" in rows:
        report["optional"] = optional()
    if "rig" in rows:
        from pair_rig import rest_pose
        report["joints"] = len(rest_pose())
        if report["joints"] != 32:
            raise ValueError("Invalid RIG-32")
    if "character" in rows and set(rows) == set(names()):
        from pair import verify_kate, verify_demo
        left_out = omitted()
        if not any(name.startswith("examples/") for name in left_out):
            verify_demo()
        verify_kate()
        report["presets"] = "verified"
        if left_out:
            report["not_in_package"] = left_out
    if "catalog" in rows:
        import cast
        from rig import inspect
        left_out = {name for name in omitted() if name.startswith("assets/cast/")}
        if left_out and set(rows) == set(names()):
            report["catalog"] = "not in package"
        else:
            report["catalog"] = list(cast.catalog())
        for key in report["catalog"] if isinstance(report["catalog"],list) else []:
            inspect(cast.LIBRARY / (key+".glb"))
    if "quality" in rows:
        from validate import validators
        report["schemas"] = list(validators())
    for key,schema in (("character","design"),("animation","contacts"),("video","shotmap")):
        if key in rows:
            from jsonschema import Draft202012Validator
            data=json.loads((ROOT/"schemas"/(schema+".schema.json")).read_text("utf8"))
            Draft202012Validator.check_schema(data)
            report.setdefault("schemas",[]).append(schema)
    if "directing" in rows:
        import board
        board.Draft202012Validator.check_schema(board.SCHEMA)
        report.setdefault("schemas",[]).append("storyboard")
    if "render" in rows or "video" in rows:
        import av
        report["encode"] = [av.Codec(k,"w").name for k in ("libx264","aac")]
    if "godot" in rows:
        if offline:
            report["godot"] = "not probed"
        else:
            from gd import engine
            report["godot"] = engine()[1]
    report["checked"] = "local files and dependencies" if offline else "requirements"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modules", nargs="*")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--no-engine", action="store_true", help="Never start Godot, even for --version")
    args = parser.parse_args()
    if args.all and args.modules:
        parser.error("Use --all or selected IDs")
    return diagnose(names() if args.all else args.modules or ["core"], args.no_engine)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        print(json.dumps(main(), indent=2))
    except (ValueError, KeyError, TypeError, OSError, ImportError, subprocess.SubprocessError) as exc:
        sys.exit(f"doctor: {exc}")
