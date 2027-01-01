"""Actor identity, irregular shot clocks, audio transfer and decoded facial review."""
from fractions import Fraction
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import av
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import expression as ex
import expression_audio as sound
import expression_review as review
from timeline import frame_count


def dump(path,obj):
    path.write_text(json.dumps(obj), encoding="utf8")


class Reactions(unittest.TestCase):
    def test_lead_hold_and_reset_at_cut(self):
        times=[0,.02,.04,.12,.18,.20,.21,.24]
        cue=dict(beats=[dict(frame=0,pose="warm",gaze=[.65,.05],ms=200)],blinks=[5])
        rows=ex.bake(cue,times,[0,6,8])
        self.assertGreater(rows[2][0], .4)
        self.assertEqual(rows[2][8],0.)
        self.assertEqual(rows[5][-2:],[1.,1.])
        self.assertEqual(rows[6],rows[7])
        self.assertEqual(rows[6][0],0.)
        self.assertEqual(rows[6][-2:],[0.,0.])
        self.assertEqual(rows,ex.bake(cue,times,[0,6,8]))

    def test_exact_override_interruption_and_left_side(self):
        t=[0,.01,.07,.17,.33,.36,.41,.50]
        first=dict(frame=0,pose="notice",gaze=[.6,0],ms=330)
        paused=ex.bake(dict(beats=[first]),t,[0,8])
        cue=dict(beats=[first,dict(frame=3,pose="doubt",ms=160,set={"press":.09})],side=-1)
        rows=ex.bake(cue,t,[0,8])
        self.assertEqual(rows[3][0],paused[3][0])
        self.assertAlmostEqual(rows[4][9],.09)
        self.assertLess(rows[4][4],0.)
        self.assertEqual(rows[5:], [rows[4]]*3)

    def test_acting_protection_and_hidden_row(self):
        acting=(["gaze_x","blink","smile"],[[.73,.4,.29],[],[-.91,1.,.66]])
        r=ex.bake(dict(beats=[dict(frame=0,pose="doubt")]),[0,.01,.13],[0,3],acting)
        self.assertEqual((r[0][0],r[0][8],r[0][10]),(.73,.29,.4))
        self.assertEqual(r[1],[])
        self.assertEqual(r[-1][-2:],[1.,1.])
        for bad in ({"blinks":[2]}, {"beats":[dict(frame=-1,pose="warm")]},
                    {"beats":[dict(frame=0,pose="warm",gaze=[float("nan"),0])]},
                    {"beats":[dict(frame=0,pose="empty")]}, {"side":0}):
            with self.assertRaises(ValueError):
                ex.bake(bad,[0.,.1],[0,2])

    def test_layout_and_shader_compatibility(self):
        for p in ex.read(ex.ASSETS/"profiles.json").values():
            self.assertIs(ex.profile(p),p)
        with self.assertRaises(ValueError):
            ex.profile(dict(p,atlas=[10,10]))
        with self.assertRaises(ValueError):
            ex.shader("shader_type spatial;")
        generated=ex.shader((ROOT/"assets/template/skin.gdshader").read_text("utf8"))
        with self.assertRaises(ValueError):
            ex.shader(generated)

    def test_compiles_copy_without_touching_source(self):
        with TemporaryDirectory() as name:
            root=Path(name)
            project=root/"template"
            project.mkdir()
            for f in ("project.godot","skin.gdshader","film.gd"):
                (project/f).write_bytes((ROOT/"assets/template"/f).read_bytes())
            take=dict(fps=30,duration=3,actors=[dict(id="lead",cast="eva")],shots=[{"at":0},{"at":1.5}])
            dump(project/"take.json",take)
            dump(project/"cast.json",{"eva":{"ref":"native"}})
            original={f:f.read_bytes() for f in project.iterdir()}
            out=root/"new"
            score=ex.ASSETS/"score.json"
            report=ex.build(project,score,out,copy=True)
            self.assertEqual((report["frames"],report["cuts"]),(90,[45]))
            track=ex.read(out/"expression"/"performance.json")
            self.assertTrue(all(len(r)==len(track["columns"]) for r in track["roles"]["lead"]["frames"]))
            self.assertEqual({f:f.read_bytes() for f in project.iterdir()},original)
            with self.assertRaises(ValueError):
                ex.build(project,score,out,copy=True)

    def test_one_frame_count_for_player_layer_and_review(self):
        with TemporaryDirectory() as name:
            root=Path(name)
            for fps,duration,count in ((30,12.01,361),(24,1,24),(24,1.0000000001,24),(30,.1,3),(25,.12,3),(30,.01,1)):
                take=dict(fps=fps,duration=duration,shots=[dict(at=0)],actors=[])
                with self.subTest(fps=fps,duration=duration):
                    self.assertEqual(frame_count(duration,fps),count)
                    self.assertEqual(len(ex.timeline(root,take,None)[0]),count)
            with av.open(str(root/"part.mp4"),"w") as mux:
                stream=mux.add_stream("libx264",rate=25)
                stream.codec_context.width,stream.codec_context.height=64,96
                for i in range(4):
                    mux.mux(stream.encode(av.VideoFrame.from_image(Image.new("RGB",(64,96),(80,40*i,40)))))
                mux.mux(stream.encode())
            # 3,25 кадра: плеер снимает четыре, приёмка должна принять тот же ролик.
            dump(root/"take.json",dict(width=64,height=96,fps=25,duration=.13))
            dump(root/"table.json",[[0,22,60,26,30]])
            self.assertEqual(review.review(root,root/"part.mp4",root/"qa",table=root/"table.json")["frames"],4)

    def test_stale_layer_is_named(self):
        with TemporaryDirectory() as name:
            root=Path(name)
            project=root/"p"
            project.mkdir()
            for f in ("project.godot","skin.gdshader","film.gd"):
                (project/f).write_bytes((ROOT/"assets/template"/f).read_bytes())
            take=dict(fps=30,duration=3,actors=[dict(id="lead",cast="eva")],shots=[{"at":0},{"at":1.5}])
            dump(project/"take.json",take)
            dump(project/"cast.json",{"eva":{"ref":"native","sha256":"1"*64}})
            self.assertEqual(ex.stale(project),[])
            out=root/"new"
            ex.build(project,ex.ASSETS/"score.json",out,copy=True)
            self.assertEqual(ex.stale(out),[])
            def check(text,bank=None,**edit):
                dump(out/"take.json",dict(take,**edit))
                dump(out/"cast.json",bank or {"eva":{"ref":"native","sha256":"1"*64}})
                found=ex.stale(out)
                self.assertEqual(len(found),1,found)
                self.assertRegex(found[0],text)
            check("длительность",duration=3.5)
            check("границы планов",shots=[{"at":0},{"at":1.4}])
            check("модель роли lead",{"eva":{"ref":"native","sha256":"2"*64}})
            check("роль lead",actors=[])
            check("дубль правили",title="другой")
            # Слой старой сборки не помнит свой дубль: об этом тоже говорим.
            file=out/"expression/performance.json"
            track=ex.read(file)
            del track["source"]
            dump(file,track)
            check("старой версией")

    def test_vfr_ledger_rejects_unconfirmed_cuts_and_shift(self):
        with TemporaryDirectory() as name:
            root=Path(name)
            t=dict(width=12,height=24,shots=[dict(first=0),dict(first=2)],duration=.3)
            meta=dict(count=3,size=[12,24],duration="3/10",cut_source="manual",
                      pts=["0","1/20","1/5"],cuts=[2])
            dump(root/"timing.json",meta)
            self.assertEqual(ex.timeline(root,t,root),([0,.05,.2],[0,2,3]))
            dump(root/"timing.json",dict(meta,cut_source="suggested"))
            with self.assertRaises(ValueError):
                ex.timeline(root,t,root)
            dump(root/"timing.json",meta)
            dump(root/"exposure.json",dict(pts=[0,.05,.21]))
            with self.assertRaises(ValueError):
                ex.timeline(root,t,root)


