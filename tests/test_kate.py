"""Exercise the local Kate preset, including drift and non-destructive --add."""
import io, struct, sys, tempfile, unittest, json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import numpy as np
from PIL import Image
import cast, gd, pair

class KateTests(unittest.TestCase):
    def test_reference(self):
        self.assertEqual(pair.verify_kate()['id'],'kate')
        self.assertEqual(pair.measure(pair.KATE/'body.png',pair.KATE/'head.png'),pair.read(pair.KATE/'marks.json'))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'Kate'
            with patch.object(sys,'argv',['gd.py','kate',str(p)]):
                gd.main()
            self.assertIn(pair.compare_models(p/'cast/kate.glb',pair.KATE/'kate.glb')['mode'],('bytes','tolerance'))
            old=(p/'take.json').read_bytes()
            with patch.object(sys,'argv',['gd.py','kate',str(p),'--add','--id','kate_2']):
                gd.main()
                with self.assertRaises(ValueError): gd.main()
            self.assertEqual(old,(p/'take.json').read_bytes())
            self.assertEqual(set(pair.read(p/'cast.json')),{'kate','kate_2'})
    def test_rebuild_tolerance(self):
        """Accept last-bit noise and recompressed PNG. Reject geometry, rig and pixel edits."""
        source=pair.KATE/'kate.glb'
        doc,buf,_=cast.load_glb(source)
        names=doc['meshes'][0]['primitives'][0]['attributes']
        def variant(path,edit=None,pixel=None):
            d,body=json.loads(json.dumps(doc)),bytearray(buf)
            if edit:
                index,kind,item,value=edit
                at=d['bufferViews'][d['accessors'][index]['bufferView']]['byteOffset']
                struct.pack_into(kind,body,at+struct.calcsize(kind)*item,value)
            # The atlas is followed by the animation. Append a new PNG instead of moving it.
            view=d['bufferViews'][d['images'][0]['bufferView']]
            with Image.open(io.BytesIO(body[view['byteOffset']:view['byteOffset']+view['byteLength']])) as im: im=im.convert('RGB')
            if pixel: im.putpixel((9,9),tuple((c+1)%256 for c in im.getpixel((9,9))))
            png=io.BytesIO(); im.save(png,'PNG',compress_level=1)
            view.update(byteOffset=len(body),byteLength=len(png.getvalue()))
            body+=png.getvalue(); body+=bytes(-len(body)%4)
            d['buffers'][0]['byteLength']=len(body)
            meta=json.dumps(d).encode(); meta+=b' '*(-len(meta)%4)
            path.write_bytes(struct.pack('<4sIII4s',b'glTF',2,28+len(meta)+len(body),len(meta),b'JSON')+meta+struct.pack('<I4s',len(body),b'BIN\0')+body)
            return pair.compare_models(path,source)
        x=float(np.frombuffer(buf,'<f4',1,doc['bufferViews'][doc['accessors'][names['POSITION']]['bufferView']]['byteOffset'])[0])
        key=doc['animations'][0]['samplers'][0]['output']
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'kate.glb'
            self.assertEqual(pair.compare_models(source,source),{'mode':'bytes'})
            self.assertEqual(variant(p)['mode'],'tolerance')
            self.assertLess(variant(p,(names['POSITION'],'<f',0,x+2e-7))['max_difference']['POSITION'],1e-6)
            for name,edit in (('POSITION',(names['POSITION'],'<f',0,x+1e-5)),('NaN',(names['POSITION'],'<f',0,float('nan'))),
                              ('WEIGHTS_0',(names['WEIGHTS_0'],'<f',0,.5)),('faces',(doc['meshes'][0]['primitives'][0]['indices'],'<I',0,7)),
                              ('clip',(key,'<f',1,.3))):
                with self.subTest(name),self.assertRaisesRegex(ValueError,'drift'): variant(p,edit)
            with self.assertRaisesRegex(ValueError,'pixels'): variant(p,pixel=True)
    def test_invalid_preset(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            (p/'manifest.json').write_bytes((pair.KATE/'manifest.json').read_bytes())
            (p/'body.png').write_bytes(b'bad sheet')
            with patch.object(pair,'KATE',p),self.assertRaisesRegex(ValueError,'body.png'):
                pair.verify_kate()
