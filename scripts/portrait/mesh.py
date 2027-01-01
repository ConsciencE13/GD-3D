"""One indexed, textured surface and its RIG-32 skin, written as a GLB 2.0."""
import io
import json
import struct
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

if __package__:
    from .motion import BONES, PARENT, clips, sole_samples
else:
    from motion import BONES, PARENT, clips, sole_samples


_ID = {bone: i for i, bone in enumerate(BONES)}
_SKIN_NAME = "psx-body-32"
_SIZE = 2048


@lru_cache(maxsize=4096)
def _linear(rgb):
    if isinstance(rgb, str):
        if len(rgb) != 7 or not rgb.startswith("#"):
            raise ValueError("Expected #rrggbb")
        rgb = bytes.fromhex(rgb[1:])
    if len(rgb) != 3 or any(not 0 <= v <= 255 for v in rgb):
        raise ValueError("Expected three sRGB channels in [0,255]")
    return tuple(c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4
                 for c in (float(v) / 255 for v in rgb))


def _influences(value):
    weights = {value: 1.} if isinstance(value, str) else dict(value)
    for name, w in weights.items():
        if name not in _ID:
            raise ValueError(f"Unknown joint {name!r}")
        if not np.isfinite(w) or w < 0:
            raise ValueError(f"Invalid weight on {name}")
    active = {name: float(w) for name, w in weights.items() if w > 0}
    if not 1 <= len(active) <= 4:
        raise ValueError(f"Expected 1 to 4 positive weights, got {active}")
    total = sum(active.values())
    return {name: w / total for name, w in active.items()}


def _normals(positions, faces):
    # Accumulating unnormalized crosses gives each triangle its area weight.
    a, b, c = positions[faces].transpose(1, 0, 2)
    face_normals = np.cross(b - a, c - a)
    normals = np.zeros_like(positions)
    for indices in faces.T:
        np.add.at(normals, indices, face_normals)
    lengths = np.linalg.norm(normals, axis=1)
    valid = lengths > 1e-18
    normals[valid] /= lengths[valid, None]
    normals[~valid] = (0, 1, 0)
    return normals


class _GLB:
    """All accessors are tightly packed. Animations occupy the tail of BIN."""
    def __init__(self):
        self.data = bytearray()
        self.doc = {
            "asset": {"version": "2.0", "generator": "3D-PSX 2.0.1 / RIG-32"},
            "extras": {"skillVersion": "2.0.1", "rigIndex": "RIG-32",
                       "skinRig": _SKIN_NAME, "jointCount": len(BONES)},
            "scene": 0, "scenes": [{"nodes": [0, len(BONES)]}],
            "nodes": [], "bufferViews": [], "accessors": [], "animations": [],
        }

    def view(self, data, target=None):
        views = self.doc["bufferViews"]
        view = {"buffer": 0, "byteOffset": len(self.data), "byteLength": len(data)}
        if target is not None:
            view["target"] = target
        views.append(view)
        self.data.extend(data)
        self.data.extend(b"\0" * (-len(self.data) % 4))
        return len(views) - 1

    def array(self, data, kind, dtype="<f4", *, target=None, bounds=False):
        width = {"VEC2": 2, "VEC3": 3, "VEC4": 4, "SCALAR": 1, "MAT4": 16}[kind]
        values = np.asarray(data, dtype=dtype).reshape(-1, width)
        if not len(values) or not np.isfinite(values).all():
            raise ValueError(f"Empty or nonfinite {kind} array")
        accessor = {"bufferView": self.view(values.tobytes(), target),
                    "componentType": {"<f4": 5126, "<u2": 5123, "<u4": 5125}[dtype],
                    "count": len(values), "type": kind}
        if bounds:
            accessor["min"] = values.min(axis=0).tolist()
            accessor["max"] = values.max(axis=0).tolist()
        self.doc["accessors"].append(accessor)
        return len(self.doc["accessors"]) - 1

    def skin(self, joints):
        inverse = np.repeat(np.eye(4)[None], len(BONES), axis=0)
        for i, name in enumerate(BONES):
            parent = PARENT[name]
            local = joints[name] - joints[parent] if parent else joints[name]
            node = {"name": name, "translation": local.tolist()}
            children = [_ID[k] for k in BONES if PARENT[k] == name]
            if children:
                node["children"] = children
            self.doc["nodes"].append(node)
            # glTF matrices are column major, so translation is in floats 12..14.
            inverse[i, 3, :3] = -joints[name]
        self.doc["nodes"].append({"name": "Portrait", "mesh": 0, "skin": 0})
        self.doc["skins"] = [{"name": _SKIN_NAME, "skeleton": 0,
                              "joints": list(range(len(BONES))),
                              "inverseBindMatrices": self.array(inverse, "MAT4")}]

    def material(self, atlas):
        if atlas.size != (_SIZE, _SIZE):
            raise ValueError(f"Expected a {_SIZE} x {_SIZE} atlas")
        png = io.BytesIO()
        atlas.convert("RGB").save(png, format="PNG", compress_level=6)
        self.doc["images"] = [{"name": "PortraitAtlas", "mimeType": "image/png",
                               "bufferView": self.view(png.getvalue())}]
        self.doc["samplers"] = [{"magFilter": 9729, "minFilter": 9987,
                                 "wrapS": 33071, "wrapT": 33071}]
        self.doc["textures"] = [{"source": 0, "sampler": 0}]
        self.doc["materials"] = [{"name": "Portrait", "doubleSided": True,
                                  "pbrMetallicRoughness": {
                                      "baseColorTexture": {"index": 0},
                                      "metallicFactor": 0., "roughnessFactor": .85}}]

    def animate(self, joints, soles):
        for name, times, hips, rotations in clips(joints, soles=soles):
            clip = {"name": name, "channels": [], "samplers": []}
            time_index = self.array(times, "SCALAR", bounds=True)
            for bone, path, keys in [("Hips", "translation", hips)] + [
                    (bone, "rotation", frames) for bone, frames in rotations.items()]:
                output = self.array(keys, "VEC4" if path == "rotation" else "VEC3")
                clip["channels"].append({"sampler": len(clip["samplers"]),
                                         "target": {"node": _ID[bone], "path": path}})
                clip["samplers"].append({"input": time_index, "output": output,
                                         "interpolation": "LINEAR"})
            self.doc["animations"].append(clip)

    def write(self, path):
        self.doc["buffers"] = [{"byteLength": len(self.data)}]
        header = json.dumps(self.doc, separators=(",", ":"), allow_nan=False).encode()
        header += b" " * (-len(header) % 4)
        with Path(path).open("wb") as stream:
            stream.write(struct.pack("<4sIIII", b"glTF", 2, 28 + len(header) + len(self.data),
                                     len(header), 0x4E4F534A))
            stream.write(header)
            stream.write(struct.pack("<I4s", len(self.data), b"BIN\0"))
            stream.write(self.data)


