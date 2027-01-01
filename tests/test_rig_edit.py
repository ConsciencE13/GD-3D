from pathlib import Path
import tempfile
import sys
import unittest
import numpy as np

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'scripts'))
import rig_edit as editor
import cast

class Editing(unittest.TestCase):
    def test_weight_patch(self):
        sample=root/'assets/pair/kate/kate.glb'
        before=cast.sha(sample)
        report=editor.adjust(sample,'Index.L')
        self.assertGreater(report['vertices'],0)
        with tempfile.TemporaryDirectory() as d:
            dest=Path(d)/'patch.glb'
            opts=dict(target='Hand.L',amount=.12,out=dest,expected=before)
            result=editor.adjust(sample,'Index.L',**opts)
            self.assertEqual(result['model']['weighted_joints'],32)
            self.assertEqual(cast.sha(sample),before)
            self.assertNotEqual(cast.sha(dest),before)
            doc,a,_=cast.load_glb(sample)
            new,b,_=cast.load_glb(dest)
            self.assertEqual(doc,new)
            _,pos,i,w,hit=editor.selected(doc,a,'Index.L')
            _,dst,j,u,other=editor.selected(new,b,'Index.L')
            np.testing.assert_array_equal(pos,dst)
            np.testing.assert_array_equal(hit,other)
            slot=editor.NAMES.index('Index.L')
            np.testing.assert_allclose((u*(j==slot)).sum(1),.88*(w*(i==slot)).sum(1),atol=1e-6)
            np.testing.assert_array_equal(np.delete(w,hit,axis=0),np.delete(u,hit,axis=0))
            with self.assertRaises(ValueError):
                editor.adjust(sample,'Index.L',**opts)
    def test_color_selection(self):
        sample=root/'assets/cast/relay.glb'
        with tempfile.TemporaryDirectory() as d:
            dest=Path(d)/'color.glb'
            with self.assertRaisesRegex(ValueError,"sha256"):
                editor.adjust(sample,'Chest',out=dest,tint=[.8,.5,.9],expected='wrong')
            self.assertFalse(dest.exists())
            result=editor.adjust(sample,'Chest',out=dest,tint=[.8,.5,.9],expected=cast.sha(sample))
            self.assertEqual(result['model']['sha256'],cast.sha(dest))
            with self.assertRaisesRegex(ValueError,"Empty"):
                editor.adjust(sample,'Chest',box=[9]*6)
