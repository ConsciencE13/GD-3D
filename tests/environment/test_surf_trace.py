"""Обводка пены в пикселях переводится в метры теми же камерой и водой, что у площадки. Без движка."""
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/"assets/surf"))
sys.dont_write_bytecode = True
import surf_trace

KEYS = json.loads((ROOT/"assets/surf/surf_keys.json").read_text("utf-8"))
SIZE = [720, 1280]


def blocking(frames=12, fps=30):
    rows = lambda *v: [list(v) for _ in range(frames)]
    return dict(pts=[i/fps for i in range(frames)],
                tracks={"camera.pos": rows(0, 1.3, 4.2), "camera.aim": rows(0, .717, 0), "camera.fov": rows(40),
                        "board.pos": rows(.1, .1, .2)})


def pixel(p):
    """Своя проекция той же камеры: независимая от проверяемого кода."""
    tilt = math.atan2(1.3-.717, 4.2)
    x, y, z = p[0], p[1]-1.3, p[2]-4.2
    ahead = z*-math.cos(tilt)+y*-math.sin(tilt)
    up = y*math.cos(tilt)+z*-math.sin(tilt)
    focal = 640/math.tan(math.radians(20))
    return [360+x/ahead*focal, 640-up/ahead*focal]


def on_water(x, z, f=0):
    high, _ = surf_trace.water(KEYS, f, (.1, .1, .2))
    return [x, high(x, z), z]


def spec(**over):
    crest = [on_water(x, -.4) for x in (-.8, -.4, 0, .4, .8)]
    edge = [on_water(x, .9) for x in (-.8, -.4, 0, .4, .8)]
    row = [0, [pixel(p) for p in crest], [pixel(p) for p in edge]]
    return dict(size=SIZE, shell=[dict(id="a", keys=[row], cover=[1, 1, 1], power=[1], **over)]), crest, edge


class Trace(unittest.TestCase):
    def test_pixels_come_back_to_the_water(self):
        doc, crest, edge = spec()
        net = surf_trace.trace(doc, blocking(), KEYS)["shell"][0]["net"][0]
        self.assertEqual(len(net), 46)
        for row, want in ((0, crest), (2, edge)):
            for i, p in enumerate(want):
                got = net[1+(row*5+i)*3:4+(row*5+i)*3]
                self.assertLess(math.dist(got, p), .05, (row, i, got, p))

    def test_frames_of_the_source_become_key_frames(self):
        doc, _, _ = spec(along=True)
        shell = doc["shell"][0]
        shell["keys"].append([10, *shell["keys"][0][1:]])
        shell["power"] = [[0, 1], [10, 0]]
        out = surf_trace.trace(doc, blocking(fps=30), KEYS)["shell"][0]
        self.assertEqual([r[0] for r in out["net"]], [0, 8])       # кадр 10 при 30 fps это кадр 8 при 24
        self.assertEqual(out["power"], [[0, 1], [8, 0]])
        self.assertTrue(out["along"])
        self.assertNotIn("keys", out)

    def test_above_the_crest_stays_behind_it(self):
        doc, _, _ = spec()
        doc["shell"][0]["keys"][0][1] = [[x, 60] for x in (100, 200, 300, 400, 500)]
        net = surf_trace.trace(doc, blocking(), KEYS)["shell"][0]["net"][0]
        _, zc = surf_trace.water(KEYS, 0, None)
        for i in range(5):
            self.assertAlmostEqual(net[1+i*3+2], zc, delta=.05)
            self.assertGreater(net[1+i*3+1], 1.6)

    def test_mistakes_are_named(self):
        for change, word in (({"cover": None}, "cover"), ({"keys": []}, "нет ключей"), ({"keys": [[99, [], []]]}, "кадры"),
                             ({"keys": [[0, [[1, 2]], [[1, 2]]]]}, "пять точек")):
            doc, _, _ = spec()
            if change.get("cover", 0) is None:
                del doc["shell"][0]["cover"]
            else:
                doc["shell"][0].update(change)
            with self.assertRaisesRegex(ValueError, word):
                surf_trace.trace(doc, blocking(), KEYS)

    def test_command_writes_a_file_for_take_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            doc, _, _ = spec()
            (tmp/"pixels.json").write_text(json.dumps(doc), "utf-8")
            (tmp/"blocking.json").write_text(json.dumps(blocking()), "utf-8")
            report = surf_trace.main([str(tmp/"pixels.json"), str(tmp/"surf_trace.json"), "--blocking", str(tmp/"blocking.json")])
            self.assertEqual(report["take"], {"surf": {"trace": "surf_trace.json"}})
            self.assertEqual(list(json.loads((tmp/"surf_trace.json").read_text("utf-8"))), ["shell"])


if __name__ == "__main__":
    unittest.main()
