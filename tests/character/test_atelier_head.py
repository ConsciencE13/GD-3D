"""Exercise head adjustments on the actual registered bind meshes."""
from pathlib import Path
import io
import sys
import unittest

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
import atelier_head
import cast
import rig
import rig_schema


def reference(base):
    path = ROOT/"assets/pair/kate/kate.glb" if base=="kate" else cast.LIBRARY/(base+".glb")
    doc,buf,_ = cast.load_glb(path)
    attrs = doc["meshes"][0]["primitives"][0]["attributes"]
    def read(name, components=(5126,)):
        idx = attrs[name]
        kind = doc["accessors"][idx]["type"]
        return rig._array(doc,buf,idx,name,kind,components).copy()
    view = doc["bufferViews"][doc["images"][0]["bufferView"]]
    start = view.get("byteOffset",0)
    with Image.open(io.BytesIO(buf[start:start+view["byteLength"]])) as im:
        tex = im.convert("RGB")
    return (read("POSITION"),read("JOINTS_0",(5121,5123)),read("WEIGHTS_0"),
            read("TEXCOORD_0"),read("COLOR_0")[:,:3],tex)


class CataloguePortrait(unittest.TestCase):
    def test_original_weights_and_local_adjustments(self):
        cast.catalog()
        for base,figure in [("mira","woman"),("beach_girl","woman_slim"),
                            ("mira","woman_athletic"),("kate","woman_full"),
                            ("relay","man"),("patrol","man_broad"),
                            ("relay","man_muscular"),("vibeman","man_full")]:
            with self.subTest(figure=figure):
                pos,joints,weights,uv,rgb,atlas = reference(base)
                data = [pos,joints,weights,uv,rgb,atlas]
                old = [item.copy() for item in data]
                active = ((joints==rig_schema.NAMES.index("Head"))&(weights>0)).any(axis=1)
                atelier_head.sculpt(base,figure,*data)
                for now,before in zip(data[1:4],old[1:4]):
                    np.testing.assert_array_equal(now,before)
                np.testing.assert_array_equal(pos[~active],old[0][~active])
                np.testing.assert_array_equal(rgb[~active],old[4][~active])
                self.assertTrue(np.isfinite(pos).all())
                self.assertGreater(np.max(abs(pos-old[0])),.002)
                self.assertTrue(np.all((rgb>=0)&(rgb<=1)))
                self.assertTrue(atlas.tobytes()!=old[5].tobytes() or np.any(rgb!=old[4]))
                atelier_head.sculpt(base,figure,*old)
                np.testing.assert_array_equal(pos,old[0])
                self.assertTrue(atlas.tobytes()==old[5].tobytes())
