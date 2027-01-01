"""Check profile round-trip and all poses of a trusted native studio project on a copy."""
import argparse
import json
from pathlib import Path
import re
import shutil
import sys
from zipfile import ZipFile

from probe import HERE, ROOT, cast, check_take, gd, need, transfer
import rig_schema


FIELDS = ("chest", "waist", "hips", "depth", "arms", "width", "jaw", "nose",
          "eyes", "spacing", "smile", "brow")
VALUES = (-100, 100, 21, -13, 0, -1, 1, 82, -75, 46, -38, 93)
EXCHANGE = {".glb", ".gltf"}
OFFLINE = "ERROR: Failed to read the root certificate store."


def inventory(project):
    files = {}
    for path in transfer.members(project):
        need(path.suffix.lower() not in EXCHANGE, f"Unexpected exchange model: {path}")
        files[path.relative_to(project)] = transfer.sha(path)
    return files


def html_payload(path):
    page = path.read_text(encoding="utf-8")
    contents = re.findall(r'<script type="application/json" id="payload">(.*?)</script>', page, re.S)
    need(len(contents) == 1, f"Expected one editor payload: {path}")
    return json.loads(contents[0])


def actor_probe(project, qa, binary, env, actor, phase):
    log = gd.run([binary, "--headless", "--path", project, "--log-file", qa / f"{phase}.log",
                  "--audio-driver", "Dummy", "--quit-after", "30", "--script",
                  HERE.with_suffix(".gd").as_posix(), "--", actor, f"cast/{actor}", "read"],
                 project, timeout=120, env=env).replace(OFFLINE, "")
    marker = "PROBE_OK "
    results = [line[len(marker):] for line in log.splitlines() if line.startswith(marker)]
    need(len(results) == 1 and "ERROR:" not in log, f"{phase}: {log[-3200:]}")
    return json.loads(results[0])


def check(project, qa, expected_actor=None):
    project = project.resolve(strict=True)
    qa = qa.resolve()
    need(not qa.is_relative_to(project) and not qa.is_relative_to(ROOT),
         "Use a new QA directory outside the project and skill")
    take = cast.read(project / "take.json")
    roles = take["actors"]
    need(take["version"] == "0.1" and take["duration"] == 12 and take["fps"] == 30
         and len(roles) == 1 and roles[0]["id"] == "lead"
         and [event["clip"] for event in roles[0]["clips"]] == list(rig_schema.CLIPS),
         "Expected the 12 s, 30 fps lead take with all five RIG-32 clips")
    actor = cast.valid_id(roles[0]["cast"])
    need(expected_actor is None or actor == expected_actor, f"Unexpected lead cast ID: {actor}")
    bank = cast.read(project / "cast.json")
    need(set(bank) == {actor} and bank[actor]["ref"] == "native", "Expected one native actor")
    cast.verify(project, {}, roles)
    before_files = inventory(project)
    seed = Path("source") / actor / "base.gdseed"
    profile = Path("cast") / actor / "profile.tres"
    with ZipFile(project / seed) as archive:
        info = json.loads(archive.read("info"))
    names = list(rig_schema.NAMES)
    parents = [names.index(name) if name is not None else -1 for name in rig_schema.PARENT.values()]
    need(info["names"] == names and info["parents"] == parents, "Noncanonical RIG-32 hierarchy")

    qa.mkdir(parents=True, exist_ok=False)
    copy = qa / "copy"
    for path in before_files:
        dest = copy / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(project / path, dest)
    need(inventory(copy) == before_files, "Project copy differs")

    binary, engine = gd.engine()
    env = gd.profile_env(qa)
    env["GODOT4"] = binary
    initial_summary, initial_frames = check_take(copy, qa / "before.json", env)
    baseline = actor_probe(copy, qa, binary, env, actor, "baseline")
    need(baseline["before"] == baseline["applied"], "Initial profile is not applied to the actor")
    audit = baseline["audit"]
    need(audit["bones"] == audit["weighted"] == 32 and audit["shapes"] == 12
         and audit["clips"] == list(rig_schema.CLIPS), "Unexpected loaded actor resources")
    original = html_payload(copy / f"{actor}.html")
    document = {"format": "gd-3d-profile/1", "actor": actor, "seed_sha256": before_files[seed]}
    need(all(original["profile"].get(k) == v for k, v in document.items()),
         "Initial HTML belongs to different actor or seed")

    values = dict(zip(FIELDS, VALUES, strict=True))
    if baseline["before"] == values:
        values = {key: -value for key, value in values.items()}
    document["values"] = values
    profile_json = qa / "profile.json"
    cast.write(profile_json, document)

    def web_cli(flag, path):
        return json.loads(gd.run([sys.executable, "-B", ROOT / "scripts/web_profile.py", copy,
                                  actor, flag, path], ROOT, timeout=180, env=env))

    applied = web_cli("--apply", profile_json)
    need(applied == {"actor": actor, "verified": True, "values": values}, "CLI changed values")
    html = qa / f"{actor}.html"
    exported = web_cli("--out", html)
    payload = html_payload(html)
    need(exported["profile"] == payload["profile"] == document and payload["meta"]["values"] == values,
         "Saved profile differs from its HTML export")
    need(payload["blobs"] == original["blobs"], "HTML export changed the mesh, shapes or atlas")

    edited = actor_probe(copy, qa, binary, env, actor, "edited")
    need(edited == dict(baseline, before=values, applied=values),
         "Loaded profile, skin weights, shapes, animation or 360 full poses differ")
    after_summary, after_frames = check_take(copy, qa / "after.json", env)
    need(initial_frames == after_frames, "Stage pose samples changed after profile edit")
    cast.verify(copy, {}, roles)
    after_files = inventory(copy)
    need(after_files.keys() == before_files.keys()
         and {path for path in before_files if before_files[path] != after_files[path]} == {profile},
         "A project file other than the profile changed")
    need(inventory(project) == before_files, "Original project changed during audit")
    report = dict(ok=True, actor=actor, engine=engine, format=bank[actor]["format"], role="lead",
                  fps=30, duration=12, frames=len(after_frames), joints_per_frame=audit["bones"],
                  clips=audit["clips"], audit=audit, values=values, seed_sha256=before_files[seed],
                  weights_sha256=edited["weights_sha256"], poses_sha256=edited["poses_sha256"],
                  profile_sha256=after_files[profile], unchanged_files=len(before_files) - 1,
                  glb_files=0, stage=dict(before=initial_summary, after=after_summary))
    dest = qa / "report.json"
    cast.write(dest, report)
    return {"ok": True, "actor": actor, "poses": len(after_frames), "report": str(dest)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("qa", type=Path)
    parser.add_argument("--actor", help="Verify the expected cast ID as well as the lead role")
    args = parser.parse_args()
    print(json.dumps(check(args.project, args.qa, args.actor)))
