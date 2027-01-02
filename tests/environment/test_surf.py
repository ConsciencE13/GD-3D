"""Площадка серфа. Данные проверяются всегда; GD_SURF_TEST=1 и GODOT4 снимают кадры."""
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/"scripts"))
import shotmap
import take
import validate

HOME = ROOT/"assets/surf"
ENGINE = os.getenv("GD_SURF_TEST", "")
FRAMES = 75
# Вода самой волны: губа, выброс гребня, пыль. Доске не принадлежит и идёт по кадрам, как crest и curl.
WAVE = {"crest_mist", "crest_throw", "lip", "puffs_top", "puffs_lip", "throw_drops", "lip_drops"}


def keys(trace=False):
    """Общий набор или, как в surf.gd, он же поверх обводки ролика."""
    data = json.loads((HOME/"surf_keys.json").read_text("utf-8"))
    if trace:
        data.update(json.loads((HOME/"surf_trace.json").read_text("utf-8")))
    return data


def active(spec, f):
    """Не погашено ли на кадре f. Константа действует всегда."""
    rows = spec["power"]
    return not isinstance(rows[0], list) or (rows[0][0] < f or rows[0][1] > 0) and (f < rows[-1][0] or rows[-1][1] > 0)


def project(path, shift=0., trace=False, turn=0., roll=6):
    """Площадка в пустом проекте: доска едет по ключам, актёров нет."""
    shutil.copytree(ROOT/"assets/template", path, ignore=shutil.ignore_patterns(".godot", "*.uid", "*.import"))
    for f in HOME.iterdir():
        shutil.copyfile(f, path/f.name)
    (path/"cast.json").write_text("{}", "utf-8")
    if trace:
        surf(path, trace="surf_trace.json")
    ticks = [i/24 for i in range(FRAMES)]
    rows = lambda *v: [list(v) for _ in ticks]
    doc = dict(version=1, source_sha256="0"*64, pts=ticks, duration=FRAMES/24, size=[180, 320], shot=[0]*FRAMES, events=[], review=[],
               tracks={"camera.pos": rows(0, 1.3, 4.2), "camera.aim": rows(0, .717, 0), "camera.fov": rows(40),
                       "board.pos": [[.4-.8*t/3+shift, .05+.1*t, .2] for t in ticks], "board.rot": [[-4, -60+40*t+turn, roll] for t in ticks]})
    blocking = path/"blocking.json"
    shotmap.write(blocking, doc)
    take.init(path, blocking, "surf")
    stage = path/"reference/stage.json"
    data = json.loads(stage.read_text("utf-8"))
    data["props"]["board"] = {"node": "Props/Board", "parents": ["world"]}
    stage.write_text(json.dumps(data), "utf-8")
    return path


def surf(path, **own):
    """Блок surf в take.json проекта."""
    doc = json.loads((path/"take.json").read_text("utf-8"))
    doc["surf"] = own
    (path/"take.json").write_text(json.dumps(doc), "utf-8")


