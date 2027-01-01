"""Check rigid accessories and their contact with the sculpted bind surface."""
from pathlib import Path
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
import atelier_body
import atelier_gear
import cast
import rig
from pair import KATE, verify_kate
from rig_schema import NAMES


CASES = (("mira","woman"),("beach_girl","woman_slim"),("mira","woman_athletic"),
         ("kate","woman_full"),("relay","man"),("patrol","man_broad"),
         ("relay","man_muscular"),("vibeman","man_full"))


def depths(triangles, x, y):
    """All hits along +Z through (x,y), ignoring edge-on triangles."""
    a,b,c = triangles.transpose(1,0,2)
    e,f = b-a,c-a
    det = e[:,0]*f[:,1]-e[:,1]*f[:,0]
    valid = np.abs(det)>1e-10
    a,e,f,det = a[valid],e[valid],f[valid],det[valid]
    u = ((x-a[:,0])*f[:,1]-(y-a[:,1])*f[:,0])/det
    v = (e[:,0]*(y-a[:,1])-e[:,1]*(x-a[:,0]))/det
    return (a[:,2]+u*e[:,2]+v*f[:,2])[(u>=-1e-5)&(v>=-1e-5)&(u+v<=1.00001)]


class Gear(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cast.catalog()
        verify_kate()

    def model(self,base,figure):
        path = KATE/"kate.glb" if base=="kate" else cast.LIBRARY/(base+".glb")
        doc,buf,_ = cast.load_glb(path)
        primitive, = doc["meshes"][0]["primitives"]
        attrs = primitive["attributes"]
        p = rig._array(doc,buf,attrs["POSITION"],"POSITION","VEC3")
        j = rig._array(doc,buf,attrs["JOINTS_0"],"JOINTS_0","VEC4",(5121,5123))
        w = rig._array(doc,buf,attrs["WEIGHTS_0"],"WEIGHTS_0","VEC4")
        tris = rig._array(doc,buf,primitive["indices"],"indices","SCALAR",(5123,5125)).reshape(-1,3)
        return atelier_body.sculpt(base,figure,p,j,w), j, w, tris

    def test_eight_fittings(self):
        for base,figure in CASES:
            with self.subTest(figure=figure):
                p,j,w,tris = self.model(base,figure)
                before = p.copy()
                pieces = atelier_gear.gear(base,figure,p,j,w)
                np.testing.assert_array_equal(before,p)
                self.assertTrue(pieces)
                for part in pieces:
                    self.assertIn(part["bone"],NAMES)
                    verts,faces,rgb = (part[k] for k in ("positions","faces","rgb"))
                    self.assertEqual(verts.shape,rgb.shape)
                    self.assertEqual(verts.shape[1],3)
                    self.assertTrue(np.isfinite(verts).all())
                    self.assertTrue(((0<=rgb)&(rgb<=1)).all())
                    self.assertTrue((0<=faces).all() and (faces<len(verts)).all())
                    self.assertEqual(len(np.unique(faces)),len(verts))
                    a,b,c = verts[faces].transpose(1,0,2)
                    area2 = np.linalg.norm(np.cross(b-a,c-a),axis=1)
                    self.assertGreater(area2.min(),1e-9)
                    # Every oriented edge has exactly one opposite.
                    edges = np.vstack((faces[:,[0,1]],faces[:,[1,2]],faces[:,[2,0]]))
                    directed = set(map(tuple,edges))
                    self.assertEqual(len(directed),len(edges))
                    self.assertEqual(directed,{(b,a) for a,b in directed})
                    # Three rays must cross garment and gear without an air gap.
                    x,y,_ = (verts.min(0)+verts.max(0))/2
                    for dx in (-.015,0,.015):
                        source = depths(p[tris],x+dx,y)
                        gear = depths(verts[faces],x+dx,y)
                        self.assertTrue(len(source) and len(gear))
                        self.assertLess(gear.min(),source.max())
                        self.assertGreater(gear.max(),source.max()+.001)
                        self.assertLess(gear.max()-source.max(),.075)

    def test_invalid_fit_fails_before_export(self):
        p,j,w,_ = self.model("relay","man")
        with self.assertRaises(ValueError):
            atelier_gear.gear("relay","unknown",p,j,w)
        with self.assertRaises(ValueError):
            atelier_gear.gear("relay","man",p,j,w[:1])


if __name__=="__main__":
    unittest.main()
