from pathlib import Path
import json, sys, tempfile, unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))
import numpy as np
import cast, gd, rig, toon, toon_mesh as m


class Toon(unittest.TestCase):
    def test_missing_project_is_explained(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaisesRegex(ValueError, "проект"):
            toon.build(Path(d)/"нет", "em", "clay")

    def test_surface_is_closed_and_outward(self):
        p,n,f = m.surface(lambda q: m.ellipsoid(q,(0,0,0),np.array([.1,.1,.1])),(-.15,)*3,(.15,)*3,.012)
        edges = np.sort(f[:,[0,1,1,2,2,0]].reshape(-1,2),axis=1)
        self.assertEqual(set(np.unique(edges,axis=0,return_counts=True)[1]),{2})
        self.assertLess(abs(np.linalg.norm(p,axis=1)-.1).max(),1e-6)
        self.assertTrue((np.einsum("ij,ij->i",np.cross(p[f[:,1]]-p[f[:,0]],p[f[:,2]]-p[f[:,0]]),p[f[:,0]])>0).all())

    def test_snap_curve(self):
        v = [toon.snap(i/6) for i in range(12)]
        steps = np.diff(v)
        self.assertIn(int(steps.argmax())+1,(2,3))
        self.assertTrue(1.02<max(v)<1.12)
        self.assertEqual(v[9:],[1.,1.,1.])

    def test_recipe_and_play_rejections(self):
        for own in ({"colours":{}},{"colors":{"skin":"red"}},{"face":{"mouth_w":9}},{"hair":{"kind":"wig"}},{"body":{"leg":float("nan")}}):
            with self.subTest(own=own), self.assertRaises(ValueError):
                toon.recipe("clay",own)
        self.assertEqual(toon.recipe("clay",{"hair":{"kind":"balls"}})["hair"]["kind"],"balls")
        take = dict(actors=[dict(id="lead",cast="hero")],duration=2.,fps=30)
        demo = cast.read(toon.ASSETS/"demo_play.json")
        row = toon.compile_play(demo,take)["roles"]["lead"]
        self.assertEqual({k[3:].index(max(k[3:])) for k in row["mouth"]},set(range(6)))
        for bad in ({"blink":[1,.5]},{"mouth":[[0,"oops"]]},{"snap":[{"at":0,"bones":{"Tail":[0,0,0]}}]},{"gaze":[[3,0,0]]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                toon.compile_play({"version":1,"roles":{"lead":bad}},take)

    def test_hook_is_idempotent(self):
        text = (cast.HOME/"assets/template/film.gd").read_text("utf8")
        once = toon.wired(text)
        self.assertEqual(toon.wired(once),once)
        with self.assertRaises(ValueError):
            toon.wired("extends Node")

    def test_build_registers_full_rig(self):
        with tempfile.TemporaryDirectory() as root:
            project = Path(root).resolve()/"film"
            gd.init_project(project,type("A",(),dict(set="empty",ref=None))(),{})
            for style in toon.STYLES:
                toon.build(project,style+"_hero",style,step=.012)
                self.assertEqual(rig.inspect(project/f"cast/{style}_hero.glb")["weighted_joints"],32)
                book = json.loads((project/f"toon/{style}_hero.json").read_text("utf8"))
                self.assertEqual(set(book["hole"]),set(m.SHAPES))
                for mesh in book["meshes"].values():
                    self.assertEqual(mesh["p"][1],mesh["n"][1])
            with self.assertRaisesRegex(ValueError,"ID занят"):
                toon.build(project,"clay_hero","clay",step=.012)


if __name__ == "__main__":
    unittest.main()
