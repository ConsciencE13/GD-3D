from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import contacts
from motion_fit import fit


def fixture():
    take = dict(version="0.1", fps=4, duration=2, shots=[{"at": 0}, {"at": .5000000001}],
                actors=[dict(id="hero", path=[[0,0,0,0,0], [1,1,2,3,4], [2,2,4,6,8]],
                             clips=[dict(at=0, clip="Stand"), dict(at=1, clip="Head_Turn")])])
    frames = []
    for i, dx in enumerate([0, .01, .03, .04, .01, -.07, .005, 1]):
        points = {j: [0, 0, 0, .5, .5, False] for j in
                  ("Head", "Hips", "Hand.R", "Hand.L", "Boot.R", "Boot.L")}
        # Camera coordinates jump at the cut. The foot metric only uses world XZ.
        points["Boot.R"][:4] = [dx, 100*i, 0, 1 if i < 3 else 0]
        points["Hand.L"][:3] = [i / 4, 1, 0]
        points["Hand.R"][:3] = [i / 4, 1 + (i == 4), 0]
        frames.append(dict(t=i/4, shot=int(i >= 3), actors={"hero": points}))
    foot = dict(id="support", actor="hero", joint="Boot.R", start=0, end=1.75, tolerance_m=.01)
    grip = dict(id="grip", actor="hero", joint="Hand.L", start=0, end=2, tolerance_m=0,
                target={"keys": [[0,0,1,0], [1,1,1,0], [2,2,1,0]]})
    return take, dict(frames=frames), dict(version="1.0", contacts=[foot, grip])


