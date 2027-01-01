"""Offline checks for the comparison studio. Real renders use scripts/lineup.py."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/"scripts"))
import cast
import gd
import lineup
import pair


class Lineup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = self.root/"Исходный проект"
        self.output = self.root/"Новые листы"
        gd.init_project(self.project, SimpleNamespace(set="studio",ref=None), {})
        cast.add_actor(self.project,"lead",None,{},cast.LIBRARY/"mira.glb")
        self.args = [str(self.project),"--ids","lead","--out",str(self.output)]

    def snapshot(self):
        return {p.relative_to(self.project):cast.sha(p) for p in self.project.rglob("*") if p.is_file()}

    def test_project_only_skips_catalog(self):
        with patch("cast.catalog",side_effect=AssertionError), patch("pair.verify_kate",side_effect=AssertionError):
            items = lineup.select(self.project,["lead"],[],["Анна"])
        self.assertEqual(items[0][1]["label"], "Анна")
        self.assertAlmostEqual(items[0][1]["height_m"],1.8,places=3)

    def test_invalid_input_does_not_render_or_overwrite(self):
        with patch("gd.render_stage",side_effect=AssertionError):
            for extra in (["--labels","А","Б"],["--ids","absent"],["--ids","lead","lead"],
                          ["--out",str(self.project/"local")],["--ids","../other"]):
                with self.assertRaises(ValueError):
                    lineup.main(self.args+extra)
            self.output.mkdir()
            with self.assertRaises(ValueError):
                lineup.main(self.args)
            altered = self.project/"cast/lead.glb"
            altered.write_bytes(altered.read_bytes()+b"x")
            with self.assertRaisesRegex(ValueError, "digest"):
                lineup.main(self.args+["--out",str(self.root/"blocked")])
        self.assertFalse((self.root/"blocked").exists())
        self.assertEqual(list(self.output.iterdir()),[])

    def test_kate_also_checks_catalog(self):
        with patch("cast.catalog",wraps=cast.catalog) as catalog, \
             patch("pair.verify_kate",side_effect=ValueError("Kate failed")):
            with self.assertRaisesRegex(ValueError,"Kate failed"):
                lineup.main(self.args+["--refs","kate"])
        catalog.assert_called_once()
        self.assertFalse(self.output.exists())

    def test_two_pages_have_exact_views_and_identical_scale(self):
        before = self.snapshot()
        sizes = set()
        def stills(job,project,spec,count):
            self.assertFalse(project.is_relative_to(self.project))
            self.assertEqual(spec["look"]["skin"], "source")
            self.assertNotIn("environment", spec)
            job.out.mkdir()
            for i,actor in enumerate(spec["actors"]):
                points = {p[0]:p[-1] for p in actor["path"]}
                # Later columns must not start turning before their front exposure.
                self.assertEqual([points[3*i+j] for j in range(3)],[0,-90,0])
                shots = spec["shots"][3*i:3*i+3]
                self.assertEqual(shots[0]["ortho"],shots[1]["ortho"])
                sizes.add((shots[0]["ortho"],shots[2]["ortho"]))
            for idx in job.at:
                pic = Image.new("RGB",(spec["width"],spec["height"]),"white")
                pic.putpixel((1, spec["height"]//2), (idx,13,27))
                pic.save(job.out/f"{idx:04d}.png")
            return dict(engine="fixture",warnings=[])
        with patch("gd.render_stage",side_effect=stills), patch("pair.verify_kate",wraps=pair.verify_kate) as kate:
            result = lineup.main(self.args+["--labels","Анна","--refs",*cast.REFS,"kate"])
        kate.assert_called_once()
        self.assertEqual(result["pages"],["lineup-01.png","lineup-02.png"])
        self.assertEqual(before,self.snapshot())
        self.assertEqual(len(sizes),1)
        self.assertGreaterEqual(lineup.WIDTH,300)
        pages = cast.read(self.output/"manifest.json")["pages"]
        self.assertEqual([len(p["models"]) for p in pages],[5,2])
        self.assertEqual(pages[1]["models"][-1]["label"],"Кейт")
        for page in pages:
            with Image.open(self.output/page["file"]) as sheet:
                for i,_ in enumerate(page["models"]):
                    for j in range(3):
                        x = lineup.LEFT+i*(lineup.WIDTH+lineup.GAP)
                        y = lineup.TOP+j*(lineup.HEIGHT+lineup.GAP)
                        h = lineup.HEIGHT if j<2 else lineup.FACE
                        self.assertEqual(sheet.getpixel((x+1,y+h//2)),(i*3+j,13,27))
        self.assertFalse(list(self.output.rglob("*.glb")))


if __name__ == "__main__":
    unittest.main()
