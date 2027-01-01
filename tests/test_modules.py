from concurrent.futures import ThreadPoolExecutor
import importlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import route
import release
import doctor

# Команды, чей русский отказ пока уходит кодами \uXXXX. Список должен оставаться пустым.
CP1252_WAITING = set()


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

    def test_unknown_task_lists_modules(self):
        def call(*args):
            done = subprocess.run([sys.executable,"-B",str(route.ROOT/"scripts/route.py"),*args],
                                  capture_output=True,encoding="utf8",env=dict(os.environ,PYTHONUTF8="1"))
            return done.returncode,done.stdout,done.stderr
        self.assertEqual(route.suggest("абракадабра"),[])
        code,out,err = call("--task","абракадабра","--json")
        self.assertEqual((code,[m["module"] for m in json.loads(out)]),(0,route.names()))
        self.assertIn("Маршрут по словам не найден",err)
        self.assertEqual(call("--task","Сделай комнату")[1:],
                         ("environment → references/environment.md: Окружение, масштаб, геометрия и глубина\n",""))
        self.assertEqual([line.split(" → ")[0] for line in call()[1].splitlines()],route.names())

    def test_command_version_is_project_version(self):
        done = subprocess.run([sys.executable,"-B",str(route.ROOT/"scripts/gd.py"),"--version"],
                              capture_output=True,encoding="utf8")
        self.assertEqual(done.stdout.strip(),"GD-3D "+(route.ROOT/"VERSION").read_text("utf8").strip())

    def test_no_engine_for_data(self):
        with patch("gd.engine", side_effect=AssertionError), patch("cast.catalog", side_effect=AssertionError):
            doctor.diagnose(["environment"], offline=True)
            doctor.diagnose(["character","video","directing","memory"])

    def test_doctor_names_optional_tracking_packages(self):
        real = importlib.import_module
        def check(found):
            def load(name, *args):
                if name not in ("cv2", "mediapipe"):
                    return real(name, *args)
                if not found:
                    raise ModuleNotFoundError(name)
            with patch("importlib.import_module", load):
                return doctor.diagnose(["video"], offline=True)["optional"]
        for text in check(False).values():
            self.assertIn("не установлен", text)
        self.assertEqual(check(True), {"cv2": "есть", "mediapipe": "есть"})
        self.assertNotIn("optional", doctor.diagnose(["environment"], offline=True))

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
        # requires и настоящие импорты: плеер дубля (video) берёт риг и запуск Godot, хотя в карточке их нет.
        self.assertLessEqual({"rig","character","animation","catalog","shorts","portrait","video","godot","render","quality"},
                             set(release.affected(["rig"],changed)))
        self.assertIn("video",release.affected(["godot"],modules))
        self.assertEqual(release.affected(["memory"],modules),["memory"])     # его код никто не берёт
        graph = release.imports()
        self.assertIn("scripts/rig_levels.py",graph["scripts/take.py"])
        self.assertIn("scripts/pose_fit.py",graph["scripts/action.py"])    # запуск по имени файла
        self.assertIn("scripts/portrait/build.py",graph["scripts/design_face.py"])
        self.assertIn("scripts/rig_schema.py",graph["scripts/rig.py"])     # from . import

    def test_since_without_git_says_so(self):
        with tempfile.TemporaryDirectory() as d, patch.object(release, "ROOT", Path(d)), \
                patch.object(release, "resolve", return_value={}), patch.object(release, "names", return_value=[]), \
                patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": str(Path(d).parent)}), \
                self.assertRaisesRegex(ValueError, "репозитори"):
            release.release("HEAD")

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

    def test_claude_entry(self):
        name,description = release.frontmatter()
        self.assertEqual(name,"gd-3d")
        for word in ("GD-3D","MP4","Instagram","Godot"):
            self.assertIn(word,description)
        for page in [*route.ROOT.glob("*.md"),*(route.ROOT/"references").glob("*.md")]:
            text = page.read_text("utf8")
            self.assertNotRegex(text,r"(?i)codex|fork_turns",page.name)
            for link in re.findall(r"\]\((?!https?:)([^)#\s]+)",text):
                self.assertTrue((page.parent/link).exists(),f"{page.name}: {link}")

    def test_package(self):
        with tempfile.TemporaryDirectory() as d:
            report = release.pack(Path(d)/"gd-3d.skill")
            self.assertLessEqual(report["files"],release.MAX_FILES)
            self.assertLessEqual(report["unpacked_bytes"],release.MAX_BYTES)
            with self.assertRaisesRegex(ValueError,"новый файл"):
                release.pack(Path(d)/"gd-3d.skill")
            with zipfile.ZipFile(Path(d)/"gd-3d.skill") as archive:
                self.assertTrue(all(n.startswith("gd-3d/") for n in archive.namelist()))
                self.assertFalse([n for n in archive.namelist() if n.endswith((".npz",".zip"))])
                archive.extractall(d)
            def call(root,script,*args):
                return subprocess.run([sys.executable,"-B",str(root/"scripts"/script),*map(str,args)],
                                      capture_output=True,encoding="utf8",env=dict(os.environ,PYTHONUTF8="1"))
            installed,work = Path(d)/"gd-3d",Path(d)/"work"
            self.assertIn("--setup",call(installed,"doctor.py","video").stderr)
            made = call(installed,"release.py","--setup",work)
            self.assertEqual(made.returncode,0,made.stderr)
            self.assertNotEqual(call(installed,"release.py","--setup",work).returncode,0)
            self.assertTrue(all(p.stat().st_mtime > 315619200 for p in work.rglob("*")))
            checked = call(work,"doctor.py","--all","--no-engine")
            self.assertEqual(checked.returncode,0,checked.stderr)
            self.assertEqual(json.loads(checked.stdout)["not_in_package"],sorted(release.OMIT))
            # Копия копии: запись о пакете описывает новую папку, а не ту сборку, из которой всё началось.
            (work/"VERSION").write_text("9.9\n","utf8")
            again = Path(d)/"again"
            self.assertEqual(call(work,"release.py","--setup",again).returncode,0)
            record = json.loads((again/"PACK.json").read_text("utf8"))
            self.assertEqual((record["version"],record["omitted"],record["files"]),("9.9",sorted(release.OMIT),{}))
            (installed/"recipes/short.json").write_bytes(b"{}")
            self.assertIn("повреждён",call(installed,"release.py","--setup",Path(d)/"other").stderr)

    def test_commands_speak_utf8_on_cp1252(self):
        """Компьютер с cp1252: у каждой команды --help проходит, а отчёт и отказ печатаются в UTF-8."""
        probe = ("import runpy,sys\n"
                 "path=sys.argv[1]; sys.path.insert(0,sys.argv[2]); sys.argv=[path,'--help']\n"
                 "try:\n    runpy.run_path(path,run_name='__main__'); code=0\n"
                 "except SystemExit as exc:\n    code=exc.code\n"
                 "sys.__stderr__.write(f'\\nPROBE {code} {sys.stdout.encoding} {sys.stderr.encoding}\\n')\n")
        env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0", PYTHONDONTWRITEBYTECODE="1")
        scripts = route.ROOT/"scripts"
        commands = [p for p in sorted([*scripts.glob("*.py"), *scripts.glob("portrait/*.py")])
                    if "__main__" in p.read_text("utf8")]
        def run(path):
            done = subprocess.run([sys.executable,"-B","-c",probe,str(path),str(path.parent)],
                                  capture_output=True, env=env, timeout=120)
            return path.relative_to(scripts).as_posix(), done.stderr.decode("utf8","replace").strip()
        with ThreadPoolExecutor(2) as pool:
            results = dict(pool.map(run, commands))
        self.assertGreater(len(results), 40)
        for name, err in results.items():
            with self.subTest(name):
                last = err.splitlines()[-1] if err else ""
                self.assertRegex(last, r"^PROBE 0 ", err[-600:])
                if name not in CP1252_WAITING:
                    self.assertRegex(last, r"^PROBE 0 utf-?8 utf-?8$",
                                     "добавь reconfigure обоим потокам, как в release.py")

    def test_cyrillic_report_on_cp1252(self):
        env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
        def call(script, *args):
            done = subprocess.run([sys.executable,"-B",str(route.ROOT/"scripts"/script),*map(str,args)],
                                  capture_output=True, env=env, timeout=300)
            return done.returncode, done.stdout.decode("utf8"), done.stderr.decode("utf8")
        with tempfile.TemporaryDirectory() as d:
            work = Path(d)/"Рабочая копия"
            code, out, err = call("release.py", "--setup", work)
            self.assertEqual(code, 0, err)
            self.assertEqual(Path(json.loads(out)["workspace"]).name, work.name)
            code, out, err = call("release.py", "--setup", work)
            self.assertIn("Нужна новая папка", err)
            code, out, err = call("shotmap.py", "bake", Path(d)/"нет разметки", "plan.json", "out.json")
            self.assertEqual(code, 1)
            self.assertIn("нет разметки", err)

    def test_offline_editor(self):
        folder = route.ROOT / "assets/web"
        page = (folder/"atelier.html").read_text("utf8")
        self.assertIn("connect-src 'none'",page)
        for field in ("{{APP}}","{{STYLE}}","{{PAYLOAD}}"):
            self.assertEqual(page.count(field),1)
        for p in folder.iterdir():
            if p.is_file() and p.suffix in {".js",".css",".html"}:
                self.assertNotRegex(p.read_text("utf8"),r"https?://|fetch\s*\(|WebSocket\s*\(|XMLHttpRequest")

    def test_apply_keeps_the_previous_sliders(self):
        import web_profile as form
        values = dict.fromkeys(form.FIELDS, 5)
        with tempfile.TemporaryDirectory() as d:
            project = Path(d)
            profile = project/"cast/em/profile.tres"
            profile.parent.mkdir(parents=True)
            source = project/"new.json"
            source.write_text(json.dumps(dict(format=form.FORMAT, actor="em", seed_sha256="a"*64, values=values)), "utf8")

            def apply(text):
                def godot(*_):
                    profile.write_text(text, "utf8")
                    return values
                with patch.object(form, "actor_key", return_value="a"*64), patch.object(form, "call_godot", godot):
                    return form.apply_json(project, "em", source)

            profile.write_text("first", "utf8")
            one = apply("second")
            two = apply("third")
            self.assertEqual([Path(r["previous"]).read_text("utf8") for r in (one, two)], ["first", "second"])
            self.assertIsNone(apply("third")["previous"])
            self.assertEqual(len(list((project/"profile_backups").iterdir())), 2)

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