PROBE = '''extends SceneTree
func _init():
    var layer = load("res://expression/driver.gd").new()
    var out = []
    for t in [1.1333333, 1.13333334, 34.0/30.0, 1.133, 1.15, 0.0, 0.9999999, 1.0, 99.0]:
        out.append(layer.frame_at(t))
    print("FRAMES ", JSON.stringify(out))
    quit()
'''


class StudioFace(unittest.TestCase):
    """Лицо героя studio.py приклеено к низу атласа, а одежда над ним у нарядов разной высоты."""
    def layout(self, spec, height, ref="native", look=None):
        with TemporaryDirectory() as d:
            project = Path(d)
            source = project/"source"/"lina"
            source.mkdir(parents=True)
            with ZipFile(source/"base.gdseed", "w") as seed, source.joinpath("a.png").open("w+b") as png:
                Image.new("RGB", (1171, height)).save(png, "PNG")
                png.seek(0)
                seed.writestr("atlas", png.read())
            dump(project/"take.json", dict(fps=10, duration=1, width=720, height=1280, shots=[dict(at=0)],
                                           actors=[dict(id="lead", cast="lina")]))
            dump(project/"cast.json", dict(lina=dict(ref=ref, sha256="0")))
            dump(source/"design.json", {"look": look} if look else {})
            score = dict(version=1, roles=dict(lead=dict(profile=spec, beats=[dict(frame=0, pose="warm")])))
            return ex.compile_score(project, score)["roles"]["lead"]["profile"]

    def test_audio_only_fields_are_not_ignored(self):
        with TemporaryDirectory() as d:
            project = Path(d)
            dump(project/"take.json", dict(fps=10, duration=1, width=720, height=1280, shots=[dict(at=0)],
                                           actors=[dict(id="lead", cast="lina")]))
            dump(project/"cast.json", dict(lina=dict(ref="pair", sha256="0")))
            for extra in (dict(at=.5), dict(protect=[[0, 3]])):
                score = dict(version=1, roles=dict(lead=dict(profile="woman", **extra)))
                with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, "curves"):
                    ex.compile_score(project, score)

    def test_eyes_follow_the_face_sheet(self):
        evening = self.layout("woman", 2227)
        self.assertEqual((evening["atlas"], evening["eyes"]), ([1171, 2227], [514, 1664, 78, 39]))
        surf = self.layout("woman", 2435)
        self.assertEqual((surf["atlas"], surf["eyes"]), ([1171, 2435], [514, 1872, 78, 39]))
        self.assertEqual(surf["shape"], evening["shape"])

    def test_eye_colour_follows_the_makeup(self):
        brown = self.layout("woman", 2227)["iris"]
        self.assertEqual(self.layout("woman", 2227, look="natural")["iris"], brown)
        red, green, blue = self.layout("woman", 2435, look="island")["iris"]
        self.assertGreater(green, .8*red)          # оливково-зелёный, а не карий
        self.assertGreater(red, blue)

    def test_other_profiles_stay_as_written(self):
        self.assertEqual(self.layout("kate", 2435)["atlas"], [1171, 1835])
        self.assertEqual(self.layout("woman", 2435, ref="pair")["atlas"], [1171, 2227])
        own = dict(atlas=[1171, 2227], eyes=[514, 1664, 78, 39], shape=[13, 4, 39, .44], iris=[.1, .04, .02])
        self.assertEqual(self.layout(own, 2435), own)


