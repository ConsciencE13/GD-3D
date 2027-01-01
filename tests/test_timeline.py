"""Regression checks for preview samples and the 0-based Godot shot report."""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import timeline


def scene(at, fps=24):
    return dict(fps=fps, shots=[{"at": 0.0}, {"at": at}], actors=[])


def pose(t, shot):
    return dict(t=t, shot=shot, actors={})


class PreviewTests(unittest.TestCase):
    def test_sides_of_cut_agree_with_player(self):
        for fps in [24, 25, 30, 60, 100]:
            for i in (1, 7, 19, fps, fps + 5):
                edge = i / fps
                for at in (math.nextafter(edge, 0), edge, math.nextafter(edge, math.inf),
                           edge + 0.000000001):
                    with self.subTest(fps=fps, cut=at):
                        count = fps * 2
                        start = next(k for k in range(count) if k / fps >= at)
                        times = timeline.board(scene(at, fps), count)
                        expected = {0, start // 2, start-1, start, (start+count)//2, count-1}
                        self.assertEqual(times, [k/fps for k in sorted(expected)])

    def test_regression_24_25(self):
        times = timeline.board(scene(1.000000001), 48)
        self.assertEqual([round(t*24) for t in times], [0, 12, 24, 25, 36, 47])

    def test_short_shots_and_exclusive_end(self):
        s = scene(1)
        s['shots'].append({'at': 1.000000001})
        self.assertIn(1, timeline.board(s, 48))
        with self.assertRaisesRegex(ValueError, "shorter"):
            timeline.board(scene(47/24+0.000000001), 48)

    def test_clip_transition(self):
        s = scene(0.5)
        s["actors"] = [dict(clips=[dict(at=0), dict(at=1.000000001)])]
        self.assertIn(25/24, timeline.board(s, 48))

    def test_validate_each_reported_shot(self):
        s = scene(1.000000001)
        times = [25/24, 1, 0, 1.000000001, 1]
        shots = [1, 0, 0, 1, 0]
        rows = [pose(t, shot) for t, shot in zip(times, shots)]
        self.assertEqual(timeline.review(s, rows, times), [])
        rows[0]['shot'] = 0
        with self.assertRaisesRegex(ValueError, "shot"):
            timeline.review(s, rows, times)

    def test_invalid_indices_are_not_coerced(self):
        for value in (1, -1, 3, True, False, 0.25, '0', None):
            with self.subTest(shot=value), self.assertRaisesRegex(ValueError, 'shot'):
                timeline.review(scene(0.5), [pose(0, value)], [0])
        with self.assertRaisesRegex(ValueError, 'shot'):
            timeline.review(scene(0.5), [dict(t=0, actors={})], [0])

    def test_existing_time_checks(self):
        with self.assertRaisesRegex(ValueError, 'drift'):
            timeline.review(scene(0.5), [pose(0.1, 0)], [0])
        with self.assertRaisesRegex(ValueError, 'Incomplete'):
            timeline.review(scene(0.5), [], [0])


if __name__ == '__main__':
    unittest.main()
