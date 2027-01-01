import sys
from pathlib import Path
import unittest
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import voice

class Speech(unittest.TestCase):
    def test_constant_loudness_does_not_hide_cues(self):
        pcm=np.full(72000,8500,dtype=np.int16)
        a,w=voice.articulation(voice.mouth_keys(pcm,9600),[[0,"round"],[.14,"closed"],[.28,"wide"]])
        self.assertEqual(np.interp(.4,*zip(*a)),0)
        self.assertEqual(np.interp(.4,*zip(*w)),0)
        self.assertEqual(np.interp(.5,*zip(*w)),1)
    def test_calibrated(self):
        samples=np.full(48000,8500,dtype=np.int16)
        samples[24000:30000]=0
        rms=voice.mouth_keys(samples,48000)
        a,w=voice.articulation(rms,[[0,"closed"],[.2,"round"],[.7,"wide"]])
        self.assertEqual({v for _,v in w},{-1,0,1})
        self.assertTrue(all(v==0 for t,v in a if t<1.2 or 1.56<t<1.59))
        self.assertEqual((w[0],w[-1]),([1,0],[2,0]))
        for cues in ([[.1,"closed"]],[[0,"a"]],[[0,"wide"],[1,"round"]]):
            with self.assertRaises(ValueError):
                voice.articulation(rms,cues)
    def test_overlapping(self):
        a={"lip_shape":[[0,0],[.25,-1],[.4,0]]}
        with self.assertRaises(ValueError):
            voice.merge(a,[[.1,0],[.3,0]],"lip_shape")
        voice.merge(a,[[.4,0],[.5,1],[.6,0]],"lip_shape")
        self.assertEqual(len(a["lip_shape"]),5)
