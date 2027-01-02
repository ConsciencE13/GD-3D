"""Уровни рига core, hands, full: порядок костей, веса, клипы, выбор уровня и правила."""
import contextlib
from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import cast
import gd
import pair
import pair_rig
import rig_grasp
import rig_levels as levels
import rig_schema as schema
import studio


def quat(axis, degrees):
    half = np.radians(degrees)/2
    return np.r_[np.sin(half)*np.asarray(axis, float)/np.linalg.norm(axis), np.cos(half)]


def matrix(q):
    x, y, z, w = q
    return np.array([[1-2*(y*y+z*z), 2*(x*y-w*z), 2*(x*z+w*y)], [2*(x*y+w*z), 1-2*(x*x+z*z), 2*(y*z-w*x)],
                     [2*(x*z-w*y), 2*(y*z+w*x), 1-2*(x*x+y*y)]])


def deform(seed, turns):
    """Скиннинг NumPy. turns: {кость: кватернион}; ведомые кости считаются по правилам."""
    info, data, _ = seed
    names = info["names"]
    q = {n: np.array([0., 0, 0, 1]) for n in names}
    q.update(turns)
    for rule in info.get("rig_drive", []):
        if rule["bone"] not in turns:
            q[rule["bone"]] = levels.drive(rule, q[rule["source"]])[0]
    R, T, rest = [], [], []
    for i, parent in enumerate(info["parents"]):
        r, t = matrix(q[names[i]]), data["rest"][i].astype(float)
        rest.append(t if parent < 0 else rest[parent]+t)
        R.append(r if parent < 0 else R[parent]@r)
        T.append(t if parent < 0 else R[parent]@t+T[parent])
    R, T, rest = map(np.array, (R, T, rest))
    ids, w = data["joints"], data["weights"].astype(float)
    p = np.einsum("vkij,vkj->vki", R[ids], data["p"].astype(float)[:, None]-rest[ids])+T[ids]
    return (p*w[..., None]).sum(1), dict(zip(names, rest))


class RigLevelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        root = Path(cls.temp.name)
        cls.seed, cls.meta = {}, {}
        for figure, level in (("woman", "core"), ("woman", "hands"), ("woman", None), ("man", None)):
            source = root/f"{figure}-{level}"
            source.mkdir()
            _, meta = studio.References(figure, level).build(source, "hero", None)
            cls.meta[figure, level] = meta
            cls.seed[figure, level] = levels.read_seed(source/"base.gdseed")
        cls.core_bytes = (root/"woman-core/base.gdseed").read_bytes()
        again = root/"again"
        again.mkdir()
        studio.References("woman").build(again, "hero", None)
        cls.default_bytes = (again/"base.gdseed").read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_core_is_untouched(self):
        # References без уровня остаётся прежним путём; явный core обязан совпасть с ним побайтно.
        self.assertEqual(self.core_bytes, self.default_bytes)
        info, data, tracks = self.seed["woman", "core"]
        self.assertEqual(tuple(info["names"]), schema.NAMES)
        self.assertFalse({"rig_level", "rig_groups", "rig_drive", "landmarks_mm"} & set(info))
        self.assertEqual((info["vertices"], info["triangles"], len(tracks)), (14001, 19368, 85))
        rest = pair_rig.rest_pose()
        world = {}
        for name, at in zip(schema.NAMES, data["rest"].astype(float)):
            world[name] = world.get(schema.PARENT[name], 0)+at
        for name in ("Hips", "Head", "Arm.L", "Toe.R"):
            np.testing.assert_allclose(world[name], rest[name]*info["scale"], atol=1e-6)

    def test_order_parents_and_counts(self):
        self.assertEqual(len(levels.names("core")), 32)
        self.assertEqual(len(levels.names("hands")), 52)
        self.assertEqual(len(levels.names("full", [])), 77)
        self.assertEqual(len(levels.names("full")), 92)
        for level in levels.CHOICES:
            bones = levels.names(level)
            self.assertEqual(bones[:32], schema.NAMES)
            self.assertEqual(len(bones), len(set(bones)))
        self.assertEqual(levels.names("full")[:52], levels.names("hands"))
        parents = [pair_rig.JOINT.get(p, -1) for p in schema.PARENT.values()]
        for key, (info, _, _) in self.seed.items():
            with self.subTest(hero=key):
                self.assertEqual(info["parents"][:32], parents)
                self.assertTrue(all(p < i for i, p in enumerate(info["parents"])))

    def test_weights(self):
        for key, (info, data, _) in self.seed.items():
            with self.subTest(hero=key):
                w, ids = data["weights"].astype(float), data["joints"]
                self.assertEqual(w.shape[1], 4)
                np.testing.assert_allclose(w.sum(1), 1, atol=1e-6)
                self.assertEqual(set(np.unique(ids[w > 0])), set(range(len(info["names"]))))

    def test_old_clips_are_exact_and_new_tracks_follow_the_rule(self):
        original = self.seed["woman", "core"][2]
        info, _, tracks = self.seed["woman", None]
        for key, keys in original.items():
            np.testing.assert_array_equal(keys, tracks[key])
        rules = {r["bone"]: r for r in info["rig_drive"]}
        for key in set(tracks)-set(original):
            clip, _, bone = key.split(".", 2)
            source = tracks[f"{clip}.rotation.{rules[bone]['source']}"]
            np.testing.assert_allclose(tracks[key][:, 1:], levels.drive(rules[bone], source[:, 1:]), atol=1e-6)
        self.assertIn("Hand_Signal.rotation.Index2.L", tracks)

    def test_rule_bends_only_toward_the_palm(self):
        rules = {r["bone"]: r for r in self.seed["woman", None][0]["rig_drive"]}
        for side in (".L", ".R"):
            rule = rules["Index2"+side]
            bent = levels.twist(levels.drive(rule, quat(rule["axis"], 60)), rule["axis"])[0]
            back = levels.twist(levels.drive(rule, quat(rule["axis"], -30)), rule["axis"])[0]
            self.assertGreater(bent, 60)
            self.assertLessEqual(abs(back), 10)
            self.assertAlmostEqual(float(levels.twist(levels.drive(rule, quat([1, 0, 0], 50)), rule["axis"])[0]),
                                   0, delta=8)

    def test_forearm_keeps_volume_in_a_right_angle_twist(self):
        def thickness(key):
            info, data, _ = self.seed["woman", key]
            turned, rest = deform(self.seed["woman", key], {"Hand.R": quat([1, 0, 0], 90)})
            a, b = rest["Forearm.R"][0], rest["Hand.R"][0]
            p = data["p"].astype(float)
            # Сама трубка кожи: без браслетов, уже запястья до среза кисти.
            u = (p[:, 0]-a)/(b-a)
            line = np.hypot(p[:, 1]-rest["Hand.R"][1], p[:, 2]-rest["Hand.R"][2])
            sel = (u > .3) & (u < 1.02) & (line < .06)
            now = np.hypot(turned[:, 1]-rest["Hand.R"][1], turned[:, 2]-rest["Hand.R"][2])
            return float((now[sel]/line[sel]).min())
        self.assertLess(thickness("core"), .80)
        self.assertGreater(thickness(None), .90)

    def test_fist_brings_finger_tips_to_the_palm(self):
        def gap(key):
            seed = self.seed["woman", key]
            shape = levels.hand_shape("fist", ".R", level=key or "full")
            rules = {r["bone"]: r for r in seed[0].get("rig_drive", [])}
            turns = {}
            for bone, (x, y, z) in shape.items():
                q = quat([0, 1, 0], y), quat([1, 0, 0], x), quat([0, 0, 1], z)
                turns[bone] = self._mul(self._mul(q[0], q[1]), q[2])
            for bone in [b for b in turns if b in rules]:
                base = levels.drive(rules[bone], turns.get(rules[bone]["source"], [0, 0, 0, 1]))[0]
                turns[bone] = self._mul(base, turns[bone])
            moved, rest = deform(seed, turns)
            info, data, _ = seed
            tip = info["names"].index("Middle3.R" if key != "core" else "Middle.R")
            mine = ((data["joints"] == tip)*data["weights"]).sum(1) > .95
            far = mine & (data["p"][:, 0] < data["p"][mine, 0].min()+.012)
            return float(np.linalg.norm(moved[far].mean(0)-rest["Hand.R"]))
        self.assertLess(gap(None), .078)
        self.assertGreater(gap("core"), gap(None)+.015)

    @staticmethod
    def _mul(a, b):
        x1, y1, z1, w1 = a
        x2, y2, z2, w2 = b
        return np.array([w1*x2+x1*w2+y1*z2-z1*y2, w1*y2-x1*z2+y1*w2+z1*x2,
                         w1*z2+x1*y2-y1*x2+z1*w2, w1*w2-x1*x2-y1*y2-z1*z2])

    def test_blink_closes_and_jaw_opens(self):
        for figure in ("woman", "man"):
            seed = self.seed[figure, None]
            info, data, _ = seed
            names, k = info["names"], info["scale"]
            start = info["head_start"]
            p = data["p"][start:start+info["face_count"]].astype(float)
            turns = {b+s: quat([1, 0, 0], a) for s in schema.SIDES for b, a in (("LidUp", 40), ("LidLow", -12))}
            closed = deform(seed, turns)[0][start:start+info["face_count"]]
            w = np.zeros((len(p), len(names)))
            np.put_along_axis(w, data["joints"][start:start+len(p)], data["weights"][start:start+len(p)], 1)
            up, low = w[:, names.index("LidUp.L")], w[:, names.index("LidLow.L")]
            with self.subTest(figure=figure):
                # Край верхнего века опускается не меньше чем на 5 мм основы, нижнее чуть поднимается.
                self.assertLess((closed[up > .4]-p[up > .4])[:, 1].min(), -.005*k)
                self.assertGreater((closed[low > .5]-p[low > .5])[:, 1].max(), .0008*k)
                opened = deform(seed, {"Jaw": quat([1, 0, 0], 18)})[0][start:start+len(p)]
                jaw = w[:, names.index("Jaw")]+w[:, names.index("LipLow")]
                self.assertLess((opened[jaw > .9]-p[jaw > .9])[:, 1].min(), -.02*k)
                self.assertLess(np.abs(opened[jaw == 0]-p[jaw == 0]).max(), 1e-6)

    def test_face_at_rest_matches_the_portrait_mesh(self):
        a_info, a, _ = self.seed["woman", "core"]
        b_info, b, _ = self.seed["woman", None]
        for axis in range(3):
            old = a["p"][a_info["head_start"]:, axis]
            new = b["p"][b_info["head_start"]:, axis]
            self.assertAlmostEqual(float(old.min()), float(new.min()), delta=.001)
            self.assertAlmostEqual(float(old.max()), float(new.max()), delta=.001)
        self.assertEqual(len(b_info["landmarks_mm"]), 3)

    def test_default_picks_full_and_explains_lowering(self):
        self.assertEqual(self.meta["woman", None]["rig_report"]["level"], "full")
        self.assertEqual(self.meta["man", None]["rig_report"]["bones"], 77)
        self.assertNotIn("rig_report", self.meta["woman", "core"])
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)
            spec = studio._kate_marks()
            report, trunk, coat, skull, face = pair.sheet_geometry(
                "hero", pair.KATE/"body.png", pair.KATE/"head.png", deepcopy(spec))
        bare = [{k: v for k, v in p.items() if k != "grid"} for p in skull]
        args = report["body_fit"], report["head_fit"], face, coat
        skeleton, body, _, chosen = levels.choose(None, trunk, bare, *args)
        self.assertEqual((chosen["level"], len(skeleton.names)), ("hands", 52))
        self.assertIn("full", chosen["lowered"][0])
        plain = [{k: v for k, v in p.items() if k != "tag"} for p in trunk]
        skeleton, body, _, chosen = levels.choose(None, plain, bare, *args)
        self.assertIsNone(skeleton)
        self.assertIs(body, plain)
        self.assertEqual((chosen["level"], len(chosen["lowered"])), ("core", 2))
        with self.assertRaisesRegex(ValueError, "Риг full невозможен"):
            levels.choose("full", plain, bare, *args)
        with self.assertRaises(ValueError):
            levels.choose("RIG-64", trunk, skull, *args)

    def test_unknown_portrait_finds_the_irises(self):
        import rig_face
        book = json.loads(rig_face.EYES.read_text(encoding="utf8"))
        spec = studio._kate_marks()
        report, _, coat, skull, face = pair.sheet_geometry(
            "hero", pair.KATE/"body.png", pair.KATE/"head.png", deepcopy(spec))
        measured = rig_face.Marks(face, coat, rig_face.Grid(skull[0]).uv, rig_face.Grid(skull[0]))
        with tempfile.TemporaryDirectory() as folder:
            bare = Path(folder)/"eyes.json"
            bare.write_text(json.dumps({"default": book["default"]}), encoding="utf8")
            with patch.object(rig_face, "EYES", bare):
                guess = rig_face.Marks(face, coat, rig_face.Grid(skull[0]).uv, rig_face.Grid(skull[0]))
        np.testing.assert_allclose(guess.centre, measured.centre, atol=3)
        self.assertAlmostEqual(guess.gap, measured.gap, delta=8)
        self.assertIn("проверь", guess.source)

    def test_cast_record_and_take_bones(self):
        self.assertEqual(levels.record_names({}), schema.NAMES)
        entry = dict(rig=dict(level="full", groups=levels.groups("full", [])))
        self.assertEqual(len(levels.record_names(entry)), 77)
        for broken in (dict(level="core", groups=[]), dict(level="hands", groups=[]), dict(level="full"), []):
            with self.subTest(record=broken), self.assertRaises(ValueError):
                levels.record_names(dict(rig=broken))

    def test_hand_shapes(self):
        for name in ("relaxed", "fist", "point", "pinch", "grip", "glass", "phone", "flip", "flip_open",
                     "phone_hold", "phone_selfie", "phone_call"):
            right, left = (levels.hand_shape(name, s) for s in (".R", ".L"))
            self.assertEqual({b[:-2] for b in right}, {b[:-2] for b in left})
            for bone, (x, y, z) in right.items():
                self.assertEqual(left[bone[:-2]+".L"], [x, -y, -z])
            self.assertTrue(set(levels.hand_shape(name, ".R", level="core")) <= set(schema.NAMES))
        thin, thick = (levels.hand_shape("grip", ".R", diameter_mm=d)["Index.R"][2] for d in (20, 80))
        self.assertGreater(thin, thick+15)
        with self.assertRaises(ValueError):
            levels.hand_shape("wave", ".R")

    def test_flat_grasp_touches_without_sinking(self):
        import rig_grasp
        for name, box in (("phone", [70, 10, 146]), ("flip", [50, 22, 96]), ("flip_open", [50, 11, 96])):
            item, report = rig_grasp.solve(box)
            with self.subTest(shape=name):
                for finger, row in report.items():
                    self.assertLess(abs(row["pad_gap_mm"]), 2.5, finger)
                    self.assertGreater(row["deepest_mm"], -3, finger)
                for bone, angles in levels.hand_book()[name]["bones"].items():
                    np.testing.assert_allclose(item["bones"][bone], angles, atol=1.5)
        with self.assertRaises(ValueError):
            rig_grasp.solve([120, 10, 146])

    def test_hand_asset_matches_the_schema(self):
        with np.load(levels.HAND) as data:
            joints, flex = data["joints"]*1000, data["flex"]
        skeleton = levels.Skeleton("hands")
        world = skeleton.world()
        for i, finger in enumerate(schema.FINGERS):
            for k, part in enumerate(("", "2", "3")):
                at = (world[finger+part+".R"]-world["Hand.R"])*1000
                np.testing.assert_allclose(at, joints[i, k], atol=.02)
        for rule in skeleton.rules():
            if rule["bone"].endswith("2.R"):
                np.testing.assert_allclose(rule["axis"], flex[schema.FINGERS.index(rule["source"][:-2]), 0], atol=2e-3)

    @unittest.skipUnless(os.getenv("GD_RIG_GODOT"), "GD_RIG_GODOT=1 собирает героя и проверяет rig.gd в Godot без окна")
    def test_godot_runtime(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)/"hero"
            run = [sys.executable, "-B", ROOT/"scripts/studio.py", project, "--figure", "woman", "--id", "hero"]
            built = json.loads(subprocess.run(run, capture_output=True, text=True, encoding="utf8", check=True).stdout)
            self.assertEqual(built["model"]["rig"]["level"], "full")
            self.assertEqual(levels.audit(project, "hero")["bones"], built["model"]["bones"])
            binary, _ = gd.engine()
            log = subprocess.run([binary, "--headless", "--path", project, "--script",
                                  ROOT/"tests/native/rig_runtime.gd", "--", "hero"],
                                 capture_output=True, text=True, encoding="utf8", timeout=120).stdout
            row = json.loads(log.split("RUNTIME_OK ", 1)[1].splitlines()[0])
            for key in ("refresh_idempotent", "pose_repeat", "explicit_kept", "named_kept", "zero_amount", "python_gap_deg"):
                self.assertLess(row[key], .2, key)
            self.assertTrue(all(0 <= v < .2 for v in row["hands"].values()))
            self.assertLess(row["mirror_mm"], .01)


