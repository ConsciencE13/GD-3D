from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave
import numpy as np

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
import cast
import gd
import voice
import validate


class Cast(unittest.TestCase):
    def test_interrupted_import_can_be_repeated(self):
        """Ctrl+C посреди регистрации не оставляет файл, из-за которого повтор отвечает «ID занят»."""
        with tempfile.TemporaryDirectory() as d:
            project = Path(d).resolve()
            (project/"cast.json").write_text("{}", "utf8")
            model = project/"model.glb"
            model.write_bytes(b"glb")
            entry = dict(sha256=cast.sha(model), joints=32, clips=[])
            with patch.object(cast, "inspect", return_value=entry):
                with patch.object(cast, "write", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                    cast.add_actor(project, "em", None, {}, model)
                self.assertFalse((project/"cast/em.glb").exists())
                self.assertFalse((project/".cast-writer").exists())
                cast.add_actor(project, "em", None, {}, model)
            (project/".cast-writer").mkdir()
            with self.assertRaisesRegex(ValueError, "cast-writer"), cast.cast_lock(project):
                pass

    def test_recast_and_dialogue_without_catalog(self):
        with tempfile.TemporaryDirectory() as tmp, patch("cast.catalog",side_effect=AssertionError):
            project=Path(tmp).resolve()/"scene"
            with patch.object(sys,"argv",["gd.py","kate",str(project)]):
                gd.main()
            original=(project/"take.json").read_bytes()
            model=project/"cast/kate.glb"
            with patch.object(sys,"argv",["gd.py","cast",str(project),"double","--model",str(model)]):
                gd.main()
                with self.assertRaises(ValueError):
                    gd.main()
            self.assertEqual((project/"take.json").read_bytes(),original)
            wav=Path(tmp)/"fixture.wav"
            with wave.open(str(wav),"wb") as out:
                out.setparams((1,2,48000,0,"NONE",""))
                rng=np.random.default_rng(9)
                block=np.zeros(24000,dtype="<i2")
                block[4800:14000]=rng.integers(-12000,12000,9200)
                out.writeframes(block.tobytes())
            with patch.object(sys,"argv",["voice.py",str(project),"lead",str(wav),"--at","1.25"]):
                result=voice.main()
                self.assertGreater(result["peak"],0)
                with self.assertRaises(ValueError):
                    voice.main()
            self.assertEqual(validate.project_report(project,all_cast=True)["models"],2)
            self.assertEqual((project/result["backup"]).read_bytes(),original)
            model.write_bytes(b"corrupt")
            with self.assertRaises(ValueError):
                validate.project_report(project)
