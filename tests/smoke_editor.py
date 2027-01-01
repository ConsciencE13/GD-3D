#!/usr/bin/env python3
"""Run the native editor checks and capture both builds in a fresh directory.

Usage: python -B tests/smoke_editor.py NEW_DIRECTORY
Requires a graphics session. The --version probe is headless, the test is not.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import gd
import pair


FRAMES = (
    "editor", "zoom", "empty", "choices", "viewer", "portrait", "grid",
    "walking", "duty", "viewer_duty", "portrait_duty", "turn_duty",
    "grid_duty", "grid_small",
)
CERT_WARNING = "ERROR: Failed to read the root certificate store."
QA = Path("qa-only")
CHECKS = 46
EXAMPLES = ("body.png", "head.png", "duty.png", "marks.json", "duty.json")
MANIFEST = Path("assets/pair/patrol.json")


def replaced_sheet(home: Path, fixture: Path) -> None:
    (fixture / MANIFEST).parent.mkdir(parents=True)
    shutil.copyfile(home / MANIFEST, fixture / MANIFEST)
    (fixture / "examples").mkdir()
    for name in EXAMPLES:
        source = "duty.png" if name == "head.png" else name
        shutil.copyfile(home / "examples" / source, fixture / "examples" / name)


def environment(out: Path) -> dict[str, str]:
    """Isolate Godot, the two Python builds, and their temporary files."""
    env = gd.profile_env(out)
    # The portable executable is normally found under the original LOCALAPPDATA.
    # Preserve that lookup before even the version probe gets the isolated env.
    env["GODOT4"]=gd.find_binary()
    env.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    for name in ("APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
        directory = out / name
        directory.mkdir(exist_ok=True)
        env[name] = str(directory)
    env.update(TMPDIR=env["TMP"], XDG_CONFIG_HOME=env["APPDATA"],
               XDG_DATA_HOME=env["LOCALAPPDATA"], XDG_CACHE_HOME=env["TEMP"])
    return env


def check_sources(out: Path) -> dict:
    """Require both projects to identify the inputs of this installation."""
    hashes = {name: hashlib.sha256((gd.HOME / "examples" / name).read_bytes()).hexdigest()
              for name in ("body.png", "head.png", "duty.png")}
    for actor, head in (("qa_solo", "head.png"), ("qa_duty", "duty.png")):
        project = out / QA / "projects" / actor
        report = json.loads((project / "pair" / actor / "report.json").read_text(encoding="utf-8"))
        if report.get("id") != actor or not (project / "cast" / f"{actor}.glb").is_file():
            raise ValueError(f"Missing or mismatched QA model: {actor}")
        for role, name in (("body", "body.png"), ("head", head)):
            if report.get(role, {}).get("input_sha256") != hashes[name]:
                raise ValueError(f"{actor}: {role} does not match examples/{name}")
    return hashes


def check_output(out: Path, output: str) -> dict:
    from PIL import Image, ImageStat

    checked = output.replace(CERT_WARNING, "")
    errors = re.findall(r"(?mi)^(?:(?:SCRIPT |SHADER )?ERROR:|FAIL |FATAL:).*", checked)
    if errors:
        raise ValueError("\n".join(errors[:8]))
    labels = re.findall(r"(?m)^PASS (.+)$", checked)
    if len(labels) != CHECKS or not re.search(r"(?m)^END TEST failures 0$", checked):
        raise ValueError(f"Incomplete test run ({len(labels)} of {CHECKS} checks). See {out / 'godot.log'}")
    snapshots = {}
    for name in FRAMES:
        path = out / QA / "screenshots" / (name + ".png")
        expected = (950, 600) if name == "grid_small" else (1360, 850)
        with Image.open(path, formats=("PNG",)) as image:
            if image.size != expected or max(ImageStat.Stat(image.convert("RGB")).stddev) < 1:
                raise ValueError(f"Blank or incorrectly sized snapshot: {path}")
        snapshots[name] = str(path)
    return {"passed": len(labels), "checks": labels, "snapshots": snapshots,
            "input_sha256": check_sources(out),
            "warnings": [CERT_WARNING] if CERT_WARNING in output else []}


def smoke(out: Path) -> dict:
    deadline = time.monotonic() + 120
    if not pair.PATROL:
        raise ValueError(f"Манифест примеров отсутствует или повреждён: {gd.HOME / MANIFEST}")
    pair.verify_demo()
    projects = out / QA / "projects"
    projects.mkdir(parents=True)
    (out / QA / "screenshots").mkdir()
    project = out / "editor"
    shutil.copytree(gd.HOME / "assets/pair/editor", project,
                    ignore=shutil.ignore_patterns(".godot", "*.uid", "*.import"))
    shutil.copyfile(HERE / "test_editor.gd", project / "test_editor.gd")
    env = environment(out)
    with patch.dict(os.environ, env):
        binary, version = gd.engine()
    driver = env.get("GDPSX_DRIVER", "opengl3_angle" if gd.WIN else "opengl3")
    command = [
        binary, "--path", project, "--log-file", out / "godot.log",
        "--audio-driver", "Dummy", "--rendering-method", "gl_compatibility",
        "--rendering-driver", driver, "--resolution", "1360x850",
        "--position", "-8192,-8192", "--max-fps", "60", "--quit-after", "3000",
        "--script", "res://test_editor.gd", "--", "--python", sys.executable,
        "--skill", gd.HOME, "--out", projects, "--test-build",
    ]
    with tempfile.TemporaryDirectory(dir=out / QA, prefix="replaced-") as folder:
        replaced_sheet(gd.HOME, Path(folder))
        command += ["--qa-replaced", folder]
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Editor preparation exceeded 120 seconds")
        output = gd.run(command, project, timeout=remaining, env=env)
    (out / "console.log").write_text(output + "\n", encoding="utf-8")
    print(output, flush=True)
    result = check_output(out, output)
    return dict(result, engine=version, driver=driver, verified=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, metavar="NEW_DIRECTORY")
    dest = parser.parse_args().destination.expanduser()
    if dest.is_symlink() or dest.exists():
        parser.error(f"Choose a new directory: {dest}")
    out = dest.resolve()
    if out.is_relative_to(gd.HOME):
        parser.error("Choose a directory outside the skill installations")
    out.mkdir(parents=True, exist_ok=False)
    report = out / "result.json"
    try:
        result = smoke(out)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        result = {"verified": False, "error": str(exc)}
        print(exc, file=sys.stderr)
    result["purpose"] = "smoke_test"
    report.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"verified": result["verified"], "report": str(report)}, ensure_ascii=False))
    return 0 if result["verified"] else 1


if __name__ == "__main__":
    for stream in (sys.stdout,sys.stderr):
        stream.reconfigure(encoding="utf-8",errors="backslashreplace")
    raise SystemExit(main())
