"""Пляжная причёска: сетка, веса, цвет, зазор с телом, прежние герои без изменений."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import rig_levels
import studio
import studio_hair as hair


def build(folder, *args, **kw):
    kept = {}
    original = studio.native.write_geometry

    def spy(path, spec, trunk, coat, fit, skull, face, head, **rest):
        kept.update(spec=spec, trunk=trunk, skull=skull)
        return original(path, spec, trunk, coat, fit, skull, face, head, **rest)
    with patch.object(studio.native, "write_geometry", spy):
        kept["spec"], kept["meta"] = studio.References(*args, **kw).build(folder, "x", None)
    kept["seed"] = rig_levels.read_seed(folder/"base.gdseed")
    return kept


class Beach(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as d:
            cls.new = build(Path(d), "woman", None, "surf")
        with tempfile.TemporaryDirectory() as d:
            cls.old = build(Path(d), "woman", None, "surf", hair="locks")

    def test_recipe_and_marks(self):
        self.assertEqual(self.new["spec"]["hair"]["style"], "beach")
        info = self.new["seed"][0]
        name, fine = info["hair_style"]
        self.assertEqual(name, "beach")
        self.assertTrue(0 < fine < len(info["hair_ranges"]))
        self.assertIn("hair_front", info["rig_groups"])
        self.assertNotIn("hair_style", self.old["seed"][0])
        self.assertNotIn("hair", self.old["spec"])

    def test_body_and_face_do_not_move(self):
        """Причёска меняет только волосы: остальные вершины те же и идут в том же порядке."""
        rest = []
        for item in (self.new, self.old):
            info, data, _ = item["seed"]
            keep = np.ones(len(data["p"]), bool)
            for a, b in info["hair_ranges"]:
                keep[a:b] = False
            rest.append(data["p"][keep])
        moved = np.abs(rest[0]-rest[1]).max(1) > 0
        self.assertLess(moved.mean(), .005)                 # только две ушные раковины прижаты к голове
        self.assertLess(np.abs(rest[0]-rest[1]).max(), .0075)

    def test_strands_are_long_even_and_tapered(self):
        info, data, _ = self.new["seed"]
        rows = [data["p"][a:b] for a, b in info["hair_ranges"][:info["hair_style"][1]]]
        self.assertGreater(len(rows), 80)
        low = np.array([p[:, 1].min() for p in rows])
        self.assertLess(low.min(), 1.10)
        self.assertGreater(np.ptp(low), .05)                # неровные кончики
        for p in rows[::9]:
            tip = p[np.argsort(p[:, 1])[:6]]
            self.assertLess(np.linalg.norm(np.ptp(tip, axis=0)), .02)
        total = sum(len(p) for p in rows)
        self.assertLess(total, 40000)

    def test_rest_pose_stays_out_of_body(self):
        head = hair.Head(self.new["skull"], [p for p in self.old["trunk"] if p["positions"][:, 1].max() < 1.61])
        rng = np.random.default_rng(1)
        for azimuth in (60, 75, 90, 120, 179):
            line, _, ahead = hair._guide(head, 1, azimuth, 0., 1.12, rng, 40)
            low = line[line[:, 1] < 1.44]
            i = np.clip(np.round((low[:, 1]-1.02)/.01).astype(int), 0, 48)
            k = np.clip(np.round(np.abs(low[:, 0])/.01).astype(int), 0, 26)
            skin = head.front[i, k] if ahead else head.back[i, k]
            solid = np.abs(skin) < 5
            gap = (low[:, 2]-skin if ahead else skin-low[:, 2])[solid]
            self.assertGreater(gap.min(), .006, azimuth)

    def test_same_recipe_gives_same_mesh(self):
        with tempfile.TemporaryDirectory() as d:
            again = build(Path(d), "woman", None, "surf")
        for key in ("p", "weights", "tri"):
            np.testing.assert_array_equal(again["seed"][1][key], self.new["seed"][1][key])


class Color(unittest.TestCase):
    def test_palette(self):
        self.assertEqual(set(hair.palette("copper")), set(hair.KEYS))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"c.json"
            path.write_text(json.dumps(dict(root="#102030", length="#203040", tip="#304050", streak="#405060")), encoding="utf8")
            self.assertEqual(hair.palette(str(path))["root"], [16, 32, 48])
            path.write_text(json.dumps(dict(root="red", length="#203040", tip="#304050", streak="#405060")), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "rrggbb"):
                hair.palette(str(path))
        with self.assertRaisesRegex(ValueError, "нет такого набора"):
            hair.palette("зелёный")

    def test_useless_keys_are_named(self):
        with tempfile.TemporaryDirectory() as d, patch.object(studio.native, "create") as create:
            for args, word in ((["--figure", "man", "--hair", "beach"], "--hair beach"),
                               (["--figure", "woman", "--look", "classic", "--hair", "beach"], "--hair beach"),
                               (["--figure", "woman", "--hair-color", "sun"], "--hair-color"),
                               (["--figure", "woman", "--outfit", "surf", "--hair", "locks", "--hair-color", "sun"], "--hair-color"),
                               (["--figure", "woman", "--hair", "beach", "--hair-color", "нет"], "нет такого набора")):
                with self.subTest(args=args), patch.object(sys, "argv", ["studio.py", d+"/p", *args]):
                    with self.assertRaisesRegex(ValueError, word):
                        studio.main()
            create.assert_not_called()
            with patch.object(sys, "argv", ["studio.py", d+"/p", "--figure", "woman", "--hair", "beach", "--hair-color", "black"]):
                studio.main()
            self.assertEqual(create.call_args.kwargs["references"].hair, "beach")


if __name__ == "__main__":
    unittest.main()
