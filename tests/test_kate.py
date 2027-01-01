"""Exercise the local Kate preset, including drift and non-destructive --add."""
import sys, tempfile, unittest, json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import gd, pair

class KateTests(unittest.TestCase):
    def test_reference(self):
        self.assertEqual(pair.verify_kate()['id'],'kate')
        self.assertEqual(pair.measure(pair.KATE/'body.png',pair.KATE/'head.png'),pair.read(pair.KATE/'marks.json'))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'Kate'
            with patch.object(sys,'argv',['gd.py','kate',str(p)]):
                gd.main()
            self.assertEqual((p/'cast/kate.glb').read_bytes(),(pair.KATE/'kate.glb').read_bytes())
            old=(p/'take.json').read_bytes()
            with patch.object(sys,'argv',['gd.py','kate',str(p),'--add','--id','kate_2']):
                gd.main()
                with self.assertRaises(ValueError): gd.main()
            self.assertEqual(old,(p/'take.json').read_bytes())
            self.assertEqual(set(pair.read(p/'cast.json')),{'kate','kate_2'})
    def test_invalid_preset(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            (p/'manifest.json').write_bytes((pair.KATE/'manifest.json').read_bytes())
            (p/'body.png').write_bytes(b'bad sheet')
            with patch.object(pair,'KATE',p),self.assertRaisesRegex(ValueError,'body.png'):
                pair.verify_kate()