def skin_of(item):
    """Сетка всей правой кисти по записи hands.json, мм от запястья: своя прямая кинематика, не из решателя."""
    hand = rig_grasp.Hand()
    total, share = np.zeros_like(hand.p), np.zeros(len(hand.p))
    for i, name in enumerate(rig_grasp.FINGERS):
        base = rig_grasp.euler(item["bones"][name])
        turns = [base]
        for k, rule in zip("23", hand.rules[name]):
            led = rig_grasp.matrix(levels.drive(rule, rig_grasp.quaternion(base)[None])[0])
            turns.append(turns[-1]@led@rig_grasp.euler(item["bones"][name+k]))
        joint = hand.joints[i]
        at = [joint[0]]
        for n in (1, 2):
            at.append(at[-1]+turns[n-1]@(joint[n]-joint[n-1]))
        for n in range(3):
            w = hand.w[:, 2+3*i+n]
            total += w[:, None]*((hand.p-joint[n])@turns[n].T+at[n])
            share += w
    return hand, total+(1-share)[:, None]*hand.p


# Телефоны: настоящие 65, 72, 78 мм на кисти 180 мм и 72, 78 мм на кисти героини studio.py (165 мм).
PHONES = ((65, 9, 148), (72, 9, 155), (78, 9, 162), (78.5, 9.8, 169), (85, 9.8, 177))


