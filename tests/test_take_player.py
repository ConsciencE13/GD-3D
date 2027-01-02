"""Reference take player. Data rules run everywhere, GD_TAKE_TEST=1 adds the engine, GD_TAKE_TEST=draw the frames."""
from fractions import Fraction as F
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import looks
import shotmap
import take

ENGINE = os.getenv("GD_TAKE_TEST", "")
SIZE = [360, 640]
CUT = 60
TOP = .96                       # Table surface.
START, END = [.24, TOP+.05, .33], [.07, TOP+.05, .32]     # Cup centre before and after.
PALM = [-.5, -.5, -.5, .5]      # Fingers forward, palm inward, thumb up (left hand).

ROOM = """[gd_scene load_steps=14 format=3]

[sub_resource type="StandardMaterial3D" id="wall"]
albedo_color = Color(0.6, 0.5, 0.4, 1)
[sub_resource type="StandardMaterial3D" id="floor"]
albedo_color = Color(0.45, 0.3, 0.2, 1)
[sub_resource type="StandardMaterial3D" id="wood"]
albedo_color = Color(0.4, 0.27, 0.17, 1)
[sub_resource type="StandardMaterial3D" id="pink"]
albedo_color = Color(0.95, 0.35, 0.55, 1)
[sub_resource type="StandardMaterial3D" id="blue"]
albedo_color = Color(0.2, 0.45, 0.7, 1)
[sub_resource type="BoxMesh" id="wall_mesh"]
size = Vector3(4, 3, 0.1)
material = SubResource("wall")
[sub_resource type="BoxMesh" id="floor_mesh"]
size = Vector3(4, 0.1, 4)
material = SubResource("floor")
[sub_resource type="BoxMesh" id="top_mesh"]
size = Vector3(1.1, 0.04, 0.42)
material = SubResource("wood")
[sub_resource type="CylinderMesh" id="cup_mesh"]
top_radius = 0.034
bottom_radius = 0.028
height = 0.1
material = SubResource("pink")
[sub_resource type="BoxMesh" id="mark_mesh"]
size = Vector3(0.012, 0.012, 0.03)
material = SubResource("blue")
[sub_resource type="BoxMesh" id="poster_mesh"]
size = Vector3(0.5, 0.7, 0.02)
material = SubResource("blue")
[sub_resource type="Environment" id="air"]
background_mode = 1
background_color = Color(0.5, 0.65, 0.8, 1)
ambient_light_source = 2
ambient_light_color = Color(1, 0.9, 0.8, 1)
ambient_light_energy = 0.4

[node name="Room" type="Node3D"]
[node name="Air" type="WorldEnvironment" parent="."]
environment = SubResource("air")
[node name="Sun" type="DirectionalLight3D" parent="."]
transform = Transform3D(0.8, -0.35, 0.49, 0, 0.81, 0.58, -0.6, -0.47, 0.65, 0, 3, 2)
light_color = Color(1, 0.9, 0.75, 1)
light_energy = 0.9
shadow_enabled = true
[node name="Wall" type="MeshInstance3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 1.5, -1)
mesh = SubResource("wall_mesh")
[node name="Poster" type="MeshInstance3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0.6, 1.6, -0.94)
mesh = SubResource("poster_mesh")
[node name="Floor" type="MeshInstance3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, -0.05, 0)
mesh = SubResource("floor_mesh")
[node name="Top" type="MeshInstance3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0.94, 0.45)
mesh = SubResource("top_mesh")
[node name="Props" type="Node3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0.1, 0.2, 0)
[node name="Cup" type="MeshInstance3D" parent="Props"]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0.1, 0.81, 0.36)
mesh = SubResource("cup_mesh")
[node name="Mark" type="MeshInstance3D" parent="Props/Cup"]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0.02, 0.035)
mesh = SubResource("mark_mesh")
"""


def meta():
    """Uneven exposures: 24 fps, then 30000/1001, then two long holds."""
    steps = [F(1, 24)]*30 + [F(1001, 30000)]*26 + [F(1, 10)]*2 + [F(1, 24)]*8
    pts = [sum(steps[:i], F(0)) for i in range(len(steps))]
    return dict(count=len(pts), start=0, pts=list(map(str, pts)), duration=str(sum(steps)), size=SIZE,
                rotation=0, video_origin="0", cuts=[CUT], cut_source="manual", sha256="fixture")


def project_point(point, eye, aim, fov):
    """Independent pinhole projection for a camera without roll."""
    eye, aim, point = map(np.asarray, (eye, aim, point))
    f = (aim-eye)/np.linalg.norm(aim-eye)
    r = np.cross(f, [0, 1, 0])
    r = r/np.linalg.norm(r)
    u = np.cross(r, f)
    d = point-eye
    z = d@f
    scale = 1/(2*math.tan(math.radians(fov)/2))
    return [.5+(d@r)/z*scale*SIZE[1]/SIZE[0], .5-(d@u)/z*scale]