class Keys(unittest.TestCase):
    def test_rows(self):
        for trace in (False, True):
            self.check_set(keys(trace))

    def check_set(self, data):
        width = dict(body=4, crest=5, curl=5, froth=5, flow=2, glint=4, shore=2)
        for name, n in width.items():
            self.rows(name, data[name], n)
        for spec in data["foam"]:
            for name, n in (("a", 3), ("b", 3), ("r", 1), ("power", 1)):
                self.rows(f"{spec['id']}.{name}", spec[name], n)
        for spec in data["spray"]:
            self.assertIn(spec["kind"], ("drops", "puffs", "sheet"))
            self.assertIn(spec.get("on", "world"), ("world", "board"))
            self.assertGreater(spec["life"], 0)
            self.assertTrue(spec["kind"] == "sheet" or spec["count"] > 0)
            for name, n in (("a", 3), ("b", 3), ("va", 3), ("vb", 3), ("power", 1)):
                self.rows(f"{spec['id']}.{name}", spec[name], n)
        for spec in data["shell"]:
            self.assertIn(spec.get("on", "world"), ("world", "board"))
            for name, n in (("net", 45), ("cover", 3), ("power", 1)):
                self.rows(f"{spec['id']}.{name}", spec[name], n)
            self.assertEqual(len(spec.get("lean", [0, 0])), 2)
        names = [s["id"] for s in data["shell"]]+[s["id"] for s in data["foam"]]+[s["id"] for s in data["spray"]]
        self.assertEqual(len(names), len(set(names)))

    def rows(self, name, value, n):
        with self.subTest(name=name):
            if not isinstance(value[0], list):
                value = [[0, *value]]
            self.assertTrue(all(len(r) == n+1 for r in value), "число значений в ключе")
            frames = [r[0] for r in value]
            self.assertEqual(frames, sorted(set(frames)))

    def test_no_more_marks_than_shader_holds(self):
        limit = int(re.search(r"const MARKS := (\d+)", (HOME/"surf.gd").read_text("utf-8"))[1])
        self.assertIn(f"const int MARKS = {limit};", (HOME/"surf_water.gdshader").read_text("utf-8"))
        for f in range(FRAMES):
            live = [s["id"] for s in keys()["foam"]+keys(True)["foam"] if active(s, f)]
            self.assertLessEqual(len(live), limit, f)

    def test_water_keeps_out_of_depth(self):
        """Иначе полотна пены ныряют под волну и в них появляются дыры."""
        water = (HOME/"surf_water.gdshader").read_text("utf-8")
        self.assertIn("depth_draw_never", water)
        self.assertRegex(water, r"ALPHA\s*=\s*1")
        self.assertRegex((HOME/"surf.gd").read_text("utf-8"), r"water\.render_priority = -100")
        for trace in (False, True):
            self.assertLess(len(keys(trace)["shell"]), 40)      # у полотен порядок -40..-1

    def test_board_spray_follows_the_board(self):
        for trace in (False, True):
            held = [s for s in keys(trace)["spray"] if s.get("on") == "board" and "lean" not in s]
            for f in range(FRAMES):     # На каждом кадре у доски есть свои брызги.
                self.assertTrue(any(active(s, f) for s in held), f)

    def test_default_foam_belongs_to_the_board(self):
        """Всё, что идёт от доски, в её осях и без ключей по кадрам. В мире только вода самой волны."""
        data = keys()
        self.assertEqual(data["foam"], [])
        self.assertTrue(data["shell"])
        for spec in data["shell"]:
            self.assertEqual(spec.get("on"), "board", spec["id"])
            for name in ("net", "cover", "power"):
                self.assertFalse(isinstance(spec[name][0], list), f"{spec['id']}.{name}: ключи по кадрам")
        for spec in data["spray"]:
            if spec["id"] in WAVE:
                self.assertEqual(spec.get("on", "world"), "world", spec["id"])
            else:
                self.assertEqual((spec.get("on"), spec.get("aim")), ("board", "board"), spec["id"])
                self.assertFalse(isinstance(spec["power"][0], list), spec["id"])

    def test_trace_is_opt_in(self):
        """Полотна, обведённые под один ролик, включает только take.json."""
        self.assertIn("surf_trace.json", json.loads((HOME/"site.json").read_text("utf-8"))["files"])
        self.assertNotIn("surf", json.loads((HOME/"take.json").read_text("utf-8")))
        code = (HOME/"surf.gd").read_text("utf-8")
        self.assertEqual(code.count("surf_trace"), 0)
        self.assertIn('if own.has("trace"):', code)
        self.assertTrue(all(s.get("on", "world") == "world" for s in keys(True)["shell"]))

    def test_time_is_absolute(self):
        code = (HOME/"surf.gd").read_text("utf-8")
        self.assertNotRegex(code, r"_process|delta|GPUParticles|CPUParticles|Time\.")
        body = code[code.index("func sample("):code.index("# --- отражение")]
        self.assertNotRegex(body, r"rng|rand|\+=")
        for f in HOME.glob("*.gdshader"):
            self.assertNotRegex(re.sub(r"//.*", "", f.read_text("utf-8")), r"\bTIME\b", f.name)

    def test_project_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = project(Path(tmp).resolve()/"scene")
            self.assertEqual(validate.project_report(path)["actors"], 0)


