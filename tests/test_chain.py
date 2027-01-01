"""Ручной путь из references/pose_fit.md целиком: marks -> staging -> blocking -> take.py init -> check.

До 0.6 каждая команда по отдельности была зелёной, а ноги стояли мимо доски. Проверка в движке идёт без экрана
и пропускается только там, где Godot не найден.
"""
from fractions import Fraction as F
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import gd
import pose_fit as fit
import shotmap
import take

try:
    gd.find_binary()
    ENGINE = True
except (OSError, ValueError):
    ENGINE = False


def meta(count):
    return dict(count=count, start=0, pts=[str(F(i, 24)) for i in range(count)], duration=str(F(count, 24)), size=[720, 1280],
                rotation=0, video_origin="0", cuts=[], cut_source="manual", sha256="fixture")


def board(hips=(0, .6, 0), deck=(0, 0, 0)):
    """Карта в один ключ: герой и опора, стопы в осях опоры."""
    hold = lambda *v: [dict(mode="hold", keys=[[0, *v], [3, *v]])]
    tracks = {"camera.pos": hold(0, 1, 4), "camera.aim": hold(0, .7, 0), "camera.fov": hold(40), "lead.root": hold(0, 0, 0),
              "lead.bone.Hips.pos": hold(*hips), "board.pos": hold(*deck), "board.rot": hold(0, 90, 0),
              "lead.step.L": hold(0, .1, .22), "lead.step.R": hold(0, .1, -.42)}
    return shotmap.bake(meta(4), dict(version=1, tracks=tracks))


def on(project):
    stage = json.loads((project/"reference/stage.json").read_text("utf8"))
    return {side: foot["on"] for side, foot in stage["actors"]["lead"]["step"].items()}


class Footing(unittest.TestCase):
    """На чём стоят стопы решает take.py init: ключ, длина ног или вопрос в todo."""
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project, self.map = self.root/"scene", self.root/"blocking.json"

    def init(self, doc, **extra):
        self.map.write_text(json.dumps(doc), "utf8")
        return take.init(self.project, self.map, **extra)

    def hero(self):
        """Герой эталонного роста: длину ног init берёт из его сборки."""
        home = self.project/"source/lead"
        home.mkdir(parents=True)
        (home/"base.gdseed").touch()
        (self.project/"cast.json").write_text(json.dumps({"lead": {}}), "utf8")
        rest = fit.skeleton(None, None)[0]
        self.enterContext(patch.object(fit, "skeleton", return_value=(rest, None)))

    def test_key_and_question(self):
        report = self.init(board())
        self.assertEqual(on(self.project), dict(L="world", R="world"))
        self.assertTrue(any("--deck board" in row for row in report["todo"]), report)
        with self.assertRaisesRegex(ValueError, "Есть: board"):
            self.init(board(), update=True, deck=["bord"])
        with self.assertRaisesRegex(ValueError, "guest"):
            self.init(board(), update=True, deck=["guest=board"])
        report = self.init(board(), update=True, deck=["lead=board"])
        self.assertEqual(on(self.project), dict(L="board", R="board"))
        self.assertFalse(any("--deck" in row for row in report["todo"]), report)
        self.init(board(), update=True)
        self.assertEqual(on(self.project), dict(L="board", R="board"))

    def test_leg_length_decides_when_only_one_answer_is_possible(self):
        self.init(board())
        shutil.rmtree(self.project/"reference")
        self.hero()
        report = self.init(board((0, 1.6, 0), (0, 1, 0)))
        self.assertEqual(on(self.project), dict(L="board", R="board"))
        self.assertIn("board", report["notes"][0])
        # Ручное решение обновление карты не отменяет, только напоминает.
        self.init(board((0, 1.6, 0), (0, 1, 0)), update=True, deck=["world"])
        report = self.init(board((0, 1.6, 0), (0, 1, 0)), update=True)
        self.assertEqual(on(self.project), dict(L="world", R="world"))
        self.assertEqual(len([row for row in report["todo"] if "--deck board" in row]), 1)

    def test_distant_prop_is_not_a_support(self):
        self.init(board())
        shutil.rmtree(self.project/"reference")
        self.hero()
        report = self.init(board((0, .6, 0), (0, 1.4, 2)))
        self.assertEqual(on(self.project), dict(L="world", R="world"))
        self.assertFalse(any("--deck" in row for row in report["todo"]), report)

    def test_rotation_order_matches_the_engine(self):
        """Углы Эйлера в каналах идут как в Godot: Y, X, Z."""
        x, y, z = np.radians([20, 30, -50])
        rx = np.array([[1, 0, 0], [0, np.cos(x), -np.sin(x)], [0, np.sin(x), np.cos(x)]])
        ry = np.array([[np.cos(y), 0, np.sin(y)], [0, 1, 0], [-np.sin(y), 0, np.cos(y)]])
        rz = np.array([[np.cos(z), -np.sin(z), 0], [np.sin(z), np.cos(z), 0], [0, 0, 1]])
        m, v = ry@rx@rz, np.array([.1, -.2, .7])
        np.testing.assert_allclose(take.turned([20, 30, -50], v), m@v, atol=1e-9)
        np.testing.assert_allclose(take.turned(fit.quaternions(m[None])[0], v), m@v, atol=1e-9)