class PhoneGrip(unittest.TestCase):
    """Телефон держат как человек: на пальцах, мизинец снизу, большой палец над экраном или на кромке."""
    @classmethod
    def setUpClass(cls):
        cls.solved = {(box, use): rig_grasp.solve_phone(box, use) for box in PHONES for use in ("hold", "selfie", "call")}

    def local(self, item, points):
        """Точки кисти в осях предмета: X ширина (пальцы за кромкой -X), Y толщина (экран -Y), Z длина."""
        return (np.asarray(points)-item["at"])@rig_grasp.turn((0, 1, 0), np.radians(item["turn"][1]))

    def test_widths_pass_the_thresholds(self):
        for key, (item, report) in self.solved.items():
            with self.subTest(phone=key):
                self.assertEqual(rig_grasp.problems(report), [])

    def test_saved_angles_keep_the_mesh_out_and_in_touch(self):
        for (box, use), (item, report) in self.solved.items():
            hand, skin = skin_of(item)
            gap = rig_grasp.slab(skin, np.array(item["at"]), np.array(item["size"])/2,
                                 rig_grasp.turn((0, 1, 0), np.radians(item["turn"][1])))
            with self.subTest(phone=box, use=use):
                self.assertGreater(gap.min(), -3.3)                   # вся кисть вместе с ладонью
                for i, name in enumerate(rig_grasp.FINGERS):
                    self.assertLess(abs(gap[hand.pads[i]]), 2.6, name)
                self.assertLess(gap[np.setdiff1d(np.arange(len(skin)), np.concatenate(hand.own))].min(), 2.5, "ладонь")

    def test_the_pose_reads_as_a_hand_holding_a_phone(self):
        for (box, use), (item, report) in self.solved.items():
            w, t, length = (v/2 for v in box)
            pads = {name: self.local(item, row["pad"]) for name, row in report.items() if name != "Palm"}
            with self.subTest(phone=box, use=use):
                for name in ("Index", "Middle", "Ring"):              # за дальней кромкой, экран не закрыт
                    self.assertLess(pads[name][0], -w+7, name)
                x, y, z = pads["Thumb"]
                if use == "call":                                     # у уха на экране пальцев нет
                    self.assertGreater(x, w-3)
                    self.assertLess(abs(y), t+2)
                    self.assertLess(pads["Little"][0], -w+9)
                else:
                    self.assertLess(y, -t+1)                          # подушечка на стекле
                    self.assertLess(abs(x), w-4)
                    self.assertLess(pads["Little"][2], -length+3)     # мизинец полкой под нижним торцом
                if use == "selfie":
                    self.assertLess(z, -length*.3)                    # у кнопки съёмки внизу

    def test_neighbouring_fingers_do_not_merge(self):
        for (box, use), (item, report) in self.solved.items():
            hand, skin = skin_of(item)
            tips = [skin[hand.pads[i]] for i in range(1, 5)]
            with self.subTest(phone=box, use=use):
                for a, b in zip(tips, tips[1:]):
                    self.assertGreater(np.linalg.norm(a-b), 12)

    def test_ready_shapes_come_from_the_solver(self):
        book = levels.hand_book()
        for use in ("hold", "selfie", "call"):
            item, shape = self.solved[(72, 9, 155), use][0], book["phone_"+use]
            with self.subTest(use=use):
                self.assertEqual(shape["size"], item["size"])
                np.testing.assert_allclose(shape["at"], item["at"], atol=1.)
                for bone, angles in shape["bones"].items():
                    np.testing.assert_allclose(item["bones"][bone], angles, atol=2., err_msg=bone)

    def test_phone_grip_limits(self):
        with self.assertRaisesRegex(ValueError, "hold"):
            rig_grasp.solve_phone([72, 9, 155], "wave")
        with self.assertRaisesRegex(ValueError, "Телефон"):
            rig_grasp.solve_phone([110, 9, 155])

    def test_shapes_of_old_projects_are_unchanged(self):
        book = levels.hand_book()
        old = {k: book[k] for k in ("relaxed", "fist", "point", "pinch", "grip", "glass", "phone", "flip", "flip_open")}
        self.assertEqual(hashlib.sha256(json.dumps(old, sort_keys=True).encode()).hexdigest(),
                         "af01621c23c354c63195def3ebcdac2685baf0f7f0db92e02c923fc86c4fcca2")


