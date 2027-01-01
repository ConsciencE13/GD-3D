"""Пропорции: звенья нужной длины, кисть, стопа и голова целые, опора клипов на полу, без ключа всё прежнее."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import native
import rig_levels
import studio
import studio_proportions as sp
import web_profile

LONG = sp.PRESETS["longlegs"]
# Ползунки тела из sculpt.gd: высота центра на обычном теле, полуширина колокола, коэффициент по X.
SLIDERS = {"chest": (1.28, .125, .145), "waist": (1.095, .108, .18), "hips": (.875, .158, .15)}
LINKS = {"thigh": ("Leg", "Shin"), "shin": ("Shin", "Boot"), "upper_arm": ("Arm", "Forearm"), "forearm": ("Forearm", "Hand")}


def world(info, data):
    at = data["rest"].astype(float)
    for i, parent in enumerate(info["parents"]):
        if parent >= 0:
            at[i] += at[parent]
    return dict(zip(info["names"], at))


class Rules(unittest.TestCase):
    def test_input(self):
        self.assertIsNone(sp.load(None))
        self.assertEqual(sp.load("longlegs"), LONG)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"p.json"
            path.write_text(json.dumps({"shin": 1.2}), encoding="utf8")
            self.assertEqual(sp.load(path), dict(thigh=1, shin=1.2, torso=1, upper_arm=1, forearm=1))
        for bad in ({}, {"neck": 1.1}, {"shin": 3}, {"shin": True}, {"shin": "1"}, {"shin": float("nan")}, [1]):
            with self.assertRaisesRegex(ValueError, "Пропорции"):
                sp.check(bad)
        with self.assertRaisesRegex(ValueError, "longlegs"):
            sp.load("нет такого")

    def test_ones_change_nothing(self):
        p = np.random.default_rng(1).uniform((-.9, 0, -.2), (.9, 1.8, .2), (500, 3))
        np.testing.assert_allclose(sp.Form({"shin": 1}).move(p), p, atol=1e-12)

    def test_field_never_folds(self):
        """Крайние значения всех звеньев: порядок точек вдоль звена сохраняется."""
        y, x = np.linspace(0, 1.8, 3000), np.linspace(0, .9, 3000)
        for side in (0, 1):
            form = sp.Form({k: v[side] for k, v in sp.LIMITS.items()})
            self.assertGreater(np.diff(form.move(np.column_stack((0*y, y, 0*y)))[:, 1]).min(), 0)
            self.assertGreater(np.diff(form.move(np.column_stack((x, 0*x+1.404, 0*x)))[:, 0]).min(), 0)

    def test_body_heights_return_the_old_anatomy(self):
        """По этой таблице sculpt.gd ищет талию, бёдра и грудь на вытянутом теле."""
        extremes = [{k: v[side] for k, v in sp.LIMITS.items()} for side in (0, 1)]
        for values in (LONG, *extremes):
            form = sp.Form(values)
            new, old = np.array(form.body_heights()).T
            self.assertGreater(np.diff(new).min(), 0)
            self.assertGreater(np.diff(old).min(), 0)
            self.assertLess(np.diff(old).max(), .0101)
            self.assertEqual((old[0], old[-1]), (0, 1.9))
            # sculpt.gd берёт сужение тела из первого шага: ниже щиколотки ничего не тянется.
            self.assertAlmostEqual(new[1]/old[1], form.unit, 4)
            for y, _, _ in SLIDERS.values():
                moved = float(form.move([0, y, 0])[1])
                self.assertAlmostEqual(np.interp(moved, new, old), y, 4)


class Built(unittest.TestCase):
    """Одна и та же заготовка пишется дважды: без пропорций и с ними."""
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.seeds, cls.specs, original = {}, {}, native.write_geometry

        def twice(path, spec, trunk, coat, fit, skull, face, head, *, rig_level, finish, form):
            for other, key in ((None, "plain"), (form, "long")):
                args = deepcopy((spec, trunk, coat, fit, skull, face, head))
                target = path if other else path.with_name("plain.gdseed")
                meta = original(target, *args, rig_level=rig_level, finish=finish, form=other)
                cls.seeds[name, key] = rig_levels.read_seed(target)
            return meta
        native.write_geometry = twice
        cls.addClassCleanup(setattr, native, "write_geometry", original)
        for name, rig, outfit in (("surf", "full", "surf"), ("dress", "core", "evening"), ("hands", "hands", "evening")):
            source = Path(folder.name)/name
            source.mkdir()
            cls.specs[name], _ = studio.References("woman", rig, outfit, proportions=LONG).build(source, "x", None)

    def pairs(self):
        for name in self.specs:
            with self.subTest(name=name):
                yield self.seeds[name, "plain"], self.seeds[name, "long"]

    def test_links_have_asked_length(self):
        for (i, a, _), (j, b, _) in self.pairs():
            p, q = world(i, a), world(j, b)
            for side in (".L", ".R"):
                for key, (start, end) in LINKS.items():
                    ratio = np.linalg.norm(q[end+side]-q[start+side])/np.linalg.norm(p[end+side]-p[start+side])
                    self.assertAlmostEqual(ratio, LONG[key], 4)
            self.assertAlmostEqual((q["Neck"]-q["Hips"])[1]/(p["Neck"]-p["Hips"])[1], LONG["torso"], 4)
            self.assertAlmostEqual(q["Boot.L"][1], p["Boot.L"][1], 5)
            self.assertAlmostEqual(q["Neck"][1]/j["scale"], p["Neck"][1]/i["scale"], 5)     # свет и камеры ищут шею здесь

    def test_hand_foot_head_keep_shape(self):
        for (i, a, _), (j, b, _) in self.pairs():
            np.testing.assert_array_equal(a["joints"], b["joints"])
            np.testing.assert_array_equal(a["weights"], b["weights"])
            np.testing.assert_array_equal(a["tri"], b["tri"])
            p, q = world(i, a), world(j, b)
            for root, limit in (("Hand.L", 1e-6), ("Hand.R", 1e-6), ("Toe.L", 1e-6), ("Head", 1e-6)):
                own = {i["names"].index(root)}
                for k, parent in enumerate(i["parents"]):
                    if parent in own:
                        own.add(k)
                mine = np.where(np.isin(a["joints"], list(own)), a["weights"], 0).sum(1) > .999
                if root == "Head":      # концы прядей ниже шеи едут вместе со спиной
                    mine &= a["p"][:, 1] > p["Neck"][1]
                self.assertGreater(mine.sum(), 20)
                np.testing.assert_allclose(b["p"][mine]-q[root], a["p"][mine]-p[root], atol=limit)
                for k in own-{i["names"].index(root)}:
                    np.testing.assert_allclose(b["rest"][k], a["rest"][k], atol=1e-6)

    def test_surface_does_not_flip(self):
        for (_, a, _), (_, b, _) in self.pairs():
            def normal(p):
                p = p.astype(float)[a["tri"]]
                return np.cross(p[:, 1]-p[:, 0], p[:, 2]-p[:, 0])
            m, n = normal(a["p"]), normal(b["p"])
            size = np.linalg.norm(m, axis=1)*np.linalg.norm(n, axis=1)
            big = size > 1e-13
            self.assertGreater(((m*n).sum(1)[big]/size[big]).min(), .2)

    def test_clips_keep_the_ground(self):
        for first, second in self.pairs():
            low = {}
            for key, (info, data, tracks) in (("plain", first), ("long", second)):
                pick = (data["p"][:, 1] < .05) | (np.arange(len(data["p"])) % 9 == 0)
                for clip in info["clips"]:
                    row = tracks[clip+".translation.Hips"].astype(float)
                    times = np.linspace(0, row[-1, 0], 41)
                    hips = np.column_stack([np.interp(times, row[:, 0], row[:, k]) for k in (1, 2, 3)])
                    turns = sp._rotations(tracks, clip, info["names"], times)
                    low[key, clip] = sp.lowest(data["rest"].astype(float), info["parents"], turns, hips,
                                               data["p"][pick].astype(float), data["joints"][pick], data["weights"][pick].astype(float))
            for clip in first[0]["clips"]:
                np.testing.assert_allclose(low["long", clip], low["plain", clip], atol=.002)
                for key in set(first[2]) | set(second[2]):
                    if ".rotation." in key:
                        np.testing.assert_array_equal(first[2][key], second[2][key])

    def test_audit_checks_the_hips_height(self):
        info, _, tracks = self.seeds["surf", "long"]
        spec = dict(self.specs["surf"], rig=info["rig_level"])
        key = "Stand.translation.Hips"
        plain = self.seeds["surf", "plain"][2][key]
        for name, track in (("ok", tracks[key]), ("not_settled", plain), ("sunk", tracks[key]-[0, 0, .3, 0]),
                            ("slid", tracks[key]+[0, .05, 0, 0])):
            project = self.root/("audit_"+name)
            source = project/"source"/"x"
            source.mkdir(parents=True)
            with ZipFile(self.root/"surf"/"base.gdseed") as old, ZipFile(source/"base.gdseed", "w") as new:
                for item in old.namelist():
                    new.writestr(item, np.asarray(track, "<f4").tobytes() if item == key else old.read(item))
            (source/"design.json").write_text(json.dumps(spec), encoding="utf8")
            entry = dict(ref="native", joints=len(info["names"]),
                         rig=dict(level=info["rig_level"], groups=info["rig_groups"]))
            (project/"cast.json").write_text(json.dumps(dict(x=entry)), encoding="utf8")
            with self.subTest(name=name):
                if name == "ok":
                    self.assertEqual(rig_levels.audit(project, "x")["actor"], "x")
                else:
                    with self.assertRaisesRegex(ValueError, "таз"):
                        rig_levels.audit(project, "x")

    def test_recipe(self):
        for name, spec in self.specs.items():
            self.assertEqual(spec["proportions"], LONG)
            self.assertEqual(self.seeds[name, "long"][0]["proportions"], LONG)
            self.assertNotIn("proportions", self.seeds[name, "plain"][0])
            self.assertEqual(self.seeds[name, "long"][0]["body_heights"], sp.Form(LONG).body_heights())
            self.assertNotIn("body_heights", self.seeds[name, "plain"][0])
            self.assertEqual(spec["cm"], 176.5)


@unittest.skipUnless(os.getenv("GD_RIG_GODOT"), "GD_RIG_GODOT=1 собирает героя и проверяет ползунки тела в Godot без окна")
class Sliders(unittest.TestCase):
    def test_shapes_follow_anatomy(self):
        """Сдвиги из готового mesh.res равны колоколу sculpt.gd на той же анатомии, что и у обычного тела."""
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            project, data = tmp/"hero", tmp/"data"
            data.mkdir()
            run = [sys.executable, "-B", ROOT/"scripts/studio.py", project, "--figure", "woman", "--id", "hero",
                   "--outfit", "surf", "--proportions", "longlegs"]
            subprocess.run(run, capture_output=True, text=True, encoding="utf8", check=True)
            meta = web_profile.call_godot(project, "hero", "export_preview.gd", data, "PREVIEW_OK ", tmp)
            info, seed, _ = rig_levels.read_seed(project/"source/hero/base.gdseed")
            p = np.frombuffer((data/"positions.bin").read_bytes(), "<f4").reshape(-1, 3).astype(float)
            move = np.frombuffer((data/"shapes.bin").read_bytes(), "<f4").reshape(len(meta["keys"]), -1, 3)
            alpha = np.frombuffer((data/"colors.bin").read_bytes(), "<f4").reshape(-1, 4)[:, 3]
        bones = np.array([n.split(".")[0] for n in info["names"]])[seed["joints"][:, 0]]
        torso = np.isin(bones, ["Hips", "Leg", "LegTwist", "Spine", "Spine2", "Chest", "Neck"]) & (alpha == 0)
        torso &= (np.arange(len(p)) < info["head_start"]) & (np.abs(p[:, 0]) > .05*info["scale"])
        new, old = np.array(info["body_heights"]).T
        y = p[torso, 1]/info["scale"]
        h = np.interp(y, new, old)
        for key, (centre, radius, gain) in SLIDERS.items():
            with self.subTest(key=key):
                weight = move[meta["keys"].index(key)][torso, 0]/(p[torso, 0]*gain)
                bell = np.maximum(0, 1-(h-centre)**2/(4*radius*radius))**4
                if key == "chest":
                    t = np.clip((h-1.35)/.10, 0, 1)
                    bell *= 1-t*t*(3-2*t)
                np.testing.assert_allclose(weight, bell, atol=2e-3)
                self.assertGreater(weight.max(), .95)
                moved = float(sp.Form(LONG).move([0, centre, 0])[1])
                self.assertLess(abs(y[np.argmax(weight)]-moved), .010)


if __name__ == "__main__":
    unittest.main()
