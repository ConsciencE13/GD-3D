from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import checkpoint


class Memory(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.project=Path(td.name).resolve()
        for file in ["project.godot","take.json","cast.json","deck.tscn"]:
            (self.project/file).write_text("{}","utf8")
        self.fields=dict(modules=["environment"],done="Проверен общий",next_step="Крупный план")

    def test_resume_without_replacing_manual_edit(self):
        p=self.project
        self.assertEqual(checkpoint.load(p)["revision"],0)
        checkpoint.save(p,revision=0,approved=["Свет"],issues=["Поручень"],track=["deck.tscn"],**self.fields)
        (p/"deck.tscn").write_text("manual","utf8")
        current=checkpoint.load(p)
        self.assertEqual(current["changed"],["deck.tscn"])
        self.assertEqual(current["approved"],["Свет"])
        self.assertIn("godot",current["modules"])
        with self.assertRaisesRegex(ValueError,"Revision"):
            checkpoint.save(p,revision=0,**self.fields)
        checkpoint.save(p,revision=1,issues=[],**self.fields)
        self.assertEqual(checkpoint.load(p)["open"],[])
        self.assertEqual((p/"deck.tscn").read_text("utf8"),"manual")
        self.assertEqual(len(list((p/".3dpsx").glob("*.json"))),2)
        with patch("checkpoint.resolve",side_effect=ValueError("missing")):
            self.assertEqual(checkpoint.load(p)["versions_changed"]["godot"],"unavailable")

    def test_resume_sees_changes_of_the_video_take(self):
        p=self.project
        checkpoint.save(p,revision=0,**self.fields)
        (p/"reference").mkdir()
        for name,text in [("reference/stage.json",'{"set":"surf"}'),("reference/blocking.json","{}"),
                          ("blocking.json","{}"),("surf.gd","extends Node"),("surf_keys.json","{}")]:
            (p/name).write_text(text,"utf8")
        # Дубль собран после сохранения: это тоже изменение, о котором надо сказать.
        self.assertEqual(checkpoint.load(p)["new"],
                         ["blocking.json","reference/blocking.json","reference/stage.json","surf.gd","surf_keys.json"])
        checkpoint.save(p,revision=1,**self.fields)
        self.assertEqual((checkpoint.load(p)["changed"],checkpoint.load(p)["new"]),([],[]))
        (p/"reference/stage.json").write_text('{"set":"surf","hook":"x"}',"utf8")
        (p/"surf_keys.json").unlink()
        self.assertEqual(checkpoint.load(p)["changed"],["reference/stage.json","surf_keys.json"])
        # Исчезнувший файл дубля не запирает следующее сохранение.
        checkpoint.save(p,revision=2,**self.fields)
        self.assertEqual(checkpoint.load(p)["changed"],[])

    def test_invalid_input_does_not_publish(self):
        for item in ("../source","missing.gd",".3dpsx/00000001.json"):
            with self.assertRaises(ValueError):
                checkpoint.save(self.project,revision=0,track=[item],**self.fields)
        self.assertFalse((self.project/".3dpsx").exists())
