import json
import sys
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"scripts"))
import cut, gd, cast, route

class Cut(unittest.TestCase):
    def test_vfr_two_fast_edits(self):
        meta=dict(pts=["0","1/27","1/19","17/200","1/8"],count=5,start=8,duration="1/6",
                  cuts=[1,2],cut_source="manual")
        n,starts,receipt=cut.remap(meta,24)
        self.assertEqual((n,starts),(4,[0,1,2]))
        self.assertEqual(receipt["source_frames"],[8,9,10,12])
        with self.assertRaisesRegex(ValueError,"higher fps"):
            cut.remap(meta,12)
        with self.assertRaisesRegex(ValueError,"Review"):
            cut.remap(dict(meta,cut_source="suggested"),24)

    def test_compose(self):
        self.assertIn("shorts",route.suggest("Создай вирусный ролик"))
        with tempfile.TemporaryDirectory() as d:
            path=Path(d).resolve()
            p=path/"PROJECT"
            refs=cast.catalog()
            gd.init_project(p,SimpleNamespace(set="studio",ref="mira"),refs)
            old=(p/"take.json").read_bytes()
            cast.add_actor(p,"friend","relay",refs)
            cut.draft(p,None,path/"new",recast=("lead","friend"))
            value=cast.read(path/"new/take.json")
            self.assertEqual(value["actors"][0]["cast"],"friend")
            value["actors"][0]["cast"]="lead"
            self.assertEqual(json.loads(old),value)
            plan=root/"recipes/blocking.json"
            story=root/"examples/board/board.json"
            result=cut.draft(p,plan,path/"Новый дубль",story)
            self.assertEqual(result["frames"],600)
            self.assertEqual(result["actors"],2)
            self.assertEqual((p/"take.json").read_bytes(),old)
            shot=cast.read(path/"Новый дубль/take.json")["shots"][1]
            self.assertEqual(shot["at"],14)
            with self.assertRaises(ValueError):
                cut.draft(p,plan,path/"Новый дубль",story)
            bad=cast.read(plan)
            del bad["cameras"]["SCENE_001_SHOT_007"]["eye"]
            with self.assertRaisesRegex(ValueError,"eye"):
                cut.compose(p,bad,story)
            bad["roles"].pop("lida")
            with self.assertRaisesRegex(ValueError,"lida"):
                cut.compose(p,bad,story)
            result=cut.draft(p,root/"recipes/short.json",path/"Short")
            self.assertEqual(result["frames"],96)
            self.assertEqual(result["shots"],4)
            self.assertEqual((p/"take.json").read_bytes(),old)

    def test_duplicate(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"ambiguous.json"
            path.write_text('{"fps":24,"fps":50}')
            with self.assertRaises(ValueError):
                cast.read(path)
