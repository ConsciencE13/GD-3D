#!/usr/bin/env python3
"""Audit PROJECT/cast/{solo,duty}.glb via Godot and write a new JSON report.
Usage: python -B scripts/audit_pair.py ABSOLUTE_PROJECT NEW_JSON
No catalogue, model generator or graphics driver is invoked.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
SCRIPTS = ROOT
sys.path.insert(0, str(SCRIPTS))
import numpy as np
import cast
import gd
from audit_rig import Rig, check, peak, compare_clip, SAMPLES, TOLERANCE
from pair_rig import RIG_SHA256

NAMES = ('solo', 'duty')
OFFLINE = 'ERROR: Failed to read the root certificate store.'


def godot_binary():
    override = os.getenv('GODOT4') or os.getenv('GODOT')
    local = Path(os.environ.get('LOCALAPPDATA', '.')) / 'Programs/Godot/4.6.3/Godot_v4.6.3-stable_win64_console.exe'
    path = override or (str(local) if local.is_file() else None) or shutil.which('godot4') or shutil.which('godot')
    check(path, 'Set GODOT4 to the Godot console executable')
    return path


def probe(project, root, bank):
    (root / 'project.godot').write_text('config_version=5\n', encoding='ascii')
    for script in ('rig.gd', 'keys.gd', 'drive.gd'):
        check(cast.sha(project / script) == cast.sha(gd.TEMPLATE / script), 'Runtime differs from template: '+script)
        shutil.copyfile(gd.TEMPLATE / script, root / script)
    code = (SCRIPTS / 'rig_probe.gd').read_text(encoding='utf8')
    code, edits = re.subn(r'^const MODELS := .*$', 'const MODELS := '+json.dumps(NAMES), code, flags=re.M)
    check(edits == 1, 'Unexpected probe format')
    (root / 'rig_probe.gd').write_text(code, encoding='utf8')
    for name in NAMES:
        dest = root / (name+'.glb')
        shutil.copyfile(project / 'cast' / dest.name, dest)
        check(cast.sha(dest) == bank[name]['sha256'], 'Changed during copy: '+name)
    env = os.environ.copy()
    for key in ('APPDATA', 'LOCALAPPDATA', 'TMP', 'TEMP'):
        folder = root / key
        folder.mkdir()
        (folder/'write-check').write_bytes(b'OK')
        env[key] = str(folder)
    command = [godot_binary(), '--headless', '--path', root, '--log-file', root / 'probe.log',
               '--audio-driver', 'Dummy', '--quit-after', '5', '--script', 'res://rig_probe.gd']
    log = gd.run(command, root, timeout=120, env=env)
    check('RIG_AUDIT_OK' in log and not re.search(r'(?mi)^(SCRIPT ERROR|SHADER ERROR|ERROR):',
                                                log.replace(OFFLINE, '')), log[-2200:])
    return [OFFLINE] if OFFLINE in log else []


def step_metrics(rig, poses, ids, weights, seconds, limit):
    """Per-foot signed minima of vertices skinned by the boot and toe joints."""
    rows = {}
    for side in ('R', 'L'):
        bones = [rig.names.index(j+'.'+side) for j in ('Boot', 'Toe')]
        used = (np.isin(ids, bones) & (weights > 0)).any(1)
        check(used.any(), 'No foot geometry on '+side)
        points = np.column_stack((rig.p[used], np.ones(used.sum())))
        height = np.zeros((len(poses), len(points)))
        for joint in np.unique(ids[used]):
            w = (weights[used]*(ids[used] == joint)).sum(1)
            if w.any():
                height += np.einsum('ti,vi->tv', poses[:, joint, 1], points*w[:, None])
        rows[side] = height.min(1)*1000
    y = np.minimum(rows['R'], rows['L'])
    t = np.linspace(0, seconds, len(y))
    return dict(min_mm=float(y.min()), max_mm=float(y.max()), worst_time_s=float(t[np.abs(y).argmax()]),
                out_of_tolerance=int(np.count_nonzero(abs(y)>=limit)), limit_mm=limit,
                feet={k:dict(min_mm=float(v.min()), max_mm=float(v.max()),
                             grounded_samples=int(np.sum(abs(v)<limit))) for k,v in rows.items()})


# Keep the runtime skin-slot mapping and winding checks from scripts/audit_rig.py.
def inspect(root, name, receipt):
    d = json.loads((root / (name+".json")).read_bytes())
    check(d["sha256"] == receipt["sha256"], "wrong input GLB")
    rig = Rig((root / (name+".glb")).read_bytes())
    check(rig.doc["extras"]["id"] == name, "wrong actor ID")
    check(set(rig.clips) == set(SAMPLES), "unexpected GLB clips")
    check(np.all(np.isfinite(rig.w)) and peak(rig.w.sum(1)-1) < 1e-6, "export weights")
    check(np.unique(rig.j[rig.w>0]).size == 32, "unweighted exported joints")
    check(peak(rig.world(rig.local) @ rig.inv - np.eye(4)) < 1e-6, "rest inverse")
    walk_keys = rig.verify_walk(d["walk_keys"])
    bones, binds = d["bones"], d["binds"]
    check(len(bones) == len(binds) == len(rig.names) == 32, "bone/bind count")
    bone_ids = np.asarray([rig.names.index(x["name"]) for x in bones])
    bind_ids = bone_ids[[x["bone"] for x in binds]]
    check(sorted(bone_ids) == sorted(bind_ids) == list(range(32)), "bone/bind map")
    for i, bone in enumerate(bones):
        parent = bone["parent"]
        check((-1 if parent == -1 else bone_ids[parent]) == rig.parents[bone_ids[i]], bone["name"]+" parent")
    rest = np.array([b["rest"] for b in bones]).reshape(32, 3, 4)
    world = np.array([b["global_rest"] for b in bones]).reshape(32, 3, 4)
    inv = np.array([b["pose"] for b in binds]).reshape(32, 3, 4)
    err = [peak(rest-rig.local[bone_ids, :3]), peak(world-rig.world(rig.local)[bone_ids, :3]),
           peak(inv-rig.inv[bind_ids, :3])]
    check(max(err) < 1e-6, "rest/bind transform")
    for key in ("skeleton_global", "mesh_global"):
        check(peak(np.array(d[key]).reshape(3, 4)-np.eye(4)[:3]) < 1e-6, key)
    n = len(rig.p)
    check(d["vertices"] == n and d["indices"] == rig.f.size and d["slots"] == 4*n, "surface")
    check(sorted(d["animations"]) == sorted(SAMPLES) and
          {c["name"]: c["samples"] for c in d["clips"]} == SAMPLES, "clip set")
    with (root / (name+".bin")).open("rb") as f:
        p = np.fromfile(f, "<f4", n*3).reshape(n, 3)
        uv = np.fromfile(f, "<f4", n*2).reshape(n, 2)
        ids = np.fromfile(f, "<i4", n*4).reshape(n, 4)
        weights = np.fromfile(f, "<f4", n*4).reshape(n, 4).astype(float)
        faces = np.fromfile(f, "<i4", rig.f.size).reshape(-1, 3)[:, [0, 2, 1]]
        # The index stream fixes the correspondence even at UV seams and coincident vertices.
        check(ids.min() >= 0 and ids.max() < 32 and faces.min() >= 0 and faces.max() < n, "range")
        order = np.full(n, -1, int)
        order[rig.f] = faces
        check(np.unique(order).size == n and order.min() == 0 and np.array_equal(order[rig.f], faces),
              "triangle correspondence after reversing Godot winding")
        check(np.array_equal(p[order], rig.p) and np.array_equal(uv[order], rig.uv), "position or UV")
        ids, weights = bind_ids[ids[order]], weights[order]
        def dense(j, w):
            a = np.zeros((n, 32))
            np.add.at(a, (np.arange(n)[:, None], j), w)
            return a
        before, after = dense(rig.j, rig.w), dense(ids, weights)
        check(np.all(weights >= 0) and peak(after-before) <= 1/65535+1e-7, "joint weights")
        check(peak(weights.sum(1)-1) < 4/65535+1e-7, "weight sums")
        check(np.array_equal(np.sort(ids), np.sort(rig.j)), "JOINTS_0 multiset")
        report = dict(sha256=d["sha256"], weighted_joints=int(np.count_nonzero(after.any(0))),
                      godot=d["godot"], import_fps=d["fps"], walk_keys=walk_keys,
                      bones=len(bones), binds=len(binds), parents_checked=len(bones),
                      bone_to_gltf=bone_ids.tolist(), bind_to_gltf=bind_ids.tolist(),
                      rest_error=err[0], global_rest_error=err[1], inverse_bind_error=err[2],
                      vertices=n, triangles=len(faces), reordered_vertices=int((order != np.arange(n)).sum()),
                      changed_joint_slots=int((ids != rig.j).sum()), weight_max_error=peak(after-before),
                      min_weight_sum=float(weights.sum(1).min()), zeroed=int(((before > 0) & (after == 0)).sum()),
                      clips={})
        for info in d["clips"]:
            data = np.fromfile(f, "<f4", info["samples"]*32*12).reshape(info["samples"], 32, 3, 4)
            poses = data[:, np.argsort(bind_ids)]
            stats = compare_clip(rig, info, poses, ids, weights)
            if info["name"] == "Walk_In_Place":
                stats["step"] = step_metrics(rig, poses, ids, weights, info["length"], stats["floor_limit_mm"])
            report["clips"][info["name"]] = stats
        check(not f.read(1), "trailing bytes")
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('project', type=Path)
    ap.add_argument('out', type=Path)
    args = ap.parse_args()
    check(args.project.is_absolute(), 'Expected an absolute project path')
    check(not args.out.exists() and not args.out.is_symlink(), 'Use a new output file')
    project = args.project.resolve(strict=True)
    bank = cast.read(project / 'cast.json')
    cast.verify(project, {}, [dict(cast=k) for k in NAMES])
    for name in NAMES:
        check(bank[name]['ref'] == 'pair', 'Expected a pair actor: '+name)
        receipt = cast.read(project / 'pair' / name / 'report.json')
        check(receipt['rig_sha256'] == RIG_SHA256, 'Unexpected RIG-32 motion hash: '+name)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with gd.publish_dir(args.out.parent.resolve(), '.pair-audit-') as root:
        diagnostics = probe(project, root, bank)
        models = {k:inspect(root, k, bank[k]) for k in NAMES}
    clips = [c for m in models.values() for c in m['clips'].values()]
    passed = sum(c['source_match'] and c['contact_pass'] for c in clips)
    matches = sum(c['source_match'] for c in clips)
    steps = all(m['clips']['Walk_In_Place']['step']['out_of_tolerance']==0 for m in models.values())
    results = dict(ok=passed==len(clips) and steps, passed=passed, total=len(clips),
                   source_matches=matches, walk_support_pass=steps, godot=models['solo']['godot'],
                   project=project.name, tolerance=TOLERANCE, rig_sha256=RIG_SHA256,
                   max_support_delta_mm=max(c['support_delta_mm'] for c in clips),
                   diagnostics=diagnostics, models=models)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open('x',encoding='utf8') as f:
        json.dump(results, f, indent=2, ensure_ascii=False, allow_nan=False)
    print(f"{passed}/{len(clips)} contacts + transforms, {matches} match source, {args.out}")
    for k,m in models.items():
        for name,c in m['clips'].items():
            print(k,name,'contact mm',round(c['godot_contact_mm'],6),'limit',c['floor_limit_mm'],
                  'delta mm',round(c['support_delta_mm'],7),'match',c['source_match'])
    check(results['ok'], 'Contact or source tolerance exceeded. Inspect the JSON for details.')


if __name__ == '__main__':
    for stream in (sys.stdout,sys.stderr):
        stream.reconfigure(encoding='utf8', errors='backslashreplace')
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f'Pair rig audit: {exc}') from None
