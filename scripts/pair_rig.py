"""Pack new T-pose geometry and the local RIG-32 motion library into one GLB.

Reproduction of assets/pair/rig.npz from the verified RIG-32 export:
  rest = nodes[j].translation in skins[0].joints order, little-endian float64.
  For each clip/channel in file order, take the LINEAR sampler's two FLOAT
  accessors. Store column_stack((input, output)) as little-endian float32
  under '<clip>.<path>.<bone>'. Save rest first with np.savez_compressed.
Only local offsets and numeric keyframes are retained. The rig is translation
only in the bind pose. Inverse bind matrices are computed at export scale.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
from numbers import Real
from pathlib import Path
import re
import struct

import numpy as np
from PIL import Image

if __package__:
    from . import rig_schema as schema
else:
    import rig_schema as schema


LIBRARY = Path(__file__).resolve().parents[1] / "assets/pair/rig.npz"
RIG_SHA256 = "21d8b12ae3ed137f2b3f6710658ae2c4f80a5e32bf926aceedecfe489b8f8508"
JOINT = {name: i for i, name in enumerate(schema.NAMES)}


def _library():
    raw = LIBRARY.read_bytes()
    if hashlib.sha256(raw).hexdigest() != RIG_SHA256:
        raise ValueError(f"Damaged RIG-32 motion library: {LIBRARY}")
    return np.load(io.BytesIO(raw), allow_pickle=False)


def _world(local):
    xyz = {}
    for bone, offset in zip(schema.NAMES, local, strict=True):
        parent = schema.PARENT[bone]
        xyz[bone] = offset.copy() if parent is None else xyz[parent] + offset
    return xyz


def rest_pose() -> dict[str, np.ndarray]:
    """World joint centres in metres, Y up, facing +Z, before height scaling."""
    with _library() as data:
        return _world(data["rest"])


def _skin(rows, count, joint=None):
    joint = JOINT if joint is None else joint
    if not isinstance(rows, (list, tuple, np.ndarray)) or np.ndim(rows) != 1 or len(rows) != count:
        raise ValueError("Expected one weight dictionary per vertex")
    ids = np.zeros((count, 4), dtype="<u2")
    weights = np.zeros((count, 4), dtype="<f4")
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or not row:
            raise ValueError(f"Missing weights on vertex {i}")
        influences = []
        for name, value in row.items():
            if (name not in joint or not isinstance(value, Real) or isinstance(value, bool)
                    or not math.isfinite(value) or value < 0):
                raise ValueError(f"Invalid weight on vertex {i} for {name}")
            if value > 0:
                influences.append((float(value), joint[name]))
        if not influences:
            raise ValueError(f"Unweighted vertex {i}")
        influences.sort(key=lambda item: (-item[0], item[1]))
        top = influences[:4]
        # Divide by the maximum first to avoid overflow on unnormalised input.
        total = sum(v / top[0][0] for v, _ in top)
        for k, (v, j) in enumerate(top):
            ids[i, k], weights[i, k] = j, (v / top[0][0]) / total
    return ids, weights


def _matrix(part, key, width):
    values = np.asarray(part.get(key))
    kinds = "iu" if key == "faces" else "iuf"
    if (values.ndim != 2 or values.shape[1] != width or not len(values)
            or values.dtype.kind not in kinds or not np.all(np.isfinite(values))):
        raise ValueError(f"Expected a finite nonempty N x {width} array for {key}")
    return values


def _geometry(parts, scale, joint=None):
    if not isinstance(parts, (list, tuple)) or not parts:
        raise ValueError("Expected nonempty parts")
    chunks, welds = [], {}
    offset = dropped = 0
    for part in parts:
        if not isinstance(part, dict):
            raise ValueError("Expected a part dictionary")
        positions = _matrix(part, "positions", 3)
        uv = _matrix(part, "uv", 2)
        colors = _matrix(part, "colors", 3)
        faces = _matrix(part, "faces", 3)
        n = len(positions)
        if len(uv) != n or len(colors) != n:
            raise ValueError("UV and color counts must match the vertex count")
        if any(arr.min() < 0 or arr.max() > 1 for arr in (uv, colors)):
            raise ValueError("UV and linear colors must be in [0, 1]")
        if faces.min() < 0 or faces.max() >= n:
            raise ValueError("Out-of-range face index")
        ids, weights = _skin(part.get("weights"), n, joint)
        with np.errstate(over="ignore"):
            pos = (positions.astype(float) * scale).astype("<f4")
        if not np.isfinite(pos).all():
            raise ValueError("Scaled positions exceed the FLOAT range")
        # Compute in double precision on the actual exported coordinates.
        a, b, c = pos.astype(float)[faces.T]
        cross = np.cross(b - a, c - a)
        live = np.any(cross != 0, axis=1)
        dropped += len(faces) - int(live.sum())
        if not live.any():
            continue
        kept, index = np.unique(faces[live], return_inverse=True)
        index = index.reshape(-1, 3)
        normals = np.zeros((len(kept), 3))
        for column in index.T:
            np.add.at(normals, column, cross[live])
        # Opposite incident faces can cancel. Use one valid incident normal.
        empty = np.flatnonzero(~normals.any(axis=1))
        if len(empty):
            _, first = np.unique(index, return_index=True)
            normals[empty] = cross[live][first[empty] // 3]
        if part.get("weld"):        # швы UV одной поверхности не должны ломать свет
            welds.setdefault(part["weld"], []).append((len(chunks), pos[kept], normals.copy()))
        normals /= np.linalg.norm(normals, axis=1, keepdims=True)
        if part.get("soften"):      # доля нормали гладкого овала: (центр в метрах, 0..1)
            centre, amount = part["soften"]
            ray = pos[kept]-np.asarray(centre)*scale
            ray /= np.maximum(np.linalg.norm(ray, axis=1, keepdims=True), 1e-9)
            normals = normals*(1-amount)+ray*amount
            normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-9)
        chunks.append((pos[kept], normals.astype("<f4"), uv[kept].astype("<f4"),
                       colors[kept].astype("<f4"), ids[kept], weights[kept],
                       (index + offset).astype("<u4")))
        offset += len(kept)
    if not chunks:
        raise ValueError("No nondegenerate triangles in parts")
    for rows in welds.values():
        spot = np.concatenate([p for _, p, _ in rows]).round(5)
        _, same = np.unique(spot, axis=0, return_inverse=True)
        total = np.zeros((same.max()+1, 3))
        np.add.at(total, same.ravel(), np.concatenate([n for *_, n in rows]))
        total = total[same.ravel()]
        size = np.linalg.norm(total, axis=1, keepdims=True)
        start = 0
        for index, p, _ in rows:
            part = slice(start, start+len(p))
            good = size[part, 0] > 1e-12
            chunks[index][1][good] = (total[part]/np.maximum(size[part], 1e-12))[good]
            start += len(p)
    return [np.concatenate(column) for column in zip(*chunks)], dropped


class _Glb:
    """One embedded buffer. Animation keys.gd expects tightly packed float arrays."""

    def __init__(self, actor_id):
        self.buf = bytearray()
        self.doc = {
            "asset": {"version": "2.0", "generator": schema.GENERATOR},
            "extras": {**schema.SKIN_META, "id": actor_id},
            "scene": 0, "scenes": [{"nodes": [0, 1], "name": actor_id}],
            "nodes": [{"name": actor_id, "mesh": 0, "skin": 0}],
            "bufferViews": [], "accessors": [], "animations": [],
        }

    def view(self, raw, target=None):
        view = dict(buffer=0, byteOffset=len(self.buf), byteLength=len(raw))
        if target:
            view["target"] = target
        self.buf.extend(raw)
        self.buf.extend(bytes(-len(self.buf) % 4))
        self.doc["bufferViews"].append(view)
        return len(self.doc["bufferViews"]) - 1

    def array(self, arr, kind, *, bounds=False, target=None):
        code = {"<f4": 5126, "<u2": 5123, "<u4": 5125}[arr.dtype.str]
        item = dict(bufferView=self.view(arr.tobytes(), target),
                    componentType=code, type=kind, count=len(arr))
        if bounds:
            item.update(min=arr.min(axis=0).tolist(), max=arr.max(axis=0).tolist())
        self.doc["accessors"].append(item)
        return len(self.doc["accessors"]) - 1

    def rig(self, local):
        for name, xyz in zip(schema.NAMES, local, strict=True):
            joint = dict(name=name, translation=xyz.tolist())
            children = [JOINT[n] + 1 for n in schema.NAMES if schema.PARENT[n] == name]
            if children:
                joint["children"] = children
            self.doc["nodes"].append(joint)
        # glTF stores each MAT4 column-major.
        binds = np.tile(np.eye(4, dtype="<f4"), (len(local), 1, 1))
        binds[:, 3, :3] = -np.array(list(_world(local).values()))
        self.doc["skins"] = [dict(name=schema.RIG, joints=list(range(1, len(local) + 1)),
                                  skeleton=1, inverseBindMatrices=self.array(binds, "MAT4"))]

    def motion(self, data, scale):
        for clip in schema.CLIPS:
            channels, samplers, grids = [], [], {}
            for key in data.files:
                if not key.startswith(clip + "."):
                    continue
                _, path, bone = key.split(".", 2)
                keys = data[key]
                times, values = keys[:, :1], keys[:, 1:]
                raw = times.tobytes()
                if raw not in grids:
                    grids[raw] = self.array(times, "SCALAR", bounds=True)
                if path == "translation":
                    values = (values.astype(float) * scale).astype("<f4")
                kind = {"rotation": "VEC4", "translation": "VEC3"}[path]
                channels.append(dict(sampler=len(samplers), target=dict(node=JOINT[bone]+1, path=path)))
                samplers.append(dict(input=grids[raw], output=self.array(values, kind), interpolation="LINEAR"))
            self.doc["animations"].append(dict(name=clip, channels=channels, samplers=samplers))

    def mesh(self, geometry, png):
        pos, normals, uv, colors, ids, weights, indices = geometry
        attributes = {
            "POSITION": self.array(pos, "VEC3", bounds=True, target=34962),
            "NORMAL": self.array(normals, "VEC3", target=34962),
            "TEXCOORD_0": self.array(uv, "VEC2", target=34962),
            "COLOR_0": self.array(colors, "VEC3", target=34962),
            "WEIGHTS_0": self.array(weights, "VEC4", target=34962),
            "JOINTS_0": self.array(ids, "VEC4", target=34962),
        }
        faces = self.array(indices.ravel(), "SCALAR", target=34963)
        self.doc.update(
            meshes=[dict(primitives=[dict(attributes=attributes, material=0, indices=faces)])],
            images=[dict(bufferView=self.view(png), mimeType="image/png")],
            textures=[dict(source=0, sampler=0)],
            samplers=[dict(magFilter=9729, minFilter=9729, wrapS=33071, wrapT=33071)],
            extensionsUsed=["KHR_materials_unlit"],
            materials=[dict(doubleSided=True, extensions={"KHR_materials_unlit": {}},
                            pbrMetallicRoughness=dict(metallicFactor=0, roughnessFactor=1,
                                                      baseColorTexture=dict(index=0)))],
        )

    def pack(self):
        self.doc["buffers"] = [dict(byteLength=len(self.buf))]
        schema.check_structure(self.doc)
        meta = json.dumps(self.doc, separators=(",", ":"), allow_nan=False).encode("utf-8")
        meta += b" " * (-len(meta) % 4)
        header = struct.pack("<4sIII4s", b"glTF", 2, 28+len(meta)+len(self.buf), len(meta), b"JSON")
        return header + meta + struct.pack("<I4s", len(self.buf), b"BIN\0") + self.buf


def export_glb(path: Path, actor_id: str, parts: list, atlas: Image.Image,
               height_scale: float = 1.0, *, arm_scale: float = 1.0) -> dict:
    """Fit a uniform scale to rig, translations and mesh. Never replace a file."""
    if not isinstance(actor_id, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,55}", actor_id):
        raise ValueError("Invalid actor ID")
    if (not isinstance(height_scale, Real) or isinstance(height_scale, bool)
            or not math.isfinite(height_scale) or not 0 < height_scale
            or height_scale < np.finfo("f4").tiny or height_scale > float(np.finfo("f4").max) / 4):
        raise ValueError("Expected a finite positive FLOAT height scale")
    if not isinstance(atlas, Image.Image) or min(atlas.size) < 1:
        raise ValueError("Expected a nonempty atlas image")
    scale = float(height_scale)
    geometry, dropped = _geometry(parts, scale)
    png = io.BytesIO()
    rgb = atlas.convert("RGB")
    rgb.info.clear()
    rgb.save(png, "PNG", compress_level=3)
    glb = _Glb(actor_id)
    with _library() as data:
        local = data["rest"] * scale
        if arm_scale != 1.0:
            if not .80 <= arm_scale <= 1.18:
                raise ValueError("Out-of-range fitted arm span")
            # Scale offsets from the shoulder, including finger pivots.
            # The library uses only rotations on these chains.
            for side in schema.SIDES:
                for name in ("Forearm", "Hand", *schema.FINGERS):
                    local[JOINT[name+side], 0] *= arm_scale
        glb.rig(local)
        glb.mesh(geometry, png.getvalue())
        glb.motion(data, scale)
    raw = glb.pack()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as dst:
        dst.write(raw)
    pos, _, _, _, ids, weights, faces = geometry
    return dict(sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw),
                vertices=len(pos), triangles=len(faces), dropped_triangles=dropped,
                joints=len(JOINT), weighted_joints=int(np.unique(ids[weights > 0]).size),
                height_m=float(np.ptp(pos[:, 1].astype(float))), height_scale=scale,
                atlas_size=list(rgb.size), clips=list(schema.CLIPS))
