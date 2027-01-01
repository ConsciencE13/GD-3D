"""Self-contained image fixtures. The assertions read the actual exported skin."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import cast
import pair
import rig_schema
import three_views
from audit_rig import Rig


def draw_inputs(root):
    skin, cloth, trousers = '#da9366', '#32698a', '#423c53'
    front = Image.new('RGB', (384, 440), 'white')
    d = ImageDraw.Draw(front)
    d.ellipse((171, 20, 213, 80), skin)
    d.rectangle((182, 73, 202, 103), skin)
    d.rectangle((15, 98, 369, 119), cloth)
    d.rectangle((151, 90, 233, 212), cloth)
    d.rectangle((153, 201, 231, 235), trousers)
    for x in [153, 197]:
        d.rectangle((x, 230, x+34, 419), trousers)
    front.save(root/'front.png')
    for label, radius in [('side', 24), ('wide', 36)]:
        # Identical bounds. Only the waist changes, not the head or feet.
        side = Image.new('RGBA', (180, 440))
        d = ImageDraw.Draw(side)
        d.ellipse((65, 20, 115, 80), skin)
        d.rectangle((80, 72, 100, 103), skin)
        d.polygon([(62, 90), (118, 90), (118, 140), (90+radius, 168), (118, 205),
                   (62, 205), (90-radius, 168), (62, 140)], cloth)
        d.rectangle((61, 200, 119, 243), trousers)
        d.rectangle((72, 228, 108, 410), trousers)
        d.rectangle((46, 403, 130, 419), '#231d2e')
        side.save(root/(label+'.png'))
    face = Image.new('RGB', (168, 198), '#aaaaaa')
    d = ImageDraw.Draw(face)
    d.ellipse((20, 14, 148, 184), skin)
    d.ellipse((20, 14, 148, 66), '#54392d')
    for x in (54, 104):
        d.ellipse((x, 97, x+9, 106), '#312318')
    d.line((68, 146, 99, 146), '#952823', width=4)
    face.save(root/'face.png')


class ThreeViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix='three-views-')
        cls.addClassCleanup(scratch.cleanup)
        cls.root = Path(scratch.name).resolve()
        draw_inputs(cls.root)
        cls.project = cls.root/'project'
        args = [sys.executable, '-B', str(ROOT/'scripts/three_views.py'), *cls.args(cls.project)]
        run = subprocess.run(args, capture_output=True, encoding='utf8')
        if run.returncode:
            raise AssertionError(run.stderr)
        cls.original = json.loads(run.stdout)
        cls.report = cast.read(cls.original['report'])
        cls.rig = Rig(Path(cls.original['glb']).read_bytes())

    @classmethod
    def args(cls, project, alias='lead', **updates):
        paths = {role: cls.root/(role+'.png') for role in ('front', 'side', 'face')}
        paths.update(updates)
        return [str(project), alias, *[arg for role, path in paths.items() for arg in ('--'+role, str(path))]]

    def test_receipt_and_rig(self):
        report = self.report
        self.assertEqual(report['input_mode'], 'three_views')
        for role in ('front', 'side', 'face'):
            source = self.root/(role+'.png')
            self.assertEqual(report['inputs'][role]['sha256'], cast.sha(source))
            with Image.open(source) as im:
                self.assertEqual(report['inputs'][role]['px'], list(im.size))
        self.assertEqual(report['body']['input_sha256'], report['inputs']['front']['sha256'])
        self.assertEqual(report['head']['input_sha256'], report['inputs']['face']['sha256'])
        self.assertEqual(report['inputs']['side']['background'], 'alpha')
        self.assertEqual(set(report['body_fit']['side_sections']), {'chest','waist','hips','thigh','calf'})
        self.assertNotIn('torso depth', report['body_fit']['hidden'])
        self.assertEqual(report['model']['weighted_joints'], 32)
        self.assertEqual(report['model']['dropped_triangles'], 0)
        rig_schema.check_structure(self.rig.doc)
        cast.verify(self.project, {}, [{'cast':'lead'}])
        replay = three_views.main(self.args(self.root/'repeat'))
        self.assertEqual(cast.read(replay['report']), report)
        self.assertEqual(Path(replay['glb']).read_bytes(), Path(self.original['glb']).read_bytes())

    def test_only_profile_changes_depth_and_add_preserves_take(self):
        take = self.project/'take.json'
        before = take.read_bytes()
        args = self.args(self.project, 'wide', side=self.root/'wide.png')
        result = three_views.main([*args, '--add'])
        self.assertEqual(before, take.read_bytes())
        cast.verify(self.project, {}, [{'cast':'lead'}, {'cast':'wide'}])
        second = cast.read(result['report'])
        self.assertEqual(self.report['head'], second['head'])
        self.assertNotEqual(self.original['body'], result['body'])
        self.assertEqual(self.report['inputs']['side']['box'], second['inputs']['side']['box'])
        a, b = self.rig, Rig(Path(result['glb']).read_bytes())
        for key in ('f', 'w', 'j', 'uv', 'local'):
            np.testing.assert_array_equal(getattr(a, key), getattr(b, key))
        np.testing.assert_array_equal(a.p[:, :2], b.p[:, :2])
        waist = (a.p[:, 1] > 1.06) & (a.p[:, 1] < 1.12)
        self.assertGreater(np.ptp(b.p[waist, 2]), np.ptp(a.p[waist, 2])+.02)
        unchanged = (a.p[:, 1] > 1.30) | (a.p[:, 1] < .84)
        np.testing.assert_array_equal(a.p[unchanged], b.p[unchanged])

    def test_face_and_front_contribute_independently(self):
        for role in ('face','front'):
            path = self.root/('new-'+role+'.png')
            with Image.open(self.root/(role+'.png')) as original:
                image = original.copy()
            box = (71, 113, 98, 130) if role == 'face' else (173, 132, 204, 172)
            ImageDraw.Draw(image).rectangle(box, '#763494')
            image.save(path)
            result = three_views.main(self.args(self.root/role, **{role:path}))
            for part in ('body','head'):
                self.assertEqual(self.original[part] != result[part], (role == 'face') == (part == 'head'))

    def test_reject_bad_views_without_publication(self):
        blank, broken = self.root/'blank.png', self.root/'broken.png'
        Image.new('RGB', (240, 440), 'white').save(blank)
        broken.write_bytes(b'not an image')
        cut = self.root/'cut.png'
        with Image.open(self.root/'side.png') as im:
            im.crop((0, 35, im.width, im.height)).save(cut)
        target = self.root/'bad'
        for kwargs in (dict(side=blank), dict(face=broken), dict(side=cut), dict(face=self.root/'side.png'),
                       dict(front=self.root/'side.png'), dict(side=self.root/'missing.png')):
            with self.subTest(inputs=kwargs):
                with self.assertRaises(ValueError):
                    three_views.main(self.args(target, **kwargs))
                self.assertFalse(target.exists())
        self.assertFalse(list(self.root.glob('.pair-*')))

    def test_rejected_add_preserves_registry(self):
        registry = self.project/'cast.json'
        bank = registry.read_bytes()
        for alias, options in [('lead', {}), ('bad', dict(side=self.root/'face.png')), ('../bad', {})]:
            with self.assertRaises(ValueError):
                three_views.main([*self.args(self.project, alias, **options), '--add'])
        self.assertEqual(registry.read_bytes(), bank)
        self.assertFalse((self.project/'cast/bad.glb').exists())
        self.assertFalse((self.project/'pair/bad').exists())
        marks = cast.read(self.project/'pair/lead/marks.json')
        with self.assertRaisesRegex(ValueError, 'three_views'):
            pair.create(self.project, 'bad', self.root/'front.png', self.root/'face.png', marks, add=True)

    def test_publication_rollback_and_installation_guard(self):
        with self.assertRaisesRegex(ValueError, 'outside'):
            three_views.main(self.args(ROOT))
        bank = (self.project/'cast.json').read_bytes()

        def fail_registry(path, data):
            if path.name == 'cast.json':
                raise OSError('registry write failed')
            cast.write(path, data)

        with patch.object(pair, 'write', fail_registry), self.assertRaisesRegex(OSError, 'registry'):
            three_views.main([*self.args(self.project, 'rollback'), '--add'])
        self.assertEqual((self.project/'cast.json').read_bytes(), bank)
        self.assertFalse((self.project/'cast/rollback.glb').exists())
        self.assertFalse((self.project/'pair/rollback').exists())
        self.assertFalse(list(self.project.glob('.pair-*')))


if __name__ == '__main__':
    unittest.main()