class Player(unittest.TestCase):
    @unittest.skipUnless(os.getenv("GODOT4") or os.getenv("GODOT"), "Нужен Godot")
    def test_typed_time_picks_the_marked_frame(self):
        import gd
        with TemporaryDirectory() as name:
            root=Path(name).resolve()
            (root/"expression").mkdir()
            (root/"project.godot").write_text("config_version=5\n","utf8")
            (root/"probe.gd").write_text(PROBE,"utf8")
            (root/"expression/driver.gd").write_bytes((ex.ASSETS/"driver.gd").read_bytes())
            (root/"expression/face.gdshader").write_text("shader_type spatial;","utf8")
            dump(root/"expression/performance.json",dict(pts=[i/30 for i in range(60)],cuts=[30],roles={}))
            dump(root/"take.json",{})
            def frames():
                log=gd.run([gd.find_binary(),"--headless","--path",root,"--script","res://probe.gd"],root,60,gd.profile_env(root))
                self.assertNotIn("ERROR",log)
                return json.loads(next(r for r in log.splitlines() if r.startswith("FRAMES "))[7:]),log
            # 1.133 и 1.1333333 — кадр 34 с округлением. Между кадрами держим предыдущий.
            # До склейки на кадре 30 плеер ещё показывает старый план, лицо тоже.
            self.assertEqual(frames()[0],[34,34,34,34,34,0,29,30,59])
            self.assertNotIn("устарел",frames()[1])
            book=dict(pts=[0],cuts=[],roles={},source=dict(files={"take.json":"0"*64}))
            dump(root/"expression/performance.json",book)
            self.assertIn("Слой лица устарел: take.json",frames()[1])