def staging():
    eye, aim = [.55, 1.5, 1.9], [0, 1.18, .2]
    close, look = [-.35, 1.25, 1.1], END
    hold = lambda *rows: dict(mode="hold", keys=[list(r) for r in rows])
    spline = lambda *rows: dict(mode="spline", keys=[list(r) for r in rows])
    lift = [(START[k]+END[k])/2 + (.12 if k == 1 else 0) for k in range(3)]
    away = [.30, 1.10, .24]
    still = project_point(START, eye, aim, 42)
    # The same orientation as camera.aim in the second shot, written as a quaternion.
    f = np.subtract(look, close)/np.linalg.norm(np.subtract(look, close))
    r = np.cross(f, [0, 1, 0])
    r /= np.linalg.norm(r)
    m = np.column_stack([r, np.cross(r, f), -f])
    w = math.sqrt(1+np.trace(m))/2
    quat = [(m[2, 1]-m[1, 2])/4/w, (m[0, 2]-m[2, 0])/4/w, (m[1, 0]-m[0, 1])/4/w, w]
    n = meta()["count"]-1
    curl = lambda angle: [spline([0, 0, 0, -12], [10, 0, 0, -12], [16, 0, 0, angle], [44, 0, 0, angle], [50, 0, 0, -8], [CUT-1, 0, 0, -12])]
    tracks = {
        "camera.pos": [spline([0, *eye], [20, *eye], [40, .45, 1.45, 1.7], [CUT-1, .35, 1.42, 1.6]), hold([CUT, *close], [n, *close])],
        "camera.aim": [hold([0, *aim], [CUT-1, *aim])],
        "camera.quat": [hold([CUT, *quat], [n, *quat])],
        "camera.roll": [spline([20, 0], [40, 3], [CUT-1, 3])],
        "camera.fov": [hold([0, 42], [CUT-1, 42]), hold([CUT, 30], [n, 30])],
        "lead.root": [hold([0, 0, 0, 0, 0], [CUT-1, 0, 0, 0, 0]), hold([CUT, 0, 0, 0, 0], [n, 0, 0, 0, 0])],
        "lead.bone.Head": [spline([0, 0, 0, 0], [12, 22, 12, 0], [44, 24, -2, 0], [CUT-1, 0, 8, 0])],
        "lead.bone.Chest": [hold([0, 6, 0, 0], [CUT-1, 6, 0, 0])],
        "lead.reach.L": [spline([0, *away], [16, *START], [30, *lift], [44, *END], [46, *END], [CUT-1, *away])],
        "lead.reach.L_rot": [hold([0, *PALM], [CUT-1, *PALM])],
        "lead.reach.R_xy": [spline([0, .24, .66, 1.75], [30, .28, .52, 1.6], [CUT-1, .24, .5, 1.45])],
        "cup.pos": [hold([0, *START], [16, *START]), hold([46, *END], [CUT-1, *END]), hold([CUT, *END], [n, *END])],
        "cup.parent": [hold([0, 0], [16, 1], [46, 0], [CUT-1, 0])],
        "cup.center_xy": [hold([0, *still], [15, *still]), hold([CUT, .5, .5], [n, .5, .5])],
        "text.title": [hold([0, 1], [CUT-1, 1])],
        "focus.depth": [hold([CUT, math.dist(close, END)], [n, math.dist(close, END)])],
        "lead.gaze": [hold([0, 0, 0])],
    }
    tracks |= {f"lead.bone.{k}.L": curl(-52) for k in ("Index", "Middle", "Ring", "Little")}
    tracks["lead.bone.Thumb.L"] = [hold([0, 0, 0, -18], [CUT-1, 0, 0, -18])]
    return dict(version=1, tracks=tracks, events=[[16, "grab"], [46, "release"]])


def build(project):
    """A native actor in a plain room, with the staged take installed."""
    subprocess.run([sys.executable, "-B", str(ROOT/"scripts/studio.py"), str(project), "--figure", "woman", "--id", "lead"],
                   check=True, capture_output=True)
    install(project)


SPY = """extends RefCounted
func sample(player: Node, i: int) -> void:
	if i != 25:
		return
	var rig: Skeleton3D = player.actors["lead"].rig
	var out := {}
	for bone in rig.get_bone_count():
		var q := rig.get_bone_pose_rotation(bone)
		out[rig.get_bone_name(bone)] = [q.x, q.y, q.z, q.w]
	var file := FileAccess.open("%s", FileAccess.WRITE)
	file.store_string(JSON.stringify(out, "", false, true))
"""


