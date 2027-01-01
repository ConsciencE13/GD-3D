"""Каналы сходства: каждый реагирует на своё искажение, одинаковые кадры дают максимум."""
import contextlib
import csv
from fractions import Fraction as F
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import likeness as like
import reel
import reel_export

W, H = 192, 320
GRID = (4, 6)


def picture(i=0, seed=3):
    """Комната из плашек. Предмет движется с разной скоростью, общий сдвиг в нём не заметен."""
    rng = np.random.default_rng(seed)
    im = Image.new("RGB", (W*2, H*2), (150, 120, 95))
    d = ImageDraw.Draw(im)
    for _ in range(26):
        x, y, a, b = rng.integers((0, 0, 20, 20), (W*2, H*2, 130, 130))
        d.rectangle([x, y, x + a, y + b], fill=tuple(map(int, rng.integers(50, 190, 3))))
    x = 60 + 100*np.sin(i*.45)
    d.ellipse([x, 250, x + 130, 400], fill=(190, 60, 110))
    return np.asarray(im.filter(ImageFilter.GaussianBlur(1)).resize((W, H), Image.Resampling.BOX))


def scores(a, b, past=None, keep=None):
    keep = like.keep_map((W, H), None) if keep is None else keep
    a, b, *past = (like.features(v, keep) for v in (a, b, *(past or [])))
    return like.compare(a, b, keep, GRID, past or None)


def expose(a, ev):
    return (255*np.interp(like.LINEAR[a]*2**ev, like.LINEAR, np.arange(256)/255)).round().astype(np.uint8)


def film(path, images, size=(W, H), fps=24):
    with av.open(str(path), "w") as c:
        s = c.add_stream("libx264", rate=fps)
        s.codec_context.width, s.codec_context.height = size
        s.codec_context.pix_fmt = "yuv420p"
        s.codec_context.options = {"crf": "12", "preset": "ultrafast"}
        for i, a in enumerate(images):
            frame = av.VideoFrame.from_image(Image.fromarray(a).resize(size))
            frame.pts, frame.time_base = i, F(1, fps)
            c.mux(s.encode(frame))
        c.mux(s.encode())


