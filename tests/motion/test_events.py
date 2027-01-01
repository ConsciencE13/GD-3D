import sys
from pathlib import Path
import unittest
import json

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
import timeline


class Motion(unittest.TestCase):
    def test_clip_sides_and_invisible_events(self):
        spec=dict(actors=[dict(clips=[{"at":0},{"at":1.000000001}])],fps=24,shots=[{"at":0}])
        frames=timeline.board(spec,48)
        self.assertIn(1,frames)
        self.assertIn(25/24,frames)
        for time in (1.99,1.000000002):
            spec["actors"][0]["clips"].append({"at":time})
            with self.assertRaisesRegex(ValueError,"visible"):
                timeline.board(spec,48)
            spec["actors"][0]["clips"].pop()

    def test_unknown_bone(self):
        project=ROOT/"assets/marea"
        data=json.loads((project/"take.json").read_text("utf8"))
        data["actors"][0]["bones"]["Index.Z"]=[[0,1,1,1]]
        with self.assertRaisesRegex(ValueError,"bone"):
            timeline.validate(data,project)
