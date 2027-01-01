"""Поза по точкам: решатель возвращает известное движение, стопы не скользят, каналы принимает плеер."""
from pathlib import Path
import sys
import unittest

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
        at, _, _ = source.skeleton(x)
        assert max(np.abs(at["Boot."+s]-x[:, fit.AT["deck_pos"]]-board@cls.spots[s]).max() for s in "LR") < .001, "эталон недостижим"
        points = [at[b] for b in fit.POINTS.values()]+[x[:, fit.AT["deck_pos"]]+board@np.array(v) for v in DECK["points"].values()]
        cls.truth = source.project(np.stack(points, 1))
        keys = {str(f): dict({n: cls.truth[i, k].tolist() for k, n in enumerate(names) if (i+k) % 9}, yaw=-90-10*i, deck_yaw=-80+8*i)
                for i, f in enumerate(frames)}
        cls.model = fit.Model(rest, parents, marks(keys, range=[0, 26]))
        cls.x, cls.feet, _ = cls.model.solve()

    def test_points_and_contact(self):
        at, _, _ = self.model.skeleton(self.x)
        board = fit.spin(self.x[:, fit.AT["deck"]])
        seen = self.model.project(np.stack([at[b] for b in fit.POINTS.values()], 1))
        miss = np.linalg.norm((seen-self.truth[:, :len(fit.POINTS)])*[720, 1280], axis=2)
        self.assertLess(np.median(miss), 9)
        for k, side in enumerate("LR"):
            gap = np.linalg.norm(at["Boot."+side]-(self.x[:, fit.AT["deck_pos"]]+board@self.feet[k]), axis=1)
            self.assertLess(gap.max(), .010)
            self.assertLess(np.linalg.norm(self.feet[k]-self.spots[side]), .05)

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

    def test_bad_marks_are_refused(self):
        rest, parents = fit.skeleton(None, None)
        with self.assertRaisesRegex(ValueError, "неизвестная точка"):
            fit.Model(rest, parents, marks({"0": dict(hipL=[.5, .5], yaw=0, deck_yaw=0, knee=[0, 0])}))
        with self.assertRaisesRegex(ValueError, "yaw"):
            fit.Model(rest, parents, marks({"0": dict(hipL=[.5, .5], hipR=[.5, .5])}))


if __name__ == "__main__":
    unittest.main()
