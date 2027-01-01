"""Append compact production decisions to a project and report drift on resume."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from datetime import datetime, timezone
import os
import tempfile

from route import ROOT, resolve


# Дубль по видео живёт отдельно от take.json. Эти файлы и ключи площадки следим без --track.
TAKE_FILES = ("blocking.json", "reference/blocking.json", "reference/stage.json", "reference/hands.json")


def automatic(rel):
    return rel in TAKE_FILES or rel.endswith("_keys.json") and "/" not in rel


def watched(project):
    """Файлы дубля, которые сейчас есть в проекте."""
    found = [rel for rel in TAKE_FILES if (project/rel).is_file()]
    found += [path.name for path in project.glob("*_keys.json") if path.is_file()]
    if "reference/stage.json" in found:
        scenery = json.loads((project/"reference/stage.json").read_text("utf-8-sig")).get("set")
        if scenery and (project/(scenery+".gd")).is_file():
            found.append(scenery+".gd")
    return found


def snapshot(project, tracked):
    paths = {"take.json", "cast.json", "project.godot", *tracked}
    take = json.loads((project/"take.json").read_text("utf-8-sig"))
    if take.get("set_scene"):
        paths.add(take["set_scene"])
    files = {}
    for rel in sorted(paths):
        f = project / rel
        if (Path(rel).is_absolute() or ".." in Path(rel).parts or f.resolve() != f
                or not f.is_relative_to(project) or f.is_relative_to(project/".3dpsx")):
            raise ValueError(f"Use local project files: {rel}")
        if f.is_file():
            with f.open("rb") as src:
                files[f.relative_to(project).as_posix()] = hashlib.file_digest(src, "sha256").hexdigest()
        else:
            files[rel] = None
    return files


def state_dir(project):
    path = project / ".3dpsx"
    if (not project.is_dir() or project.is_relative_to(ROOT) or path.resolve() != path
            or not (project / "project.godot").is_file()):
        raise ValueError("Use an existing Godot project outside the installation")
    return path


def latest(project):
    path = state_dir(project)
    item = max(path.glob("[0-9]"*8 + ".json"), default=None)
    if not item:
        return {"revision": 0, "approved": [], "open": [], "modules": {}, "files": {}}
    if item.resolve() != item:
        raise ValueError("Linked checkpoint")
    note = json.loads(item.read_text("utf-8"))
    if note["format"] != 1 or note["revision"] != int(item.stem):
        raise ValueError(f"Unexpected checkpoint or revision: {item.name}")
    return note


def load(project):
    data = latest(project)
    if not data["revision"]:
        return {"revision": 0, "status": "no checkpoint"}
    current = snapshot(project, [*data["files"], *watched(project)])
    stored = data.pop("files")
    data["changed"] = [k for k,v in stored.items() if v != current[k]]
    data["new"] = sorted(set(current) - set(stored))
    data["versions_changed"] = {}
    for name, version in data["modules"].items():
        try:
            new = resolve([name])[name]["version"]
        except (ValueError, OSError):
            new = "unavailable"
        if version != new:
            data["versions_changed"][name] = new
    return data


def save(project, *, revision, modules, done, next_step, approved=None, issues=None, track=None):
    old = latest(project)
    if old["revision"] != revision:
        raise ValueError(f"Revision changed to {old['revision']}. Resume before saving")
    if not modules:
        raise ValueError("List the modules used in this step")
    approved = old["approved"] if approved is None else approved
    issues = old["open"] if issues is None else issues
    if len(approved) + len(issues) > 24 or any(not text.strip() or len(text)>500
                                             for text in [done, next_step, *approved, *issues]):
        raise ValueError("Keep each note to 1–500 characters and use at most 24 active notes")
    if track is None:
        track = [k for k in old["files"] if not automatic(k) or (project/k).is_file()]
    files = snapshot(project, [*track, *watched(project)])
    if sum(not automatic(k) for k in files)>32 or None in files.values():
        raise ValueError("Check tracked files. Use up to 32 existing project files")
    versions = dict(old["modules"])
    versions.update({k:v["version"] for k,v in resolve(["core", *modules]).items()})
    new = dict(format=1, revision=revision+1, utc=datetime.now(timezone.utc).isoformat(),
               done=done, next=next_step, approved=approved, open=issues, modules=versions, files=files)
    folder = state_dir(project)
    folder.mkdir(exist_ok=True)
    dest = folder / f"{revision+1:08d}.json"
    with tempfile.NamedTemporaryFile(dir=folder, delete=False, mode="w", encoding="utf-8") as tmp:
        json.dump(new, tmp, indent=2, ensure_ascii=False)
    source = Path(tmp.name)
    try:
        if os.name == "nt":
            source.rename(dest)
        else:
            os.link(source, dest)
    finally:
        source.unlink(missing_ok=True)
    return {"revision":revision+1, "saved":dest.name, "next":next_step}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--revision", type=int)
    parser.add_argument("--modules", nargs="+")
    parser.add_argument("--done")
    parser.add_argument("--next", dest="next_step")
    parser.add_argument("--approved", nargs="*")
    parser.add_argument("--open", dest="issues", nargs="*")
    parser.add_argument("--track", nargs="*")
    args = vars(parser.parse_args())
    project = args.pop("project").resolve(strict=True)
    if all(v is None for v in args.values()):
        return load(project)
    if any(args[k] is None for k in ("revision","modules","done","next_step")):
        parser.error("Save requires --revision, --modules, --done and --next")
    return save(project, **args)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        print(json.dumps(main(), indent=2, ensure_ascii=False))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        sys.exit(f"checkpoint: {exc}")
