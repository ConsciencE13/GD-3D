"""Regression checks for dress silhouettes and walk contacts."""
from pathlib import Path
import json,sys,tempfile,unittest
import numpy as np
from PIL import Image, ImageDraw
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from audit_rig import Rig,floor_mm
from pair_body import build_body
from pair_detect import detect_multiview
from pair_rig import rest_pose,export_glb

class FittedTests(unittest.TestCase):
    def build(self,w=34,**kw):
        im=Image.new('RGB',(500,500),'#474747')
        d=ImageDraw.Draw(im)
        d.polygon([(200,110),(300,110),(250+w,191),(307,265),(316,297),
                   (184,297),(193,265),(250-w,191)],fill='#c78866')
        spec=dict(front=[0,0,500,500],cut='dress',pose='T',rows=dict(front=dict(waist=191)))
        return build_body(im,spec|kw,rest_pose(),(224,157,116))
    def test_fit(self):
        _,_,a=self.build(31)
        _,_,b=self.build(38)
        self.assertGreater(b['waist_width_m'],a['waist_width_m']+.03)
        _,_,c=self.build(38,fit=dict(waist=.9))
        self.assertAlmostEqual(c['waist_width_m'],.9*b['waist_width_m'])
        json.dumps(c,allow_nan=False)
    def test_validation(self):
        for bad in [dict(gear='patrol'),dict(fit=dict(hips=4)),dict(long_hair=True),
                    dict(fit=dict(ankle=1)),dict(cut='unknown'),dict(fit=dict(legs=True))]:
            with self.assertRaises(ValueError):self.build(**bad)
        for name in ('body','head'):
            self.assertIsNone(detect_multiview(Image.new('RGB',(600,300),'#545454'),name))
    def test_support(self):
        parts,atlas,info=self.build(back=[190,0,310,500],long_hair=True,pendant=True)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'hero.glb'
            out=export_glb(p,'hero',parts,atlas,arm_scale=info['arm_scale'])
            rig=Rig(p.read_bytes())
        self.assertEqual(out['weighted_joints'],32)
        self.assertEqual(info['triangles'],len(rig.f))
        for name,count,limit in [('Stand',49,1),('Walk_In_Place',1025,.12),('Jump_Roll',433,1)]:
            end=rig.read(rig.clips[name]['samplers'][0]['input'])[-1,0]
            t=np.linspace(0,float(end),count)
            y=floor_mm(rig,rig.sample(name,t),rig.j,rig.w)
            if name=='Jump_Roll': y=y[(t<=.80001)|(t>=1.19999)]
            self.assertLess(np.abs(y).max(),limit)
