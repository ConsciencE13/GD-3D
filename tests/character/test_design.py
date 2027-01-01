"""Exercise the original-character path without the catalogue or engine."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from jsonschema import Draft202012Validator
import numpy as np
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
import cast
import design
import three_views
import transfer
from audit_rig import Rig, floor_mm


class Design(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.project = self.base/"cast test"

    def test_design_revision_and_pack(self):
        Draft202012Validator.check_schema(design.SCHEMA)
        with patch("cast.catalog",side_effect=AssertionError), patch("pair.load_image",side_effect=AssertionError):
            a = design.main([str(self.project),"iva","--recipe",str(design.DEFAULT)])
            take = (self.project/"take.json").read_bytes()
            b = design.main([str(self.project),"iva_hair","--add","--from-id","iva",
                             "--set","face.hair=bun","--set","palette.hair=#202830"])
            c = design.main([str(self.project),"iva_shirt","--add","--from-id","iva",
                             "--set","body.reach=1.12","--set","clothes.style=shirt",
                             "--set","clothes.sleeves=short","--set","clothes.pants=short"])
        self.assertEqual(take, (self.project/"take.json").read_bytes())
        self.assertEqual(a["body"], b["body"])
        self.assertEqual(a["head"], c["head"])
        self.assertNotEqual(a["head"], b["head"])
        self.assertNotEqual(a["body"], c["body"])
        self.assertEqual(b["controls"]["parent"]["sha256"], a["model"]["sha256"])
        for item in (a,b,c):
            cast.verify(self.project, {}, [{"cast":item["id"]}])
            self.assertEqual(item["controls"], cast.read(item["recipe"]))
            self.assertEqual(item["model"]["weighted_joints"],32)
            self.assertEqual(item["model"]["dropped_triangles"],0)
            self.assertEqual(item["model"]["clips"],list(cast.CLIPS))
            rig = Rig(Path(item["glb"]).read_bytes())
            sample = rig.clips["Walk_In_Place"]["samplers"][0]
            ts = np.linspace(0,float(rig.read(sample["input"])[-1,0]), 65)
            heights = floor_mm(rig,rig.sample("Walk_In_Place",ts),rig.j,rig.w)
            self.assertLess(abs(heights).max(), .15)
        again = design.main([str(self.base/"again"),"iva","--recipe",a["recipe"]])
        self.assertEqual(again["model"],a["model"])
        archive = self.base/"packed.zip"
        transfer.pack(self.project,archive)
        self.assertTrue(transfer.verify_pack(archive)["verified"])
        registry = (self.project/"cast.json").read_bytes()
        Path(a["recipe"]).write_text("{}","utf8")
        with self.assertRaisesRegex(ValueError,"metadata"):
            design.main([str(self.project),"bad","--add","--from-id","iva"])
        with self.assertRaises(ValueError):
            transfer.pack(self.project,self.base/"damaged.zip")
        self.assertEqual(registry,(self.project/"cast.json").read_bytes())
        self.assertFalse((self.project/"cast/bad.glb").exists())

    def test_brief_and_strict_overrides(self):
        brief = "Крепкий механик 189 см, борода, ирокез, синяя куртка, шорты карго"
        a = design.main([str(self.project),"mechanic","--brief",brief,"--set","face.eyes=1.1"])
        spec = a["controls"]
        self.assertEqual(spec["brief"],brief)
        self.assertEqual(spec["cm"],189)
        self.assertTrue(spec["face"]["beard"])
        self.assertEqual(spec["face"]["hair"],"crest")
        self.assertEqual(spec["face"]["eyes"],1.1)
        self.assertEqual(spec["clothes"]["pants"],"short")
        self.assertEqual(spec["palette"]["coat"],"#2e568e")
        self.assertGreater(spec["body"]["chest"],1)
        for invalid in ("body.unknown=1","body.reach=2","cm=NaN","palette.coat=#zzzzzz","face.beard=1"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                design.main([str(self.project),"bad","--add","--from-id","mechanic","--set",invalid])
        with self.assertRaises(ValueError):
            design.main([str(self.project),"mechanic","--add","--from-id","mechanic"])
        self.assertEqual(set(cast.read(self.project/"cast.json")),{"mechanic"})

    def test_separate_back_and_lengths(self):
        # Split known local calibration panels for the regression fixture only.
        marks = cast.read(ROOT/"examples/marks.json")
        body = Image.open(ROOT/"examples/body.png")
        head = Image.open(ROOT/"examples/head.png")
        self.addCleanup(body.close)
        self.addCleanup(head.close)
        args = []
        for role,box in [("front",marks["body"]["front"]),("side",[1289,154,1535,985]),
                         ("face",marks["head"]["front"]),("back",marks["body"]["back"])]:
            panel = (head if role=="face" else body).crop(box).convert("RGB")
            color = tuple(int(x) for x in np.median(np.asarray(panel)[:8,:10],axis=(0,1)))
            sample = self.base/(role+".png")
            ImageOps.expand(panel,18,fill=color).save(sample)
            args += ["--"+role,str(sample)]
        a = three_views.main([str(self.project),"work",*args[:-2]])
        b = three_views.main([str(self.project),"back","--add",*args])
        c = three_views.main([str(self.project),"summer","--add",*args,"--cargo",
                              "--sleeves","short","--pants","short","--cm","181"])
        self.assertIn("back",cast.read(a["report"])["body_fit"]["hidden"])
        report = cast.read(b["report"])
        self.assertNotIn("back",report["body_fit"]["hidden"])
        self.assertIn("back of head",report["head_fit"]["hidden"])
        self.assertEqual(report["inputs"]["back"]["sha256"],cast.sha(args[-1]))
        self.assertEqual(a["head"],b["head"])
        self.assertNotEqual(a["body"],b["body"])
        self.assertNotEqual(b["body"],c["body"])
        self.assertEqual(c["model"]["weighted_joints"],32)
        self.assertEqual(c["model"]["height_scale"],181/176.9)
        with self.assertRaisesRegex(ValueError,"different"):
            three_views.main([str(self.project),"bad","--add",*args[:-1],args[1]])
