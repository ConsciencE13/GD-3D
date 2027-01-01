"""Check a static prop in Godot. Preview a local move or commit it with --apply."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import gd
from timeline import need


def node_path(path):
    need(path and not any(c in path for c in '\\:"\r\n%') and
         all(part not in ("", ".", "..") for part in path.split("/")),
         f"Expected a stable, relative node path: {path!r}")
    return path


def patch_position(raw, path, xyz):
    """Keep all original bytes outside one position, including comments and CRLF."""
    node_path(path)
    need(len(xyz) == 3 and all(math.isfinite(v) for v in xyz), "Expected finite XYZ")
    text = raw.decode("utf8")
    parent, _, name = path.rpartition("/")
    headers = list(re.finditer(r"(?m)^[ \t]*\[[^\r\n]*", text))
    blocks = []
    for i, h in enumerate(headers):
        if not h[0].lstrip().startswith("[node "):
            continue
        attrs = dict(re.findall(r'\s(name|parent)="([^"]*)"', h[0]))
        if attrs.get("name") == name and attrs.get("parent") == (parent or "."):
            blocks.append((h.end(), headers[i+1].start() if i+1 < len(headers) else len(text)))
    need(len(blocks) == 1, f"Missing or ambiguous node: {path}")
    start, end = blocks[0]
    body = text[start:end]
    entries = list(re.finditer(r"(?m)^[ \t]*(position|transform)[ \t]*=[ \t]*", body))
    need(len(entries) <= 1, "Ambiguous position and transform")
    value = ", ".join(format(v, ".12g") for v in xyz)
    if not entries:
        offset = start
        value = ("\r\n" if body.startswith("\r\n") else "\n") + "position = Vector3(" + value + ")"
        return (text[:offset] + value + text[offset:]).encode("utf8")
    key = entries[0]
    transform = key[1] == "transform"
    constructor = "Transform3D" if transform else "Vector3"
    record = re.match(constructor + r"\s*\(([^()\n\r]+)\)", body[key.end():])
    need(record, f"Unsupported {constructor} syntax")
    values = record[1].split(",")
    need(len(values) == (12 if transform else 3) and all(math.isfinite(float(v)) for v in values),
         f"Invalid {constructor}")
    # Godot serializes the basis first and the local origin last.
    left = start + key.end() + record.start(1) + sum(len(v)+1 for v in values[:-3])
    left += len(values[-3]) - len(values[-3].lstrip())
    right = start + key.end() + record.end(1)
    return (text[:left] + value + text[right:]).encode("utf8")


def probe(project, tmp, job):
    params = tmp/"job.json"
    params.write_text(json.dumps(job, ensure_ascii=False), "utf8")
    cmd = [gd.find_binary(), "--headless", "--path", project, "--log-file", tmp/"probe.log",
           "--script", Path(__file__).with_name("prop_probe.gd").resolve(), "--", params.as_posix()]
    log = gd.run(cmd, project, env=gd.profile_env(tmp))
    checked = log.replace("ERROR: Failed to read the root certificate store.", "")
    need((tmp/"result.json").is_file() and not re.search(r"(?mi)^(SCRIPT ERROR|ERROR):", checked),
         "Godot could not inspect the scene: " + log[-1800:])
    result = gd.read(tmp/"result.json")
    need("error" not in result, result.get("error"))
    gd.check_version(result["engine"])
    return result


def edit(project, path, support, to=None, apply=False):
    project = Path(project).resolve(strict=True)
    need(not project.is_relative_to(gd.HOME), "Use a project outside the installation")
    for filename in ("project.godot", "take.json", "environment.tscn"):
        item = project/filename
        need(item.is_file() and item.resolve() == item, "Expected local " + filename)
    take = project/"take.json"
    spec = take.read_bytes()
    data = json.loads(spec.decode("utf-8-sig"))
    need(data.get("set") == "environment" and data.get("set_scene") == "environment.tscn",
         "Expected an editable environment.tscn in the active take")
    need(to is not None or not apply, "--apply requires --to X Y Z")
    scene = project/"environment.tscn"
    raw = scene.read_bytes()
    job = dict(path=node_path(path), support=node_path(support), to=to)
    candidate = patch_position(raw, path, to) if to is not None else raw
    # Inherit ordinary project permissions, including after the Windows rename.
    with gd.publish_dir(project, ".gdpsx-") as tmp:
        (tmp/".gdignore").touch()
        draft = tmp/"candidate.tscn"
        draft.write_bytes(candidate)
        job["draft"] = "res://" + draft.relative_to(project).as_posix()
        result = probe(project, tmp, job)
        need(draft.read_bytes() == candidate and scene.read_bytes() == raw and take.read_bytes() == spec,
             "Project changed during inspection. Read the current checkpoint and retry")
        if apply and raw != candidate:
            shutil.copymode(scene, draft)
            os.replace(draft, scene)
    return dict(result, applied=apply and raw != candidate, source_sha256=hashlib.sha256(raw).hexdigest(),
                candidate_sha256=hashlib.sha256(candidate).hexdigest())


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("path", help="Path below the environment root, e.g. Props/Lantern")
    parser.add_argument("--support", required=True, help="Path to a level BoxMesh")
    parser.add_argument("--to", nargs=3, type=float, metavar=("X", "Y", "Z"), help="Local position in metres")
    parser.add_argument("--apply", action="store_true", help="Commit a verified change in this working copy")
    try:
        print(json.dumps(edit(**vars(parser.parse_args())), indent=2, ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, OverflowError, subprocess.SubprocessError) as exc:
        sys.exit(f"prop_edit: {exc}")
