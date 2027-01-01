"""Check a trusted, generated native project in a new QA directory, without editing the input."""
import argparse
import json
from pathlib import Path
import shutil
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve()
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import cast
import gd
import transfer
from timeline import need


def check_take(root, output, env):
    log = gd.run([sys.executable, "-B", "scripts/gd.py", "check", root, "--out", output],
                 ROOT, timeout=180, env=env)
    summary = json.loads(log)
    poses = cast.read(output)
    need(summary["frames"] == len(poses["frames"]) == 360 and summary["actors"] == 1,
         "Expected 360 samples of one actor")
    need(all(abs(frame["t"] - i/30) < 1e-5 for i, frame in enumerate(poses["frames"])),
         "Unexpected frame times")
    need(poses["take_sha256"] == cast.sha(root/"take.json"), "Wrong take")
    return summary, poses["frames"]


def tamper(root, alias, actors):
    """Corrupt one byte only on the test copy. Never run modified resources."""
    path = root/"cast"/alias/"motion.res"
    data = path.read_bytes()
    try:
        path.write_bytes(bytes([data[0] ^ 1]) + data[1:])
        for check in (lambda: cast.verify(root, {}, actors),
                      lambda: transfer.pack(root, root.parent/"tampered.zip")):
            try:
                check()
            except ValueError as error:
                need("Changed native resource" in str(error) and path.name in str(error), str(error))
            else:
                raise ValueError("Modified motion library was accepted")
    finally:
        path.write_bytes(data)
    cast.verify(root, {}, actors)


def probe(project, qa):
    project = project.resolve(strict=True)
    qa = qa.resolve()
    need(not qa.is_relative_to(project) and not qa.is_relative_to(ROOT),
         "Use a new QA directory outside both project and kit")
    take = cast.read(project/"take.json")
    roles = take["actors"]
    need(take["version"] == "0.1" and take["duration"] == 12 and take["fps"] == 30
         and len(roles) == 1 and [e["clip"] for e in roles[0]["clips"]] == list(cast.CLIPS),
         "Expected a 12 s, 30 fps native take with the five RIG-32 clips")
    alias = cast.valid_id(roles[0]["cast"])
    bank = cast.read(project/"cast.json")
    need(set(bank) == {alias} and bank[alias]["ref"] == "native", "Expected one native actor")
    cast.verify(project, {}, roles)
    qa.mkdir(parents=True, exist_ok=False)
    root, restored = qa/"copy", qa/"restored"
    for file in transfer.members(project):
        need(file.suffix.lower() not in {".glb", ".gltf"}, f"Unexpected exchange file: {file}")
        target = root/file.relative_to(project)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, target)
    need(not (root/"variants/repeat").exists(), "Expected a free repeat variant")
    binary, version = gd.engine()
    env = gd.profile_env(qa)
    env["GODOT4"] = binary

    def run(folder, phase, script, *args, marker="PROBE_OK "):
        log = gd.run([binary, "--headless", "--path", folder, "--log-file", qa/(phase+".log"),
                      "--audio-driver", "Dummy", "--quit-after", "30", "--script", script, "--", *args],
                     folder, timeout=120, env=env)
        log = log.replace("ERROR: Failed to read the root certificate store.", "")
        rows = [s[len(marker):] for s in log.splitlines() if s.startswith(marker)]
        need(len(rows) == 1 and "ERROR:" not in log, f"{phase}: {log[-3200:]}")
        return json.loads(rows[0])

    script = HERE.with_suffix(".gd").as_posix()
    model = f"cast/{alias}"
    initial, frames = check_take(root, qa/"before.json", env)
    controls = run(root, "controls", HERE.with_name("editor.gd").as_posix())
    edited = run(root, "edit", script, alias, model, "edit")
    before, applied = edited["before"], edited["applied"]
    need(applied.keys() == before.keys() and
         {k for k in before if before[k] != applied[k]} == {"chest", "jaw"},
         "Expected isolated body and face edits")
    expected = dict(edited, before=applied)
    need(run(root, "reload", script, alias, model, "read") == expected,
         "Edited profile or actor changed after a fresh launch")
    tamper(root, alias, roles)

    # Archive only the edited actor. The repeat build must not supply any missing resource.
    archive = qa/"project.zip"
    built = transfer.pack(root, archive)
    verified = transfer.verify_pack(archive)
    need(verified["verified"] and verified["sha256"] == built["sha256"], "Unverified archive")
    with ZipFile(archive) as z:
        z.extractall(restored)
    need(not any(p.suffix.lower() in {".gltf", ".glb"} for p in restored.rglob("*")),
         "An exchange file was packed")
    playback, replay = check_take(restored, qa/"restored.json", env)
    need(frames == replay, "Pose report changed after transfer")
    need(run(restored, "unpacked", script, alias, model, "read") == expected,
         "Restored actor differs from the edited one")

    rebuilt = run(root, "build", "res://native/build.gd", alias, "repeat", marker="NATIVE_OK ")
    need(rebuilt == edited["audit"], "Rebuild audit differs from the original")
    need(run(root, "repeat", script, alias, "variants/repeat", "read") == expected,
         "Rebuilt actor, shapes or profile differ from the edited one")
    report = dict(ok=True, engine=version, actor=alias, fps=30, initial=initial, restored=playback, controls=controls,
                  edited=edited, rebuilt=rebuilt, archive=verified, matched_poses=len(replay),
                  reloaded=True, repeat_shapes_match=True, tamper_rejected=["verify", "pack"],
                  glb_files=0, seed_sha256=bank[alias]["source"]["base.gdseed"])
    cast.write(qa/"report.json", report)
    return {"ok": True, "report": str(qa/"report.json"), "poses": len(replay)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("qa", type=Path)
    args = parser.parse_args()
    print(json.dumps(probe(args.project, args.qa)))