GOOD = dict(pad_gap_mm=.5, deepest_mm=-1.5)
BAD = dict(pad_gap_mm=27.6, deepest_mm=16.5)
ITEM = dict(size=[45, 20, 160], at=[0, 0, 0], turn=[0, 0, 0], bones={})


def report(**fingers):
    return {name: dict(fingers.get(name, GOOD)) for name in rig_grasp.FINGERS}


class GraspSave(unittest.TestCase):
    """Неудачный хват виден и не сохраняется молча, прежняя форма не затирается."""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name)
        self.book = self.project/"hands.json"
        self.book.write_text(json.dumps(dict(note="x", mine=dict(size=[1, 2, 3]))), encoding="utf8")

    def call(self, *args, fingers=None, name="remote"):
        """Код выхода и отчёт команды без самого расчёта позы."""
        out = io.StringIO()
        solved = (dict(ITEM), fingers or report())
        with patch.object(rig_grasp, "solve", return_value=solved), \
             patch.object(sys, "argv", ["rig_grasp.py", name, "--box", "45", "20", "160", *map(str, args)]), \
             contextlib.redirect_stdout(out):
            code = rig_grasp.run()
        return code, json.loads(out.getvalue())

    def saved(self):
        return json.loads(self.book.read_text(encoding="utf8"))

    def test_phone_takes_the_hand_length_from_the_actor(self):
        seen = []
        def solve(box, use, lean, shift):
            seen.append((box, use))
            return dict(ITEM), report()
        with patch.object(rig_grasp, "solve_phone", solve), patch.object(rig_grasp, "actor_hand", return_value=165.), \
             patch.object(sys, "argv", ["rig_grasp.py", "mine2", "--box", "72", "9", "155", "--phone", "call",
                                        "--actor", "lead", "--save", str(self.project)]), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(rig_grasp.run(), 0)
        np.testing.assert_allclose(seen[0][0], [v*180/165 for v in (72, 9, 155)])
        self.assertEqual((seen[0][1], json.loads(out.getvalue())["hand_mm"]), ("call", 165.))

    def test_phone_mode_names_the_keys_it_does_not_take(self):
        for args in (("--phone", "hold", "--thumb", "face"), ("--phone", "hold", "--over", "5")):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, "--phone"):
                self.call("--save", self.project, *args)
        with self.assertRaisesRegex(ValueError, "--actor"):
            self.call("--out", self.project/"a.json", "--actor", "lead")
        with self.assertRaisesRegex(ValueError, "base.gdseed"):
            self.call("--save", self.project, "--actor", "nobody")

    def test_problems_name_the_finger_and_the_millimetres(self):
        self.assertEqual(rig_grasp.problems(report()), [])
        found = rig_grasp.problems(report(Little=BAD, Thumb=dict(pad_gap_mm=.1, deepest_mm=-4.8)))
        self.assertEqual(len(found), 2)
        self.assertRegex(" | ".join(found), r"Little: .*27\.6 мм")
        self.assertRegex(" | ".join(found), r"Thumb: .*4\.8 мм")

    def test_good_grasp_is_saved(self):
        code, out = self.call("--save", self.project)
        self.assertEqual((code, out["problems"], out["saved"]), (0, [], True))
        self.assertEqual(set(self.saved()), {"note", "mine", "remote"})
        self.assertEqual([p.name for p in self.project.iterdir()], ["hands.json"])

    def test_failed_grasp_is_not_saved_without_force(self):
        before = self.book.read_bytes()
        code, out = self.call("--save", self.project, fingers=report(Little=BAD))
        self.assertEqual((code, out["saved"]), (2, False))
        self.assertTrue(out["problems"])
        self.assertEqual(self.book.read_bytes(), before)
        code, out = self.call("--save", self.project, "--force", fingers=report(Little=BAD))
        self.assertEqual((code, out["saved"]), (0, True))
        self.assertTrue(out["problems"])
        self.assertIn("remote", self.saved())

    def test_failed_grasp_in_a_file_is_marked(self):
        target = self.project/"shape.json"
        code, out = self.call("--out", target, fingers=report(Little=BAD))
        self.assertEqual((code, out["saved"]), (2, True))
        self.assertTrue(out["problems"] and target.is_file())

    def test_existing_shape_needs_replace(self):
        before = self.book.read_bytes()
        with self.assertRaisesRegex(ValueError, "--replace"):
            self.call("--save", self.project, name="mine")
        self.assertEqual(self.book.read_bytes(), before)
        code, _ = self.call("--save", self.project, "--replace", name="mine")
        self.assertEqual(code, 0)
        self.assertEqual(self.saved()["mine"]["size"], ITEM["size"])

    def test_interrupted_write_keeps_the_book(self):
        before = self.book.read_bytes()
        with patch("os.replace", side_effect=OSError("stop")), self.assertRaises(OSError):
            self.call("--save", self.project)
        self.assertEqual(self.book.read_bytes(), before)
        self.assertEqual([p.name for p in self.project.iterdir()], ["hands.json"])

    def test_replace_without_save_is_named(self):
        with self.assertRaisesRegex(ValueError, "--replace"):
            self.call("--out", self.project/"shape.json", "--replace")

    def test_names_are_checked_before_the_long_solve(self):
        with patch.object(rig_grasp, "solve", side_effect=AssertionError("solve")), \
             patch.object(sys, "argv", ["rig_grasp.py", "phone", "--box", "70", "10", "146", "--save", str(self.project)]), \
             self.assertRaisesRegex(ValueError, "встроенной"):
            rig_grasp.run()



if __name__ == "__main__":
    unittest.main()
