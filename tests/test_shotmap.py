from fractions import Fraction as F
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

import av
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import reel
import reel_export
import shotmap


def meta():
    return dict(count=6, start=0, pts=["0","1/30","1/10","2/15","1/6","1/5"],
                duration="4/15", size=[128,96], rotation=0, video_origin="0",
                cuts=[3], cut_source="manual", sha256="fixture")


class ShotMap(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "NTFS access rules")
    def test_windows_movie_permissions(self):
        # An MP4 must remain as accessible as other files in its output folder.
        import ctypes as ct
        security = ct.WinDLL("advapi32", use_last_error=True).GetFileSecurityW
        security.argtypes = [ct.c_wchar_p,ct.c_uint32,ct.c_void_p,ct.c_uint32,ct.POINTER(ct.c_uint32)]
        security.restype = ct.c_int
        def dacl(file):
            size=ct.c_uint32()
            security(str(file),4,None,0,ct.byref(size))
            data=ct.create_string_buffer(size.value)
            if not security(str(file),4,data,len(data),ct.byref(size)):
                raise ct.WinError(ct.get_last_error())
            return data.raw
        # Python 3.13 sets a protected DACL on TemporaryDirectory itself.
        # Create an ordinary folder with inherited rights for this fixture.
        from uuid import uuid4
        root=Path(tempfile.gettempdir())/("gd-3d-export-"+uuid4().hex)
        root.mkdir()
        self.addCleanup(root.rmdir)
        rgb,movie,paired=[root/name for name in ("source.rgb","main.mp4","comparison.mp4")]
        for f in (rgb,movie,paired):
            self.addCleanup(f.unlink,missing_ok=True)
        rgb.write_bytes(bytes(128*96*3*6))
        reel_export.encode(meta(),rgb,movie)
        self.assertEqual(dacl(movie),dacl(rgb))
        reel_export.encode(dict(meta(),sha256=reel.digest(movie)),rgb,paired,pair=movie)
        self.assertEqual(dacl(paired),dacl(rgb))

    def test_failed_export_cleans_up(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            rgb=root/"source.rgb"
            rgb.write_bytes(bytes(128*96*3*6))
            with self.assertRaises(FileNotFoundError):
                reel_export.encode(meta(),rgb,root/"main.mp4",root/"absent.wav")
            self.assertEqual(list(root.iterdir()),[rgb])

    def test_segments_and_hold(self):
        plan = {"version":1, "tracks":{
            "hand_xy":[{"keys":[[0,0,0],[2,.9,.3]]},{"keys":[[3,.1,.2]]}],
            "prop":[{"keys":[[0,1],[2,0]],"mode":"hold"}]}, "events":[[4,"release"]]}
        data = shotmap.bake(meta(),plan)
        self.assertAlmostEqual(data["tracks"]["hand_xy"][1][0],.3)
        self.assertEqual(data["shot"], [0,0,0,1,1,1])
        self.assertEqual(data["tracks"]["prop"], [[1],[1],[0],None,None,None])
        self.assertEqual(data["review"], [0,2,3,4,5])
        obs = json.loads(json.dumps(data))
        obs["tracks"]["hand_xy"][0] = None
        obs["tracks"]["hand_xy"][2][0] -= .125
        report = shotmap.compare(data,obs,5)
        self.assertEqual(report["checked"],3)
        self.assertEqual(report["missing"],[[0,"hand_xy"]])
        self.assertAlmostEqual(report["outside"][0]["px"],16)
        self.assertFalse(report["within_tolerance"])
        self.assertTrue(shotmap.compare(data,data,0)["within_tolerance"])
        with self.assertRaises(ValueError):
            shotmap.compare(data,dict(data,pts=[]),1)
        for keys in [[[1,1],[4,2]], [[1,1],[1,1]], [[8,0]], [[0,1],[1,2,3]], [[0,float("nan")]]]:
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                shotmap.bake(meta(),dict(version=1,tracks={"id":[dict(keys=keys)]}))

    def test_bake_makes_folder_and_refuses_turned_video(self):
        plan = dict(version=1, tracks={"a": [dict(keys=[[0, 1]])]})
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/"plan.json").write_text(json.dumps(plan), "utf-8")
            def bake(name, dest, **row):
                (root/name).mkdir()
                (root/name/"timing.json").write_text(json.dumps(dict(meta(), **row)), "utf-8")
                return subprocess.run([sys.executable, "-B", str(ROOT/"scripts/shotmap.py"), "bake", str(root/name),
                                       str(root/"plan.json"), str(dest)], capture_output=True, encoding="utf-8")
            done = bake("ok", root/"new"/"deeper"/"blocking.json")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertTrue((root/"new/deeper/blocking.json").is_file())
            # Отказ до съёмки и без пустой папки: encode всё равно не примет повёрнутые или нечётные кадры.
            for name, row, word in (("turned", dict(rotation=90), "повёрнут"), ("flipped", dict(rotation=-180), "повёрнут"),
                                    ("odd", dict(size=[127, 96]), "нечётн")):
                done = bake(name, root/name/"out"/"blocking.json", **row)
                self.assertEqual(done.returncode, 1, name)
                self.assertIn(word, done.stderr)
                self.assertFalse((root/name/"out").exists(), name)
        # Сама функция размер не судит: ею track.py проверяет готовый план уже после замеров.
        self.assertEqual(len(shotmap.bake(dict(meta(), size=[127, 96]), plan)["pts"]), 6)

    def test_invalid_clock(self):
        for row in (dict(duration="1/5"),dict(cuts=[3,3]),dict(cut_source="suggested"),
                    dict(count=5),dict(pts=["0"]*6)):
            with self.assertRaises(ValueError):
                shotmap.clock(dict(meta(),**row))

    def test_pts_and_pair(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            rgb, wav, dest = [root/p for p in ["a.rgb","a.wav","a.mp4"]]
            rgb.write_bytes(b"".join(bytes([c])*128*96*3 for c in (55,80,110,130,168,202)))
            with wave.open(str(wav),"wb") as a:
                a.setparams((2,2,48000,0,"NONE","not compressed"))
                a.writeframes(b"\0"*12800*4)
            m=meta()
            check=reel_export.encode(m,rgb,dest,wav)
            self.assertEqual(check["samples"],12800)
            self.assertEqual(reel.inspect(dest)["pts"],m["pts"])
            m["sha256"]=reel.digest(dest)
            pair=root/"pairs.mp4"
            self.assertEqual(reel_export.encode(m,rgb,pair,pair=dest)["size"],[260,142])
            self.assertEqual(reel.inspect(pair)["audio_streams"],0)
            with self.assertRaises(ValueError):
                reel_export.encode(m,rgb,dest)
            with self.assertRaises(ValueError):
                reel_export.encode(dict(m,rotation=90),rgb,root/"bad.mp4")
            with self.assertRaises(ValueError):
                reel_export.encode(m,wav,root/"bad.mp4")
            fractional=dict(m,pts=[str(F(1001*i,30000)) for i in range(6)],duration="1001/5000")
            f=root/"fractional.mp4"
            reel_export.encode(fractional,rgb,f)
            self.assertEqual(reel.inspect(f)["duration"],fractional["duration"])

    def test_colour_is_bt709_in_master_and_pair(self):
        patches=[(232,96,120),(40,160,170),(220,180,60),(30,40,200)]
        size=[1280,720]
        rgb=np.zeros((720,1280,3),np.uint8)
        for k,c in enumerate(patches):
            rgb[:,320*k:320*(k+1)]=c
        def decoded(path, x, y):
            """Плоскости Y, Cb, Cr и формула BT.709 вручную, без преобразований PyAV."""
            with av.open(str(path)) as box:
                frame=next(box.decode(video=0))
            self.assertEqual((frame.colorspace,frame.color_primaries,frame.color_trc,frame.color_range),(1,1,1,1))
            yy,cb,cr=[np.frombuffer(p,np.uint8).reshape(p.height,p.line_size).astype(float) for p in frame.planes]
            luma=(yy[y,x]-16)/219
            b,r=(cb[y//2,x//2]-128)/224,(cr[y//2,x//2]-128)/224
            red,blue=luma+1.5748*r,luma+1.8556*b
            return np.array([red,(luma-.2126*red-.0722*blue)/.7152,blue])*255
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            raw,master,pair=[root/n for n in ("a.rgb","a.mp4","pair.mp4")]
            raw.write_bytes(rgb.tobytes()*2)
            m=dict(count=2,start=0,pts=["0","1/24"],duration="1/12",size=size,rotation=0,
                   video_origin="0",cuts=[],cut_source="manual",sha256="")
            reel_export.encode(m,raw,master)
            m["sha256"]=reel.digest(master)
            reel_export.encode(m,raw,pair,pair=master)
            for k,c in enumerate(patches):
                self.assertLess(np.abs(decoded(master,320*k+160,360)-c).max(),4,c)
                for x in (0,544):  # слева референс (второе сжатие), справа рендер
                    self.assertLess(np.abs(decoded(pair,x+135*k+68,200)-c).max(),7,(c,x))

    def test_trim_and_edge_padding(self):
        with tempfile.TemporaryDirectory() as temp:
            src, dest = [Path(temp)/p for p in ["pcm.mov","mix.wav"]]
            with av.open(str(src),"w") as mux:
                a=mux.add_stream("pcm_s16le", rate=48000)
                a.codec_context.layout="stereo"
                data=np.arange(12800*2,dtype=np.int16).reshape(1,-1)
                pcm=av.AudioFrame.from_ndarray(data,format="s16",layout="stereo")
                pcm.pts,pcm.sample_rate,pcm.time_base=0,48000,F(1,48000)
                mux.mux(a.encode(pcm))
                mux.mux(a.encode())
            # Дорожка кончается на 10 мс раньше: меньше двух кадров, тишина дописана и записана в отчёт.
            m=dict(meta(),sha256=reel.digest(src),video_origin="1/100")
            report=reel_export.sound(m,src,dest,False)
            self.assertEqual((report["tail"],report["tail_frames"],report["silence"]),(480,.225,"tolerance"))
            dest.unlink()
            # Средний кадр 2/45 с, допуск 4266 сэмплов. На сэмпл больше уже отказ.
            for edge,fits in ((4266,True),(4267,False)):
                for sign in (1,-1):
                    late=dict(m,video_origin=str(F(sign*edge,48000)))
                    with self.subTest(edge=edge,sign=sign):
                        if fits:
                            report=reel_export.sound(late,src,dest,False)
                            self.assertEqual(report["tail" if sign>0 else "lead"],edge)
                            dest.unlink()
                        else:
                            with self.assertRaisesRegex(ValueError,"Uncovered"):
                                reel_export.sound(late,src,dest,False)
                            self.assertEqual(reel_export.sound(late,src,dest,True)["silence"],"pad")
                            dest.unlink()
            exact=dict(m,video_origin="0")
            self.assertEqual(reel_export.sound(exact,src,dest,False)["silence"],"none")
            dest.unlink()
            nested=dest.parent/"новая"/"mix.wav"
            reel_export.sound(exact,src,nested,False)
            self.assertTrue(nested.is_file())
            # Занятое имя называем до разбора звука.
            with patch("reel_export.aligned",side_effect=AssertionError), self.assertRaisesRegex(ValueError,"свободный"):
                reel_export.sound(exact,src,nested,False)
            self.assertEqual(reel_export.sound(m,src,dest,True)["tail"],480)
            with wave.open(str(dest),"rb") as track:
                self.assertEqual(track.readframes(12800),data[:,960:].tobytes()+bytes(480*4))
            with self.assertRaisesRegex(ValueError,"свободный"):
                reel_export.sound(m,src,dest,True)