class Mesh:
    """Editable bind pose in metres. +Y up, +Z forward. UVs are atlas pixels."""
    def __init__(self):
        self.positions = []
        self.weights = []
        self.faces = []
        self.colors = []
        self.uvs = []
        self.bones = {}
        self.facets = {}
        self.atlas = Image.new("RGB", (_SIZE, _SIZE), "white")

    def v(self, pos, color, bone, uv=None):
        rgb = _linear(color if isinstance(color, str) else tuple(color))
        weights = _influences(bone)
        self.positions.append(tuple(pos))
        self.weights.append(weights)
        self.colors.append(rgb)
        self.uvs.append((8, 8) if uv is None else tuple(uv))
        return len(self.positions) - 1

    def tri(self, a, b, c):
        self.faces.append((a, b, c))

    def quad(self, a, b, c, d):
        self.tri(a, b, c)
        self.tri(a, c, d)

    def save(self, path):
        n = len(self.positions)
        if not n or not n == len(self.weights) == len(self.colors) == len(self.uvs):
            raise ValueError("Vertex arrays must be nonempty and the same length")
        pts = np.asarray(self.positions, dtype=float).reshape(n, 3)
        faces = np.asarray(self.faces, dtype=np.int64).reshape(-1, 3)
        if not len(faces) or faces.min() < 0 or faces.max() >= n:
            raise ValueError("Missing triangles or invalid vertex indices")
        joints = {name: np.asarray(self.bones[name], dtype=float).reshape(3) for name in BONES}
        indices = np.zeros((n, 4), dtype="<u2")
        weights = np.zeros((n, 4), dtype="<f4")
        for i, value in enumerate(self.weights):
            for k, (key, weight) in enumerate(_influences(value).items()):
                indices[i, k] = _ID[key]
                weights[i, k] = weight
        used = np.unique(faces)
        present = set(indices[used][weights[used] > 0].tolist())
        missing = [name for name in BONES if _ID[name] not in present]
        if missing:
            raise ValueError(f"Missing joint influences on indexed vertices: {missing}")
        glb = _GLB()
        colors = np.column_stack((np.asarray(self.colors).reshape(n, 3), np.ones(n)))
        normals=_normals(pts,faces)
        uv=np.asarray(self.uvs).reshape(n,2)/_SIZE
        # Preserve common bind positions and smooth joint weights while allowing
        # a controlled blend towards the actual polygon normal on skin planes.
        if self.facets:
            alpha=np.array([self.facets.get(i,0.) for i in range(n)])
            corners=np.where(alpha[faces]>0)
            idx=faces[corners].copy()
            a,b,c=pts[faces].transpose(1,0,2)
            flat=np.cross(b-a,c-a)[corners[0]]
            flat/=np.maximum(1e-12,np.linalg.norm(flat,axis=1))[:,None]
            base=normals[idx]
            weight=alpha[idx,None]*np.clip((np.sum(flat*base,axis=1)[:,None]-.45)*3,0,1)
            mixed=base+(flat-base)*weight
            mixed/=np.maximum(1e-12,np.linalg.norm(mixed,axis=1))[:,None]
            normals=np.concatenate((normals,mixed))
            faces[corners]=n+np.arange(len(idx))
            active,remap=np.unique(faces.ravel(),return_inverse=True)
            faces=remap.reshape(faces.shape)
            normals=normals[active]
            source=np.concatenate((np.arange(n),idx))[active]
            pts,colors,uv,indices,weights=(x[source] for x in (pts,colors,uv,indices,weights))
        self.exported_count=len(pts)
        attrs = {
            "POSITION": glb.array(pts, "VEC3", target=34962, bounds=True),
            "NORMAL": glb.array(normals, "VEC3", target=34962),
            "COLOR_0": glb.array(colors, "VEC4", target=34962),
            "TEXCOORD_0": glb.array(uv, "VEC2", target=34962),
            "JOINTS_0": glb.array(indices, "VEC4", "<u2", target=34962),
            "WEIGHTS_0": glb.array(weights, "VEC4", target=34962),
        }
        primitive = {"attributes": attrs, "material": 0, "mode": 4,
                     "indices": glb.array(faces, "SCALAR", "<u4", target=34963)}
        glb.doc["meshes"] = [{"name": "Portrait", "primitives": [primitive]}]
        glb.skin(joints)
        glb.material(self.atlas)
        glb.animate(joints, sole_samples(pts, indices, weights))
        glb.write(path)
