"""Check the real clothed meshes, including accessory triangles and skin weights."""
from pathlib import Path
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts'))

from atelier_body import sculpt
from audit_rig import Rig, floor_mm


SOURCES = {
    'woman':'mira', 'woman_slim':'beach_girl', 'woman_athletic':'mira', 'woman_full':'kate',
    'man':'relay', 'man_muscular':'relay', 'man_broad':'patrol', 'man_full':'vibeman',
}


def model(base):
    models = ROOT/'assets'
    path = models/'pair/kate/kate.glb' if base=='kate' else models/'cast'/(base+'.glb')
    return Rig(path.read_bytes())


class AtelierBody(unittest.TestCase):
    def test_preserve_layers_and_bind(self):
        for name, base in SOURCES.items():
            with self.subTest(figure=name):
                rig = model(base)
                p, j, w = rig.p.copy(), rig.j.copy(), rig.w.copy()
                q = sculpt(base,name,p,j,w)
                self.assertEqual(p.dtype,q.dtype)
                self.assertFalse(np.shares_memory(p,q))
                self.assertTrue(np.isfinite(q).all())
                for a,b in [(p,rig.p),(j,rig.j),(w,rig.w)]:
                    np.testing.assert_array_equal(a,b)

                # Unchanged head, fingers, hands and ground contact geometry.
                primary = j[np.arange(len(p)),np.argmax(w,axis=1)]
                fixed = [i for i,k in enumerate(rig.names)
                         if k.split('.')[0] in ('Head','Hand','Thumb','Index','Middle',
                                                'Ring','Little','Boot','Toe')]
                keep = np.isin(primary,fixed) | (p[:,1]<.17)
                np.testing.assert_array_equal(p[keep],q[keep])

                def normals(vertices):
                    a,b,c = vertices[rig.f.T].astype(float)
                    return np.cross(b-a,c-a)
                old,new = normals(p), normals(q)
                nonzero = np.linalg.norm(old,axis=1)>1.e-12
                # Also catches degenerate or flipped trim and pocket details.
                self.assertTrue(np.all((old[nonzero]*new[nonzero]).sum(1)>0))

                track = rig.clips['Walk_In_Place']['samplers'][0]
                duration = float(rig.read(track['input'])[-1,0])
                motion = rig.sample('Walk_In_Place',np.linspace(0,duration,17))
                contact = floor_mm(rig,motion,j,w)
                rig.p = q
                np.testing.assert_array_equal(contact,floor_mm(rig,motion,j,w))

    def test_different_builds_on_the_same_base(self):
        for base,regular,strong in [('relay','man','man_muscular'),
                                    ('mira','woman','woman_athletic')]:
            with self.subTest(base=base):
                r = model(base)
                a,b = [sculpt(base,key,r.p,r.j,r.w) for key in [regular,strong]]
                upper = (r.p[:,0]>.26)&(r.p[:,0]<.35)&(r.p[:,1]>1.3)
                self.assertGreater(np.ptp(b[upper,1]),np.ptp(a[upper,1])*1.16)
                # UV-split duplicates must not depend on vertex order.
                order = np.arange(len(r.p)-1,-1,-1)
                replay = sculpt(base,strong,r.p[order],r.j[order],r.w[order])
                np.testing.assert_array_equal(replay,b[order])

    def test_reject_bad_input(self):
        p = np.zeros((3,3),np.float32)
        j = np.zeros((3,4),np.uint16)
        w = np.ones((3,4),np.float32)*.25
        for args in [('bad','man',p,j,w),('relay','man',p,j[:1],w),
                     ('relay','man',p,j+32,w),('relay','bad',p,j,w)]:
            with self.assertRaises(ValueError):
                sculpt(*args)