class Contacts(unittest.TestCase):
    def test_schema_and_example(self):
        contacts.Draft202012Validator.check_schema(contacts.SCHEMA)
        contacts.VALIDATOR.validate(contacts.read(ROOT / "recipes/contacts.json"))

    def test_intervals_grid_and_cut_sides(self):
        result = contacts.analyze(*fixture())
        self.assertFalse(result["ok"])
        foot, hand = result["contacts"]
        self.assertEqual((foot["peak_m"], foot["peak_frame"], foot["failed_frames"]), (.07, 5, 3))
        self.assertEqual([(r["first"], r["last"]) for r in foot["intervals"]], [(2,3), (5,5)])
        self.assertEqual(hand["peak_m"], 0)
        self.assertEqual([(x["before"], x["after"]) for x in result["boundaries"]], [(2,3),(3,4)])
        self.assertEqual([s["frame"] for s in result["samples"]], [2,3,4])
        self.assertEqual([s["errors_m"]["support"] for s in result["samples"]], [.03,.04,.01])

    def test_hand_targets_and_distance(self):
        take, poses, plan = fixture()
        grip = plan["contacts"][1]
        grip["target"] = {"actor": "hero", "joint": "Hand.R"}
        result = contacts.analyze(take, poses, plan)["contacts"][1]
        self.assertEqual((result["peak_m"], result["failed_frames"], result["peak_frame"]), (1,1,4))
        grip.update(start=.750000001, end=1.25, target=[1,4,4])
        result = contacts.analyze(take, poses, plan)["contacts"][1]
        self.assertEqual((result["first"], result["last"], result["peak_m"]), (4,4,5))

    def test_reject_bad_plans(self):
        for idx, changes in [
            (0, dict(actor="ghost")), (0, dict(end=.1)), (0, dict(end=2.01)),
            (0, dict(tolerance_m=-1)), (0, dict(tolerance_m=float("nan"))),
            (0, dict(target=[1,2,3])), (0, dict(joint="Toe.R")), (0, dict(id="grip")),
            (1, dict(target={"actor":"hero", "joint":"Hand.L"})),
            (1, dict(target={"actor":"other", "joint":"Hand.R"})),
            (1, dict(target=[0,1,float("inf")])), (1, dict(target=None)),
            (1, dict(target={"keys":[[0,0,0,0], [0,0,0,0]]})),
            (1, dict(target={"keys":[[0,0,0,0], [1,0,0,0]]})),
        ]:
            with self.subTest(changes=changes):
                take, poses, plan = fixture()
                plan["contacts"][idx].update(changes)
                with self.assertRaises(ValueError):
                    contacts.analyze(take, poses, plan)

    def test_reject_incomplete_or_stale_poses(self):
        for mutate in [
            lambda rows: rows.pop(),
            lambda rows: rows[2].update(t=.499),
            lambda rows: rows[2].update(shot=1),
            lambda rows: rows[2].update(actors={}),
            lambda rows: rows[2]["actors"]["hero"]["Hand.L"].__setitem__(1, float("nan")),
        ]:
            take, poses, plan = fixture()
            mutate(poses["frames"])
            with self.assertRaises(ValueError):
                contacts.analyze(take, poses, plan)

    def test_fingerprint_and_duplicate_fields(self):
        take, poses, plan = fixture()
        self.assertIn("Legacy", contacts.analyze(take, poses, plan)["warnings"][0])
        poses["take_sha256"] = "a"*64
        with self.assertRaisesRegex(ValueError, "take_sha256"):
            contacts.analyze(take, poses, plan, take_sha256="b"*64)
        self.assertFalse(contacts.analyze(take, poses, plan, take_sha256="a"*64)["warnings"])
        with self.assertRaisesRegex(ValueError, "Repeated JSON key"):
            contacts._load(b'{"id":"first","id":"second"}')

    def test_fit_preserves_grid_bound_and_unrelated_data(self):
        take, poses, plan = fixture()
        actor = take["actors"][0]
        actor["ease"] = "smooth"
        for i, row in enumerate(poses["frames"]):
            u = min(i, 8-i) / 4
            w = u*u*(3 - 2*u)
            row["actors"]["hero"]["Boot.R"][:3] = [.03*w, 0, -.04*w]
        plan["contacts"][0].update(start=.25, end=2)
        report = contacts.analyze(take, poses, plan)
        original = deepcopy(take)
        draft, changes = fit(take, poses, report, .02)
        self.assertEqual(take, original)
        self.assertEqual(len(changes), 1)
        dx, dz = changes[0]["delta_xz_m"]
        self.assertAlmostEqual(math.hypot(dx, dz), .02)
        self.assertAlmostEqual(dx, -.012)
        self.assertAlmostEqual(dz, .016)
        draft["actors"][0]["path"][1][1] = 1
        draft["actors"][0]["path"][1][3] = 3
        self.assertEqual(draft, original)
        # No free key means no motion can be changed without moving an endpoint.
        actor["path"].pop(1)
        self.assertEqual(fit(take, poses, report, .08), (take, []))
        for limit in (0, float("inf")):
            with self.assertRaises(ValueError):
                fit(take, poses, report, limit)

    def test_cli_preserves_inputs_and_returns_status(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(StringIO()):
            files = [Path(folder) / f"{name}.json" for name in ("take","poses","plan","out")]
            for path, data in zip(files, fixture()):
                path.write_text(json.dumps(data), "utf8")
            args = [*map(str, files[:3]), "--out", str(files[3])]
            self.assertEqual(contacts.main(args), 1)
            self.assertFalse(contacts.read(files[3])["ok"])
            with self.assertRaises(ValueError):
                contacts.main(args)
            with self.assertRaises(ValueError):
                contacts.main(args[:-1] + [str(files[0])])
            self.assertEqual(contacts.read(files[0]), fixture()[0])
            draft = Path(folder) / "draft.json"
            out = Path(folder) / "before.json"
            self.assertEqual(contacts.main(args[:-1] + [str(out), "--fit-path", str(draft),
                                                        "--max-shift-m", ".01"]), 1)
            self.assertEqual(contacts.read(out)["max_shift_m"], .01)
            self.assertTrue(contacts.read(out)["draft_changes"])
            self.assertNotEqual(contacts.read(draft), fixture()[0])
            self.assertEqual(contacts.read(files[0]), fixture()[0])
