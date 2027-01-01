from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
import gd
import scenery
import validate


class Environment(unittest.TestCase):
    def test_no_catalog_or_actor(self):
        with tempfile.TemporaryDirectory() as tmp, patch("gd.catalog",side_effect=AssertionError):
            for name in ["studio",*scenery.sites()]:
                project=Path(tmp).resolve()/name
                with patch.object(sys,"argv",["gd.py","init",str(project),"--set",name]):
                    gd.main()
                    with self.assertRaisesRegex(ValueError,"new path"):
                        gd.main()
                take=json.loads((project/"take.json").read_text("utf8"))
                self.assertEqual(take["actors"],[])
                self.assertFalse(any("focus" in s for s in take["shots"]))
                self.assertEqual(json.loads((project/"cast.json").read_text("utf8")),{})
                self.assertEqual(validate.project_report(project)["models"],0)
                self.assertEqual((project/"marea.gd").exists(),name=="marea")
                (project/(take["set"]+".gd")).unlink()
                with self.assertRaisesRegex(ValueError,"Unknown set"):
                    validate.project_report(project)

    def test_install_into_a_ready_project(self):
        """Площадка ставится в любой проект и не затирает правки."""
        with tempfile.TemporaryDirectory() as tmp:
            for name in scenery.sites():
                project=Path(tmp).resolve()/name
                with patch.object(sys,"argv",["gd.py","init",str(project),"--set","studio"]):
                    gd.main()
                target,notes=scenery.install(name,project)
                self.assertEqual(notes,[])
                self.assertTrue((project/(target+".gd")).is_file())
                self.assertEqual(scenery.install(name,project),(target,[]))
            keys=Path(tmp).resolve()/"surf/surf_keys.json"
            keys.write_text("{}","utf8")
            target,notes=scenery.install("surf",keys.parent)
            self.assertEqual(keys.read_text("utf8"),"{}")
            self.assertIn("surf_keys.json",notes[0])
            with self.assertRaisesRegex(ValueError,"--set environment"):
                scenery.install("fir_bay",Path(tmp).resolve()/"empty")
            with self.assertRaisesRegex(ValueError,"Нет площадки yard"):
                scenery.install("yard",keys.parent)
            (keys.parent/"yard.gd").touch()
            self.assertEqual(scenery.install("yard",keys.parent),("yard",[]))

    def test_edit_restored_scene_and_add_first_actor(self):
        import zipfile
        import transfer
        import checkpoint
        import cast
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp).resolve()
            original, restored=d/"first",d/"second"
            with patch.object(sys,"argv",["gd.py","init",str(original),"--set","fir_bay"]):
                gd.main()
            checkpoint.save(original,revision=0,modules=["environment"],done="Pier",next_step="Check ring")
            archive=d/"scene.zip"
            transfer.pack(original,archive)
            with zipfile.ZipFile(archive) as z:
                z.extractall(restored)
            self.assertEqual(checkpoint.load(restored)["changed"],[])
            source=restored/"environment.tscn"
            data=source.read_bytes()
            position=b"Vector3(-1.436,1.26,-0.79)"
            self.assertEqual(data.count(position),1)
            source.write_bytes(data.replace(position,b"Vector3(-1.436,0.94,-0.79)"))
            self.assertEqual(checkpoint.load(restored)["changed"],["environment.tscn"])
            self.assertEqual((original/"take.json").read_bytes(),(restored/"take.json").read_bytes())
            cast.add_actor(restored,"first",None,{},ROOT/"assets/pair/kate/kate.glb")
            self.assertEqual(validate.project_report(restored,all_cast=True)["models"],1)
            source.unlink()
            with self.assertRaisesRegex(ValueError,"Missing local set scene"):
                validate.project_report(restored)