def install(project, plan=None):
    (project/"environment.gd").write_bytes((ROOT/"assets/empty/environment.gd").read_bytes())
    (project/"environment.tscn").write_text(ROOM, "utf-8")
    blocking = project/"blocking.json"
    shotmap.write(blocking, shotmap.bake(meta(), plan or staging()))
    report = take.init(project, blocking, "environment")
    path = project/"reference/stage.json"
    stage = json.loads(path.read_text("utf-8"))
    stage["actors"]["lead"]["reach"] = {"L": {"tip": [.085, -.045, .012]}, "R": {"tip": [-.085, -.02, 0]}}
    stage["points"] = {"cup.center_xy": {"on": "cup", "at": [0, 0, 0]}}
    stage["text"]["title"].update(text="how island life feels", size=.034, at=[.5, .2])
    path.write_text(json.dumps(stage), "utf-8")
    return report


class Spline(unittest.TestCase):
    def bake(self, name, keys, mode="spline"):
        return shotmap.bake(meta(), dict(version=1, tracks={name: [dict(mode=mode, keys=keys)]}))

    def test_even_motion_keeps_its_speed(self):
        pts = [float(F(t)) for t in meta()["pts"]]
        keys = [[i, 2*pts[i]] for i in (0, 7, 11, 30, 41, 58)]
        for i, row in enumerate(self.bake("a", keys)["tracks"]["a"][:59]):
            self.assertAlmostEqual(row[0], 2*pts[i], 12)
        slow = self.bake("a", keys, "smooth")["tracks"]["a"]
        self.assertGreater(abs(slow[9][0]-2*pts[9]-slow[8][0]+2*pts[8]), 1e-4)

    def test_no_overshoot_and_continuous_speed(self):
        keys = [[0, 0], [6, 1], [9, 1], [20, 1.1], [31, 4], [37, -2], [50, -2.01]]
        rows = [r[0] for r in self.bake("a", keys)["tracks"]["a"][:51]]
        for (a, x), (b, y) in zip(keys, keys[1:]):
            part = rows[a:b+1]
            self.assertTrue(min(x, y) <= min(part) and max(part) <= max(x, y))
            self.assertEqual(part, sorted(part, reverse=y < x))
        # One-sided derivatives of the same curve agree at every inner key.
        ts = [float(F(meta()["pts"][k[0]])) for k in keys]
        ys = [k[1] for k in keys]
        m, e = shotmap.slopes(ts, ys), 1e-6
        for k in range(1, len(keys)-1):
            left = shotmap.hermite(1-e, ts[k]-ts[k-1], ys[k-1], ys[k], m[k-1], m[k])
            right = shotmap.hermite(e, ts[k+1]-ts[k], ys[k], ys[k+1], m[k], m[k+1])
            self.assertAlmostEqual((ys[k]-left)/e/(ts[k]-ts[k-1]), m[k], 3)
            self.assertAlmostEqual((right-ys[k])/e/(ts[k+1]-ts[k]), m[k], 3)

    def test_two_keys_and_quaternions(self):
        self.assertEqual(self.bake("a", [[0, 1], [4, 3]])["tracks"]["a"][2], [2.])
        half = math.sqrt(.5)
        for mode in ("linear", "spline"):
            # The second key has the opposite sign: the turn must still take the short way.
            rows = self.bake("lead.bone.Head", [[0, 0, 0, 0, 1], [10, 0, -half, 0, -half]], mode)["tracks"]["lead.bone.Head"]
            self.assertAlmostEqual(rows[5][1], math.sin(math.pi/8), 2)
            self.assertTrue(all(abs(math.hypot(*q)-1) < 1e-12 for q in rows[:11]))
        with self.assertRaisesRegex(ValueError, "Zero quaternion"):
            self.bake("camera.quat", [[0, 0, 0, 0, 0]])

    def test_depth_after_xy(self):
        doc = self.bake("lead.reach.L_xy", [[0, .5, .5, 2], [4, .6, .5, 1]])
        seen = {k: [v and v[:2] for v in rows] for k, rows in doc["tracks"].items()}
        self.assertEqual(shotmap.compare(doc, dict(doc, tracks=seen), 0)["checked"], 5)
        with self.assertRaises(ValueError):
            self.bake("lead.reach.L_xy", [[0, .5, .5, 2, 1]])


