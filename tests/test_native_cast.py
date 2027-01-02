"""Перенос нативного актёра на другую площадку без сборки модели и без движка."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import cast
import gd
import lineup
import unpack_actor


def stage(root, **bank):
    """Площадка из шаблона без актёров."""
    shutil.copytree(gd.TEMPLATE, root)
    (root/"cast").mkdir()
    cast.write(root/"cast.json", bank)
    cast.write(root/"take.json", {})
    return root


def native(root, key="lina", **files):
    """Запись и файлы нативного актёра. Содержимое ресурсов условное, структура настоящая."""
    stage(root)
    shutil.copytree(cast.HOME/"assets/native", root/"native")
    base, source = root/"cast"/key, root/"source"/key
    for folder in (base/"parts", source):
        folder.mkdir(parents=True)
    text = {"actor.tscn": f'[ext_resource type="Script" path="res://native/actor.gd" id="1"]\n'
                          f'[ext_resource type="ArrayMesh" path="res://cast/{key}/mesh.res" id="2"]\n',
            "wardrobe.tscn": f'[ext_resource type="Script" path="res://native/wardrobe.gd" id="1"]\n'
                             f'[ext_resource type="ArrayMesh" path="res://cast/{key}/parts/face.res" id="2"]\n',
            "profile.tres": '[ext_resource type="Script" path="res://native/profile.gd" id="1"]\njaw = 12.0\n', **files}
    for name in (*cast.NATIVE_FILES, "wardrobe.tscn", "profile.tres", "parts/face.res"):
        (base/name).write_text(text.get(name, name), "utf8")
    for name in ("base.gdseed", "design.json", "body.png", "head.png"):
        (source/name).write_text(name, "utf8")
    cast.write(source/"refs.json", dict(entries=[dict(role=r, file=r+".png", sha256=cast.sha(source/(r+".png")))
                                                 for r in ("body", "head")]))
    entry = dict(ref="native", format="gd-3d-native/1", reference_sha256=None, sha256=cast.sha(base/"actor.tscn"),
                 files={f: cast.sha(base/f) for f in cast.NATIVE_FILES}, joints=32, clips=list(cast.CLIPS),
                 mouth_mm=[1, 2, 3, 4], source={f: cast.sha(source/f) for f in ("base.gdseed", "design.json")},
                 refs_sha256=cast.sha(source/"refs.json"),
                 wardrobe={f: cast.sha(base/f) for f in ("wardrobe.tscn", "parts/face.res")})
    cast.write(root/"cast.json", {key: entry})
    return root


def run(*args):
    with patch.object(sys, "argv", ["gd.py", *map(str, args)]), contextlib.redirect_stderr(io.StringIO()) as err:
        try:
            return gd.main()
        except SystemExit:
            raise ValueError(err.getvalue()) from None


def listing(root):
    return {p.relative_to(root).as_posix(): cast.sha(p) for p in root.rglob("*") if p.is_file()}


class NativeCast(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def test_two_native_actors_on_one_stage(self):
        target = stage(self.root/"Площадка")
        lina, iva = native(self.root/"Lina"), native(self.root/"Iva", "iva")
        before = listing(lina)
        take = (target/"take.json").read_bytes()
        self.assertEqual(run("cast", target, "--native", lina, "lina")["ref"], "native")
        run("cast", target, "iva", "--native", iva, "iva")
        bank = cast.read(target/"cast.json")
        self.assertEqual(bank, {**cast.read(lina/"cast.json"), **cast.read(iva/"cast.json")})
        cast.verify(target, {}, [dict(cast="lina"), dict(cast="iva")])
        # Правка ползунков переезжает, редактор площадке не навязывается, источник и дубль целы.
        self.assertIn("jaw = 12.0", (target/"cast/lina/profile.tres").read_text("utf8"))
        self.assertEqual({p.name for p in (target/"native").iterdir()}, {"actor.gd", "profile.gd", "wardrobe.gd"})
        self.assertEqual(listing(lina), before)
        self.assertEqual((target/"take.json").read_bytes(), take)
        self.assertFalse((target/".cast-writer").exists())

    def test_refusals_leave_stage_intact(self):
        target, lina = stage(self.root/"stage"), native(self.root/"Lina")
        evil = native(self.root/"Evil", "evil", **{"actor.tscn": '[ext_resource type="Script" path="res://film.gd" id="1"]\n'})
        inner = native(self.root/"Inner", "inner", **{"profile.tres": '[sub_resource type="GDScript" id="1"]\n'})
        broken = native(self.root/"Broken", "broken")
        (broken/"cast/broken/mesh.res").write_text("другая сетка", "utf8")
        clean = listing(target)
        for args, text in (((target, "hero", "--native", lina, "lina"), "только под своим ID"),
                           ((target, "--native", lina, "nobody"), "Нет нативного актёра"),
                           ((target, "--native", evil, "evil"), "Чужая зависимость"),
                           ((target, "--native", inner, "inner"), "Чужая зависимость"),
                           ((target, "--native", broken, "broken"), "Changed native resource"),
                           ((lina, "--native", lina, "lina"), "другой проект"),
                           ((target, "--ref", "mira"), "ID")):
            with self.subTest(text), self.assertRaisesRegex(ValueError, text):
                run("cast", *args)
            self.assertEqual(listing(target), clean)
        run("cast", target, "--native", lina, "lina")
        clean = listing(target)
        with self.assertRaisesRegex(ValueError, "in use"):
            run("cast", target, "--native", lina, "lina")
        self.assertEqual(listing(target), clean)
        # Свободные волосы в проекте, чей skin.gd о них не знает.
        import zipfile
        loose, before = native(self.root/"Loose", "loose"), stage(self.root/"before")
        seed = loose/"source/loose/base.gdseed"
        with zipfile.ZipFile(seed, "w") as pack:
            pack.writestr("info", '{"hair_style": ["beach", 9]}')
        bank = cast.read(loose/"cast.json")
        bank["loose"]["source"]["base.gdseed"] = cast.sha(seed)
        cast.write(loose/"cast.json", bank)
        (before/"skin.gd").write_text("extends Node", "utf8")
        clean = listing(before)
        with self.assertRaisesRegex(ValueError, "свободные волосы.*beach"):
            run("cast", before, "--native", loose, "loose")
        self.assertEqual(listing(before), clean)
        report = run("cast", target, "--native", loose, "loose")
        self.assertEqual(report["warnings"], [])
        # Плеер без поддержки .tscn и другая версия сценариев называются сразу.
        old = stage(self.root/"old")
        (old/"film.gd").write_text('path = "res://cast/%s.glb"', "utf8")
        with self.assertRaisesRegex(ValueError, "film.gd"):
            run("cast", old, "--native", lina, "lina")
        other = stage(self.root/"other")
        (other/"native").mkdir()
        (other/"native/profile.gd").write_text("extends Resource", "utf8")
        with self.assertRaisesRegex(ValueError, "native/profile.gd"):
            run("cast", other, "--native", lina, "lina")
        self.assertFalse((other/"cast/lina").exists() or (other/"source/lina").exists())

    def test_glb_tools_name_the_reason(self):
        lina = native(self.root/"Lina")
        with self.assertRaisesRegex(ValueError, "lina.*нативный.*gd.py stills"):
            lineup.select(lina, ["lina"], [], None)
        for args in ((lina, self.root/"out"),):
            with self.assertRaisesRegex(ValueError, "lina.*нативный.*уже сцена"):
                unpack_actor.gallery(*args)
        with self.assertRaisesRegex(ValueError, "lina.*нативный.*уже сцена"):
            unpack_actor.build(lina/"cast/lina.glb", self.root/"out")
        self.assertFalse((self.root/"out").exists())


if __name__ == "__main__":
    unittest.main()
