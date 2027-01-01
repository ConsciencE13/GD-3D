"""Cross-sections, rig coverage and repeatability of the eight figure cuts."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'scripts'))

from audit_rig import Rig, floor_mm
from design_mesh import body
from pair import _digest
from pair_rig import _geometry, export_glb, JOINT, rest_pose
from physique import FIGURES


def recipe(name):
    spec = json.loads((ROOT/'recipes/design.json').read_text(encoding='utf8'))
    spec['figure'] = name
    spec['body'] = dict.fromkeys(spec['body'], 1.)
    spec['clothes'].update(style='shirt', sleeves='short', pants='long',
                           cargo=False, scarf=False, stripes=False, gloves=False)
    return spec


class Physiques(unittest.TestCase):
    def test_mesh_sections(self):
        sizes = {}
        self.assertEqual(len(FIGURES), 8)
        for name in FIGURES:
            with self.subTest(figure=name):
                parts, atlas, fit = body(recipe(name))
                geometry, dropped = _geometry(parts, 1.)
                self.assertEqual(dropped, 0)
                p, _, _, _, joints, weights, _ = geometry
                self.assertEqual(set(np.unique(joints[weights > 0])), set(JOINT.values()))
                self.assertEqual(float(p[:,1].min()), 0.)
                np.testing.assert_allclose(weights.sum(1), 1., atol=1.e-6)
                self.assertAlmostEqual(np.ptp(p[np.isclose(p[:,1],.835),0]),fit['hip_width_m'],5)
                torso = parts[0]['positions']
                for key, level in [('waist',1.095),('chest',1.26)]:
                    self.assertAlmostEqual(np.ptp(torso[np.isclose(torso[:,1],level),0]),
                                           fit[key+'_width_m'],5)
                # Compare literal geometry of the same arm and leg rings.
                fit['upper_arm'] = float(np.ptp(p[np.isclose(p[:,0],.365),1]))
                fit['calf'] = float(np.ptp(p[np.isclose(p[:,1],.311),0]))
                sizes[name] = fit
        for field in ('waist_width_m','chest_width_m','neck_width_m','hip_width_m',
                      'belly_depth_m','shoulder_drop_m','upper_arm','calf'):
            self.assertEqual(len({round(s[field],5) for s in sizes.values()}), 8, field)
        self.assertLess(sizes['woman_slim']['waist_width_m'],sizes['woman']['waist_width_m'])
        self.assertGreater(sizes['woman_full']['hip_width_m'],sizes['woman_athletic']['hip_width_m'])
        self.assertGreater(sizes['man_muscular']['upper_arm'],sizes['man_broad']['upper_arm'])
        self.assertGreater(sizes['man_full']['belly_depth_m'],sizes['man_muscular']['belly_depth_m'])

    def test_sleeve_join_in_stand(self):
        # Compare posed vertices including their actual GLB weights, so this
        # also catches regressions that are invisible in the bind pose.
        for name in ('woman', 'woman_slim'):
            with self.subTest(figure=name), tempfile.TemporaryDirectory() as tmp:
                parts, atlas, fit = body(recipe(name))
                path = Path(tmp)/'body.glb'
                export_glb(path,name,parts,atlas)
                rig = Rig(path.read_bytes())

                def sample(clip, count):
                    track = rig.clips[clip]['samplers'][0]
                    end = float(rig.read(track['input'])[-1,0])
                    return rig.sample(clip,np.linspace(0,end,count))

                stand = sample('Stand',2)[0]
                matrices = np.einsum('ij,ijkm->ikm',rig.w,stand[rig.j])
                posed = np.einsum('ikm,im->ik',matrices,np.column_stack([rig.p,np.ones(len(rig.p))]))
                shoulder = posed[(posed[:,1]>1.315)&(posed[:,1]<1.43)]
                self.assertLess(np.ptp(shoulder[:,0])/fit['hip_width_m'],1.25)

                # At each height project the crossed triangles onto X.
                # Their intervals must cover the path from armpit to sternum.
                triangles = posed[rig.f]
                for y in [1.318,1.335,1.35]:
                    a = triangles[(triangles[:,:,1].min(1)<y)&(triangles[:,:,1].max(1)>=y)]
                    b = np.roll(a,-1,axis=1)
                    hit = (a[:,:,1]<y)!=(b[:,:,1]<y)
                    a,b = a[hit],b[hit]
                    x = a[:,0]+(b[:,0]-a[:,0])*(y-a[:,1])/(b[:,1]-a[:,1])
                    spans = np.sort(x.reshape(-1,2),axis=1)
                    spans = spans[np.argsort(spans[:,0])]
                    gaps = spans[1:,0]-np.maximum.accumulate(spans[:-1,1])
                    self.assertLess(float(gaps.max()),.0001)
                walk = sample('Walk_In_Place',65)
                self.assertLess(abs(floor_mm(rig,walk,rig.j,rig.w)).max(),.15)

    def test_reach_and_compatibility(self):
        spec = recipe('woman')
        torso, atlas, _ = body(spec)
        repeat, tex, _ = body(spec)
        self.assertEqual(_digest(torso,atlas), _digest(repeat,tex))
        arm = rest_pose()['Arm.L'][0]
        extent = max(p['positions'][:,0].max() for p in torso)
        for style, reach in [('sweater',.85),('jacket',1.15)]:
            spec['clothes'].update(style=style, sleeves='long', pants='short',
                                   cargo=True, scarf=True, stripes=True, gloves=True)
            spec['body']['reach'] = reach
            parts, _, report = body(spec)
            geometry, dropped = _geometry(parts,1.)
            self.assertEqual(dropped,0)
            self.assertAlmostEqual(float(geometry[0][:,0].max()),arm+(extent-arm)*reach,6)
            self.assertEqual(report['arm_scale'],reach)
        spec.pop('figure')
        _, atlas, report = body(spec)
        self.assertNotIn('figure',report)
        self.assertEqual(atlas.size,(544,352))