class Contract(unittest.TestCase):
    def setUp(self):
        self.doc = shotmap.bake(meta(), staging())
        self.stage = dict(version=1, set="environment", actors={"lead": dict(cast="lead")},
                          props={"cup": dict(parents=["world", "lead.Hand.L"])}, text={"title": {}}, points={})

    def test_names_and_notes(self):
        found = take.inspect(self.doc, self.stage)
        self.assertEqual([found[k] for k in ("actor", "prop", "text", "unused")], [["lead"], ["cup"], ["title"], ["lead.gaze"]])
        self.assertEqual(take.point_names(self.doc, self.stage), ["cup.center_xy"])
        self.assertEqual(take.resets(self.doc, self.stage), [])
        self.doc["tracks"]["cup.pos"][CUT:] = [None]*(len(self.doc["pts"])-CUT)
        self.assertEqual(len(take.resets(self.doc, self.stage)), 1)

    def test_refusals(self):
        n = len(self.doc["pts"])
        for name, row, text in (
                ("camera.fov", None, "camera.fov"), ("camera.quat", [0, 0, 0, 1], "сразу"),
                ("lead.bone.Index2.L", [0, 0, 0], "нет кости"), ("lead.hand.L", [1], "фаланг"),
                ("lead.reach.L", [0, 0], "чисел в ключе"), ("cup.parent", [2], "parents"),
                ("cup.parent", [.5], "parents"), ("focus.depth", [0], "больше 0"),
                ("lead.reach.R", [0, 1, 0], "сразу"), ("friend.root", [0, 0, 0], "actors.friend"),
                ("cup.root", [0, 0, 0], "Одно имя"), ("lead.step.L", [0, 0], "чисел в ключе")):
            tracks = dict(self.doc["tracks"], **{name: [row]*n})
            with self.subTest(name=name, row=row), self.assertRaisesRegex(ValueError, text):
                take.inspect(dict(self.doc, tracks=tracks), self.stage)
        self.stage["actors"]["lead"]["step"] = {"L": {"on": "cup"}}
        with self.assertRaisesRegex(ValueError, "не может лежать в руке"):
            take.inspect(self.doc, self.stage)
        self.stage["actors"]["lead"]["step"] = {"L": {"on": "board"}}
        with self.assertRaisesRegex(ValueError, "world или предмет"):
            take.inspect(self.doc, self.stage)
        del self.stage["actors"]["lead"]["step"]
        self.stage["props"]["cup"]["parents"] = ["world", "lead.Palm.L"]
        with self.assertRaisesRegex(ValueError, "АКТЁР.КОСТЬ"):
            take.inspect(self.doc, self.stage)

    @unittest.skipUnless(take.rig_levels, "Нет scripts/rig_levels.py")
    def test_extended_rig(self):
        bank = {"lead": {"rig": {"level": "hands", "groups": take.rig_levels.groups("hands", [])}}}
        n = len(self.doc["pts"])
        self.doc["tracks"] |= {"lead.bone.Index2.L": [[0, 0, -40]]*n, "lead.hand.R": [[1.5]]*n}
        self.stage["actors"]["lead"]["hands"] = ["clip", "relaxed", "grip"]
        take.inspect(self.doc, self.stage, bank, ["relaxed", "grip"])
        with self.assertRaisesRegex(ValueError, "нет кости"):
            take.inspect(self.doc, self.stage, {"lead": {}}, ["relaxed", "grip"])

    def test_grip_names_are_checked(self):
        self.stage["props"]["cup"]["parents"] = ["world", "lead.Hand.L"]
        good = dict(self.stage, props=dict(cup=dict(self.stage["props"]["cup"], grip={"lead.Hand.L": "phone"})))
        take.inspect(self.doc, good, seats=["phone"])
        for grip, word in (({"lead.Hand.L": "phnoe"}, "phnoe"), ({"lead.Hand.R": "phone"}, "родителя")):
            good["props"]["cup"]["grip"] = grip
            with self.assertRaisesRegex(ValueError, word):
                take.inspect(self.doc, good, seats=["phone"])

    def test_check_does_not_pass_without_measuring(self):
        """Движок подменён: вердикт check зависит только от отчёта плеера."""
        data = dict(points=[], projected=dict(self.doc, tracks={}), misses={}, runs={}, order_drift=0, trace={})
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            found = take.names(self.doc)
            with patch.object(take, "load", return_value=(self.doc, self.stage, found)), patch.object(take, "launch", return_value=data):
                report = take.check(project)
                self.assertFalse(report["ok"])
                self.assertTrue(any("cup.center_xy" in row for row in report["problems"]))
                self.assertTrue(take.check(project, skip=found["anchors"])["ok"])
                with self.assertRaisesRegex(ValueError, "nope_xy"):
                    take.check(project, skip=["nope_xy"])
                self.stage["actors"]["lead"]["hand"] = ["clip"]
                self.assertTrue(any("actors.lead.hand" in row for row in take.check(project)["warnings"]))
                # Вложенные поля теряются так же тихо.
                actor = self.stage["actors"]["lead"]
                actor.update(reach={"L": {"tpi": [0, 0, 0]}}, step={"L": {"no": "board"}})
                self.stage["text"]["title"]["colour"] = "#fff"
                found_names = " ".join(take.check(project, skip=found["anchors"])["warnings"])
                for word in ("actors.lead.reach.L.tpi", "actors.lead.step.L.no", "text.title.colour"):
                    self.assertIn(word, found_names)
                del actor["step"]
                bare = dict(self.doc, tracks={k: v for k, v in self.doc["tracks"].items() if not k.endswith("_xy")})
                with patch.object(take, "load", return_value=(bare, self.stage, take.names(bare))):
                    report = take.check(project)
                    self.assertTrue(report["ok"])
                    self.assertIn("не измерялось", report["notes"][-1])

    def test_actor_added_later_is_picked_up(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            project, blocking = root/"scene", root/"blocking.json"
            shotmap.write(blocking, self.doc)
            take.init(project, blocking)
            (project/"cast.json").write_text(json.dumps({"lina": {}}), "utf-8")
            report = take.init(project, blocking, update=True)
            self.assertNotIn("укажи actors.lead.cast", report["todo"])
            self.assertEqual(json.loads((project/"reference/stage.json").read_text("utf-8"))["actors"]["lead"]["cast"], "lina")

    def test_old_shared_scripts_are_named(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            project, blocking = root/"scene", root/"blocking.json"
            shotmap.write(blocking, self.doc)
            self.assertEqual(take.init(project, blocking)["warnings"], [])
            mark = json.loads((project/"gd-3d.json").read_text("utf-8"))
            self.assertEqual(mark, dict(created=take.cast.VERSION, player=take.cast.VERSION))
            with (project/"rig.gd").open("a", encoding="utf-8") as file:
                file.write("# old\n")
            self.assertIn("rig.gd", take.init(project, blocking, update=True)["warnings"][0])
            self.assertIn("# old", (project/"rig.gd").read_text("utf-8"))

    def test_frame_list(self):
        self.assertEqual(take.frame_list(["0", "4-6"], 7), [0, 4, 5, 6])
        for bad in (["7"], ["3-1"], ["2", "1"], ["a"]):
            with self.assertRaises(ValueError):
                take.frame_list(bad, 7)

    def test_init_keeps_manual_edits(self):
        with tempfile.TemporaryDirectory() as temp:
            project, blocking = Path(temp).resolve()/"scene", Path(temp)/"blocking.json"
            shotmap.write(blocking, self.doc)
            report = take.init(project, blocking)
            self.assertTrue(report["created"])
            self.assertIn("укажи actors.lead.cast", report["todo"])
            with self.assertRaisesRegex(ValueError, "--update"):
                take.init(project, blocking)
            path = project/"reference/stage.json"
            stage = json.loads(path.read_text("utf-8"))
            stage["props"]["cup"]["settle"] = .5
            path.write_text(json.dumps(stage), "utf-8")
            take.init(project, blocking, update=True)
            self.assertEqual(json.loads(path.read_text("utf-8"))["props"]["cup"]["settle"], .5)
            with self.assertRaisesRegex(ValueError, "cast.json"):
                take.load(project)

    def test_init_warns_about_lost_style(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            project, blocking = root/"scene", root/"blocking.json"
            blocking.write_text(json.dumps(self.doc), "utf-8")
            self.assertEqual(take.init(project, blocking)["warnings"], [])      # grade и skin плеер читает.
            report = looks.install(project, True, "ps2_hd")
            self.assertIn("look.preset", report["warnings"][0])
            sheet = json.loads((project/"take.json").read_text("utf-8"))
            sheet["lights"] = [{"id": "key", "pos": [0, 2, 0]}]
            (project/"take.json").write_text(json.dumps(sheet), "utf-8")
            (note,) = take.init(project, blocking, update=True)["warnings"]
            self.assertIn("look.preset, lights", note)
            (project/"style.gd").write_text('var looks = load("res://looks/look.gd")\n', "utf-8")
            path = project/"reference/stage.json"
            path.write_text(json.dumps(json.loads(path.read_text("utf-8")) | {"hook": "res://style.gd"}), "utf-8")
            self.assertEqual(take.init(project, blocking, update=True)["warnings"], [])

    @unittest.skipUnless(take.rig_levels, "Нет scripts/rig_levels.py")
    def test_init_takes_saved_hand_shapes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            project, blocking = root/"scene", root/"blocking.json"
            blocking.write_text(json.dumps(self.doc), "utf-8")
            take.init(project, blocking)
            made = project/"reference/hands.json"
            builtin = json.loads(made.read_text("utf-8"))
            self.assertEqual(set(builtin), set(take.rig_levels.hand_book())-{"note"})
            # Проект героя снимается без света, ролик со светом. Выбранное в stage.json не меняется, но названо.
            sheet = project/"reference/stage.json"
            row = json.loads(sheet.read_text("utf-8"))
            self.assertEqual(row["look"]["skin"], "cinema")
            hero = json.loads((project/"take.json").read_text("utf-8"))
            hero["look"] = dict(hero.get("look", {}), skin="source", msaa=2)
            (project/"take.json").write_text(json.dumps(hero), "utf-8")
            self.assertEqual({k: take.draft(self.doc, project, None, None)["look"][k] for k in ("skin", "msaa")}, dict(skin="cinema", msaa=2))
            sheet.write_text(json.dumps(dict(row, look=dict(row["look"], skin="source"))), "utf-8")
            self.assertTrue(any("cinema" in n for n in take.init(project, blocking, update=True)["notes"]))
            self.assertEqual(json.loads(sheet.read_text("utf-8"))["look"]["skin"], "source")
            sheet.write_text(json.dumps(row), "utf-8")
            path = project/"hands.json"
            book = json.loads(path.read_text("utf-8"))
            book["mug"] = {"bones": {"Index2": [1, 2, -40]}}
            book["fist"] = {"bones": {"Index2": [0, 0, 0]}}
            del book["flip"]        # Проект 0.30: формы ещё не было, её добавит навык.
            path.write_text(json.dumps(book), "utf-8")
            report = take.init(project, blocking, update=True)
            shapes = json.loads(made.read_text("utf-8"))
            self.assertEqual(set(shapes.pop("mug")), {"Index2.L", "Index2.R"})
            # Место предмета плеер берёт из hands.json проекта, поэтому и пальцы оттуда же.
            self.assertEqual(shapes.pop("fist")["Index2.L"], [0, 0, 0])
            self.assertEqual(shapes, {k: v for k, v in builtin.items() if k != "fist"})
            self.assertIn("fist", report["warnings"][0])
            # Форма названа в grip, а проект старше неё: init --update добавит место предмета, своё не тронет.
            stage = project/"reference/stage.json"
            row = json.loads(stage.read_text("utf-8"))
            next(iter(row["props"].values()))["grip"] = {"lead.Hand.R": "flip"}
            stage.write_text(json.dumps(row), "utf-8")
            report = take.init(project, blocking, update=True)
            self.assertTrue(any("flip" in n for n in report["notes"]), report["notes"])
            saved = json.loads(path.read_text("utf-8"))
            row, shapes = json.loads(stage.read_text("utf-8")), json.loads(made.read_text("utf-8"))
            take.same_grips(project, row, shapes, list(saved))
            other = json.loads(json.dumps(saved))
            other["flip"]["bones"]["Index2"][2] += 9        # Хват пересчитан под другой телефон, init --update забыт.
            path.write_text(json.dumps(other), "utf-8")
            with self.assertRaisesRegex(ValueError, "flip.*init --update"):
                take.same_grips(project, row, shapes, list(saved))
            path.write_text(json.dumps(saved), "utf-8")
            self.assertEqual(saved.pop("flip"), take.rig_levels.hand_book()["flip"])
            self.assertEqual(saved, book)
            path.unlink()
            take.init(project, blocking, update=True)
            self.assertEqual(json.loads(made.read_text("utf-8")), builtin)
            path.write_text(json.dumps({"mug": {}}), "utf-8")
            with self.assertRaisesRegex(ValueError, "mug"):
                take.init(project, blocking, update=True)


@unittest.skipUnless(ENGINE, "GD_TAKE_TEST=1 и GODOT4")
class Engine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name).resolve()
        cls.project = cls.root/"scene"
        build(cls.project)

    def trace(self, out):
        return {k: np.array(v) for k, v in json.loads((out/"trace.json").read_text("utf-8")).items()}

    def test_contact_and_projection(self):
        report = take.check(self.project, px=.1, reach_mm=.1, settle_mm=.1, out=self.root/"qa")
        self.assertTrue(report["ok"], report["problems"])
        self.assertEqual(report["order_drift"], 0)
        self.assertEqual(report["anchors_checked"], 60+16+6)
        rows = self.trace(self.root/"qa")
        cup, hand = rows["cup"], rows["lead.Hand.L"]
        step = lambda a: np.linalg.norm(np.diff(a[:, :3], axis=0), axis=1)
        np.testing.assert_allclose(cup[:17, :3], [START]*17, atol=1e-5)
        np.testing.assert_allclose(step(cup)[16:45], step(hand)[16:45], atol=2e-5)   # Rigid while held.
        self.assertLess(step(cup)[45], 1e-6)                                         # Frame 46: released.
        np.testing.assert_allclose(cup[46:, :3], [END]*(len(cup)-46), atol=1e-4)

    def test_foot_stays_on_a_moving_support(self):
        """Кружка едет и крутится вместо доски: лодыжка держит точку в её осях на каждом кадре."""
        path, sheet = self.project/"reference/blocking.json", self.project/"reference/stage.json"
        for file in (path, sheet):
            self.addCleanup(file.write_text, file.read_text("utf-8"), "utf-8")
        doc, stage = (json.loads(f.read_text("utf-8")) for f in (path, sheet))
        n = len(doc["pts"])
        drop = ("cup.", "lead.reach")
        doc["tracks"] = {k: v for k, v in doc["tracks"].items() if not k.startswith(drop)}
        turn = [[0, math.sin(i*.01), 0, math.cos(i*.01)] for i in range(n)]
        doc["tracks"] |= {"cup.pos": [[.1, .12+.001*i, .05+.002*i] for i in range(n)], "cup.rot": turn,
                          "lead.step.L": [[.02, .10, .04]]*n}
        stage["points"] = {}
        stage["actors"]["lead"] = dict(cast="lead", step={"L": dict(on="cup")})
        path.write_text(json.dumps(doc), "utf-8")
        sheet.write_text(json.dumps(stage), "utf-8")
        report = take.check(self.project, reach_mm=.1, out=self.root/"foot")
        # Стоять на кружке негде, и проверка подошвы это видит. Остальное в порядке.
        self.assertTrue(all("за краем cup" in row for row in report["problems"]), report["problems"])
        self.assertEqual(report["order_drift"], 0)
        self.assertLess(report["reach"]["lead.step.L"]["mm"], .1)

    def test_release_gap_is_eased(self):
        path = self.project/"reference/blocking.json"
        old = path.read_text("utf-8")
        self.addCleanup(path.write_text, old, "utf-8")
        doc = json.loads(old)
        moved = [END[0]+.015, END[1]-.004, END[2]]
        doc["tracks"]["cup.pos"][46:] = [moved]*(len(doc["pts"])-46)
        path.write_text(json.dumps(doc), "utf-8")
        report = take.check(self.project, px=50, settle_mm=10, out=self.root/"gap")
        self.assertIn("отпущен в 16 мм", report["problems"][0])
        cup = self.trace(self.root/"gap")["cup"]
        self.assertLess(np.linalg.norm(cup[46, :3]-cup[45, :3]), 1e-6)
        self.assertLess(np.linalg.norm(np.diff(cup[45:51, :3], axis=0), axis=1).max(), .007)
        np.testing.assert_allclose(cup[51, :3], moved, atol=1e-5)

    @unittest.skipUnless(take.rig_levels, "Нет scripts/rig_levels.py")
    def test_extended_rig_follows_hand_and_arm(self):
        levels = take.rig_levels
        project = self.root/"full"
        subprocess.run([sys.executable, "-B", str(ROOT/"scripts/studio.py"), str(project), "--figure", "woman",
                        "--id", "lead", "--rig", "full"], check=True, capture_output=True)
        plan = staging()
        for name in [k for k in plan["tracks"] if k.startswith("lead.bone.") and k.endswith(".L")]:
            del plan["tracks"][name]
        plan["tracks"]["lead.hand.L"] = [dict(mode="spline", keys=[[0, 1], [10, 1], [16, 2], [44, 2], [50, 1], [CUT-1, 1]])]
        plan["tracks"]["lead.bone.Ring2.L"] = [dict(keys=[[20, 0, 0, -11], [30, 0, 0, -11]])]
        report = install(project, plan)
        self.assertNotIn("lead.hand.L", report["unused"])
        (project/"spy.gd").write_text(SPY % (self.root/"spy.json").as_posix(), "utf-8")
        path = project/"reference/stage.json"
        stage = json.loads(path.read_text("utf-8"))
        stage["hook"] = "res://spy.gd"
        path.write_text(json.dumps(stage), "utf-8")
        result = take.check(project, px=.1, reach_mm=.1, settle_mm=.1)
        self.assertTrue(result["ok"], result["problems"])
        self.assertEqual(result["order_drift"], 0)
        spy = json.loads((self.root/"spy.json").read_text("utf-8"))
        same = lambda a, b: self.assertGreater(abs(np.dot(a, np.ravel(b))), 1-1e-6)
        grip = levels.hand_shape("grip", ".L")
        def euler(degrees):  # Godot Basis.from_euler, порядок YXZ.
            (sx, sy, sz), (cx, cy, cz) = (f(np.radians(degrees)/2) for f in (np.sin, np.cos))
            return [sx*cy*cz+cx*sy*sz, cx*sy*cz-sx*cy*sz, cx*cy*sz-sx*sy*cz, cx*cy*cz+sx*sy*sz]

        def times(a, b):
            v = a[3]*np.asarray(b[:3])+b[3]*np.asarray(a[:3])+np.cross(a[:3], b[:3])
            return [*v, a[3]*b[3]-np.dot(a[:3], b[:3])]

        same(spy["Index.L"], euler(grip["Index.L"]))
        rules = {r["bone"]: r["rule"] for r in levels.table("full") if "rule" in r}
        for bone in ("Index2.L", "Index3.L", "ForearmTwist.L", "ForearmTwist2.L", "ArmTwist.L"):
            # Как rig.gd hand_pose: добавка формы к ведомой кости идёт после правила.
            driven = levels.drive(rules[bone], spy[rules[bone]["source"]])[0]
            same(spy[bone], times(driven, euler(grip.get(bone, [0, 0, 0]))))
        z = math.radians(-11)/2
        same(spy["Ring2.L"], [0, 0, math.sin(z), math.cos(z)])
        # Канала кисти нет, в grip названа форма: пальцы смыкаются сами.
        plan = project/"reference/blocking.json"
        doc = json.loads(plan.read_text("utf-8"))
        kept = doc["tracks"].pop("lead.hand.L")
        plan.write_text(json.dumps(doc), "utf-8")
        stage["props"]["cup"]["grip"] = {"lead.Hand.L": "phone_hold"}
        path.write_text(json.dumps(stage), "utf-8")
        self.assertEqual(take.check(project, px=99, reach_mm=99, settle_mm=99)["order_drift"], 0)
        spy, shape = json.loads((self.root/"spy.json").read_text("utf-8")), levels.hand_shape("phone_hold", ".L")
        for bone in ("Index.L", "Thumb.L"):
            same(spy[bone], euler(shape[bone]))
        doc["tracks"]["lead.hand.L"] = kept
        plan.write_text(json.dumps(doc), "utf-8")
        if ENGINE == "draw" and os.getenv("GD_TAKE_KEEP"):
            take.render(project, self.root/"full.rgb", ["16", "25", "46", "52"], png=Path(os.environ["GD_TAKE_KEEP"]))

    @unittest.skipUnless(ENGINE == "draw", "GD_TAKE_TEST=draw и экран")
    def test_frames(self):
        import reel
        import reel_export
        film = take.render(self.project, self.root/"film.rgb")
        self.assertEqual((film["frames"], film["draws"], film["ready_for_encode"]), (66, 66, True))
        size = SIZE[0]*SIZE[1]*3
        pixels = np.fromfile(self.root/"film.rgb", np.uint8).reshape(-1, size)
        part = take.render(self.project, self.root/"part.rgb", ["5", "16-18", "62"])
        self.assertEqual((part["draws"], part["ready_for_encode"]), (5, False))
        np.testing.assert_array_equal(np.fromfile(self.root/"part.rgb", np.uint8).reshape(-1, size), pixels[[5, 16, 17, 18, 62]])
        # The pink cup is where the projection says it is.
        frame = pixels[62].reshape(SIZE[1], SIZE[0], 3).astype(int)
        ys, xs = np.nonzero((frame[..., 0] > 200) & (frame[..., 1] < 140) & (frame[..., 2] > 90))
        self.assertLess(abs(xs.mean()/SIZE[0]-.5), .03)
        self.assertLess(abs(ys.mean()/SIZE[1]-.5), .03)
        white = lambda i: (pixels[i].reshape(SIZE[1], SIZE[0], 3)[100:156].min(axis=-1) > 245).sum()
        self.assertGreater(white(CUT-1), 200)
        self.assertEqual(white(CUT), 0)
        reel_export.encode(meta(), self.root/"film.rgb", self.root/"film.mp4")
        self.assertEqual(reel.inspect(self.root/"film.mp4")["pts"], meta()["pts"])


class Png(unittest.TestCase):
    def test_threads_write_the_same_bytes(self):
        from PIL import Image
        w, h, chosen = 32, 24, list(range(3, 22))
        frames = np.random.default_rng(1).integers(0, 256, (len(chosen), h, w, 3), np.uint8)
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            (root/"raw.rgb").write_bytes(frames.tobytes())
            (root/"png").mkdir()
            take.export_png(root/"raw.rgb", root/"png", chosen, w, h)
            for k, i in enumerate(chosen):
                Image.fromarray(frames[k]).save(root/"one.png")
                self.assertEqual((root/"png"/f"{i:05d}.png").read_bytes(), (root/"one.png").read_bytes(), i)



if __name__ == "__main__":
    if sys.argv[1:2] == ["--build"]:
        build(Path(sys.argv[2]).resolve())
    else:
        unittest.main()