@unittest.skipUnless(ENGINE, "GD_SURF_TEST=1 и GODOT4")
class Picture(unittest.TestCase):
    def shoot(self, path, name, frames):
        from PIL import Image
        out = path.parent/name
        take.render(path, path.parent/(name+".rgb"), [str(f) for f in frames], None, out)
        return {f: Image.open(out/f"{f:05d}.png").convert("RGB") for f in frames}

    def test_frame_depends_on_its_time_only(self):
        import numpy as np
        with tempfile.TemporaryDirectory() as tmp:
            path = project(Path(tmp).resolve()/"scene")
            report = take.check(path)
            self.assertTrue(report["ok"], report["problems"])
            self.assertEqual(report["order_drift"], 0)
            run = self.shoot(path, "run", [0, 5, 29, 30, 31, 60])
            alone = self.shoot(path, "alone", [30])
            pixels = lambda im: np.asarray(im).astype(int)
            self.assertLessEqual(abs(pixels(run[30])-pixels(alone[30])).max(), 1)
            self.assertGreater(abs(pixels(run[30])-pixels(run[31])).mean(), .5)
            # Вода бирюзовая, небо тёплое.
            r, g, b = pixels(run[0])[250:310, 5:60].mean((0, 1))
            self.assertTrue(g > r+25 and b > r+25, (r, g, b))
            r, g, b = pixels(run[0])[2:14, 100:170].mean((0, 1))
            self.assertTrue(r > b+30, (r, g, b))

    def test_shells_lie_over_the_water(self):
        import numpy as np
        with tempfile.TemporaryDirectory() as tmp:
            path = project(Path(tmp).resolve()/"scene", trace=True)
            full = self.shoot(path, "full", [30, 44])
            surf(path, trace="surf_trace.json", shell=[])
            bare = self.shoot(path, "bare", [30, 44])
            for f in full:
                gap = np.asarray(full[f]).astype(int)-np.asarray(bare[f]).astype(int)
                self.assertGreater((gap.max(2) > 25).mean(), .08, f)

    def foam(self, path, frame):
        """Где общие полотна меняют картинку: (x, y) центра и доля точек."""
        import numpy as np
        full = np.asarray(self.shoot(path, path.name+"_full", [frame])[frame]).astype(int)
        surf(path, shell=[])
        bare = np.asarray(self.shoot(path, path.name+"_bare", [frame])[frame]).astype(int)
        y, x = np.nonzero(abs(full-bare).max(2) > 25)
        return (x.mean(), y.mean()) if len(x) else (0, 0), len(x)/full[..., 0].size

    def test_foam_rides_the_board(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp).resolve()
            here, area = self.foam(project(tmp/"a"), 20)
            there, moved = self.foam(project(tmp/"b", .35), 20)
            turned = self.foam(project(tmp/"c", turn=100), 20)[0]
            self.assertGreater(min(area, moved), .02)
            self.assertGreater(there[0]-here[0], 12)      # доска сдвинута на 0.35 м вправо
            self.assertGreater(abs(turned[0]-here[0]), 12)  # курс повёрнут, след ушёл в другую сторону

    def test_spray_moves_with_the_board(self):
        import numpy as np
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp).resolve()
            a = self.shoot(project(tmp/"a"), "pa", [20])[20]
            b = self.shoot(project(tmp/"b", .35), "pb", [20])[20]
            # Передний план без доски: там меняются только след, тень и брызги.
            moved = abs(np.asarray(a).astype(int)-np.asarray(b).astype(int))[240:]
            self.assertGreater((moved.max(2) > 12).mean(), .01)


if __name__ == "__main__":
    unittest.main()