class ImportedPerformance(unittest.TestCase):
    def test_sparse_accents_ignore_silence_and_consonants(self):
        import numpy as np
        doc=dict(mouthCues=[dict(start=i/5,end=(i+1)/5,value=v)
                            for i,v in enumerate(("B","C","D","X","C","E"))])
        pcm=np.zeros(1200,dtype=np.int16)
        self.assertEqual(sound.find_accents(doc,pcm,1000),[])
        pcm[:]=np.repeat([16000,8000,7000,16000,0,7600],200)
        a=sound.find_accents(doc,pcm,1000)
        self.assertEqual(len(a),2)
        self.assertTrue(.2<=a[0][0]<.4 and 1<=a[1][0]<1.2)
        self.assertEqual(a,sound.find_accents(doc,pcm,1000))

    def test_accents_preserve_contact_eyes_and_authored_channels(self):
        clip=sound.convert_rhubarb(dict(mouthCues=[dict(start=0,end=.5,value="C")]))
        clip["accents"]=[[.2,.95]]
        def apply(cuts,protected):
            rows=[[0.]*12 for _ in range(5)]
            sound.overlay(clip,rows,[*ex.FIELDS,"lid_a","lid_b"],[0,.15,.2,.26,.49],
                          cuts,0,protected,{"brow"})
            return rows
        rows=apply([0,5],[])
        self.assertTrue(rows[3][6]>.07)
        self.assertTrue(all(r[2]==0 and r[10:12]==[0,0] and r[-3:]==[.45,.1,0] for r in rows))
        self.assertEqual(apply([0,2,5],[])[1][5:8],[0,0,0])
        self.assertTrue(all(r[5:8]==[0,0,0] for r in apply([0,5],[[2,3]])))

    def test_rhubarb_seal_eating_passthrough(self):
        curves=sound.convert_rhubarb(dict(mouthCues=[
            dict(start=0,end=.1,value="A"),dict(start=.1,end=.3,value="F"),
            dict(start=.3,end=.5,value="X")]))
        times=[0,.07,.12,.19,.3,.6]
        frames=[[0.]*12 for _ in times]
        self.assertEqual(sound.overlay(curves,frames,[*ex.FIELDS,"lid_a","lid_b"],times,
                                      [0,6],0,[[3,4]],set()),4)
        self.assertEqual(frames[1][-3:],[0,0,1])
        self.assertLess(frames[2][-2],0.)
        self.assertEqual(len(frames[3]),12)
        self.assertEqual(frames[4][-3:],[0,0,0])
        self.assertEqual(len(frames[5]),12)
        with self.assertRaises(ValueError):
            sound.convert_rhubarb(dict(mouthCues=[dict(start=.1,end=.2,value="A")]))

    def test_csv_arkit_transfer(self):
        with TemporaryDirectory() as tmp:
            file=Path(tmp)/"face.csv"
            file.write_text("TimeCode,JawOpen,MouthClose,EyeBlinkLeft,EyeBlinkRight,CheekSquintLeft,MouthPucker\n"
                            "0,.1,1,0,0,0,0\n.20,.9,0,.85,.09,.4,.67\n",encoding="utf8")
            clip=sound.convert_csv(file)
            first=clip["keys"][0][1]
            self.assertEqual((first["opening"],first["seal"]),(0.,1.))
            self.assertNotIn("smile",first)
            self.assertEqual(clip["keys"][1][1]["lid_b"],.85)
            self.assertEqual(clip["keys"][1][1]["shape"],-.67)
            mid=sound.at(clip["keys"],.1,0,.4,False)
            self.assertEqual((mid["seal"],mid["opening"],mid["press"]),(1.,0.,1.))
            self.assertAlmostEqual(mid["lid_b"],.425)
            rows=[[0.]*12 for _ in range(4)]
            sound.overlay(clip,rows,[*ex.FIELDS,"lid_a","lid_b"],[0,.1,.2,.3],[0,2,4],
                          0,[],{"opening","lid_b"})
            self.assertEqual([r[6] for r in rows],[0.,0.,.2,.2])
            self.assertTrue(all(len(r)==12 and r[11]==0 for r in rows))
            for text in ("TimeCode,JawOpen,MouthClose\n0,nan,1\n.2,1,0",
                         "TimeCode,JawOpen\n0,0\n0,1","TimeCode,JawOpen\n0,NaN\n.2,1",
                         "TimeCode,JawOpen\n0,50\n.2,50", "Frames,JawOpen\n0,0\n1,1"):
                file.write_text(text,encoding="utf8")
                with self.assertRaises(ValueError):
                    sound.convert_csv(file)


class DecodedFace(unittest.TestCase):
    def test_timecoded_review_skips_hidden_and_rejects_drift(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            for fps in (25,30):
                with av.open(str(root/f"{fps}.mp4"),"w") as mux:
                    stream=mux.add_stream("libx264",rate=fps)
                    stream.codec_context.width,stream.codec_context.height=64,96
                    for i in range(3):
                        frame=av.VideoFrame.from_image(Image.new("RGB",(64,96),(80,40*i,40)))
                        frame.pts,frame.time_base=i,Fraction(1,fps)
                        mux.mux(stream.encode(frame))
                    mux.mux(stream.encode())
            dump(root/"take.json",dict(width=64,height=96,fps=25,duration=.12))
            marks=root/"table.json"
            dump(marks,[[0,22,60,26,30],[1,22,61,0,0],[2,-12,60,25,25]])
            report=review.review(root,root/"25.mp4",root/"qa",table=marks,before=root/"25.mp4")
            self.assertEqual(report["shown"],[0])
            self.assertEqual(report["hidden_or_offscreen"],[1,2])
            with self.assertRaises(ValueError):
                review.review(root,root/"25.mp4",root/"wrong",table=marks,before=root/"30.mp4")


if __name__=="__main__":
    unittest.main()
