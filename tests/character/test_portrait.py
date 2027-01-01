"""Portrait shapes and materials remain independent of body and clothes."""
from pathlib import Path
import json
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
from design_face import portrait
from pair import _digest
from pair_rig import _geometry


class PortraitTests(unittest.TestCase):
    def setUp(self):
        recipe = json.loads((ROOT/"recipes/design.json").read_text("utf8"))
        self.face, self.palette = recipe["face"],recipe["palette"]

    def make(self, figure, **changes):
        return portrait(dict(self.face,**changes),self.palette,figure)

    def test_different_profiles_and_stable_variants(self):
        woman = self.make("woman")
        man = self.make("man")
        self.assertEqual(_digest(*woman[:2]),_digest(*self.make("woman_slim")[:2]))
        self.assertEqual(_digest(*man[:2]),_digest(*self.make("man_broad")[:2]))
        self.assertNotEqual(woman[1].tobytes(),man[1].tobytes())
        w, m = [result[0][0]["positions"] for result in (woman,man)]
        for y in [1.515,1.542,1.573,1.61,1.63]:
            rows = abs(w[:,1]-y)<.006
            self.assertGreater(abs(m[rows]-w[rows]).max(),.0005)
        self.assertNotEqual(woman[2]["mouth_mm"],man[2]["mouth_mm"])
        self.assertNotIn("profile",self.make(None)[2])

    def test_hair_and_expression(self):
        digests = set()
        for style in ("bob","bun","crop","bald","crest"):
            parts, atlas, info = self.make("man",hair=style)
            _, dropped = _geometry(parts,1)
            self.assertEqual(dropped,0)
            self.assertTrue(all(row=={"Head":1.} for p in parts for row in p["weights"]))
            digests.add(_digest(parts,atlas))
        self.assertEqual(len(digests),5)
        angry = self.make("man",smile=-1,eyes=.85,brow=1,beard=True)
        happy = self.make("man",smile=1,eyes=1.2,brow=-.4,beard=False)
        self.assertLess(angry[2]["mouth_mm"][3],happy[2]["mouth_mm"][3])
        self.assertNotEqual(angry[1].tobytes(),happy[1].tobytes())
