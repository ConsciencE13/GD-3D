"""Reproduce a two-body support/grip regression with two serial Godot check runs."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from cast import read, sha, write
from contacts import analyze
from motion_fit import fit
from timeline import need


def make_take(take):
    # The grip and cross-body pose use the same angles on both rigs initially.
    keys = {
        "Arm.R": ([2,38,9], [8,62,23]),
        "Forearm.R": ([0,46,2], [14,73,42]),
        "Arm.L": ([0,0,0], [16,-52,-25]),
        "Forearm.L": ([0,0,0], [14,-45,-38]),
        "Hand.R": ([-8,4,5], [0,0,0]),
        "Thumb.R": ([5,-30,20], [0,0,0]),
        "Index.R": ([0,0,48], [0,0,0]),
        "Middle.R": ([0,0,55], [0,0,0]),
        "Ring.R": ([0,0,60], [0,0,0]),
        "Little.R": ([0,0,64], [0,0,0]),
    }
    bones = {k: [[1.32,0,0,0], [1.76,*a], [2.12,*a], [2.56,*b], [2.96,*b], [3.4,0,0,0]]
             for k, (a,b) in keys.items()}
    clips = [dict(at=0, clip="Walk_In_Place"), dict(at=1.12, clip="Stand", speed=0, fade=.16),
             dict(at=3.48, clip="Hand_Signal", loop=False, fade=.16)]
    times = [0, .36, .44, .52, .60, .64, .92, 1, 1.08, 1.12, 1.36]
    actors = [dict(id=role, cast=role, path=[[t,x,0,1.2*min(0,t-1.12),0] for t in times],
                   clips=clips, bones=bones) for role, x in [("lead",-.55), ("visitor",.55)]]
    shots = [dict(at=t, eye=[x,1.28,3.8], aim=[0,.9,0], fov=37)
             for t, x in [(0,-1), (.401,1), (1.97,-1), (2.8,1), (5.01,-1)]]
    return dict(take, actors=actors, fps=25, duration=7.08, shots=shots)


def godot(*args):
    subprocess.run([sys.executable, "-B", "scripts/gd.py", *args], cwd=ROOT, check=True)


def check(project, plan):
    poses = project.parent / (project.name + "-poses.json")
    godot("check", project, "--out", poses)
    take, data = read(project / "take.json"), read(poses)
    report = analyze(take, data, plan, take_sha256=sha(project / "take.json"))
    need(report["take_sha256"], "Expected take fingerprint from Godot check")
    write(project.parent / (project.name + "-report.json"), report)
    need(report["frames"] == 177 and report["fps"] == 25, "Time grid changed")
    pairs = {(x["before"], x["after"]) for x in report["boundaries"]}
    need(pairs == {(10,11), (27,28), (49,50), (69,70), (86,87), (125,126)}, "Cut sides")
    for actor in take["actors"]:
        points = [row["actors"][actor["id"]] for row in data["frames"]]
        for i in range(64, 75):
            p = points[i]
            need(p["Hand.L"][0] < p["Hips"][0] < p["Hand.R"][0]
                 and p["Hand.R"][1] - p["Hand.L"][1] > .08, "Crossed wrist pose")
        need(points[126]["Hand.L"][1] > max(points[86]["Hand.L"][1],
                                           points[176]["Hand.L"][1]) + .4, "Gesture arc")
    return take, data, report


def probe(dest):
    dest = dest.resolve()
    need(not dest.is_relative_to(ROOT), "Use a new folder outside this kit")
    dest.mkdir(parents=True, exist_ok=False)
    original, fixed = dest / "original", dest / "fixed"
    godot("init", original, "--set", "studio", "--ref", "mira")
    godot("cast", original, "visitor", "--model", ROOT / "assets/pair/kate/kate.glb")
    write(original / "take.json", make_take(read(original / "take.json")))
    plan = read(ROOT / "recipes/contacts.json")
    take, data, before = check(original, plan)
    draft, changes = fit(take, data, before, .08)
    need(changes, "Expected path adjustments")
    # A separate, body-specific correction. The path solver never touches the arms.
    bones = draft["actors"][1]["bones"]
    for i in (1, 2):
        bones["Arm.R"][i][1:] = [-2,50,13]
        bones["Forearm.R"][i][1:] = [0,27,0]
    shutil.copytree(original, fixed)
    write(fixed / "take.json", draft)
    _, _, after = check(fixed, plan)
    peaks = {old["id"]: [old["peak_m"], new["peak_m"]]
             for old, new in zip(before["contacts"], after["contacts"], strict=True)}
    need(peaks["visitor-grip"][0] > .04 and all(a > b for k, (a,b) in peaks.items()
                                                if k != "lead-grip"), "Expected measured misses")
    need(after["ok"], f"Residual error {peaks}")
    return dict(engine=after["engine"], frames=after["frames"], peaks_m=peaks)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path)
    print(json.dumps(probe(ap.parse_args().out), indent=2))
