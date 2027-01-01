"""Check GD-3D's actual runtime poses and skinned foot contacts against five bundled RIG-32 GLBs."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile

import numpy as np

from cast import catalog, HOME, LIBRARY, read, sha
from gd import TEMPLATE, engine, run

SAMPLES = {"Stand": 49, "Walk_In_Place": 1025, "Head_Turn": 49, "Hand_Signal": 49, "Jump_Roll": 433}
TOLERANCE = {"matrix_basis": 1e-5, "matrix_origin_mm": .01, "support_delta_mm": .001}


def check(ok, what):
    if not ok:
        raise ValueError(what)


def peak(a):
    return float(np.abs(a).max())


class Rig:
    """Reader for the generator's tightly packed, translation-only rest rigs."""
    def __init__(self, raw):
        n = struct.unpack_from("<I", raw, 12)[0]
        self.doc = json.loads(raw[20:20+n])
        self.buf = memoryview(raw)[28+n:]
        skin, = self.doc["skins"]
        nodes = [self.doc["nodes"][i] for i in skin["joints"]]
        self.names = [n["name"] for n in nodes]
        self.parents = [next((j for j, n in enumerate(nodes) if i in n.get("children", [])), -1)
                        for i in skin["joints"]]
        self.local = np.tile(np.eye(4), (32, 1, 1))
        self.local[:, :3, 3] = [n["translation"] for n in nodes]
        self.inv = self.read(skin["inverseBindMatrices"]).reshape(32, 4, 4).transpose(0, 2, 1)
        prim, = self.doc["meshes"][0]["primitives"]
        self.p, self.uv, self.j, self.w = [self.read(prim["attributes"][key])
                                          for key in ("POSITION", "TEXCOORD_0", "JOINTS_0", "WEIGHTS_0")]
        self.f = self.read(prim["indices"]).reshape(-1, 3)
        self.clips = {c["name"]: c for c in self.doc["animations"]}

    def read(self, i):
        a = self.doc["accessors"][i]
        v = self.doc["bufferViews"][a["bufferView"]]
        dtype = {5126: "<f4", 5125: "<u4", 5123: "<u2", 5121: "u1"}[a["componentType"]]
        width = {"MAT4": 16, "VEC4": 4, "VEC3": 3, "VEC2": 2, "SCALAR": 1}[a["type"]]
        return np.frombuffer(self.buf, dtype, count=a["count"] * width,
                             offset=v.get("byteOffset", 0) + a.get("byteOffset", 0)).reshape(-1, width)

    def world(self, poses):
        result = poses.copy()
        for bone, parent in enumerate(self.parents):
            if parent >= 0:
                result[..., bone, :, :] = result[..., parent, :, :] @ result[..., bone, :, :]
        return result

    def verify_walk(self, imported):
        expected = {}
        clip = self.clips["Walk_In_Place"]
        for ch in clip["channels"]:
            target = ch["target"]
            name = self.doc["nodes"][target["node"]]["name"] + "/" + target["path"]
            sampler = clip["samplers"][ch["sampler"]]
            expected[name] = np.column_stack([self.read(sampler[k]) for k in ("input", "output")])
        check(imported.keys() == expected.keys(), "Walk_In_Place track names")
        for name, keys in expected.items():
            check(np.array_equal(keys, np.asarray(imported[name], dtype="<f4")), "Walk_In_Place keys: " + name)
        return {name: len(keys) for name, keys in expected.items()}

    def sample(self, name, t):
        pose = np.tile(self.local, (len(t), 1, 1, 1))
        clip = self.clips[name]
        for ch in clip["channels"]:
            target = ch["target"]
            bone = self.names.index(self.doc["nodes"][target["node"]]["name"])
            track = clip["samplers"][ch["sampler"]]
            keys = self.read(track["input"]).ravel().astype(float)
            check(keys[0] == 0 and keys[-1] == t[-1], name + " duration")
            value = self.read(track["output"]).astype(float)
            right = np.searchsorted(keys, t).clip(1, len(keys)-1)
            left = right-1
            u = ((t-keys[left]) / (keys[right]-keys[left]))[:, None]
            a, b = value[left], value[right]
            if target["path"] == "translation":
                pose[:, bone, :3, 3] = a + (b-a)*u
            else:
                check(target["path"] == "rotation", "unsupported animation")
                dot = (a*b).sum(1, keepdims=True)
                angle = np.arccos(np.minimum(np.abs(dot), 1-1e-12))
                q = a*np.sin((1-u)*angle) + b*np.sign(dot)*np.sin(u*angle)
                x, y, z, w = (q / np.linalg.norm(q, axis=1, keepdims=True)).T
                pose[:, bone, :3, :3] = np.stack([
                    1-2*(y*y+z*z), 2*(x*y-w*z), 2*(x*z+w*y),
                    2*(x*y+w*z), 1-2*(x*x+z*z), 2*(y*z-w*x),
                    2*(x*z-w*y), 2*(y*z+w*x), 1-2*(x*x+y*y)], 1).reshape(-1, 3, 3)
        return (self.world(pose) @ self.inv)[:, :, :3, :]


def floor_mm(rig, matrices, joints, weights):
    low = rig.p[:, 1] < .32 * rig.local[0, 1, 3]
    p = np.column_stack((rig.p[low], np.ones(low.sum())))
    y = np.zeros((len(matrices), len(p)))
    ids, w = joints[low], weights[low].astype(float)
    for bone in np.unique(ids):
        weight = (w*(ids == bone)).sum(axis=1)
        used = weight > 0
        if used.any():
            y[:, used] += np.einsum("ti,vi->tv", matrices[:, bone, 1], p[used]*weight[used, None])
    return y.min(1)*1000


