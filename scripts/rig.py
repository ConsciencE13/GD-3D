"""Validate a GD-3D 1.1 RIG-32 model or transfer its motion to another RIG-32."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

if __package__:
    from . import cast, rig_schema as schema
else:
    import cast
    import rig_schema as schema


def _array(doc, buf, index, field, kind, components=(5126,)):
    """Read a bounded accessor from cast.load_glb, respecting interleaved vertices."""
    a = schema._bind_entry(doc, "accessors", index, field)
    code = a["componentType"]
    if (a["type"] != kind or code not in components or
            a.get("normalized", False) is not False):
        raise ValueError(f"Invalid {field} format at accessor {index}")
    dtype = np.dtype({5121: "u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}[code])
    width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[kind]
    view = doc["bufferViews"][a["bufferView"]]
    offset = view.get("byteOffset", 0) + a.get("byteOffset", 0)
    stride = view.get("byteStride", width * dtype.itemsize)
    if offset % dtype.itemsize or stride % dtype.itemsize:
        raise ValueError(f"Misaligned {field} data")
    return np.ndarray((a["count"], width), dtype, buf, offset, (stride, dtype.itemsize))


def _binds(doc, buf):
    skin = doc["skins"][0]
    world = {}
    for name, idx in zip(schema.NAMES, skin["joints"], strict=True):
        node = doc["nodes"][idx]
        xyz = node.get("translation")
        if ("matrix" in node or node.get("rotation", [0, 0, 0, 1]) != [0, 0, 0, 1]
                or node.get("scale", [1, 1, 1]) != [1, 1, 1]
                or not isinstance(xyz, list) or len(xyz) != 3
                or any(type(n) not in (int, float) or not -3.4e38 <= n <= 3.4e38 for n in xyz)):
            raise ValueError(f"Expected finite, translation-only rest pose at {name}")
        if not any(xyz) or (name == "Hips" and xyz[1] <= 0):
            raise ValueError(f"Invalid rest offset at {name}")
        world[name] = world.get(schema.PARENT[name], 0) + np.asarray(xyz, dtype=float)
    # glTF stores MAT4 columns consecutively. Inverse rest contains -world XYZ.
    inv = _array(doc, buf, skin["inverseBindMatrices"], "inverseBindMatrices", "MAT4")
    expected = np.tile(np.eye(4), (len(world), 1, 1))
    expected[:, 3, :3] = -np.array(list(world.values()))
    matches = np.isclose(inv.reshape(expected.shape), expected, atol=1e-6, rtol=0).all((1, 2))
    if not matches.all():
        raise ValueError(f"Invalid inverse bind at {schema.NAMES[matches.argmin()]}")


def _weights(doc, buf):
    mesh = schema._bind_entry(doc, "meshes", 0, "mesh")
    parts = mesh.get("primitives")
    if len(doc["meshes"]) != 1 or not isinstance(parts, list) or not parts:
        raise ValueError("Expected one skinned mesh with primitives")
    used = set()
    vertices = 0
    for part, primitive in enumerate(parts):
        attrs = primitive.get("attributes") if isinstance(primitive, dict) else None
        if not isinstance(attrs, dict) or any(
                k.startswith(("JOINTS_", "WEIGHTS_")) and k not in ("JOINTS_0", "WEIGHTS_0")
                for k in attrs):
            raise ValueError(f"Expected four skin slots per vertex in primitive {part}")
        for key, index in attrs.items():
            schema._bind_entry(doc, "accessors", index, key)
        pos = _array(doc, buf, attrs.get("POSITION"), "POSITION", "VEC3")
        ids = _array(doc, buf, attrs.get("JOINTS_0"), "JOINTS_0", "VEC4", (5121, 5123))
        w = _array(doc, buf, attrs.get("WEIGHTS_0"), "WEIGHTS_0", "VEC4")
        if not (len(pos) == len(ids) == len(w)) or not np.isfinite(pos).all():
            raise ValueError(f"Invalid positions or skin attribute counts in primitive {part}")
        if (ids >= len(schema.NAMES)).any():
            raise ValueError(f"JOINTS_0 outside 0..31 in primitive {part}")
        sums = w.sum(axis=1, dtype=float)
        valid = ((w >= 0) & (w <= 1)).all(1) & (np.abs(sums - 1) <= 1e-6)
        # Padding may repeat a joint, two positive influences may not.
        slots = np.sort(np.where(w > 0, ids, 32), axis=1)
        valid &= ~((slots[:, 1:] == slots[:, :-1]) & (slots[:, 1:] < 32)).any(1)
        if not valid.all():
            raise ValueError(f"Invalid WEIGHTS_0 in primitive {part}, vertex {valid.argmin()}")
        vertices += len(pos)
        if "indices" in primitive:
            faces = _array(doc, buf, primitive["indices"], "indices", "SCALAR",
                           (5121, 5123, 5125)).ravel()
            if faces.max() >= len(pos):
                raise ValueError(f"Invalid mesh index in primitive {part}")
            drawn = np.unique(faces)
            ids, w = ids[drawn], w[drawn]
        used.update(np.unique(ids[w > 0]).tolist())
    return vertices, [name for i, name in enumerate(schema.NAMES) if i not in used]


def _tracks(doc, buf, clip):
    for channel in clip["channels"]:
        target = channel["target"]
        bone = doc["nodes"][target["node"]]["name"]
        path = target["path"]
        sampler = clip["samplers"][channel["sampler"]]
        times = _array(doc, buf, sampler["input"], "times", "SCALAR")
        kind = "VEC4" if path == "rotation" else "VEC3"
        values = _array(doc, buf, sampler["output"], path, kind)
        yield bone, path, sampler["input"], times, values


def _motion(doc, buf):
    durations = {}
    for clip in doc["animations"]:
        name = clip["name"]
        end = None
        moving = set()
        for bone, path, index, times, values in _tracks(doc, buf, clip):
            label = f"{name}/{bone}/{path}"
            t = times[:, 0]
            if (not np.isfinite(t).all() or t[0] != 0 or (t[1:] <= t[:-1]).any()
                    or (end is not None and t[-1] != end)):
                raise ValueError(f"Invalid key times in {label}")
            end = float(t[-1])
            for key, value in (("min", 0), ("max", end)):
                bounds = doc["accessors"][index].get(key)
                if (not isinstance(bounds, list) or len(bounds) != 1
                        or type(bounds[0]) not in (int, float)
                        or not 0 <= bounds[0] <= 3.4e38 or np.float32(bounds[0]) != value):
                    raise ValueError(f"Incorrect time {key} in {label}")
            if not np.isfinite(values).all():
                raise ValueError(f"Non-finite keys in {label}")
            v = values.astype(float)
            if path == "rotation":
                if (np.abs(np.linalg.norm(v, axis=1) - 1) > 1e-5).any():
                    raise ValueError(f"Invalid quaternion in {label}")
                # q and -q express the same orientation.
                v[v @ v[0] < 0] *= -1
            if np.abs(v - v[0]).max() > 1e-6:
                moving.add((bone, path))
        if name != "Stand" and not moving:
            raise ValueError(f"Static animation in {name}")
        if name == "Head_Turn" and ("Head", "rotation") not in moving:
            raise ValueError("Missing head motion in Head_Turn")
        if name == "Jump_Roll" and ("Hips", "translation") not in moving:
            raise ValueError("Missing hip motion in Jump_Roll")
        if name == "Walk_In_Place" and not all(("Leg"+s, "rotation") in moving for s in schema.SIDES):
            raise ValueError("Missing leg motion in Walk_In_Place")
        if name == "Hand_Signal" and not any((f+s, "rotation") in moving
                                              for f in schema.FINGERS for s in schema.SIDES):
            raise ValueError("Missing finger motion in Hand_Signal")
        durations[name] = end
    return durations


def check_data(doc, buf, *, require_all=False):
    """Validate numeric data after cast.load_glb. Partial test meshes may omit bones."""
    _binds(doc, buf)
    vertices, missing = _weights(doc, buf)
    if require_all and missing:
        raise ValueError("Unweighted joints: " + ", ".join(missing))
    return dict(joints=len(schema.NAMES), vertices=vertices, weighted_joints=len(schema.NAMES)-len(missing),
                clips=list(schema.CLIPS), channels={c["name"]: len(c["channels"]) for c in doc["animations"]},
                durations=_motion(doc, buf))


def inspect(path: Path | str) -> dict:
    """Return a full actor report or raise ValueError for a broken RIG-32."""
    doc, buf, digest = cast.load_glb(path)
    return dict(sha256=digest, **check_data(doc, buf, require_all=True))


def _without_motion(doc, buf):
    """Retain the original bind, mesh and atlas bytes. Replace only the animation tail."""
    if __package__:
        from .pair_rig import _Glb
    else:
        from pair_rig import _Glb

    acc, views = doc["accessors"], doc["bufferViews"]
    tracks = {s[k] for c in doc["animations"] for s in c["samplers"] for k in ("input", "output")}
    blocks = {acc[i]["bufferView"] for i in tracks}
    start = min(views[i].get("byteOffset", 0) for i in blocks)
    base = {doc["skins"][0]["inverseBindMatrices"]}
    for primitive in doc["meshes"][0]["primitives"]:
        base.update(primitive["attributes"].values())
        if "indices" in primitive:
            base.add(primitive["indices"])
    if (tracks != set(range(min(tracks), len(acc))) or blocks != set(range(min(blocks), len(views)))
            or tracks & base or any(a["bufferView"] in blocks for a in acc[:min(tracks)])
            or any(img["bufferView"] in blocks for img in doc.get("images", []))
            or any(v.get("byteOffset", 0) + v["byteLength"] > start for v in views[:min(blocks)])):
        raise ValueError("Target needs a separate packed animation tail from the RIG-32 exporter")
    writer = _Glb("actor")
    writer.doc = dict(doc, animations=[], accessors=acc[:min(tracks)], bufferViews=views[:min(blocks)])
    writer.buf = bytearray(buf[:start])
    return writer


def transfer(source, target, output, *, clip=None):
    """Retarget all clips or one selected clip. Always create a new, verified GLB."""
    if clip is not None and clip not in schema.CLIPS:
        raise ValueError(f"Unknown RIG-32 clip: {clip}")
    output = Path(output)
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Use a new output file: {output}")
    src, motion, _ = cast.load_glb(source)
    dst, body, _ = cast.load_glb(target)
    check_data(src, motion, require_all=True)
    check_data(dst, body, require_all=True)
    writer = _without_motion(dst, body)
    nodes = dict(zip(schema.NAMES, dst["skins"][0]["joints"], strict=True))
    rest = {name: np.array(dst["nodes"][i]["translation"], float) for name, i in nodes.items()}
    original = {src["nodes"][i]["name"]: np.array(src["nodes"][i]["translation"], float)
                for i in src["skins"][0]["joints"]}
    scale = rest["Hips"][1] / original["Hips"][1]
    for i, name in enumerate(schema.CLIPS):
        replace = clip is None or name == clip
        doc, buf = (src, motion) if replace else (dst, body)
        grids, channels, samplers = {}, [], []
        for bone, path, index, times, values in _tracks(doc, buf, doc["animations"][i]):
            if index not in grids:
                grids[index] = writer.array(times, "SCALAR", bounds=True)
            if replace and path == "translation":
                # Translation keys are absolute local positions, not displacements.
                values = (rest[bone] + (values - original[bone]) * scale).astype("<f4")
            kind = "VEC4" if path == "rotation" else "VEC3"
            channels.append(dict(sampler=len(samplers), target=dict(node=nodes[bone], path=path)))
            samplers.append(dict(input=grids[index], output=writer.array(values, kind), interpolation="LINEAR"))
        writer.doc["animations"].append(dict(name=name, channels=channels, samplers=samplers))
    raw = writer.pack()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        candidate = Path(directory) / "actor.glb"
        candidate.write_bytes(raw)
        report = inspect(candidate)
    with output.open("xb") as stream:
        stream.write(raw)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("model", type=Path)
    parser.add_argument("--to", type=Path, help="target model for motion transfer")
    parser.add_argument("--out", type=Path, help="new GLB for motion transfer")
    parser.add_argument("--clip", choices=schema.CLIPS, help="replace only this clip")
    args = parser.parse_args()
    if bool(args.to) != bool(args.out) or (args.clip and not args.to):
        parser.error("motion transfer requires --to TARGET.glb --out NEW.glb")
    try:
        result = (transfer(args.model, args.to, args.out, clip=args.clip)
                  if args.to else inspect(args.model))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"RIG-32: {exc}") from None
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
