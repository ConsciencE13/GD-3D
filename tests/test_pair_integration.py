"""End-to-end checks for the two-sheet project builder. No engine required."""
import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import cast
import gd
import pair
from audit_rig import Rig


BODY = ROOT / "examples/body.png"
HEAD = ROOT / "examples/head.png"
DUTY = ROOT / "examples/duty.png"


def channels(result):
    """Read back geometry and PNG pixels, independently of the build receipts."""
    report = cast.read(result["report"])
    rig = Rig(Path(result["glb"]).read_bytes())
    prim, = rig.doc["meshes"][0]["primitives"]
    attrs = [rig.read(index) for index in prim["attributes"].values()]
    view = rig.doc["bufferViews"][rig.doc["images"][0]["bufferView"]]
    start = view.get("byteOffset", 0)
    png = rig.buf[start:start + view["byteLength"]]
    fingerprints = {}
    split = report["body"]["triangles"]
    with Image.open(io.BytesIO(png)) as atlas:
        for key, faces in (("body", rig.f[:split]), ("head", rig.f[split:])):
            indices = np.unique(faces)
            geometry = hashlib.sha256((faces - indices.min()).tobytes())
            for arr in attrs:
                geometry.update(arr[indices].tobytes())
            w, h = report[key]["uv_px"]
            y = 0 if key == "body" else atlas.height - h
            pixels = atlas.crop((0, y, w, y+h)).tobytes()
            fingerprints[key] = (geometry.hexdigest(), hashlib.sha256(pixels).hexdigest())
    return fingerprints


class PairIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="gd-pair-")
        cls.addClassCleanup(scratch.cleanup)
        cls.root = Path(scratch.name).resolve()
        cls.project = cls.root / "original"
        cls.marks = pair.measure(BODY, HEAD)
        cls.plain = pair.create(cls.project, "lead", BODY, HEAD, cls.marks)
        cls.original = channels(cls.plain)

    def test_product_version_and_existing_format(self):
        report = cast.read(self.plain["report"])
        self.assertEqual(report["generator_version"], "1.1")
        self.assertEqual(report["format"], "gd-psx-pair/0.9")
        take = cast.read(self.project / "take.json")
        self.assertEqual(take["version"], "0.1")
        self.assertEqual(take["title"], "GD-3D 1.1 / lead")
        self.assertIn(take["title"], (self.project / "project.godot").read_text("utf8"))

    def test_add_second_portrait(self):
        self.assertEqual(self.marks, cast.read(ROOT / "examples/marks.json"))
        self.assertEqual(pair.measure(BODY, DUTY), cast.read(ROOT / "examples/duty.json"))
        take = self.project / "take.json"
        before = (take.read_bytes(), cast.read(self.project / "cast.json")["lead"])
        args = ["gd.py", "pair", str(self.project), "duty", "--add",
                "--body", str(BODY), "--head", str(DUTY)]
        with patch.object(sys, "argv", args):
            added = gd.main()
        bank = cast.read(self.project / "cast.json")
        self.assertEqual(set(bank), {"lead", "duty"})
        self.assertEqual((take.read_bytes(), bank["lead"]), before)
        cast.verify(self.project, {}, [{"cast": key} for key in bank])
        self.assertEqual(self.plain["body"], added["body"])
        self.assertNotEqual(self.plain["head"], added["head"])
        actual = channels(added)
        self.assertEqual(self.original["body"], actual["body"])
        self.assertNotEqual(self.original["head"][0], actual["head"][0])
        self.assertNotEqual(self.original["head"][1], actual["head"][1])

    def test_separate_measurements(self):
        for changed, key, delta, same in (("body", "build", .08, "head"),
                                          ("head", "mouth_y", 6, "body")):
            with self.subTest(changed=changed):
                marks = pair.measure(BODY, HEAD)
                marks[changed][key] += delta
                variant = pair.create(self.root / key, "lead", BODY, HEAD, marks)
                self.assertNotEqual(self.plain[changed], variant[changed])
                self.assertEqual(self.plain[same], variant[same])
                actual = channels(variant)
                self.assertEqual(self.original[same], actual[same])
                self.assertNotEqual(self.original[changed][0], actual[changed][0])

    def test_repeat_and_verify_corruption(self):
        project = self.root / "repeat"
        replay = pair.create(project, "lead", BODY, HEAD, cast.read(self.project / "pair/lead/marks.json"))
        for key in ("glb", "report"):
            self.assertEqual(Path(replay[key]).read_bytes(), Path(self.plain[key]).read_bytes())
        actors = [{"cast": "lead"}]
        cast.verify(project, {}, actors)
        for path in (project / "pair/lead/marks.json", Path(replay["report"]), Path(replay["glb"])):
            with self.subTest(file=path.name):
                clean = path.read_bytes()
                try:
                    path.write_bytes(clean + b" ")
                    with self.assertRaises(ValueError):
                        cast.verify(project, {}, actors)
                finally:
                    path.write_bytes(clean)
        cast.verify(project, {}, actors)

    def test_rejected_inputs_are_not_published(self):
        dest = self.root / "rejected"
        for body, head in ((HEAD, BODY), (BODY, BODY)):
            with self.assertRaises(ValueError):
                pair.measure(body, head)
            with self.assertRaises(ValueError):
                pair.create(dest, "lead", body, head, self.marks)
            self.assertFalse(dest.exists())
        registry = self.project / "cast.json"
        before = registry.read_bytes()
        with self.assertRaises(ValueError):
            pair.create(self.project, "lead", BODY, HEAD, self.marks, add=True)
        invalid = pair.measure(BODY, HEAD)
        invalid["head"]["front"][0] = -1
        with self.assertRaises(ValueError):
            pair.create(self.project, "invalid", BODY, HEAD, invalid, add=True)
        self.assertFalse((self.project / "cast/invalid.glb").exists())
        self.assertFalse((self.project / "pair/invalid").exists())
        self.assertEqual(registry.read_bytes(), before)
        self.assertFalse(list(self.project.glob(".pair-*")))


if __name__ == "__main__":
    unittest.main()
