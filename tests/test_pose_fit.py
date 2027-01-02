"""Поза по точкам: решатель возвращает известное движение, стопы не скользят, каналы принимает плеер."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import pose_fit as fit
import take

CAMERA = dict(pos=[0, 1.3, 4.2], aim=[0, .7, 0], fov=40)
DECK = dict(points=dict(nose=[0, .05, .95], tail=[0, .02, -.75], railL=[.25, 0, .1], railR=[-.25, 0, .1]),
            feet=dict(L=[0, .10, .22], R=[0, .10, -.42]))


def marks(keys, **extra):
    return dict(size=[720, 1280], camera=CAMERA, deck=DECK, keys=keys, **extra)


class PoseFit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """Точки рисует сама модель: правильный ответ известен."""
        rest, parents = fit.skeleton(None, None)
        frames, names = [0, 8, 16, 24], [*fit.POINTS, *DECK["points"]]
        blank = {str(f): dict(hipL=[.5, .5], hipR=[.5, .5], yaw=-90-10*k, deck_yaw=-80+8*k) for k, f in enumerate(frames)}
        source = fit.Model(rest, parents, marks(blank))
        x = source.start()
        x[:, fit.AT["legL"]], x[:, fit.AT["legR"]] = [-62, 14, 12], [-38, -12, -14]
        x[:, fit.AT["spine"]] = [[20+4*k, 0, 3] for k in range(4)]
        x[:, fit.AT["pos"]] = [[.05*k-.1, .60+.03*k, 0] for k in range(4)]
        # Стопы стоят не там, где сказано в marks: на 4 и 5 см в стороне. Решатель должен это найти.
        cls.spots = dict(L=np.array([.02, .10, .255]), R=np.array([-.02, .10, -.465]))
        x[:, fit.AT["deck_pos"]] = [[.05*k-.1, 0, 0] for k in range(4)]
        board = fit.spin(x[:, fit.AT["deck"]])
        for side in "LR":
            free = np.r_[np.arange(fit.SIZE)[fit.AT["leg"+side]], np.arange(fit.SIZE)[fit.AT["knee"+side]]]
            target = x[:, fit.AT["deck_pos"]]+board@cls.spots[side]
            for _ in range(60):
                miss = source.skeleton(x)[0]["Boot."+side]-target
                jac = np.stack([(source.skeleton(x+.01*(np.arange(fit.SIZE) == c))[0]["Boot."+side]-target-miss)/.01 for c in free], 2)
                for i in range(4):
                    x[i, free] -= jac[i].T@np.linalg.solve(jac[i]@jac[i].T+1e-7*np.eye(3), miss[i])
        at, turn, _ = source.skeleton(x)
        assert max(np.abs(at["Boot."+s]-x[:, fit.AT["deck_pos"]]-board@cls.spots[s]).max() for s in "LR") < .001, "эталон недостижим"
        points = source.body(at, turn)+[x[:, fit.AT["deck_pos"]]+board@np.array(v) for v in DECK["points"].values()]
        cls.truth = source.project(np.stack(points, 1))
        cls.source, cls.real = source, x
        keys = {str(f): dict({n: cls.truth[i, k].tolist() for k, n in enumerate(names) if (i+k) % 9}, yaw=-90-10*i, deck_yaw=-80+8*i)
                for i, f in enumerate(frames)}
        cls.model = fit.Model(rest, parents, marks(keys, range=[0, 26]))
        cls.x, cls.feet, _ = cls.model.solve()

    def test_points_and_contact(self):
        at, turn, _ = self.model.skeleton(self.x)
        board = fit.spin(self.x[:, fit.AT["deck"]])
        seen = self.model.project(np.stack(self.model.body(at, turn), 1))
        miss = np.linalg.norm((seen-self.truth[:, :len(fit.POINTS)])*[720, 1280], axis=2)
        self.assertLess(np.median(miss), 9)
        for k, side in enumerate("LR"):
            gap = np.linalg.norm(at["Boot."+side]-(self.x[:, fit.AT["deck_pos"]]+board@self.feet[k]), axis=1)
            self.assertLess(gap.max(), .010)
            self.assertLess(np.linalg.norm(self.feet[k]-self.spots[side]), .05)

    def test_head_is_marked_at_ear_level(self):
        at, turn, _ = self.source.skeleton(self.real)
        head = self.source.body(at, turn)[list(fit.POINTS).index("head")]
        np.testing.assert_allclose(np.linalg.norm(head-at["Head"], axis=1), fit.EAR, atol=1e-6)
        drawn = self.source.draw(self.real, at, turn, self.source.seen)[:, list(fit.POINTS).index("head")]      # это видит решатель
        np.testing.assert_allclose(drawn, self.source.project(head), atol=1e-9)
        self.assertGreater(np.linalg.norm((drawn-self.source.project(at["Head"]))*[720, 1280], axis=1).min(), 10)
        rest, parents = fit.skeleton(None, None)
        rest = dict(rest, **{"Eye.L": np.array([.03, .06, .07]), "Eye.R": np.array([-.03, .06, .07])})
        np.testing.assert_allclose(fit.Model(rest, parents, self.source.marks).ear, [0, .06, 0])     # высота глаз героя

    def test_face_follows_the_hint(self):
        """Одна точка поворот головы не задаёт: лицо ведут head_yaw и head_pitch, каждый ключ по желанию."""
        keys = json.loads(json.dumps(self.model.marks["keys"]))
        keys["8"].update(head_yaw=-45, head_pitch=5)
        keys["16"].update(head_yaw=-60)
        rest, parents = fit.skeleton(None, None)
        model = fit.Model(rest, parents, marks(keys))
        x, feet, _ = model.solve()
        at, turn, _ = model.skeleton(x)
        miss = np.abs(model.face_miss(turn, model.face))
        self.assertLess(miss.max(), 8)
        self.assertEqual(miss[[0, 3]].max(), 0)
        before = np.abs(model.face_miss(self.model.skeleton(self.x)[1], model.face))
        self.assertGreater(before[:, 0].max(), 25)
        np.testing.assert_array_equal(model.face[1:3, 2], 0)             # завал не задан: голова ровно
        angles = x[:, :fit.ANGLES]
        self.assertGreater(min((angles-fit.LOW).min(), (fit.HIGH-angles).min()), -4)
        seen = model.draw(x, at, turn, model.seen)[:, :len(fit.POINTS)]
        self.assertLess(np.median(np.linalg.norm((seen-self.truth[:, :len(fit.POINTS)])*[720, 1280], axis=2)), 9)
        # 179 и -179 рядом: через спину разница считается коротким путём
        back = {"Head": fit.spin(np.array([[179., 0, 0]]))}
        np.testing.assert_allclose(model.face_miss(back, np.array([-179., 0, 0])), [[-2, 0, 0]], atol=1e-6)

    def test_rail_may_be_marked_anywhere_along_the_edge(self):
        """На каждом ключе отмечено другое место края: наклон доски всё равно верный, промах считается до края."""
        names, spots = self.model.names, dict(railL=(3, 13, 6, 11), railR=(12, 5, 10, 4))
        keys = {}
        for i, f in enumerate(self.model.frames):
            keys[str(f)] = dict({n: self.truth[i, k].tolist() for k, n in enumerate(names)}, yaw=-90-10*i, deck_yaw=-80+8*i)
            for n, at in spots.items():
                where = self.source.deck_at(self.real[i:i+1], self.source.edges[n][at[i]])
                keys[str(f)][n] = self.source.project(where)[0].tolist()
        rest, parents = fit.skeleton(None, None)
        error = []
        for edges in (True, False):
            model = fit.Model(rest, parents, marks(keys))
            if not edges:
                model.edges = {}            # прежнее правило: край только в одной точке
            x, _, _ = model.solve()
            error.append(np.abs(x[:, fit.AT["deck"]]-self.real[:, fit.AT["deck"]]).max())
            if edges:
                at, turn, _ = model.skeleton(x)
                miss = np.linalg.norm((model.draw(x, at, turn, model.seen)-model.seen)*[720, 1280], axis=2)
                self.assertLess(miss[:, [names.index(n) for n in spots]].max(), 12)
        self.assertLess(error[0], 8)
        self.assertGreater(error[1], 1.5*error[0])

    def test_edge_passes_through_the_given_points(self):
        line = self.source.edges["railL"]
        self.assertLess(np.linalg.norm(line-DECK["points"]["railL"], axis=1).min(), 1e-9)
        self.assertTrue((np.diff(line[:, 2]) > 0).all())
        self.assertLessEqual(line[:, 0].max(), .25+1e-9)
        # На полпути к носу овал уже 0.866 от полной ширины, борт поднят на четверть подъёма носа. У концов край сходится.
        z = .1+.85/2
        self.assertAlmostEqual(np.interp(z, line[:, 2], line[:, 0]), .25*.866, delta=.006)
        self.assertAlmostEqual(np.interp(z, line[:, 2], line[:, 1]), .05/4, delta=.003)
        self.assertLess(line[[0, -1], 0].max(), .09)
        rest, parents = fit.skeleton(None, None)
        alone = dict(marks({"0": dict(hipL=[.5, .5], yaw=0, deck_yaw=0)}), deck=dict(DECK, points=dict(railL=[.25, 0, .1])))
        self.assertEqual(fit.Model(rest, parents, alone).edges, {})       # нет носа и хвоста: край остаётся точкой

    def test_joints_stay_human(self):
        angles = self.x[:, :fit.ANGLES]
        self.assertGreater((angles-fit.LOW).min(), -4)
        self.assertGreater((fit.HIGH-angles).min(), -4)
        self.assertGreater(angles[:, fit.AT["kneeL"]].min(), 0)

    def test_player_reads_the_result(self):
        doc = fit.staging(self.model, self.x, self.feet, "lead", "board")
        self.assertTrue(all(row["keys"][-1][0] == 26 for rows in doc["tracks"].values() for row in rows))
        for name, rows in doc["tracks"].items():
            kind = take.channel(name)
            self.assertIsNotNone(kind, name)
            self.assertIn(len(rows[0]["keys"][0])-1, kind[3], name)
        self.assertEqual(take.channel("lead.step.L_rot")[2], "step")

    def test_report_counts_edges_and_body(self):
        """Отчёт команды: край меряется до линии, медиана тела отдельно, стопы на опоре."""
        keys = json.loads(json.dumps(self.model.marks["keys"]))
        for i, f in enumerate(self.model.frames):
            keys[str(f)]["railL"] = self.source.project(self.source.deck_at(self.real[i:i+1], self.source.edges["railL"][(3, 13, 6, 11)[i]]))[0].tolist()
        with TemporaryDirectory() as root:
            root = Path(root)
            (root/"marks.json").write_text(json.dumps(marks(keys)), "utf-8")
            with patch.object(sys, "argv", ["pose_fit", str(root/"marks.json"), str(root/"out.json"), "--report", str(root/"fit.json")]):
                report = fit.main()
            self.assertEqual(json.loads((root/"fit.json").read_text("utf-8"))["names"], self.model.names)
        self.assertEqual(report["edges"], ["railL", "railR"])
        self.assertLess(report["by_point"]["railL"], 10)
        self.assertLess(report["body_px"], 9)
        self.assertLess(max(report["foot_gap_mm"]), 10)
        full = report["limb_ratio"]
        for row in keys.values():
            for name in ("neck", "kneeL", "kneeR"):
                row.pop(name, None)
        with TemporaryDirectory() as root:
            root = Path(root)
            (root/"marks.json").write_text(json.dumps(marks(keys)), "utf-8")
            with patch.object(sys, "argv", ["pose_fit", str(root/"marks.json"), str(root/"out.json"), "--report", str(root/"fit.json")]):
                report = fit.main()
            self.assertNotIn("NaN", (root/"fit.json").read_text("utf-8"))
        self.assertIsNone(report["limb_ratio"]["thigh"])        # Колен нет: длину бедра сверить не с чем.
        self.assertAlmostEqual(report["limb_ratio"]["torso"], full["torso"], delta=.1)

    def test_batch_equals_key_by_key(self):
        """Пачка строк с разными ключами даёт ровно те же невязки, что расчёт по одной."""
        model, n = self.model, len(self.model.frames)
        keys = np.repeat(np.arange(n), 3)
        rows = self.x[keys]+np.random.default_rng(1).normal(0, .03, (len(keys), fit.SIZE))
        feet = np.tile(self.feet, (len(keys), 1, 1))
        batch = model.residual(rows, feet, keys)
        single = np.concatenate([model.residual(rows[k:k+1], self.feet, i) for k, i in enumerate(keys)])
        np.testing.assert_allclose(batch, single, rtol=0, atol=1e-9)

    def test_bad_marks_are_refused(self):
        rest, parents = fit.skeleton(None, None)
        with self.assertRaisesRegex(ValueError, "points и feet"):
            fit.Model(rest, parents, dict(marks({}), deck={}))
        with self.assertRaisesRegex(ValueError, "Незнакомые поля.*rnage"):
            fit.Model(rest, parents, dict(marks({}), rnage=[0, 9]))
        with self.assertRaisesRegex(ValueError, "неизвестная точка"):
            fit.Model(rest, parents, marks({"0": dict(hipL=[.5, .5], yaw=0, deck_yaw=0, knee=[0, 0])}))
        for bad in ([420, 300], [.5, None], [.5], .5, [.5, float("nan")]):
            with self.subTest(bad), self.assertRaisesRegex(ValueError, "доли кадра"):
                fit.Model(rest, parents, marks({"12": dict(wristL=bad, yaw=0, deck_yaw=0)}))
        with self.assertRaisesRegex(ValueError, "yaw"):
            fit.Model(rest, parents, marks({"0": dict(hipL=[.5, .5], hipR=[.5, .5])}))


if __name__ == "__main__":
    unittest.main()