class Channels(unittest.TestCase):
    def only(self, row, moved, quiet=97):
        """Просел хотя бы один из moved, остальные каналы остались у максимума."""
        for name, value in row["score"].items():
            if value is not None and name not in moved:
                self.assertGreater(value, quiet, name)
        self.assertIn(row["channel"], moved)

    def test_identity(self):
        a = picture(3)
        row = scores(a, a, [picture(2)]*2)
        for name, value in row["score"].items():
            self.assertAlmostEqual(value, 100, places=4, msg=name)
        self.assertLess(row["priority"], 1e-4)
        black = np.zeros_like(a)
        self.assertTrue(all(v == 100 for v in scores(black, black, [black]*2)["score"].values()))
        self.assertLess(scores(a, black)["score"]["edges"], 10)
        self.assertLess(scores(black, a)["score"]["edges"], 10)

    def test_shift_grows(self):
        a, edge, px = picture(), [], []
        for d in (1, 3, 8):
            row = scores(a, np.pad(a, ((0, 0), (d, 0), (0, 0)), mode="edge")[:, :W])
            self.only(row, {"edges", "structure"}, 90)
            edge.append(row["score"]["edges"])
            px.append(row["raw"]["edge_px"])
        self.assertTrue(98 > edge[0] > edge[1] + 3 > edge[2] + 6, edge)
        self.assertTrue(px[0] < px[1] < px[2], px)

    def test_exposure_and_hue(self):
        a = picture()
        row = scores(a, expose(a, -.5))
        self.only(row, {"exposure"})
        self.assertAlmostEqual(row["raw"]["ev"], -.5, delta=.05)
        # Поворот a/b при той же светлоте: меняем местами R и B, затем возвращаем яркость.
        b = like.LINEAR[a][..., ::-1]
        b = b*((like.LINEAR[a] @ like.XYZ[1])/(b @ like.XYZ[1]))[..., None]
        b = (255*np.interp(b, like.LINEAR, np.arange(256)/255)).round().astype(np.uint8)
        row = scores(a, b)
        self.only(row, {"palette"})
        self.assertLess(row["score"]["palette"], 70)

    def test_zone_mirror_and_mask(self):
        a = picture()
        b = a.copy()
        b[H//2:H*2//3, W//2:W*3//4] = 90     # клетка C4
        row = scores(a, b)
        self.assertEqual(row["zones"]["structure"], "C4")
        self.assertEqual(np.argwhere(row["raw"]["_cells"] < like.LOCAL).tolist(), [[3, 2]])
        self.assertEqual(row["zones"]["edges"], "C4")
        keep = like.keep_map((W, H), [[.5, .5, .75, .6667]])
        hidden = scores(a, b, keep=keep)
        self.assertTrue(all(v > 99.99 for v in hidden["score"].values() if v is not None), hidden["score"])
        self.only(scores(a, a[:, ::-1]), {"structure", "edges"})
        for mask in ([0, 0, 1, 1], [.5, 0, .2, 1], [-.1, 0, 1, 1]):
            with self.assertRaises(ValueError):
                like.keep_map((W, H), [mask])

    def test_delay_and_freeze(self):
        keep = like.keep_map((W, H), None)
        ref = [like.features(picture(i), keep) for i in range(26)]
        for late in (-2, 0, 1, 3):
            series, motion = [], []
            for i in range(4, 22):
                found = like.compare(ref[i], ref[i - late], keep, GRID, (ref[i - 1], ref[i - late - 1]))
                series.append(found["raw"]["_flow"])
                motion.append(found["score"]["motion"])
            self.assertEqual(like.lag(series)["frames"], late)
            self.assertEqual(np.median(motion) < 99, bool(late))
        # Рендер замирает на кадре 12: одиночный повтор назван отдельно и не роняет движение до нуля.
        take = [*ref[:12], ref[11], *ref[13:]]
        series, motion, trail = [], [], []
        for i in range(5, 20):
            found = like.compare(ref[i], take[i], keep, GRID, (ref[i - 1], take[i - 1]), trail)
            series.append(found["raw"]["_flow"])
            motion.append(found["score"]["motion"])
        source, render = like.held(series, 5)       # в крайних точках хода предмет и сам почти стоит
        self.assertEqual(set(render) - set(source), {12})
        self.assertTrue(40 < min(motion) < 90, motion)
        stuck = like.compare(ref[5], ref[5], keep, GRID, (ref[4], ref[5]))
        self.only(stuck, {"motion"})
        self.assertLess(stuck["raw"]["motion_ratio"], .8)


class Command(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ref = [picture(i) for i in range(6)] + [picture(i, 8) for i in range(6)]
        film(self.root/"ref.mp4", self.ref)
        self.run_tool(reel, "scan", "ref.mp4", "ledger", "--cuts", "6")

    def run_tool(self, tool, *args):
        out = io.StringIO()
        line = [str(self.root/a) if a.endswith(".mp4") or a.isidentifier() and a != "scan" else a for a in args]
        with contextlib.redirect_stdout(out), patch.object(sys, "argv", ["tool", *line]):
            self.assertFalse(tool.main())
        return out.getvalue()

    def test_report_before_and_sheets(self):
        bad = [a.copy() for a in self.ref]
        bad[8] = self.ref[2]
        film(self.root/"old.mp4", bad)
        better = [a.copy() for a in self.ref]
        better[:6] = [expose(a, -1) for a in better[:6]]
        film(self.root/"new.mp4", better, (W//2, H//2))      # черновик меньшего размера
        text = self.run_tool(like, "ref.mp4", "ledger", "new.mp4", "qa", "--before", "old.mp4", "--sheets", "--top", "3")
        self.assertIn("не оценка художественного качества", text)
        report = json.loads((self.root/"qa/likeness.json").read_bytes())
        self.assertEqual([report["worst"][0][k] for k in ("shot", "channel")], ["shot-001", "exposure"])
        self.assertEqual(report["change"]["better_frames"][0], 8)
        self.assertLess(report["change"]["worse_frames"][0], 6)
        self.assertEqual([s["out_exclusive"] for s in report["shots"]], [6, 12])
        self.assertNotIn("percent", json.dumps(report))
        with (self.root/"qa/frames.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 12)
        self.assertEqual([i for i, r in enumerate(rows) if not r["motion"]], [0, 6])   # начала планов
        self.assertLess(float(rows[2]["change_exposure"]), -10)
        pages = sorted((self.root/"qa/worst").glob("*.jpg"))
        self.assertEqual(len(pages), len(report["worst"]))
        with Image.open(pages[0]) as im:
            self.assertEqual(im.width, 4*(W + 6) - 6)
        with self.assertRaisesRegex(ValueError, "новую папку"):
            self.run_tool(like, "ref.mp4", "ledger", "new.mp4", "qa")

    def test_draft_take_encodes_and_measures(self):
        meta = json.loads((self.root/"ledger/timing.json").read_bytes())
        raw, note = self.root/"try.rgb", self.root/"try.rgb.json"
        size = (W//2, H//2)
        raw.write_bytes(b"".join(Image.fromarray(a).resize(size).tobytes() for a in self.ref))
        # Такую записку take.py render кладёт рядом с кадрами.
        good = dict(frames=list(range(12)), size=list(size), source_sha256=meta["sha256"], ready_for_encode=False)
        def encode(name, *extra, **row):
            note.write_text(json.dumps(dict(good, **row)), "utf-8")
            line = ["reel_export", "encode", str(self.root/"ledger"), str(raw), str(self.root/name), *extra]
            with patch.object(sys, "argv", line):
                return reel_export.main()
        with self.assertRaisesRegex(ValueError, "--draft"):
            encode("full.mp4")
        for row, message in ((dict(frames=[0, 1]), "все кадры"), (dict(source_sha256="0"*64), "другой разметке"),
                             (dict(size=[96, 96]), "Пропорции"), (dict(size=[384, 640]), "Черновик"),
                             (dict(size=[48, 80]), "Wrong RGB8")):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                encode("bad.mp4", "--draft", **row)
        self.assertFalse((self.root/"bad.mp4").exists())
        done = encode("draft.mp4", "--draft")
        self.assertEqual((done["size"], done["frames"], done["draft"]), (list(size), 12, True))
        self.run_tool(like, "ref.mp4", "ledger", "draft.mp4", "qa")
        report = json.loads((self.root/"qa/likeness.json").read_bytes())
        self.assertEqual(report["take"]["size"], list(size))
        self.assertGreater(report["score"]["structure"], 80)
        note.unlink()
        with self.assertRaisesRegex(ValueError, "try.rgb.json"):
            with patch.object(sys, "argv", ["reel_export", "encode", str(self.root/"ledger"), str(raw),
                                            str(self.root/"lost.mp4"), "--draft"]):
                reel_export.main()

    def test_excerpt_after_scan_start(self):
        self.run_tool(reel, "scan", "ref.mp4", "part", "--start", "2", "--cuts", "4")
        film(self.root/"take.mp4", self.ref[2:])
        self.run_tool(like, "ref.mp4", "part", "take.mp4", "qa", "--sheets", "--top", "2")
        report = json.loads((self.root/"qa/likeness.json").read_bytes())
        self.assertEqual((report["count"], [s["out_exclusive"] for s in report["shots"]]), (10, [4, 10]))
        self.assertGreater(min(report["score"].values()), 95)
        with (self.root/"qa/frames.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([(r["frame"], r["source_frame"]) for r in (rows[0], rows[-1])], [("0", "2"), ("9", "11")])
        with self.assertRaisesRegex(ValueError, "больше 10"):      # дубль с лишними кадрами начала
            self.run_tool(like, "ref.mp4", "part", "ref.mp4", "whole")

    def test_rejects_wrong_input(self):
        film(self.root/"short.mp4", self.ref[:-1])
        film(self.root/"long.mp4", [*self.ref, self.ref[-1]])
        film(self.root/"slow.mp4", self.ref, fps=25)
        film(self.root/"wide.mp4", self.ref, (320, 192))
        for name, message in (("short", "меньше 12"), ("long", "больше 12"), ("slow", "время кадра 1"),
                              ("wide", "пропорции")):
            with self.subTest(name), self.assertRaisesRegex(ValueError, message):
                self.run_tool(like, "ref.mp4", "ledger", f"{name}.mp4", name)
            self.assertFalse((self.root/name).exists())
        with self.assertRaisesRegex(ValueError, "не соответствует"):
            self.run_tool(like, "short.mp4", "ledger", "ref.mp4", "other")
        with self.assertRaisesRegex(ValueError, "mask-frames"):
            self.run_tool(like, "ref.mp4", "ledger", "ref.mp4", "span", "--mask-frames", "0", "3")

    def test_mask_span(self):
        logo = [a.copy() for a in self.ref]
        for a in logo[:6]:
            a[100:130, 40:150] = 255
        film(self.root/"logo.mp4", logo)
        mask = ["--mask-text", ".18", ".29", ".81", ".43"]
        for name, extra in (("none", []), ("part", mask + ["--mask-frames", "0", "6"]),
                            ("late", mask + ["--mask-frames", "6", "12"])):
            self.run_tool(like, "ref.mp4", "ledger", "logo.mp4", name, *extra)
        value = lambda name: json.loads((self.root/name/"likeness.json").read_bytes())["shots"][0]["score"]
        self.assertGreater(min(value("part").values()), 90)
        self.assertLess(min(value("none").values()), 90)
        self.assertEqual(value("none"), value("late"))


if __name__ == "__main__":
    unittest.main()
