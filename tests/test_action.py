"""Подскил action: команда сцены, советы по отчёту, плагин с двумя навыками."""
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import action
import release

GOOD = dict(body_px=8.4, face_miss_deg=3, foot_gap_mm=[9.3, 6.9], limb_ratio=dict(thigh=1.05), edges=["railL", "railR"])
DECK = dict(points=dict(nose=[0, 0, 1], railL=[1, 0, 0], railR=[-1, 0, 0]))


class Action(unittest.TestCase):
    def test_advice_names_the_cause(self):
        self.assertEqual(action.advice(GOOD, DECK), [])
        for change, word in ((dict(body_px=19), "12 px"), (dict(limb_ratio=dict(shin=1.39)), "--proportions"),
                             (dict(foot_gap_mm=[4, 40]), "лодыжка"), (dict(edges=["railL"]), "railR"), (dict(face_miss_deg=30), "head_yaw")):
            found = action.advice(dict(GOOD, **change), DECK)
            self.assertEqual(len(found), 1, change)
            self.assertIn(word, found[0])
        self.assertIn("крен", action.advice(GOOD, dict(points=dict(nose=[0, 0, 1])))[0])
        self.assertEqual(action.advice(dict(body_px=5), None), [])

    def test_scene_settings(self):
        stage = action.dress(dict(actors=dict(rider={}), props=dict(skate={})), "lina", "cinema", "rider", "skate", "Props/Skate")
        self.assertEqual(stage["props"]["skate"]["node"], "Props/Skate")
        self.assertEqual(stage["actors"]["rider"], {"cast": "lina"})     # Позы кисти ставит take.py init, если есть канал hand.
        with tempfile.TemporaryDirectory() as d:
            action.backdrop("surf", Path(d))
            self.assertTrue((Path(d)/"surf_keys.json").is_file() and (Path(d)/"surf_water.gdshader").is_file())
            self.assertFalse((Path(d)/"take.json").exists())
            with self.assertRaisesRegex(ValueError, "Нет площадки"):
                action.backdrop("nowhere", Path(d))

    def test_refuses_existing_output(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaisesRegex(ValueError, "новая папка"):
            action.main([d, "--hero", d, "--marks", d, "--ledger", d])

    def test_refuses_output_inside_the_hero(self):
        with tempfile.TemporaryDirectory() as d:
            hero = Path(d)/"hero"
            hero.mkdir()
            with self.assertRaisesRegex(ValueError, "внутри проекта героя"):
                action.main([str(hero/"try1"), "--hero", str(hero), "--marks", d, "--ledger", d])
            self.assertEqual(list(hero.iterdir()), [])
            (hero/"reference").mkdir()
            (hero/"native/reference").mkdir(parents=True)
            self.assertEqual(action.parts(hero)(str(hero), ["reference", "native", ".godot", ".take-x"]), ["reference", ".godot", ".take-x"])
            self.assertEqual(action.parts(hero)(str(hero/"native"), ["reference"]), [])

    def test_deck_without_scenery_is_refused_before_work(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            (home/"hero").mkdir()
            (home/"marks.json").write_text(json.dumps(dict(deck=DECK)), "utf8")
            with self.assertRaisesRegex(ValueError, "--set"):
                action.main([str(home/"try1"), "--hero", str(home/"hero"), "--marks", str(home/"marks.json"), "--ledger", d, "--set", ""])
            self.assertFalse((home/"try1").exists())

    def test_plugin_has_both_skills(self):
        with tempfile.TemporaryDirectory() as d:
            report = release.plugin(Path(d)/"gd-3d")
            self.assertEqual(report["skills"], ["/gd-3d:gd-3d", "/gd-3d:action"])
            home = Path(d)/"gd-3d"
            self.assertEqual(json.loads((home/".claude-plugin/plugin.json").read_text("utf8"))["name"], "gd-3d")
            self.assertEqual(len(list(home.rglob("SKILL.md"))), 2)
            work = Path(d)/"work"
            # Установленный пакет распаковывается в рабочую копию вместе с подскилом.
            sys_root = release.ROOT
            try:
                release.ROOT = home/"skills/gd-3d"
                release.setup(work)
            finally:
                release.ROOT = sys_root
            self.assertTrue((work/"subskills/action/SKILL.md").is_file() and (work/"scripts/action.py").is_file())

    def test_manual_points_to_real_files(self):
        text = "".join(p.read_text("utf8") for p in (ROOT/"subskills/action").rglob("*.md"))
        for name in set(re.findall(r"(?:scripts|references)/[a-z_]+\.(?:py|md)", text)):
            self.assertTrue((ROOT/name).is_file() or (ROOT/"subskills/action"/name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
