"""Подскил action: команда сцены, советы по отчёту, плагин с двумя навыками."""
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import action
import release
import scenery

GOOD = dict(body_px=8.4, face_miss_deg=3, foot_gap_mm=[9.3, 6.9], limb_ratio=dict(thigh=1.05), edges=["railL", "railR"])
DECK = dict(points=dict(nose=[0, 0, 1], railL=[1, 0, 0], railR=[-1, 0, 0]))


class Action(unittest.TestCase):
    def test_advice_names_the_cause(self):
        self.assertEqual(action.advice(GOOD, DECK), [])
        for change, word in ((dict(body_px=19), "12 px"), (dict(worst=[[12, "wristL", 391.2], [0, "railL", 86]]), "wristL на кадре 12"), (dict(limb_ratio=dict(shin=1.39)), "--proportions"),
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

    def test_support_comes_from_the_scenery(self):
        own = scenery.deck("surf")
        self.assertEqual(action.support(dict(deck={}), "surf"), {k: own[k] for k in ("points", "feet")})
        self.assertEqual(action.support(dict(deck=dict(feet=dict(L=[0, 1, 0]))), "surf")["feet"], dict(L=[0, 1, 0]))
        self.assertIsNone(action.support({}, "surf"))
        with self.assertRaisesRegex(ValueError, "points и feet"):
            action.support(dict(deck={}), "platform")
        self.assertEqual(action.slab(DECK), dict(min=[-1, 0, 0], max=[1, 0, 1]))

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

    def test_unknown_scenery_is_refused_before_work(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            seed = home/"hero/source/lead/base.gdseed"
            seed.parent.mkdir(parents=True)
            seed.touch()
            (home/"marks.json").write_text(json.dumps(dict(deck=DECK)), "utf8")
            (home/"timing.json").write_text('{"sha256": "0"}', "utf8")
            common = [str(home/"try1"), "--hero", str(home/"hero"), "--marks", str(home/"marks.json"), "--ledger", d]
            with self.assertRaisesRegex(ValueError, "Нет героя lin .*Есть: lead"):
                action.main([*common, "--actor", "lin"])
            with self.assertRaisesRegex(ValueError, "не тот ролик"):
                action.main([*common, "--clip", str(home/"marks.json")])
            with self.assertRaisesRegex(ValueError, "Нет площадки nowhere"):
                action.main([str(home/"try1"), "--hero", str(home/"hero"), "--marks", str(home/"marks.json"), "--ledger", d, "--set", "nowhere"])
            self.assertFalse((home/"try1").exists())

    def test_plugin_has_every_subskill(self):
        with tempfile.TemporaryDirectory() as d:
            report = release.plugin(Path(d)/"gd-3d")
            subs = sorted(p.parent.name for p in (ROOT/"subskills").glob("*/SKILL.md"))
            self.assertIn("action", subs)
            self.assertEqual(report["skills"], ["/gd-3d:gd-3d", *(f"/gd-3d:{name}" for name in subs)])
            home = Path(d)/"gd-3d"
            self.assertEqual(json.loads((home/".claude-plugin/plugin.json").read_text("utf8"))["name"], "gd-3d")
            self.assertEqual(len(list(home.rglob("SKILL.md"))), 1+len(subs))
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

    def test_two_movies_are_encoded_at_once(self):
        """Оба кодирования должны идти вместе: барьер не пройдёт, если их запускать по очереди."""
        meet, seen = threading.Barrier(2, timeout=5), []

        def fake(script, *args):
            meet.wait()
            seen.append(Path(args[3]).name)

        with patch.object(action, "call", fake):
            action.encodes(Path("ledger"), Path("out"), Path("clip.mp4"))
        self.assertEqual(sorted(seen), ["pairs.mp4", "take.mp4"])



if __name__ == "__main__":
    unittest.main()
