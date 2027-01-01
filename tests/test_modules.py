import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import route
import release
import doctor


class Modules(unittest.TestCase):
    def test_scoped_routes(self):
        self.assertEqual(set(route.resolve(["environment"])), {"godot","environment"})
        self.assertEqual(route.suggest("Сделай окружение"), ["environment"])
        self.assertEqual(route.suggest("Сделай комнату"), ["environment"])
        self.assertEqual(route.suggest("Исправь пальцы на правой кисти"), ["rig"])
        self.assertEqual(set(route.suggest("Исправь риг, кости, пальцы и походку")), {"rig", "animation"})
        self.assertNotIn("catalog",route.resolve(["character","godot","video"]))
        self.assertEqual([m["read"] for m in route.describe(["environment"]) if m["read"]],
                         ["references/environment.md"])
        with self.assertRaisesRegex(ValueError, "Unknown"):
            route.resolve(["unknown"])
        with self.assertRaises(ValueError):
            route.resolve(["../bad"])

    def test_no_engine_for_data(self):
        with patch("gd.engine", side_effect=AssertionError), patch("cast.catalog", side_effect=AssertionError):
            doctor.diagnose(["environment"], offline=True)
            doctor.diagnose(["character","video","directing","memory"])

    def test_version_and_isolation(self):
        with tempfile.TemporaryDirectory() as d, patch.object(route, "MODULES", Path(d)):
            def put(name, **needs):
                data = dict(version="1.0.0", goal=name, requires=needs, owns=["file"], match=[])
                (Path(d)/f"{name}.json").write_text(json.dumps(data),"utf8")
            put("a",b=1)
            put("b",a=1)
            put("c")
            with self.assertRaisesRegex(ValueError,"cycle"):
                route.resolve(["a"])
            put("a",c=2)
            with self.assertRaisesRegex(ValueError,"requires"):
                route.resolve(["a"])
            self.assertEqual(list(route.resolve(["c"])),["c"])

    def test_versions_and_ownership(self):
        modules = route.resolve(route.names())
        for file,name in [("scripts/rig.py","rig"),("assets/pair/rig.npz","rig"),
                          ("examples/headland/headland.gd","environment"),("scripts/pair_head.py","character"),
                          ("scripts/pair_rig.py","rig"),("assets/marea/marea_sky.gdshader","environment")]:
            self.assertEqual(release.owner(file,modules),name)
        with self.assertRaisesRegex(ValueError,"Bump"):
            release.verify_bumps(["rig"],modules,modules)
        major,minor,patch_id = modules["rig"]["version"].split(".")
        changed = dict(modules,rig=dict(modules["rig"],version=f"{major}.{minor}.{int(patch_id)+1}"))
        release.verify_bumps(["rig"],modules,changed)
        self.assertEqual(set(release.affected(["rig"],changed)),{"rig","character","animation","catalog","shorts","portrait"})
        self.assertEqual(release.affected(["environment"],modules),["environment"])

    def test_no_old_runtime(self):
        root = route.ROOT
        self.assertTrue(80 <= len((root/"SKILL.md").read_text("utf8").splitlines()) <= 150)
        editor = {root/"assets/web/atelier.html",root/"assets/web/atelier.js"}
        self.assertTrue(all(path.is_file() for path in editor))
        for folder in ["scripts","assets","examples"]:
            for file in (root/folder).rglob("*"):
                if file not in editor:
                    self.assertNotIn(file.suffix.lower(), {".cjs",".js",".jsx",".html",".mjs"})
                if file.suffix in {".py",".gd"}:
                    self.assertNotIn("skills/3d-psx",file.read_text("utf8"))
        release.release()

    def test_offline_editor(self):
        folder = route.ROOT / "assets/web"
        page = (folder/"atelier.html").read_text("utf8")
        self.assertIn("connect-src 'none'",page)
        for field in ("{{APP}}","{{STYLE}}","{{PAYLOAD}}"):
            self.assertEqual(page.count(field),1)
        for p in folder.iterdir():
            if p.is_file() and p.suffix in {".js",".css",".html"}:
                self.assertNotRegex(p.read_text("utf8"),r"https?://|fetch\s*\(|WebSocket\s*\(|XMLHttpRequest")

    def test_signed_profile(self):
        import web_profile as form
        values = dict(zip(form.FIELDS,range(-99,100,18),strict=True))
        doc = dict(format=form.FORMAT,actor="em",seed_sha256="a"*64,values=values)
        self.assertEqual(form.validate(doc,"em","a"*64),values)
        for edited in (dict(doc,actor="iva"),dict(doc,seed_sha256="b"*64),
                       dict(doc,values={}),dict(doc,values=dict(values,waist=1.2)),
                       dict(doc,values=dict(values,jaw=True)),dict(doc,values=dict(values,arms=101))):
            with self.assertRaises(ValueError):
                form.validate(edited,"em","a"*64)
        with self.assertRaises(ValueError):
            json.loads('{"jaw":0,"jaw":1}',object_pairs_hook=form.unique)
