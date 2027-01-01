"""Regression checks on the native studio silhouettes and their mesh contract."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import cast
import native
import native_refs
import pair
import studio_body
import studio_costume


def section(parts, lo, hi, axis=0):
    positions = np.concatenate([part["positions"] for part in parts])
    band = (positions[:, 1] > lo) & (positions[:, 1] < hi)
    return float(np.ptp(positions[band, axis]))


class StudioBodyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Build directly from the calibrated sheet pair. The standard cut
        # uses the same input for a controlled comparison between presets.
        kate = pair.KATE
        files = tuple(kate/name for name in ("body.png", "head.png"))
        cls.marks = native_refs.measure(kate, [dict(role=path.stem, file=path.name,
                                                  sha256=cast.sha(path)) for path in files])
        cls.fixtures = {}
        for figure in studio_body.FIGURES:
            spec = deepcopy(cls.marks)
            studio_body.prepare(spec, figure)
            dress = spec["body"]["cut"] == "dress"
            spec["body"].update(sleeves="short", pants="long")
            spec["head"].update(sheet_relief=True, separate_locks=dress)
            report, trunk, coat, skull, face = pair.sheet_geometry(figure, *files, spec)
            if dress:
                native_refs.finish_portrait(trunk, coat, face, files[1])
            changed = deepcopy(trunk)
            studio_body.shape(changed, figure)
            cls.fixtures[figure] = (spec, trunk, changed, coat, skull, face, report)

    def test_shape_keeps_topology_and_binding(self):
        for figure, (spec, original, changed, *_) in self.fixtures.items():
            with self.subTest(figure=figure):
                self.assertEqual(len(original), len(changed))
                self.assertEqual(spec["head"]["front"], self.marks["head"]["front"])
                self.assertTrue(any(np.any(a["positions"] != b["positions"])
                                    for a, b in zip(original, changed, strict=True)))
                for before, after in zip(original, changed, strict=True):
                    for key in ("uv", "faces", "colors"):
                        np.testing.assert_array_equal(before[key], after[key])
                    self.assertEqual(before["weights"], after["weights"])
                    p, q = before["positions"], after["positions"]
                    self.assertTrue(np.isfinite(q).all())
                    fixed = (p[:, 1] >= 1.55) | (p[:, 1] < .084)
                    np.testing.assert_array_equal(q[fixed], p[fixed])
                    old, new = (np.diff(pos[before["faces"]], axis=1) for pos in (p, q))
                    old_n = np.cross(old[:, 0], old[:, 1])
                    new_n = np.cross(new[:, 0], new[:, 1])
                    nonzero = np.linalg.norm(old_n, axis=1) > 1.e-8
                    dot = (old_n*new_n).sum(axis=1)
                    self.assertTrue((dot[nonzero] > 0).all())

    def test_adjacent_dress_strips_share_deformed_edges(self):
        for figure in (name for name in self.fixtures if name.startswith("woman")):
            _, _, changed, coat, *_ = self.fixtures[figure]
            with self.subTest(figure=figure):
                dressed = deepcopy(changed)
                studio_costume.dress(dressed, coat, figure)
                for trunk in (changed, dressed):
                    for lower, upper in zip(trunk[0:19], trunk[1:20], strict=True):
                        for side in (0, 42):
                            np.testing.assert_allclose(lower["positions"][side+21:side+42],
                                                       upper["positions"][side:side+21], atol=1.e-7)

    def test_presets_have_distinct_anatomy(self):
        def band(figure, lo, hi, axis=0):
            changed = self.fixtures[figure][2]
            return section(changed[:20 if figure.startswith("woman") else 1], lo, hi, axis)

        self.assertLess(band("woman_slim", 1.06, 1.14), band("woman", 1.06, 1.14))
        self.assertGreater(band("woman_athletic", 1.34, 1.454), band("woman", 1.34, 1.454))
        self.assertGreater(band("woman_full", 1.06, 1.14, 2), band("woman", 1.06, 1.14, 2))
        self.assertGreater(band("man_broad", 1.34, 1.46), band("man", 1.34, 1.46)+.04)
        self.assertGreater(band("man_muscular", 1.23, 1.31), band("man_broad", 1.23, 1.31))
        self.assertGreater(band("man_full", 1.065, 1.145), band("man_broad", 1.065, 1.145))

    def test_native_seed_uses_original_rig_and_reel(self):
        for figure in ("woman", "man_broad"):
            spec, _, trunk, coat, skull, face, report = self.fixtures[figure]
            with self.subTest(figure=figure), tempfile.TemporaryDirectory() as folder:
                seed = Path(folder)/"base.gdseed"
                meta = native.write_geometry(seed, spec, deepcopy(trunk), coat, report["body_fit"],
                                             deepcopy(skull), face, report["head_fit"])
                self.assertEqual(meta["rig_sha256"], pair.RIG_SHA256)
                self.assertEqual(len(meta["names"]), 32)
                self.assertEqual(meta["clips"], list(cast.CLIPS))
                take = native.reel(figure, meta["scale"])
                self.assertEqual((take["duration"], take["fps"], take["actors"][0]["id"]), (12, 30, "lead"))


if __name__ == "__main__":
    unittest.main()
