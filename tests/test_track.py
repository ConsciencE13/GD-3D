import argparse
import contextlib
from fractions import Fraction as F
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1]/"scripts")]
import shotmap
import track
from track_scene import compose, motion, movie, put, texture, vfr

try:
    import cv2
except ImportError:
    cv2 = None

SIZE = (240, 320)


def quiet(function, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return function(*args, **kwargs)


def read(path):
    return json.loads(path.read_text("utf8"))


class Thin(unittest.TestCase):
    def test_tolerance_on_real_pts(self):
        pts = [float(t) for t in vfr(40)[0]]
        rows = {i: [.2+.1*t, .5+.05*np.sin(4*t)] for i, t in enumerate(pts)}
        keys = track.thin(pts, rows, 1, track.pixels(np.array([720, 1280])))
        self.assertLess(len(keys), 20)
        for a, b in zip(keys, keys[1:]):
            for i in range(a, b):
                u = (pts[i]-pts[a])/(pts[b]-pts[a])
                line = np.array(rows[a])*(1-u)+np.array(rows[b])*u
                self.assertLessEqual(np.hypot(*((line-rows[i])*(720, 1280))), 1+1e-9)

    def test_segments_split_at_cut_and_gap(self):
        rows = {i: [.1, .1] for i in (0, 1, 2, 3, 6, 7)}
        runs = track.segments(list(range(8)), rows, [(0, 2), (2, 8)], 1, track.pixels(np.array([100, 100])))
        self.assertEqual([[k[0] for k in r["keys"]] for r in runs], [[0, 1], [2, 3], [6, 7]])

    def test_missing_opencv(self):
        with patch.dict(sys.modules, cv2=None), self.assertRaisesRegex(ValueError, "opencv"):
            track.vision()

    def test_seed_validation(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"s.json"
            for row in (["a", 0, .1, .1], ["a_xy", 9, .1, .1], ["a_xy", 0, 1.2, .1], ["a_xy", 0, .1], ["a_xy", True, .1, .1]):
                path.write_text(json.dumps(dict(version=1, seeds=[row])), "utf8")
                with self.subTest(row=row), self.assertRaises(ValueError):
                    track.read_seeds(path, dict(count=5))


@unittest.skipUnless(cv2, "Нужен OpenCV")
class Track(unittest.TestCase):
    """Один ролик VFR: карточка едет, её на шесть кадров закрывает плашка, затем склейка и наезд."""
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        rng = np.random.default_rng(5)
        wall, card, cover = (texture(rng, n, cv2) for n in (420, 160, 160))
        cls.pts, end = vfr(30)
        cls.spot = np.array([80., 80.])
        cls.first = staticmethod(lambda t: motion(80+30*t, 130+12*t, 1+.1*t, 8*t, (80, 80)))
        cls.second = staticmethod(lambda t: motion(120, 160, 1+.25*(t-float(cls.pts[20])), 0, (210, 210)))
        frames = []
        for i, t in enumerate(map(float, cls.pts)):
            if i >= 20:
                frames.append(compose(cv2, SIZE, [(wall[:, ::-1].copy(), cls.second(t), None)]))
                continue
            layers = [(wall, motion(120, 160, 1, 0, (210, 210)), None), (card, cls.first(t), (20, 20, 140, 140))]
            if 8 <= i < 14:
                layers.append((cover, motion(90, 135, 1, 0, (80, 80)), (30, 30, 130, 130)))
            frames.append(compose(cv2, SIZE, layers))
        cls.film, cls.ledger = movie(cls.root, frames, cls.pts, end, [20])

    def points(self, name, seeds, **options):
        path = self.root/(name+".json")
        path.write_text(json.dumps(dict(version=1, seeds=seeds)), "utf8")
        args = argparse.Namespace(**dict(dict(ledger=self.ledger, source=self.film, seeds=path, out=self.root/name, px=1.,
                                              patch=21, min=.5, gap=1.5, sheets=False), **options))
        return quiet(track.points, args), args.out

    def truth(self, i):
        return put(self.first(float(self.pts[i])), self.spot)

    def test_points_occlusion_cut_and_bake(self):
        seed = ["card.mark_xy", 0, *(self.truth(0)/SIZE)]
        code, out = self.points("points", [seed], sheets=True)
        self.assertEqual(code, 2)
        meta, plan, conf = read(self.ledger/"timing.json"), read(out/"plan.json"), read(out/"confidence.json")
        line = shotmap.bake(meta, plan)["tracks"]["card.mark_xy"]
        self.assertEqual(line[8:14], [None]*6)
        self.assertEqual(line[20:], [None]*10)
        seen = [i for i in range(20) if line[i]]
        self.assertGreaterEqual(len(seen), 12)
        self.assertIn(17, seen)
        for i in seen:
            self.assertLess(np.hypot(*(np.array(conf["rows"]["card.mark_xy"][i][:2])*SIZE-self.truth(i))), .5)
            self.assertLess(np.hypot(*(np.array(line[i])*SIZE-self.truth(i))), 1.5)
        self.assertEqual(conf["rows"]["card.mark_xy"][17][5], "после возврата")
        self.assertTrue(list((out/"sheets").glob("*.jpg")))

    def test_two_seeds_backward_and_disagreement(self):
        a, b = self.truth(2), self.truth(18)
        code, out = self.points("pair", [["m_xy", 2, *(a/SIZE)], ["m_xy", 18, *(b/SIZE)], ["bad_xy", 15, *(self.truth(15)/SIZE)],
                                         ["bad_xy", 19, *((self.truth(19)+[14, 0])/SIZE)]])
        conf = read(out/"confidence.json")
        good = conf["summary"]["m_xy"][0]
        self.assertEqual((good["first"], good["last"]), (0, 19))
        self.assertLess(good["closure_px"], 1)
        self.assertEqual(conf["rows"]["bad_xy"][17][2], 0)
        self.assertEqual(conf["rows"]["bad_xy"][17][5], "затравки расходятся")

    def test_flat_or_border_seed_is_not_measured(self):
        rows = np.full((6, 200, 200), 90, np.uint8)
        got = track.follow(cv2, rows, [i/24 for i in range(6)], 0, 0, np.array([100., 100.]), 1, 21, 1)
        self.assertTrue(all(r[2] < .5 for r in got.values()))
        with self.assertRaisesRegex(ValueError, "к краю"):
            track.Anchor(cv2, rows[0], np.array([3., 100.]), 21)

    def test_wrong_source_and_existing_out(self):
        copy = self.root/"other.mp4"
        copy.write_bytes(self.film.read_bytes()+b"0")
        with self.assertRaisesRegex(ValueError, "не соответствует"):
            self.points("wrong", [["a_xy", 0, .3, .3]], source=copy)
        self.assertFalse((self.root/"wrong").exists())

    def test_camera(self):
        out = self.root/"camera"
        code = quiet(track.camera, argparse.Namespace(ledger=self.ledger, source=self.film, out=out, px=1., gap=.5, ignore=[]))
        conf = read(out/"confidence.json")
        self.assertEqual([s["kind"] for s in conf["shots"]], ["статичный", "наезд"])
        self.assertIn(code, (0, 2))
        got = conf["rows"][29]
        want = 1+.25*float(self.pts[29]-self.pts[20])
        self.assertAlmostEqual(got[2], want, delta=.003)
        meta = read(self.ledger/"timing.json")
        baked = shotmap.bake(meta, read(out/"plan.json"))["tracks"]["camera.screen"]
        self.assertEqual(baked[20], [0, 0, 1, 0])
        # Точки фона сразу годятся как затравки.
        self.assertTrue(track.read_seeds(out/"seeds.json", meta))

    def test_classify(self):
        times = [i/24 for i in range(48)]
        size = np.array([720, 1280])
        path = dict(статичный=lambda t: [0, 0, 1, 0], панорама=lambda t: [-.1*t, 0, 1, 0], наезд=lambda t: [0, 0, 1+.05*t, 0],
                    отъезд=lambda t: [0, 0, 1-.05*t, 0],
                    **{"ручная камера": lambda t: [.01*np.sin(9*t), .006*np.sin(13*t), 1, .2*np.sin(7*t)]})
        for kind, f in path.items():
            rows = {i: [*map(float, f(t)), 1., 0., 0.] for i, t in enumerate(times)}
            self.assertEqual(track.classify(times, rows, size)["kind"], kind)
        self.assertEqual(track.classify(times, {0: [0, 0, 1, 0, 1, 0, 0]}, size)["kind"], "неопределённый")


class People(unittest.TestCase):
    def test_models_are_explicit(self):
        with tempfile.TemporaryDirectory() as d:
            for folder in (None, Path(d)/"none", Path(d)):
                with self.subTest(folder=folder), self.assertRaisesRegex(ValueError, "модел|--models"):
                    track.detector(folder, 1, .5)

    def test_plan_from_detector(self):
        """Подставной детектор проверяет слоты, сторону кисти, склейку и формат. Модели здесь не участвуют."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            frames = [np.full((96, 64, 3), 40+i, np.uint8) for i in range(8)]
            film, ledger = movie(root, frames, [F(i, 24) for i in range(8)], F(8, 24), [4])
            step = iter(range(8))

            def detect(frame):
                i = next(step)
                left = ("hand", {"wrist": (.3+.01*i, .5, .9), "index_tip": (.35, .6, .9)}, {}, None)
                right = ("hand", {"wrist": (.7, .5, .9), "index_tip": (.75, .6, .9)}, {}, None)
                pose = ("pose", {"wrist_l": (.7, .51, .9), "wrist_r": (.3+.01*i, .51, .9), "knee_l": (.5, .9, .1)}, {}, None)
                face = ("face", {"nose": (.5, .2, 1.)}, {"jaw": [i/10]}, None)
                # Порядок рук меняется: слот обязан держаться на месте.
                return [*([left, right] if i % 2 else [right, left]), pose, face]
            args = argparse.Namespace(ledger=ledger, source=film, out=root/"out", px=1., min=.5, people=1, models=None)
            self.assertEqual(quiet(track.people, args, lambda *_: (detect, lambda: None, {})), 0)
            conf = read(root/"out/confidence.json")
            plan = shotmap.bake(read(ledger/"timing.json"), read(root/"out/plan.json"))
            self.assertEqual(conf["basis"], "model")
            self.assertNotIn("s001.pose0.knee_l_xy", plan["tracks"])
            side = conf["hand_side"]
            self.assertEqual(side["s001.hand0"], "l")
            self.assertEqual(side["s001.hand1"], "r")
            self.assertEqual({round(r[0], 2) for r in plan["tracks"]["s001.hand0.wrist_xy"][:4]}, {.7})
            self.assertIsNone(plan["tracks"]["s001.hand0.wrist_xy"][4])
            self.assertAlmostEqual(plan["tracks"]["s002.face0.jaw"][7][0], .7)


if __name__ == "__main__":
    unittest.main()
