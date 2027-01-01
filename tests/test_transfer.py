"""Transfer smoke and integrity tests, no GPU needed."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from transfer import MANIFEST, name_key, pack, verify_pack
from cast import sha


class TransferTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.p = self.root/"source"
        self.out = self.root/"copy.zip"
        for raw in ["stage.tscn", "film.gd", "project.godot", "set.gd", "cast/lead.glb",
                    "takes/alternate.json", ".godot/cache", ".env", ".gdpsx-123/movie.rgb",
                    # Остатки съёмки: брошенные временные папки и сырые кадры рядом с проектом.
                    ".take-abc/frames.rgb", ".take-abc/job.json", ".toon-abc/report.json", "gdpsx-studio-abc/job.json",
                    ".gd3d-abc.partial.mp4", "film.rgb", "out/draft.RGB"]:
            path = self.p/raw
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("data")
        bank = {"lead": {"sha256": sha(self.p/"cast/lead.glb"), "ref": "generated"}}
        (self.p/"cast.json").write_text(json.dumps(bank))
        take = dict(version="0.1", width=720, height=1280, duration=508/30, fps=30,
                    look={}, set="set", actors=[dict(id="lead", cast="lead", path=[[0,0,0,0,0]])],
                    shots=[dict(at=0, eye=[0,1,3], aim=[0,1,0], fov=40)])
        (self.p/"take.json").write_text(json.dumps(take))

    def test_broken_stream_is_a_plain_refusal(self):
        pack(self.p, self.out)
        with patch("transfer.hashlib.file_digest", side_effect=zlib.error("invalid block type")), \
                self.assertRaisesRegex(ValueError, "Invalid ZIP"):
            verify_pack(self.out)

    def test_round_trip(self):
        info = pack(self.p, self.out)
        self.assertEqual(info["frames"], 508)
        self.assertTrue(verify_pack(self.out)["verified"])
        with zipfile.ZipFile(self.out) as z:
            self.assertIn("takes/alternate.json", z.namelist())
            self.assertFalse(any(p.startswith(".") for p in z.namelist()))
            z.extractall(self.root/"restored")
        pack(self.root/"restored", self.root/"second.zip")
        with self.assertRaises(ValueError):
            pack(self.p, self.out)

    def test_changed_model(self):
        (self.p/"cast/lead.glb").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Invalid model"):
            pack(self.p, self.out)
        self.assertFalse(self.out.exists())

    def test_corrupt_member(self):
        pack(self.p, self.out)
        other = self.root/"broken.zip"
        with zipfile.ZipFile(self.out) as src, zipfile.ZipFile(other, "w") as bad:
            for n in src.namelist():
                bad.writestr(n, b"changed" if n == "film.gd" else src.read(n))
        with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
            verify_pack(other)

    def test_invalid_names(self):
        for name in ["../unsafe", "a//b", "C:/test", "/absolute", "cast/NUL", "a./b", "a:b"]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                name_key(name)
        with self.assertRaises(ValueError):
            pack(self.p, self.p/"recursive.zip")
