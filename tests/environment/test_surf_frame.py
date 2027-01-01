"""Эталонные кадры серфа: вид площадки не меняется незаметно. GD_SURF_TEST=1 сверяет, GD_SURF_TEST=update переписывает эталон."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/"scripts"), str(ROOT/"tests/environment")]
import take
import test_surf

MODE = os.getenv("GD_SURF_TEST", "")
GOLD = Path(__file__).with_name("surf_frame.png")
FRAMES = [0, 30, 60]


def loss(a, b):
    """Средняя разница и доля заметно других точек. Видеокарты расходятся на единицы, правка картинки на десятки."""
    import numpy as np
    gap = abs(np.asarray(a).astype(int)-np.asarray(b).astype(int)).max(2)
    return gap.mean(), (gap > 16).mean()


class Frame(unittest.TestCase):
    def test_measure_sees_a_small_change(self):
        from PIL import Image, ImageChops
        gold = Image.open(GOLD).convert("RGB")
        self.assertEqual(gold.size, (180*len(FRAMES), 320))
        self.assertEqual(loss(gold, gold), (0, 0))
        mean, share = loss(gold, ImageChops.offset(gold, 2, 0))     # Сдвиг на 2 точки уже не проходит.
        self.assertTrue(mean > 2 or share > .02, (mean, share))

    @unittest.skipUnless(MODE, "GD_SURF_TEST=1 и Godot")
    def test_surf_looks_the_same(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            path = test_surf.project(Path(tmp).resolve()/"scene")
            take.render(path, path.parent/"run.rgb", [str(f) for f in FRAMES], None, path.parent/"png")
            sheet = Image.new("RGB", (180*len(FRAMES), 320))
            for k, f in enumerate(FRAMES):
                with Image.open(path.parent/f"png/{f:05d}.png") as frame:
                    sheet.paste(frame.convert("RGB"), (180*k, 0))
        if MODE == "update":
            sheet.save(GOLD, optimize=True)
        with Image.open(GOLD) as gold:
            for k, f in enumerate(FRAMES):
                box = (180*k, 0, 180*k+180, 320)
                mean, share = loss(gold.convert("RGB").crop(box), sheet.crop(box))
                self.assertLess(mean, 2, f"кадр {f}")
                self.assertLess(share, .02, f"кадр {f}")


if __name__ == "__main__":
    unittest.main()
