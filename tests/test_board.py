"""Проверка сценария, непрерывности планов, панелей и версий доски."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import board


class BoardTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name) / "сцена"
        shutil.copytree(ROOT / "examples" / "board", self.base)
        self.previous = self.base / "board.json"
        self.path = self.base / "revision.json"
        self.data = board.load(self.previous)
        self.first, self.second = self.data["scenes"][0]["shots"]

    def validate(self, **options):
        self.path.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        return board.validate(self.path, **options)

    def test_example_and_export(self):
        board.Draft202012Validator.check_schema(board.SCHEMA)
        data, rows, count = board.validate(self.previous)
        self.assertEqual((len(rows), count, data["total_frames"]), (2, 0, 600))
        out = self.base / "out"
        board.export(self.previous, data, rows, out)
        tasks = board.load(out / "production-handoff.json")
        self.assertFalse(tasks["visual_complete"])
        self.assertEqual(len(tasks["tasks"]), 2)
        self.assertEqual(tasks["board_sha256"], hashlib.sha256(self.previous.read_bytes()).hexdigest())
        self.assertEqual(board.load(out / "shot-list.json")["shots"], rows)
        with self.assertRaises(FileExistsError):
            board.export(self.previous, data, rows, out)

    def test_source_and_paths(self):
        source = self.base / "source.md"
        external = self.base.parent / "other.md"
        shutil.copyfile(source, external)
        self.data["source"]["file"] = "../other.md"
        with self.assertRaisesRegex(ValueError, "Внешний"):
            self.validate()
        self.data["source"]["file"] = "source.md"
        source.write_text("Новая версия", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.validate()

    def test_invalid_fields(self):
        for key, value in (("start", 337), ("start", 335), ("order", 1), ("duration", 264.0),
                           ("duration", True), ("events", ["E05"]), ("events", ["E06", "E06"]),
                           ("shot_id", self.first["shot_id"]), ("scene_id", "SCENE_002"),
                           ("title", "  "), ("panels", None)):
            with self.subTest(key=key, value=value):
                actual = self.second[key]
                self.second[key] = value
                with self.assertRaises(ValueError):
                    self.validate()
                self.second[key] = actual
        self.first["production"]["limits"] = []
        with self.assertRaisesRegex(ValueError, "ограничения"):
            self.validate()

    def test_duplicate_json_key(self):
        self.path.write_text('{"fps": 24, "fps": 25}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Повтор поля"):
            board.validate(self.path)

    def test_cue_can_span_cut_but_must_begin_in_owner(self):
        cue = self.second["sound"]["dialogue"].pop()
        with self.assertRaisesRegex(ValueError, "Пропущены"):
            self.validate()
        self.first["sound"]["dialogue"].append(cue)
        cue.update(start=self.second["start"], end=self.second["start"] + 6)
        with self.assertRaisesRegex(ValueError, "реплики"):
            self.validate()
        cue["start"] -= 6
        self.validate()
        self.second["sound"]["dialogue"].append(dict(cue, start=self.second["start"]))
        with self.assertRaisesRegex(ValueError, "реплики"):
            self.validate()

    def test_retirement(self):
        with self.assertRaisesRegex(ValueError, "revision"):
            self.validate(previous=self.previous)
        self.data["revision"] += 1
        removed = self.second["shot_id"]
        self.second["shot_id"] = "SCENE_001_SHOT_009"
        with self.assertRaisesRegex(ValueError, "retired"):
            self.validate(previous=self.previous)
        self.data["retired"].append(removed)
        self.validate(previous=self.previous)
        self.second["shot_id"] = removed
        with self.assertRaisesRegex(ValueError, "выбывший"):
            self.validate(previous=self.previous)

    def test_panels_on_shared_sheet(self):
        with self.assertRaisesRegex(ValueError, "панели"):
            self.validate(visual=True)
        image = Image.new("RGB", (80, 60), "navy")
        image.paste("red", (40, 0, 80, 30))
        image.save(self.base / "sheet.png")
        panel = dict(file="sheet.png", kind="drawing", frame=0, region="TL")
        other = dict(panel, frame=self.second["start"], region="TR")
        self.first["panels"].append(panel)
        self.second["panels"].append(other)
        self.assertEqual(self.validate(visual=True)[2], 2)
        for region in ("TL", "full"):
            other["region"] = region
            with self.assertRaisesRegex(ValueError, "Повтор панели"):
                self.validate()
        other.update(frame=self.data["total_frames"], region="TR")
        with self.assertRaisesRegex(ValueError, "вне плана"):
            self.validate()


if __name__ == "__main__":
    unittest.main()