def compare_clip(rig, info, imported, ids, weights):
    name = info["name"]
    t = np.linspace(0, info["length"], info["samples"])
    reference = rig.sample(name, t)
    before = floor_mm(rig, reference, rig.j, rig.w)
    after = floor_mm(rig, imported, ids, weights)
    support = (t <= .800001) | (t >= 1.199999) if name == "Jump_Roll" else np.ones(len(t), bool)
    diff = imported-reference
    k, b, _, _ = np.unravel_index(np.abs(diff[:, :, :, :3]).argmax(), diff[:, :, :, :3].shape)
    # Contact limits include the sparse 33-key walk.
    source_keys = max(len(rig.read(s["input"])) for s in rig.clips[name]["samplers"])
    limit = (.74 if source_keys == 33 else .12) if name == "Walk_In_Place" else 1.
    basis, origin = peak(diff[:, :, :, :3]), 1000*peak(diff[:, :, :, 3])
    delta = peak((after-before)[support])
    matches = (basis < TOLERANCE["matrix_basis"] and origin < TOLERANCE["matrix_origin_mm"]
               and delta < TOLERANCE["support_delta_mm"])
    return dict(samples=len(t), seconds=float(t[-1]), imported_keys_max=info["keys"],
                matrix_basis_max=basis, matrix_origin_max_mm=origin,
                worst_basis_time_s=float(t[k]), worst_basis_bone=rig.names[b],
                source_contact_mm=peak(before[support]), godot_contact_mm=peak(after[support]),
                support_delta_mm=delta, full_height_delta_mm=peak(after-before),
                worst_height_time_s=float(t[np.argmax(abs(after-before))]),
                floor_limit_mm=limit, contact_pass=peak(after[support]) < limit,
                source_match=matches)


def inspect(root, name, receipt):
    d = json.loads((root / (name+".json")).read_bytes())
    check(d["sha256"] == receipt["sha256"], "wrong input GLB")
    rig = Rig((root / (name+".glb")).read_bytes())
    check(rig.doc["extras"]["rigSourceSHA256"] == receipt["source_sha256"], "wrong source GLB")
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
        report = dict(sha256=d["sha256"], source_sha256=rig.doc["extras"]["rigSourceSHA256"],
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
            report["clips"][info["name"]] = compare_clip(rig, info, data[:, np.argsort(bind_ids)], ids, weights)
        check(not f.read(1), "trailing bytes")
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    ap.add_argument("--out", type=Path, help="new JSON report in a writable scratch directory")
    ap.add_argument("--project", type=Path, help="Проверить уровни рига нативных героев проекта, без Godot")
    a = ap.parse_args()
    if a.project:
        from rig_levels import audit
        bank = read(a.project/"cast.json")
        rows = [audit(a.project, name) for name, entry in bank.items() if entry.get("ref") == "native"]
        check(rows, "В проекте нет нативных героев")
        text = json.dumps(rows, ensure_ascii=False, indent=2)
        if a.out:
            with a.out.open("x", encoding="utf-8") as f:
                f.write(text)
        return print(text)
    if a.out is None:
        ap.error("--out is required")
    if a.out.exists() or a.out.is_symlink():
        ap.error("use a new output path")
    refs = catalog()
    binary, version = engine()
    a.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=a.out.parent.resolve(), prefix="rigcheck-") as temp:
        root = Path(temp)
        receipts = read(HOME / "assets/cast.json")
        for key in refs:
            shutil.copyfile(LIBRARY / (key+".glb"), root / (key+".glb"))
        check(receipts.keys() == refs.keys(), "wrong cast")
        for name, digest in refs.items():
            check(receipts[name]["source_sha256"] == digest and
                  receipts[name]["sha256"] == sha(root / (name + ".glb")), name + ": unverified GLB")
        (root / "project.godot").write_text("config_version=5\n", encoding="ascii")
        for script in ("rig.gd", "keys.gd", "drive.gd"):
            shutil.copyfile(TEMPLATE / script, root / script)
        shutil.copyfile(Path(__file__).with_name("rig_probe.gd"), root / "rig_probe.gd")
        env = os.environ.copy()
        for key in ("APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
            (root / key).mkdir()
            env[key] = str(root / key)
        cmd = [binary, "--headless", "--path", root, "--log-file", root / "probe.log",
               "--quit-after", "5", "--script", "res://rig_probe.gd"]
        log = run(cmd, root, timeout=120, env=env)
        offline = "ERROR: Failed to read the root certificate store."
        check("RIG_AUDIT_OK" in log and not re.search(r"(?mi)^(SCRIPT ERROR|SHADER ERROR|ERROR):",
                                                     log.replace(offline, "")), log[-2200:])
        models = {name: inspect(root, name, receipts[name]) for name in refs}
    clips = [clip for model in models.values() for clip in model["clips"].values()]
    passed = sum(c["contact_pass"] and c["source_match"] for c in clips)
    results = dict(ok=passed == len(clips), passed=passed, total=len(clips), godot=version, tolerance=TOLERANCE,
                   max_support_delta_mm=max(c["support_delta_mm"] for c in clips),
                   diagnostics=[offline] if offline in log else [], models=models)
    with a.out.open("x", encoding="utf-8") as f:
        json.dump(results, f, indent=2, allow_nan=False)
    print(f"{passed}/{len(clips)} clips, maximum support delta {results['max_support_delta_mm']:.8f} mm, {a.out}")
    check(results["ok"], "contact or source tolerance exceeded")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as err:
        raise SystemExit(f"GD-3D rig audit: {err}") from None
