"""Migration, source integrity and contact regressions for the detachable Relay actor."""
from pathlib import Path
import sys
import unittest
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import atelier, relay, relay_parts, voice, validate


class RelayTests(unittest.TestCase):
    def test_wardrobe(self):
        original = atelier.inputs("relay")[-1]
        parts = relay_parts.groups(original)
        self.assertEqual(set(parts), set(relay_parts.titles))
        self.assertEqual(len(parts),30)
        self.assertEqual(len(relay_parts.sections["headset"]),5)
        np.testing.assert_array_equal(np.sort(np.concatenate(list(parts.values()))),np.arange(42420))
        original[-1][0,0] += 1
        with self.assertRaises(ValueError):
            relay_parts.groups(original)

    def test_native_migration(self):
        arrays, atlas, info = relay.geometry()
        self.assertEqual(atlas.size,(3136,1344))
        self.assertEqual(len(arrays[0]),24511)
        self.assertEqual(sum(part["count"] for part in info["parts"]),3*42420)
        self.assertTrue(np.all(arrays[4][info["head_start"]:,0]==5))
        self.assertAlmostEqual(float(arrays[0][:,1].max()),1.8,6)
        np.testing.assert_allclose(arrays[5].sum(1),1.,atol=1e-6)

    def test_mouth_vs_seal(self):
        cues = [[0,"closed"],[.2,"sealed"],[.31,"round"],[.67,"wide"]]
        amounts,_ = voice.articulation([[0,0],[.1,.9],[.25,.8],[.5,.85],[.8,.5],[1.,0]],cues)
        self.assertEqual(dict(amounts)[.25],0)
        track=voice.contact_keys(cues,0,1.)
        self.assertTrue(all(.2<t<.31 for t,v in track if v))
        self.assertEqual(max(v for t,v in track),1)
        data={"id":"lead","cast":"relay","path":[[0,0,0,0,0]],"mouth":amounts,"lip_seal":track}
        validate.structure("character",data)
        for bad in ([[0,1.01]],[[0,-1]],[[0,1,2]]):
            with self.assertRaises(ValueError):
                validate.structure("character",dict(data,lip_seal=bad))
