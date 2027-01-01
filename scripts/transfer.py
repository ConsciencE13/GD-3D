"""Portable, verifiable GD-3D project archives. Never run a project's code."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import tempfile
import zipfile
import zlib

from cast import read, valid_id
from timeline import need, validate

MANIFEST = "gd-psx-transfer.json"
FORMAT = "gd-psx-project/1"
REQUIRED = {"project.godot", "cast.json", "take.json", "stage.tscn", "film.gd"}
SKIP = {".godot", ".git", ".venv", "__pycache__", ".idea", ".vscode", ".ssh", ".aws", ".codex", ".claude"}
PRIVATE = {"auth.json", "credentials.json", "id_rsa", "id_ed25519", ".npmrc"}
# Временные папки и файлы команд: после обрыва остаются в проекте и весят гигабайты.
LEFTOVERS = (".gdpsx-", "gdpsx-studio-", ".stills-", ".take-", ".toon-", ".gd3d-", ".gd-psx-", ".env")


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def name_key(name):
    """Disallow ambiguous Windows paths, traversal and reserved device names."""
    need(isinstance(name, str) and name and "\\" not in name, "Invalid archive name")
    for bit in name.split("/"):
        need(bit not in ("", ".", "..") and bit.rstrip(" .") == bit
             and not any(c in '<>:"|?*' or ord(c) < 32 for c in bit)
             and not (os.path.isreserved(bit) if hasattr(os.path, "isreserved") else PureWindowsPath(bit).is_reserved()), f"Unsafe path: {name}")
    return name.casefold()


def members(root):
    for p in sorted(root.iterdir()):
        n = p.name.casefold()
        if n in SKIP or n.startswith(LEFTOVERS):
            continue
        need(not p.is_symlink() and not getattr(p, "is_junction", lambda: False)()
             and p.resolve() == p, f"Linked path: {p}")
        if p.is_dir():
            yield from members(p)
        elif n not in PRIVATE and p.suffix.lower() not in {".log", ".pyc", ".key", ".pfx", ".pem", ".rgb"}:
            need(p.is_file(), f"Not a file: {p}")
            yield p


def verify_pack(path):
    try:
        with zipfile.ZipFile(path) as arc:
            items = arc.infolist()
            keys = {name_key(i.filename) for i in items}
            need(len(keys) == len(items), "Duplicate archive path")
            need(all(not i.is_dir() and not i.flag_bits & 1 and
                     (i.external_attr >> 16) & 0o170000 in (0, 0o100000) for i in items),
                 "Unexpected entry type")
            need(MANIFEST in arc.namelist() and arc.getinfo(MANIFEST).file_size <= 16_777_216,
                 "Missing or oversized transfer manifest")
            meta = json.loads(arc.read(MANIFEST))
            data = meta["files"]
            need(meta["format"] == FORMAT and isinstance(data, dict)
                 and set(arc.namelist()) == set(data) | {MANIFEST}
                 and MANIFEST not in data and REQUIRED <= data.keys(), "Invalid transfer inventory")
            for name, digest in data.items():
                with arc.open(name) as stream:
                    checksum = hashlib.file_digest(stream, "sha256").hexdigest()
                need(checksum == digest, f"Checksum mismatch: {name}")
        return {"archive": str(path), "files": len(data), "verified": True, "sha256": sha(path)}
    except (zipfile.BadZipFile, NotImplementedError, EOFError, zlib.error) as err:
        raise ValueError(f"Invalid ZIP: {path}") from err


def pack(project, out):
    project = project.resolve(strict=True)
    need(out.suffix.lower() == ".zip" and not out.exists() and not out.is_symlink(),
         "Use a new .zip file")
    out = out.resolve()
    need(not out.is_relative_to(project), "Choose a destination outside the project")
    need(all((project/f).is_file() for f in REQUIRED), "Incomplete GD-3D project")
    files = {}
    keys = set()
    for path in members(project):
        name = path.relative_to(project).as_posix()
        if name == MANIFEST:  # Repacking an extracted project creates a fresh manifest.
            continue
        key = name_key(name)
        need(key not in keys and key != MANIFEST, f"Duplicate project path: {name}")
        keys.add(key)
        files[name] = path
    take = read(project/"take.json")
    frames = validate(take, project)
    bank = read(project/"cast.json")
    need(all(item["cast"] in bank for item in take["actors"]), "Missing actor")
    for alias, actor in bank.items():
        if actor.get("ref") == "native":
            from cast import verify_native
            verify_native(project,alias,actor)
            continue
        model = f"cast/{valid_id(alias)}.glb"
        need(model in files and sha(files[model]) == actor["sha256"], f"Invalid model: {model}")
        if actor.get("ref") == "pair":
            for receipt in ("marks", "report"):
                name = f"pair/{alias}/{receipt}.json"
                need(name in files and sha(files[name]) == actor[receipt+"_sha256"],
                     f"Invalid pair receipt: {name}")
    for track in take.get("audio", []):
        need(Path(track["file"]).as_posix() in files, "Audio excluded from archive")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        draft = Path(tmp)/"project.zip"
        with zipfile.ZipFile(draft, "x", zipfile.ZIP_DEFLATED, compresslevel=6) as arc:
            inventory = {}
            for name, path in files.items():
                inventory[name] = sha(path)
                arc.write(path, name)
            meta = {"format": FORMAT, "frames": frames, "files": inventory}
            arc.writestr(MANIFEST, json.dumps(meta, indent=2, ensure_ascii=False))
        result = verify_pack(draft)
        # Exclusive creation avoids overwriting an archive created by another job.
        with draft.open("rb") as src, out.open("xb") as dst:
            try:
                while block := src.read(1024*1024):
                    dst.write(block)
                dst.flush()
            except OSError:
                dst.close()
                out.unlink(missing_ok=True)
                raise
    need(sha(out) == result["sha256"], "Output verification failed")
    return dict(result, archive=str(out), frames=frames)
