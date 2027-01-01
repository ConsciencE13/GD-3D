"""Local RIG-32 packing checks. No reference models or renderer required."""
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import cast
import pair_rig as pair
from audit_rig import Rig


def part():
    weights = {"Head": 4, "Hips": 1, "Spine": 2, "Arm.R": 3, "Toe.L": .5}
    return dict(positions=[[0, 0, 0], [1, 0, 0], [0, 1, 0], [2, 0, 0]],
                uv=[[0, 0], [1, 0], [0, 1], [1, 1]], colors=np.full((4, 3), .25),
                weights=[weights] * 4, faces=np.array([[0, 1, 2], [0, 1, 3], [0, 2, 2]]))


class PairRigTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.atlas = Image.new("RGB", (8, 4), "#123456")

    def test_mesh(self):
        output = self.root / "test.glb"
        stats = pair.export_glb(output, "test", [part(), part()], self.atlas)
        self.assertEqual((stats["vertices"], stats["triangles"], stats["dropped_triangles"]), (6, 2, 4))
        rig = Rig(output.read_bytes())
        pair.schema.check_structure(rig.doc)
        np.testing.assert_array_equal(rig.f, [[0, 1, 2], [3, 4, 5]])
        np.testing.assert_allclose(rig.w, [[.4, .3, .2, .1]] * 6)
        attrs = rig.doc["meshes"][0]["primitives"][0]["attributes"]
        np.testing.assert_array_equal(rig.read(attrs["NORMAL"]), [[0, 0, 1]] * 6)
        np.testing.assert_array_equal(rig.read(attrs["COLOR_0"]), np.full((6, 3), .25))
        np.testing.assert_array_equal(rig.uv[:3], [[0, 0], [1, 0], [0, 1]])
        image = rig.doc["bufferViews"][rig.doc["images"][0]["bufferView"]]
        start = image["byteOffset"]
        with Image.open(io.BytesIO(rig.buf[start:start+image["byteLength"]])) as png:
            self.assertEqual(png.mode, "RGB")
            self.assertEqual(png.tobytes(), self.atlas.tobytes())
        copy = self.root / "copy.glb"
        pair.export_glb(copy, "test", [part(), part()], self.atlas)
        self.assertEqual(output.read_bytes(), copy.read_bytes())
        with self.assertRaises(FileExistsError):
            pair.export_glb(output, "test", [part()], self.atlas)

    def test_bind_and_keys(self):
        output = self.root / "test.glb"
        scale = .91
        pair.export_glb(output, "test", [part()], self.atlas, scale)
        rig = Rig(output.read_bytes())
        world = rig.world(rig.local)
        np.testing.assert_allclose(world @ rig.inv, np.tile(np.eye(4), (32, 1, 1)), atol=1e-7)
        np.testing.assert_allclose(world[:, :3, 3], np.array(list(pair.rest_pose().values())) * scale)
        np.testing.assert_allclose(rig.p[1], [scale, 0, 0])
        self.assertEqual(tuple(rig.clips), pair.schema.CLIPS)
        seen = {"rest"}
        with pair._library() as data:
            for name, clip in rig.clips.items():
                for channel in clip["channels"]:
                    target = channel["target"]
                    bone = rig.doc["nodes"][target["node"]]["name"]
                    path = target["path"]
                    key = ".".join([name, path, bone])
                    seen.add(key)
                    sampler = clip["samplers"][channel["sampler"]]
                    keys = data[key]
                    np.testing.assert_array_equal(rig.read(sampler["input"]), keys[:, :1])
                    values = keys[:, 1:]
                    if path == "translation":
                        values = (values.astype(float)*scale).astype("<f4")
                    np.testing.assert_array_equal(rig.read(sampler["output"]), values)
            self.assertEqual(set(data.files), seen)
        self.assertEqual(len(seen), 86)

    def test_cast_aliases(self):
        self.assertEqual(cast.valid_id("hero_01"), "hero_01")
        for name in ("Hero_01", "7pilot", "x"*80):
            with self.assertRaises(ValueError):
                cast.valid_id(name)
        for name in (None, "", "../actor", "x"*81, "-opts", "abc/def"):
            with self.assertRaises(ValueError):
                cast.valid_id(name)

    def test_bad_inputs(self):
        out = self.root / "bad.glb"
        for changes in [dict(faces=[[0, 1, 3]]), dict(faces=[[-1, 0, 2]]), dict(faces=[[1., 2., 3.]]),
                        dict(weights=[{"Eye": 1}]*4), dict(weights=[{"Hips": -1}]*4),
                        dict(weights=[{"Head": 0}]*4), dict(colors=np.full((4, 3), np.nan)),
                        dict(uv=np.ones((3, 2))), dict(positions=np.ones((4, 3)))]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                pair.export_glb(out, "bad", [part() | changes], self.atlas)
        for scale in [0, -1, float("inf"), True]:
            with self.assertRaises(ValueError):
                pair.export_glb(out, "bad", [part()], self.atlas, scale)
        bad = self.root / "rig.npz"
        bad.write_bytes(pair.LIBRARY.read_bytes()[:-4])
        with patch.object(pair, "LIBRARY", bad), self.assertRaisesRegex(ValueError, "Damaged"):
            pair.export_glb(out, "bad", [part()], self.atlas)
        self.assertFalse(out.exists())

    def test_inspect_chunks(self):
        path = self.root / "actor.glb"
        stats = pair.export_glb(path, "actor", [part()], self.atlas)
        self.assertEqual(cast.inspect(path), {k: stats[k] for k in ("sha256", "joints", "clips")})
        raw = path.read_bytes()
        n, = struct.unpack_from("<I", raw, 12)
        end = 20 + n
        for length in (0, 12, 19):
            path.write_bytes(raw[:length])
            with self.assertRaisesRegex(ValueError, "Truncated GLB header"):
                cast.inspect(path)
        for label, offset, replacement in [
                ("magic", 0, b"GLTF"), ("version", 4, 1), ("total", 8, len(raw)+4),
                ("JSON type", 16, b"ABCD"), ("JSON alignment", 12, n-1),
                ("JSON overflow", 12, len(raw)), ("JSON syntax", 20, b"!!!!"),
                ("BIN type", end+4, b"NOPE"), ("BIN length", end, len(raw)-end-12)]:
            data = bytearray(raw)
            data[offset:offset+4] = replacement if isinstance(replacement, bytes) else struct.pack("<I", replacement)
            path.write_bytes(data)
            with self.subTest(label=label), self.assertRaises(ValueError):
                cast.inspect(path)
        for length in (end, end+7, len(raw)-4):
            path.write_bytes(raw[:8] + struct.pack("<I", length) + raw[12:length])
            with self.subTest(length=length), self.assertRaisesRegex(ValueError, "BIN"):
                cast.inspect(path)

    def test_inspect_buffer_bounds(self):
        path = self.root / "test.glb"
        pair.export_glb(path, "test", [part()], self.atlas)
        raw = path.read_bytes()
        n, = struct.unpack_from("<I", raw, 12)
        payload = raw[28+n:]

        def rewrite(table, index, changes, extra=b""):
            doc = json.loads(raw[20:20+n])
            doc[table][index].update(changes)
            meta = json.dumps(doc).encode()
            meta += b" " * (-len(meta) % 4)
            data = payload + extra
            header = struct.pack("<4sIII4s", b"glTF", 2, 28+len(meta)+len(data), len(meta), b"JSON")
            path.write_bytes(header + meta + struct.pack("<I4s", len(data), b"BIN\0") + data)

        for table, index, changes in [
                ("buffers", 0, {"uri": "external.bin"}), ("images", 0, {"bufferView": -1}),
                ("buffers", 0, {"byteLength": len(payload)+1}),
                ("buffers", 0, {"byteLength": len(payload)-4}),
                ("bufferViews", 1, {"buffer": False}), ("bufferViews", 2, {"byteOffset": -1}),
                ("bufferViews", -1, {"byteLength": len(payload)}),
                ("accessors", 1, {"count": 123456}), ("accessors", -1, {"byteOffset": 4}),
                ("accessors", 2, {"bufferView": -1}), ("bufferViews", 1, {"byteStride": 16})]:
            rewrite(table, index, changes)
            with self.subTest(table=table, changes=changes), self.assertRaises(ValueError):
                cast.inspect(path)
        rewrite("buffers", 0, {"byteLength": len(payload)+1}, b"X\0\0\0")
        self.assertEqual(cast.inspect(path)["joints"], 32)
        rewrite("buffers", 0, {"byteLength": len(payload)+1}, b"XY\0\0")
        with self.assertRaisesRegex(ValueError, "padding"):
            cast.inspect(path)


if __name__ == "__main__":
    unittest.main()
