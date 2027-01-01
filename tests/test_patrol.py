"""A released Patrol must use the approved source sheets, even if a preset is replaced."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import cast
import pair


class PatrolTests(unittest.TestCase):
    def test_approved_sources(self):
        pair.verify_demo()
        expected = {
            'body.png': 'b3e5a3979ec0953b03ca1ca8cc15889e1191ca10c3229c4e35042ad42ec88b43',
            'head.png': '8ab2f9c9f742b1b78d03c99f5c4244b360fb6049e2d0eee2926f0b5fabb19718',
            'duty.png': 'c501fa4c8c303662f722af24b530c022b7ac4138bc39538c5eac5dc157ec6acd',
        }
        for name, digest in expected.items():
            self.assertEqual(cast.sha(pair.EXAMPLES / name), digest)

    def test_mismatched_named_sheet_is_rejected(self):
        original = pair.EXAMPLES
        with tempfile.TemporaryDirectory() as temp, patch.object(pair,'EXAMPLES',Path(temp)):
            changed = Path(temp) / 'head.png'
            changed.write_bytes((original / 'duty.png').read_bytes())
            with self.assertRaisesRegex(ValueError, 'head.png'):
                pair.measure(original / 'body.png', changed)

    def test_required_preset_and_optional_external_calibration(self):
        original = pair.EXAMPLES
        with tempfile.TemporaryDirectory() as temp, patch.object(pair,'EXAMPLES',Path(temp)):
            root = Path(temp)
            for name in ('body.png','head.png','duty.png','duty.json'):
                (root/name).write_bytes((original/name).read_bytes())
            with self.assertRaisesRegex(ValueError, 'marks.json'):
                pair.measure(root/'body.png', root/'head.png')
            self.assertEqual(pair.measure(root/'body.png',root/'duty.png'),cast.read(root/'duty.json'))
            with patch.object(pair,'_detect',return_value={'custom':True}) as detect:
                marks=pair.measure(original/'body.png',original/'head.png')
                self.assertEqual(detect.call_count,2)
                self.assertTrue(marks['head']['custom'])
