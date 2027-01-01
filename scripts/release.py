"""Check module ownership and version bumps against a local Git revision."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from route import ROOT, names, resolve


def owner(path, modules):
    if path.startswith("modules/") and path.endswith(".json"):
        return Path(path).stem
    matches = [(pattern, key) for key, row in modules.items() for pattern in row["owns"]
               if Path(path).match(pattern) and len(Path(path).parts)==len(Path(pattern).parts)]
    if not matches:
        raise ValueError(f"Unowned module file: {path}")
    keys = {key for _,key in matches}
    if len(keys) != 1:
        raise ValueError(f"Ambiguous ownership for {path}: {sorted(keys)}")
    return keys.pop()


def affected(changed, modules):
    impacted = set(changed)
    while True:
        extra = {k for k,v in modules.items() if impacted.intersection(v["requires"])}
        if not extra - impacted:
            return sorted(impacted)
        impacted |= extra


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True,
                          encoding="utf-8").stdout


def verify_bumps(changed, old, modules):
    for key in changed:
        if key not in modules:
            raise ValueError(f"Deleted module requires explicit migration: {key}")
        if key in old:
            previous = tuple(map(int, old[key]["version"].split(".")))
            current = tuple(map(int, modules[key]["version"].split(".")))
            if current <= previous:
                raise ValueError(f"Bump modules/{key}.json above {old[key]['version']}")


def release(since=None):
    modules = resolve(names())
    for name, row in modules.items():
        for pattern in row["owns"]:
            if not any(p.is_file() for p in ROOT.glob(pattern)):
                raise ValueError(f"{name}: missing {pattern}")
    for folder in ("assets","scripts","modules","schemas","references","tests","recipes","examples","agents"):
        for path in (ROOT/folder).rglob("*"):
            if (path.is_file() and not {".godot","__pycache__"}.intersection(path.parts)
                    and path.suffix not in (".pyc",".uid",".import")):
                owner(path.relative_to(ROOT).as_posix(), modules)
    report = {"versions":{k:v["version"] for k,v in modules.items()}}
    if since:
        base = git("rev-parse", "--verify", "--end-of-options", since+"^{commit}").strip()
        changes = set(git("diff","--name-only","--no-renames","-z",base,"--").split("\0"))
        changes.update(git("ls-files","--others","--exclude-standard","-z").split("\0"))
        old = {Path(path).stem:json.loads(git("show", f"{base}:{path}"))
               for path in git("ls-tree","-r","--name-only",base,"modules").splitlines()
               if path.endswith(".json")}
        if not old:
            raise ValueError("Use a baseline with modules/*.json")
        changed = set()
        for p in changes - {"","README.md","HANDOFF.md",".gitignore",".gitattributes"}:
            if p.startswith(".github/"):
                continue
            changed.add(owner(p, modules if (ROOT/p).exists() else old))
        verify_bumps(changed, old, modules)
        report.update(changed=sorted(changed), retest=affected(changed, modules))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", help="Git baseline, e.g. HEAD for uncommitted edits")
    try:
        print(json.dumps(release(parser.parse_args().since), indent=2))
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"release: {exc}")
