import sys
from pathlib import Path
from copy import deepcopy
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from unpack_actor import cast, compare

class ActorScene(unittest.TestCase):
    def setUp(self):
        poses = [[0.]*(32*12) for _ in range(25)]
        for i in range(5,25):
            poses[i][1] = i*.001
        self.base=dict(skeleton=list(range(32)),bind_count=32,surfaces=[dict(weights="abc")],
                       poses=poses, clips=dict.fromkeys(cast.CLIPS,1))
        self.current=deepcopy(self.base)

    def test_tolerance(self):
        self.current["poses"][4][0]=1.e-7
        self.assertAlmostEqual(compare(self.base,self.current)["max_joint_mm"],.0001)
        self.current["poses"][4][0]=.0002
        with self.assertRaisesRegex(ValueError,"Pose mismatch"):
            compare(self.base,self.current)

    def test_weights(self):
        self.current["surfaces"][0]["weights"]="changed"
        with self.assertRaisesRegex(ValueError,"Mesh"):
            compare(self.base,self.current)

    def test_static_walk(self):
        self.current["poses"][5:10]=self.current["poses"][:5]
        with self.assertRaisesRegex(ValueError,"static"):
            compare(self.current,self.current)