@unittest.skipUnless(ENGINE, "Godot не найден")
class Chain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = root = Path(temp.name).resolve()
        cls.project = root/"hero"
        run = lambda script, *args: subprocess.run([sys.executable, "-B", str(ROOT/"scripts"/script), *map(str, args)], check=True,
                                                   capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        run("studio.py", cls.project, "--figure", "woman", "--id", "lina", "--proportions", "longlegs")
        marks = json.loads((ROOT/"recipes/surf_marks.json").read_text("utf8"))
        marks["keys"] = {k: marks["keys"][k] for k in list(marks["keys"])[:4]}
        last = int(list(marks["keys"])[-1])
        marks["range"] = [0, last]
        (root/"marks.json").write_text(json.dumps(marks), "utf8")
        run("pose_fit.py", root/"marks.json", root/"staging.json", "--project", cls.project, "--actor", "lina")
        cls.map = root/"blocking.json"
        shotmap.write(cls.map, shotmap.bake(meta(last+1), json.loads((root/"staging.json").read_text("utf8"))))

    def setUp(self):
        shutil.rmtree(self.project/"reference", ignore_errors=True)

    def test_feet_stand_on_the_deck(self):
        for deck in (["board"], None):
            with self.subTest(deck=deck):
                self.setUp()
                take.init(self.project, self.map, "surf", deck=deck)
                report = take.check(self.project)
                self.assertTrue(report["ok"], report["problems"])
                self.assertEqual(set(report["reach"]), {"lead.step.L", "lead.step.R"})
                self.assertLess(max(v["mm"] for v in report["reach"].values()), 1)
                self.assertEqual(set(report["soles"]), set(report["reach"]))
                self.assertLess(max(abs(v["mm"]) for v in report["soles"].values()), 6)

    def raised(self, dy, name="surf", change=None):
        """Та же карта, но высота стоп в разметке другая. Нога до цели дотягивается, поэтому reach молчит."""
        doc = json.loads(self.map.read_text("utf8"))
        for side in "LR":
            doc["tracks"][f"lead.step.{side}"] = [[v[0], v[1]+dy, v[2]] for v in doc["tracks"][f"lead.step.{side}"]]
        path = self.root/"raised.json"
        path.write_text(json.dumps(doc), "utf8")
        self.setUp()
        made = take.init(self.project, path, name, deck=["board"])
        if change:
            change(self.project/"reference/stage.json")
        return made, take.check(self.project)

    def test_hanging_and_sunk_feet_are_found(self):
        for dy, word in ((.10, "висит"), (-.05, "утоплена")):
            _, report = self.raised(dy)
            self.assertFalse(report["ok"], dy)
            self.assertLess(max(v["mm"] for v in report["reach"].values()), 1)
            self.assertEqual(sum(word in row for row in report["problems"]), 2, report["problems"])
            for row in report["soles"].values():
                self.assertAlmostEqual(row["mm"], dy*1000, delta=6)

    def test_platform_of_a_wrong_size_and_a_support_without_mesh(self):
        made, report = self.raised(0, "platform")
        self.assertTrue(any("platform {min, max}" in row for row in made["warnings"]), made["warnings"])
        self.assertTrue(any("за краем" in row for row in report["problems"]), report["problems"])
        spec = json.loads((self.project/"take.json").read_text("utf8"))
        try:
            (self.project/"take.json").write_text(json.dumps(dict(spec, platform=dict(min=[-.25, -.03, -.75], max=[.25, .002, .95]))), "utf8")
            made, report = self.raised(0, "platform")
            self.assertEqual(made["warnings"], [])
            self.assertTrue(report["ok"], report["problems"])
        finally:
            (self.project/"take.json").write_text(json.dumps(spec), "utf8")
        (self.project/"bare.gd").write_text("""extends Node3D
func mount(_take: Dictionary) -> void:
	var node := Node3D.new()
	node.name = "Board"
	add_child(node)
""", "utf8")
        _, report = self.raised(0, "bare")
        self.assertEqual(sum("не проверена" in row for row in report["notes"]), 2, report["notes"])

    def test_demo_scene_is_not_taken_for_the_reference_take(self):
        import validate
        take.init(self.project, self.map, "surf", deck=["board"])
        for command in (["check"], ["stills", "--out", str(self.root/"png")]):
            with self.assertRaisesRegex(ValueError, "take.py"), patch.object(sys, "argv", ["gd.py", command[0], str(self.project), *command[1:]]):
                gd.main()
        with patch.object(sys, "argv", ["gd.py", "check", str(self.project), "--demo"]):
            self.assertIn("take.json", gd.main()["warnings"][-1])
        self.assertIn("take.py check", validate.project_report(self.project)["warnings"][-1])
        self.setUp()
        self.assertEqual(validate.project_report(self.project)["warnings"], [])

    def test_deck_matches_the_model(self):
        """site.json, пример разметки и сетка доски в surf.gd это одна и та же опора."""
        import scenery
        deck = scenery.deck("surf")
        sample = json.loads((ROOT/"recipes/surf_marks.json").read_text("utf8"))["deck"]
        self.assertEqual({k: deck[k] for k in sample}, sample)
        take.init(self.project, self.map, "surf", deck=["board"])
        probe = self.project/"probe.gd"
        probe.write_text("""extends RefCounted
func sample(player: Node, i: int) -> void:
	if i != 0:
		return
	var out := []
	for v in (player.props["board"].node as MeshInstance3D).mesh.surface_get_arrays(0)[Mesh.ARRAY_VERTEX]:
		out.append([v.x, v.y, v.z])
	FileAccess.open("res://mesh.json", FileAccess.WRITE).store_string(JSON.stringify(out))
""", "utf8")
        path = self.project/"reference/stage.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text("utf8")), hook="res://probe.gd")), "utf8")
        take.check(self.project)
        mesh = np.array(json.loads((self.project/"mesh.json").read_text("utf8")))
        for name, point in deck["points"].items():
            self.assertLess(np.linalg.norm(mesh-point, axis=1).min(), .03, name)

    def test_check_explains_a_wrong_support(self):
        take.init(self.project, self.map, "surf", deck=["world"])
        report = take.check(self.project)
        self.assertFalse(report["ok"])
        self.assertTrue(any("--deck board" in row for row in report["problems"]), report["problems"])


if __name__ == "__main__":
    unittest.main()
