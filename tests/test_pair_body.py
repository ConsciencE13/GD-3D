"""Body fitting and foot contact checks. No engine or external models needed."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from audit_rig import Rig, floor_mm
from pair_body import build_body
from pair_rig import rest_pose, export_glb


class BodyTests(unittest.TestCase):
    def setUp(self):
        self.rest = rest_pose()
        self.skin = (183, 126, 96)
        self.small = Image.new('RGB', (150, 180), 'white')
        self.spec = dict(front=[0, 0, 150, 180], pose='A', cargo=True,
                         sleeves='short', pants='short')

    def test_small_sheet_and_shorts(self):
        parts, atlas, report = build_body(self.small, self.spec, self.rest, self.skin)
        self.assertEqual(atlas.mode, 'RGB')
        self.assertLessEqual(max(atlas.size), 2048)
        self.assertIn('back', report['hidden'])
        json.dumps(report, allow_nan=False)
        bones = set()
        for part in parts:
            uv = np.asarray(part['uv'])
            self.assertTrue(np.all((uv >= 0) & (uv <= 1)))
            for w in part['weights']:
                self.assertAlmostEqual(sum(w.values()), 1.)
                self.assertLessEqual(len(w), 4)
                bones.update(w.keys())
        self.assertEqual(set(self.rest), bones)

    def test_bad_marks(self):
        for invalid in (dict(front=[-1, 0, 10, 20]), dict(build=2),
                        dict(rows=dict(front=dict(knee=170, ankle=140))),
                        dict(pose='unknown')):
            with self.assertRaises(ValueError):
                build_body(self.small, self.spec | invalid, self.rest, self.skin)

    def test_measured_width_and_repeat(self):
        def measure(radius):
            sheet = self.small.copy()
            ImageDraw.Draw(sheet).rectangle((75-radius, 32, 75+radius, 100), fill='#304060')
            return build_body(sheet, dict(front=self.spec['front']), self.rest, self.skin)
        narrow, _, narrow_report = measure(16)
        wide, _, wide_report = measure(21)
        self.assertGreater(wide_report['chest_width_m'], narrow_report['chest_width_m'])
        self.assertGreater(np.ptp(wide[0]['positions'][:, 0]), np.ptp(narrow[0]['positions'][:, 0]))
        again, _, _ = measure(16)
        np.testing.assert_array_equal(narrow[0]['positions'], again[0]['positions'])

    def test_uniform_glb(self):
        spec = json.loads((ROOT / 'examples/marks.json').read_text('utf-8-sig'))['body']
        with Image.open(ROOT / 'examples/body.png') as sheet:
            parts, atlas, fit = build_body(sheet, spec, self.rest, self.skin)
        self.assertNotIn('back', fit['hidden'])
        self.assertTrue(any(m['used'] for m in fit['views'][0]['sections']))
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / 'body.glb'
            stats = export_glb(dest, 'body', parts, atlas)
            rig = Rig(dest.read_bytes())
        self.assertEqual(stats['dropped_triangles'], 0)
        self.assertEqual(len(rig.f), fit['triangles'])
        self.assertEqual(rig.p[:, 1].min(), 0)
        for name, count, limit in [('Stand', 3, 1.), ('Walk_In_Place', 1025, .12),
                                   ('Jump_Roll', 433, 1.)]:
            track = rig.clips[name]['samplers'][0]
            t = np.linspace(0, float(rig.read(track['input'])[-1, 0]), count)
            y = floor_mm(rig, rig.sample(name, t), rig.j, rig.w)
            if name == 'Jump_Roll':
                self.assertGreater(y.max(), 30)
                y = y[(t <= .800001) | (t >= 1.199999)]
            self.assertLess(np.abs(y).max(), limit, name)


if __name__ == '__main__':
    unittest.main()
