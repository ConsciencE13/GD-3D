"""Check module ownership, build a .skill package and unpack it into a working copy."""
import argparse
import ast
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

from route import ROOT, missing, names, resolve

# claude.ai refuses a skill ZIP with over 200 entries or a nested ZIP (an .npz is one).
# The Skills API accepts up to 30 MB before compression.
MAX_FILES, MAX_BYTES = 200, 30_000_000
# The old catalogue and the two-sheet patrol example. No other route opens them.
OMIT = ("assets/cast/mira.glb", "assets/cast/beach_girl.glb", "assets/cast/patrol.glb",
        "assets/cast/vibeman.glb", "examples/body.png", "examples/head.png", "examples/duty.png")
PAYLOAD = "payload.tar.xz"
FOLDERS = ("agents", "assets", "examples", "modules", "recipes", "references", "schemas", "scripts", "subskills", "tests")
PAGES = ("SKILL.md", "README.md", "CONTEXT.md", "PLAN.md", "CHANGELOG.md", "HANDOFF.md", "AGENTS.md", "CLAUDE.md", "VERSION", "requirements.txt")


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


def imports():
    """Кто кого импортирует или запускает по имени файла: {скрипт: {скрипты}}."""
    files = {p.relative_to(ROOT).as_posix(): p for p in (ROOT/"scripts").rglob("*.py")}
    graph = {}
    for key, path in files.items():
        used = set()
        for node in ast.walk(ast.parse(path.read_text("utf-8-sig"))):   # и импорты внутри функций
            if isinstance(node, ast.Import):
                used.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                used.update([base, *(f"{base}.{alias.name}".strip(".") for alias in node.names)])
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.endswith(".py"):
                used.add(node.value.removeprefix("scripts/")[:-3])
        hits = set()
        for name in filter(None, used):
            near = (f"{base}/{name.replace('.', '/')}.py" for base in (key.rsplit("/", 1)[0], "scripts"))
            hits.update([hit] if (hit := next((n for n in near if n in files), None)) else [])
        graph[key] = hits - {key}
    return graph


def affected(changed, modules):
    """Что перепроверить: модули, которые требуют изменённые по карточке или берут их код.
    Настоящие связи образуют кольцо, поэтому в requires их не пишут, а считают здесь."""
    graph = imports()
    owners = {key: owner(key, modules) for key in graph}
    impacted = set(changed)
    hit = {key for key,name in owners.items() if name in impacted}
    while True:
        users = {k for k,v in modules.items() if impacted.intersection(v["requires"])} - impacted
        more = {key for key,used in graph.items() if used & hit or owners[key] in users} - hit
        if not users and not more:
            return sorted(impacted)
        hit |= more
        impacted |= users | {owners[key] for key in more}


def git(*args):
    try:
        return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True,
                              encoding="utf-8", errors="replace").stdout
    except FileNotFoundError as exc:
        raise ValueError("--since: не найдена программа git") from exc
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"--since работает в репозитории Git, где есть такая точка отсчёта. git ответил: "
                         f"{exc.stderr.strip().splitlines()[-1] if exc.stderr.strip() else exc.returncode}") from exc


def verify_bumps(changed, old, modules):
    for key in changed:
        if key not in modules:
            raise ValueError(f"Deleted module requires explicit migration: {key}")
        if key in old:
            previous = tuple(map(int, old[key]["version"].split(".")))
            current = tuple(map(int, modules[key]["version"].split(".")))
            if current <= previous:
                raise ValueError(f"Bump modules/{key}.json above {old[key]['version']}")


def sources():
    """Shipped files, without caches and editor leftovers."""
    yield from PAGES
    for folder in FOLDERS:
        for path in sorted((ROOT/folder).rglob("*")):
            if (path.is_file() and not {".godot","__pycache__"}.intersection(path.parts)
                    and path.suffix not in (".pyc",".uid",".import",".part")):
                yield path.relative_to(ROOT).as_posix()


def frontmatter(path="SKILL.md"):
    text = (ROOT/path).read_text("utf-8")
    head = re.match(r'---\nname: ([a-z0-9-]{1,64})\ndescription: "([^"<>\n]{1,1024})"\n---\n', text)
    if not head:
        raise ValueError(f"{path}: expected name and a quoted description up to 1024 characters without angle brackets")
    return head.groups()


