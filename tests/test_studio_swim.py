"""Купальник и макияж: своя сетка, чёткая ткань, целые веса, портрет прежнего размера."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import pair_rig
import studio
import studio_makeup as makeup
import studio_swim as swim


def detail(image):
    """Средний перепад соседних пикселей: у размытой ткани он около нуля."""
    return float(np.abs(np.diff(np.asarray(image.convert("L"), float), axis=1)).mean())


class Swim(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kept, original = {}, swim.wear
        def spy(trunk, coat, name):
            cls.kept["before"] = deepcopy(trunk)
            atlas = original(trunk, coat, name)
            cls.kept.update(trunk=deepcopy(trunk), atlas=atlas, coat=coat)
            return atlas
        swim.wear = spy
        cls.addClassCleanup(setattr, swim, "wear", original)
        with tempfile.TemporaryDirectory() as folder:
            cls.spec, cls.meta = studio.References("woman", None, "surf").build(Path(folder), "x", None)

    def test_parts_are_valid(self):
        for part in self.kept["trunk"]:
            self.assertTrue(np.isfinite(part["positions"]).all())
            if (part.get("weld") or "lock")[:4] != "lock":      # У волос и шеи v считается от листа тела, портрет ниже него.
                self.assertTrue(0 <= part["uv"].min() and part["uv"].max() <= 1)
            self.assertEqual(len(part["weights"]), len(part["positions"]))
            for row in part["weights"]:
                self.assertAlmostEqual(sum(row.values()), 1, 3)
                self.assertLessEqual(len(row), 4)

    def test_cloth_sits_over_skin_and_faces_out(self):
        by = {}
        for part in self.kept["trunk"]:
            by.setdefault(part.get("weld"), []).append(part)
        skin, top = by["torso"][0]["positions"], by["top"][0]
        for p in top["positions"][::37]:
            near = skin[np.argsort(((skin-p)**2).sum(1))[:3]].mean(0)
            self.assertGreater(np.hypot(*p[[0, 2]])-np.hypot(*near[[0, 2]]), -.004)
        for part in [top, *by["shorts"]]:
            p, f = part["positions"], part["faces"]
            n = np.cross(p[f[:, 1]]-p[f[:, 0]], p[f[:, 2]]-p[f[:, 0]])
            centre = p.mean(0)
            out = ((p[f].mean(1)-centre)*n)[:, [0, 2]].sum(1)
            self.assertGreater((out > 0).mean(), .8)

    def test_fabric_is_crisp(self):
        atlas, top = self.kept["atlas"], self.kept["coat"].height+36
        cloth = atlas.crop((4, top, 4+swim.SHEET[0], top+swim.SHEET[1]))
        self.assertGreater(detail(cloth), 4)
        self.assertGreater(detail(cloth), 3*detail(cloth.resize((143, 70)).resize(swim.SHEET)))
        with self.assertRaisesRegex(ValueError, "принт"):
            swim.wear([], self.kept["coat"], "checker")

    def test_rig_and_recipe(self):
        self.assertEqual(self.meta["rig_level"], "full")
        self.assertEqual(self.spec["outfit"], dict(kind="surf", fabric="hibiscus"))
        self.assertEqual(self.spec["look"], "island")


class Makeup(unittest.TestCase):
    def test_portrait_keeps_size_and_nail_swatch(self):
        face = Image.new("RGB", (1024, 820), (190, 130, 95))
        face.paste(studio.POLISH, (820, 551, 844, 575))
        for look in makeup.LOOKS:
            painted = makeup.paint(face, look, makeup.default_lids())
            self.assertEqual(painted.size, face.size)
            self.assertLess(np.abs(np.subtract(painted.getpixel(studio.NAIL), studio.POLISH)).max(), 12)
            np.testing.assert_array_equal(np.asarray(painted), np.asarray(makeup.paint(face, look, makeup.default_lids())))

    def test_welded_seam_has_one_normal(self):
        def strip(x0, z1):
            return dict(positions=np.array([[x0, 0, 0], [x0, 1, 0], [x0+1, 0, z1], [x0+1, 1, z1]], float), uv=np.zeros((4, 2)),
                        colors=np.ones((4, 3)), weights=[{"Hips": 1.}]*4, faces=np.array([[0, 2, 1], [1, 2, 3]]), weld="a")
        a, b = strip(0, 1.), strip(1, 0.)
        b["positions"][:2, 2] = 1.
        b["positions"][2:, 2] = 0.
        normals = pair_rig._geometry([a, b], 1.)[0][1]
        np.testing.assert_allclose(normals[2:4], normals[4:6], atol=1e-6)
        for part in (a, b):
            part.pop("weld")
        normals = pair_rig._geometry([a, b], 1.)[0][1]
        self.assertGreater(np.abs(normals[2]-normals[4]).max(), .5)


class Options(unittest.TestCase):
    """Ключ, который ничего не меняет, называется, а не пропадает."""
    def test_look_and_fabric_are_not_ignored(self):
        with tempfile.TemporaryDirectory() as d, patch.object(studio.native, "create") as create:
            for args, word in ((["--figure", "man", "--look", "island"], "--look"),
                               (["--figure", "woman", "--fabric", "hibiscus"], "--fabric")):
                with self.subTest(args=args), patch.object(sys, "argv", ["studio.py", d+"/p", *args]):
                    with self.assertRaisesRegex(ValueError, word):
                        studio.main()
            create.assert_not_called()
            for args in (["--figure", "man", "--look", "classic"], ["--figure", "woman", "--outfit", "surf"]):
                with self.subTest(args=args), patch.object(sys, "argv", ["studio.py", d+"/p", *args]):
                    studio.main()
            self.assertEqual(create.call_args.kwargs["references"].fabric, "hibiscus")


if __name__ == "__main__":
    unittest.main()
