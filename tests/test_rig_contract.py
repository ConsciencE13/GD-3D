"""Exercise packed RIG-32 payloads directly, without Godot or an external catalog."""
import copy
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import cast
import rig
import rig_schema as schema

KATE = ROOT / "assets/pair/kate/kate.glb"
VIBEMAN = ROOT / "assets/cast/vibeman.glb"


def offset(doc, i):
    a = doc["accessors"][i]
    view = doc["bufferViews"][a["bufferView"]]
    return view.get("byteOffset", 0) + a.get("byteOffset", 0)


def write_glb(path, doc, buf):
    data = json.dumps(doc).encode()
    data += b" " * (-len(data) % 4)
    header = struct.pack("<4sIII4s", b"glTF", 2, 28+len(data)+len(buf), len(data), b"JSON")
    path.write_bytes(header + data + struct.pack("<I4s", len(buf), b"BIN\0") + buf)


class RigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc, cls.buf, _ = cast.load_glb(KATE)
        cls.attrs = cls.doc["meshes"][0]["primitives"][0]["attributes"]

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "actor.glb"

    def test_all_embedded_actors(self):
        for path in [KATE, *(ROOT / "assets/cast" / (name+".glb") for name in cast.REFS)]:
            with self.subTest(model=path.name):
                result = rig.inspect(path)
                self.assertEqual(result["sha256"], cast.sha(path))
                self.assertEqual((result["weighted_joints"], result["joints"]), (32, 32))
                self.assertEqual(tuple(result["clips"]), schema.CLIPS)
                self.assertEqual(list(result["channels"].values()), [11, 11, 12, 21, 30])
                np.testing.assert_allclose(list(result["durations"].values()), [1, 1.12, 3.2, 3.6, 1.8])

    def test_invalid_structure(self):
        for change in ("boolean", "hierarchy", "sampler", "target", "missing", "count", "bounds"):
            doc = copy.deepcopy(self.doc)
            clip = doc["animations"][3]
            if change == "boolean":
                doc["nodes"][0]["skin"] = False
            elif change == "hierarchy":
                doc["nodes"][1]["children"].pop()
            elif change == "sampler":
                clip["channels"][0]["sampler"] = -1
            elif change == "target":
                clip["channels"][1]["target"] = clip["channels"][0]["target"]
            elif change == "missing":
                clip["channels"].pop()
                clip["samplers"].pop()
            elif change == "count":
                doc["accessors"][self.attrs["WEIGHTS_0"]]["count"] -= 1
            elif change == "bounds":
                doc["accessors"][clip["samplers"][0]["input"]]["max"] = [3]
            write_glb(self.path, doc, self.buf)
            with self.subTest(change=change), self.assertRaises(ValueError):
                rig.inspect(self.path)

    def test_binary_corruption(self):
        walk = self.doc["animations"][1]["samplers"]
        t = walk[0]["input"]
        for i, skip, fmt, value, error in [
                (self.doc["skins"][0]["inverseBindMatrices"], 0, "f", 0, "inverse bind"),
                (self.attrs["JOINTS_0"], 0, "H", 32, "JOINTS_0"),
                (self.attrs["WEIGHTS_0"], 0, "f", -0.1, "WEIGHTS_0"),
                (self.attrs["WEIGHTS_0"], 0, "f", 0.01, "WEIGHTS_0"),
                (self.attrs["WEIGHTS_0"], 0, "f", np.nan, "WEIGHTS_0"),
                (t, 0, "f", -1, "key times"), (t, 4, "f", 0, "key times"),
                (t, 4, "f", 3, "key times"), (t, 8, "f", np.inf, "key times"),
                (walk[0]["output"], 0, "f", np.nan, "Non-finite"),
                (walk[1]["output"], 0, "f", 2, "quaternion")]:
            buf = bytearray(self.buf)
            struct.pack_into("<"+fmt, buf, offset(self.doc, i)+skip, value)
            write_glb(self.path, self.doc, buf)
            with self.subTest(accessor=i, value=value), self.assertRaisesRegex(ValueError, error):
                rig.inspect(self.path)

    def test_missing_finger_and_static_head(self):
        buf = bytearray(self.buf)
        ids = np.frombuffer(buf, "<u2", count=self.doc["accessors"][self.attrs["JOINTS_0"]]["count"]*4,
                            offset=offset(self.doc, self.attrs["JOINTS_0"]))
        ids[ids == schema.NAMES.index("Index.L")] = schema.NAMES.index("Boot.R")
        write_glb(self.path, self.doc, buf)
        with self.assertRaisesRegex(ValueError, "Index.L"):
            rig.inspect(self.path)
        buf = bytearray(self.buf)
        clip = self.doc["animations"][2]
        head = next(v for name, _, _, _, v in rig._tracks(self.doc, buf, clip) if name == "Head")
        head[:] = head[0]
        head[::2] *= -1
        write_glb(self.path, self.doc, buf)
        with self.assertRaisesRegex(ValueError, "Static animation"):
            rig.inspect(self.path)

    def test_named_actions_need_their_own_motion(self):
        for i, freeze, expected in [
                (1, {"Leg.R"}, "leg motion"),
                (3, {f+s for f in schema.FINGERS for s in schema.SIDES}, "finger motion"),
                (4, {"Hips"}, "hip motion")]:
            buf = bytearray(self.buf)
            for name, _, _, _, values in rig._tracks(self.doc, buf, self.doc["animations"][i]):
                if name in freeze:
                    values[:] = values[0]
            write_glb(self.path, self.doc, buf)
            with self.subTest(clip=schema.CLIPS[i]), self.assertRaisesRegex(ValueError, expected):
                rig.inspect(self.path)

    def test_transfer_uses_names_and_original_grids(self):
        src, data, _ = cast.load_glb(VIBEMAN)
        # Permute two source node IDs without changing joint slots or the motion.
        swap = {1: 6, 6: 1}
        src["nodes"][1], src["nodes"][6] = src["nodes"][6], src["nodes"][1]
        for item in [*src["nodes"], src["scenes"][0], src["skins"][0]]:
            for key in ("nodes", "children", "joints"):
                if key in item:
                    item[key] = [swap.get(i, i) for i in item[key]]
        src["skins"][0]["skeleton"] = 6
        for clip in src["animations"]:
            for ch in clip["channels"]:
                target = ch["target"]
                target["node"] = swap.get(target["node"], target["node"])
        source = self.path.with_name("source.glb")
        write_glb(source, src, data)
        rig.transfer(source, KATE, self.path, clip="Walk_In_Place")
        doc, buf, _ = cast.load_glb(self.path)
        self.assertEqual(doc["nodes"], self.doc["nodes"])
        self.assertEqual(doc["skins"], self.doc["skins"])
        prefix = offset(self.doc, self.doc["animations"][0]["samplers"][0]["input"])
        self.assertEqual(buf[:prefix], self.buf[:prefix])
        for i, clip in enumerate(doc["animations"]):
            donor, raw = (src, data) if i == 1 else (self.doc, self.buf)
            before = list(rig._tracks(donor, raw, donor["animations"][i]))
            after = list(rig._tracks(doc, buf, clip))
            for (bone, path, _, t, v), (name, kind, _, u, w) in zip(before, after, strict=True):
                self.assertEqual((name, kind), (bone, path))
                np.testing.assert_array_equal(t, u)
                if i == 1 and path == "translation":
                    self.assertEqual(len(u), 33)
                    ratio = doc["nodes"][1]["translation"][1] / src["nodes"][6]["translation"][1]
                    np.testing.assert_allclose(w, v.astype(float)*ratio, atol=1e-7)
                else:
                    np.testing.assert_array_equal(v, w)
        with self.assertRaises(FileExistsError):
            rig.transfer(source, KATE, self.path)


if __name__ == "__main__":
    unittest.main()
