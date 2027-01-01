from pathlib import Path
import sys, tempfile, unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))
import atelier, cast, rig

class Atelier(unittest.TestCase):
    def test_repeat_and_changes(self):
        with tempfile.TemporaryDirectory() as root:
            root=Path(root)
            args=["--figure","woman","--id","lead"]
            for name in ["one","two","three"]:
                atelier.main([str(root/name)]+args+([] if name!="three" else ["--set","face.nose=2","--set","body.waist=0.97"]))
            paths=[root/n/"cast/lead.glb" for n in ["one","two","three"]]
            self.assertEqual(cast.sha(paths[0]),cast.sha(paths[1]))
            self.assertNotEqual(cast.sha(paths[0]),cast.sha(paths[2]))
            self.assertEqual(rig.inspect(paths[2])["weighted_joints"],32)
            self.assertGreater(cast.read(root/"one/sources.json")["lead"]["gear_vertices"],0)
            with self.assertRaises(ValueError):
                atelier.main([str(root/"one")]+args)
    def test_presets_and_rejected_fields(self):
        book=cast.read(atelier.BOOK)
        self.assertEqual(set(book),set(atelier.BASES))
        for row in book.values():
            atelier.validate_info(row)
        for patch in (dict(fit=9),dict(face=dict(sneeze=3)),dict(body=dict(hip=-2)),dict(gear="y")):
            with self.assertRaises(ValueError):
                atelier.validate_info({**book["man"],**patch})
