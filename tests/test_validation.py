from pathlib import Path
import sys
import json
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import validate


class Data(unittest.TestCase):
    def test_shipped_takes(self):
        for file in [ROOT/"assets/marea/take.json",ROOT/"examples/headland/take.json",
                     ROOT/"assets/pair/kate/take.json",*list((ROOT/"assets/studio5/takes").glob("*.json"))]:
            with self.subTest(file=file.name):
                validate.structure("scene",json.loads(file.read_text("utf8")))

    def test_refs_checked_locally(self):
        data=json.loads((ROOT/"assets/marea/take.json").read_text("utf8"))
        for path, field, value in [("actors","path",[[0,1]]), ("shots","eye",[0,0]),
                                   ("shots","ortho",1), ("actors","clips",[{"at":0,"clip":"Wrong"}])]:
            with self.subTest(field=field):
                row=data[path][0]
                backup=row.copy()
                row[field]=value
                with self.assertRaisesRegex(ValueError,path):
                    validate.structure("scene",data)
                row.clear()
                row.update(backup)