def pack(out):
    """Small assets, examples, tests and the maintainer's notes travel in one tar. Manuals and scripts stay readable."""
    out = Path(out).resolve()
    if out.exists() or out.is_relative_to(ROOT):
        raise ValueError(f"Нужен новый файл вне репозитория: {out}")
    release()
    name = frontmatter()[0]
    if (ROOT/PAYLOAD).exists():
        raise ValueError("Собирай пакет из репозитория или рабочей копии")
    everything = list(sources())
    data = {key: (ROOT/key).read_bytes() for key in everything if key not in OMIT}
    inner = [key for key in data if key.split("/")[0] in ("agents","assets","examples","subskills","tests","PLAN.md","HANDOFF.md")
             and len(data[key]) < 400_000]
    record = dict(version=data["VERSION"].decode().strip(), omitted=sorted(OMIT),
                  files={key: hashlib.sha256(raw).hexdigest() for key,raw in data.items()})
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:xz") as tar:
        for key in inner:
            item = tarfile.TarInfo(key)
            item.size = len(data[key])
            item.mtime = 1767225600  # ZIP, and so gd.py pack, rejects dates before 1980.
            tar.addfile(item, io.BytesIO(data[key]))
    outer = {key: raw for key,raw in data.items() if key not in inner}
    outer[PAYLOAD] = stream.getvalue()
    outer["PACK.json"] = (json.dumps(record, indent=1)+"\n").encode()
    size = sum(map(len, outer.values()))
    if len(outer) > MAX_FILES or size > MAX_BYTES:
        raise ValueError(f"Пакет не примут: файлов {len(outer)} из {MAX_FILES}, байт {size} из {MAX_BYTES}")
    if nested := [key for key,raw in outer.items() if raw[:4] == b"PK\3\4"]:
        raise ValueError(f"Вложенный ZIP не примут: {nested}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for key in sorted(outer):
            archive.writestr(f"{name}/{key}", outer[key])
    return dict(package=str(out), files=len(outer), packed_inside=len(inner), bytes=out.stat().st_size,
                unpacked_bytes=size, omitted=sorted(OMIT))


def plugin(out):
    """Основной навык и подскилы одним плагином: /gd-3d:gd-3d и /gd-3d:ИМЯ. Папка готова к установке."""
    out = Path(out).resolve()
    if out.exists() or out.is_relative_to(ROOT):
        raise ValueError(f"Нужна новая папка вне репозитория: {out}")
    name, about = frontmatter()
    subs = sorted(p.parent for p in (ROOT/"subskills").glob("*/SKILL.md"))
    for folder in subs:
        if frontmatter(folder.relative_to(ROOT)/"SKILL.md")[0] != folder.name:
            raise ValueError(f"Имя подскила и папки расходятся: {folder.name}")
    with tempfile.TemporaryDirectory() as temp:
        report = pack(Path(temp)/"main.skill")
        with zipfile.ZipFile(report["package"]) as archive:
            archive.extractall(out/"skills")
    for folder in subs:
        shutil.copytree(folder, out/"skills"/folder.name)
    if (ROOT/"agents").is_dir():
        shutil.copytree(ROOT/"agents", out/"agents")
    version = ((ROOT/"VERSION").read_text("utf-8").strip()+".0.0").split(".")[:3]
    (out/".claude-plugin").mkdir()
    (out/".claude-plugin/plugin.json").write_text(json.dumps(dict(name=name, version=".".join(version), description=about),
                                                             ensure_ascii=False, indent=1)+"\n", "utf-8")
    return dict(plugin=str(out), skills=[f"/{name}:{s}" for s in (name, *(f.name for f in subs))],
                files=sum(p.is_file() for p in out.rglob("*")))


def setup(dest):
    """Create a writable working copy. The installed skill may be read-only."""
    dest = Path(dest).resolve()
    if dest.exists() or dest.is_relative_to(ROOT):
        raise ValueError(f"Нужна новая папка вне навыка: {dest}")
    record = ROOT/"PACK.json"
    expected = json.loads(record.read_text("utf-8"))["files"] if record.is_file() else {}
    bundled = (ROOT/PAYLOAD).is_file()
    for key in [*([] if bundled else sources()), *(key for key in expected if bundled and (ROOT/key).is_file())]:
        (dest/key).parent.mkdir(parents=True, exist_ok=True)
        # copyfile drops the read-only mode of an installed skill.
        shutil.copyfile(ROOT/key, dest/key)
    if record.is_file() and bundled:
        shutil.copyfile(record, dest/record.name)
    elif record.is_file():
        # Запись рабочей копии осталась от давней сборки. Дальше идёт только то, чего в папке и правда нет.
        left = [name for name in json.loads(record.read_text("utf-8"))["omitted"] if not (dest/name).is_file()]
        fresh = dict(version=(dest/"VERSION").read_text("utf-8").strip(), omitted=left, files={})
        (dest/record.name).write_text(json.dumps(fresh, indent=1)+"\n", "utf-8")
    if bundled:
        with tarfile.open(ROOT/PAYLOAD) as tar:
            tar.extractall(dest, filter="data")
    damaged = [key for key,digest in expected.items() if not (dest/key).is_file()
               or hashlib.sha256((dest/key).read_bytes()).hexdigest() != digest]
    if bundled and damaged:
        shutil.rmtree(dest)
        raise ValueError(f"Пакет повреждён: {damaged[:5]}")
    return dict(workspace=str(dest), files=sum(p.is_file() for p in dest.rglob("*")))


def release(since=None):
    modules = resolve(names())
    for name, row in modules.items():
        if absent := missing(row):
            raise ValueError(f"{name}: missing {', '.join(absent)}")
    for folder in ("assets","scripts","modules","schemas","references","tests","recipes","examples","agents","subskills"):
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
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    job = parser.add_mutually_exclusive_group()
    job.add_argument("--since", help="Git baseline, e.g. HEAD for uncommitted edits")
    job.add_argument("--pack", metavar="FILE.skill", help="Собрать пакет для Claude")
    job.add_argument("--plugin", metavar="DIR", help="Собрать папку плагина: навык и подскилы")
    job.add_argument("--setup", metavar="DIR", help="Создать рабочую копию навыка с правом записи")
    args = parser.parse_args()
    try:
        result = pack(args.pack) if args.pack else plugin(args.plugin) if args.plugin else setup(args.setup) if args.setup else release(args.since)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (ValueError, KeyError, OSError, tarfile.TarError, subprocess.CalledProcessError) as exc:
        sys.exit(f"release: {exc}")
