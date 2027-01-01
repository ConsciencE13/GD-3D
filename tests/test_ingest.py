"""Вход задания: ссылка, копия, измерения планов, звук и список незаполненного."""
import contextlib
from fractions import Fraction
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import av
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ingest


def clip(path, images, stamps=None, rotation=0, clicks=None, lead=0):
    """24 кадра/с, синтетика. lead сдвигает видео относительно звука в кадрах."""
    with av.open(str(path), "w") as box:
        video = box.add_stream("libx264", rate=24, options={"crf": "12"})
        code = video.codec_context
        code.width, code.height = images[0].size
        code.pix_fmt = "yuv420p"
        if rotation:
            video.set_display_rotation(rotation)
        track = None
        if clicks is not None:
            track = box.add_stream("aac", rate=44100)
            track.codec_context.layout = "mono"
        for i, image in enumerate(images):
            frame = av.VideoFrame.from_image(image)
            frame.pts, frame.time_base = (stamps[i] if stamps else i) + lead, Fraction(1, 24)
            box.mux(video.encode(frame))
        box.mux(video.encode())
        if track:
            t = np.arange((len(images) + lead) * 44100 // 24) / 44100
            pcm = sum((t >= c) * np.exp(-40 * np.clip(t - c, 0, 9)) * np.sin(600 * (t - c)) for c in clicks)
            audio = av.AudioFrame.from_ndarray((pcm[None] * 20000).astype(np.int16), format="s16", layout="mono")
            audio.pts, audio.time_base, audio.sample_rate = 0, Fraction(1, 44100), 44100
            box.mux(track.encode(audio))
            box.mux(track.encode())


def run(*args):
    text = io.StringIO()
    with contextlib.redirect_stdout(text):
        code = ingest.main(list(map(str, args)))
    return code, text.getvalue()


class Ingest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def test_link_is_only_metadata(self):
        for text in ("https://www.instagram.com/reel/DhNn1_y-GoK/?avpt=x&igsh=abc", "instagram.com/reels/DhNn1_y-GoK",
                     "http://m.instagram.com/some.user/reel/DhNn1_y-GoK/#top"):
            self.assertEqual(ingest.link(text)["url"], "https://www.instagram.com/reel/DhNn1_y-GoK/")
        self.assertEqual(ingest.link("https://instagram.com/p/ABCDE12/?utm_source=x&igsh=1"),
                         dict(url="https://www.instagram.com/p/ABCDE12/", kind="p", code="ABCDE12",
                              dropped=["igsh", "utm_source"]))
        self.assertIsNone(ingest.link("https://www.instagram.com/share/reel/BAabc_123")["code"])
        for bad in ("https://instagram.com.evil.com/reel/ABCDE12", "https://evil.com/reel/ABCDE12",
                    "https://www.instagram.com@evil.com/reel/ABCDE12", "ftp://instagram.com/reel/ABCDE12",
                    "https://www.instagram.com/some.user/", "https://www.instagram.com/reel/", "reel"):
            with self.subTest(bad), self.assertRaises(ValueError):
                ingest.link(bad)

    def test_sound_gap_is_reported(self):
        source, out = self.root / "gap.mp4", self.root / "job"
        with av.open(str(source), "w") as box:
            video = box.add_stream("libx264", rate=24)
            video.codec_context.width, video.codec_context.height, video.codec_context.pix_fmt = 64, 96, "yuv420p"
            track = box.add_stream("aac", rate=48000)
            track.codec_context.layout = "mono"
            for i in range(48):
                frame = av.VideoFrame.from_image(Image.new("RGB", (64, 96), "teal"))
                frame.pts, frame.time_base = i, Fraction(1, 24)
                box.mux(video.encode(frame))
            box.mux(video.encode())
            tone = (np.sin(np.arange(1024) * .1) * 8000).astype(np.int16)
            for n in range(70):
                audio = av.AudioFrame.from_ndarray(tone[None], format="s16", layout="mono")
                audio.pts = n * 1024 + (12000 if n >= 40 else 0)    # четверть секунды без отсчётов
                audio.time_base, audio.sample_rate = Fraction(1, 48000), 48000
                box.mux(track.encode(audio))
            box.mux(track.encode())
        run(source, out, "--cuts")
        doc = json.loads((out / "reference.json").read_bytes())
        self.assertEqual(len(doc["audio"]["gaps"]), 1)
        begin, end = doc["audio"]["gaps"][0]
        self.assertAlmostEqual(end - begin, .25, delta=.05)
        self.assertTrue(any("разрывы" in w for w in doc["warnings"]))

    def test_tiktok_and_youtube_links(self):
        cases = {
            "https://www.tiktok.com/@some.user/video/7301234567890123456?is_from_webapp=1&sender_device=pc":
                ("https://www.tiktok.com/@some.user/video/7301234567890123456", "video", "7301234567890123456",
                 ["is_from_webapp", "sender_device"]),
            "tiktok.com/@u_1/video/7301234567890123456/":
                ("https://www.tiktok.com/@u_1/video/7301234567890123456", "video", "7301234567890123456", []),
            "https://vm.tiktok.com/ZMhAbCd12/": ("https://vm.tiktok.com/ZMhAbCd12/", "share", None, []),
            "https://www.tiktok.com/t/ZTRabc123/": ("https://www.tiktok.com/t/ZTRabc123/", "share", None, []),
            "https://youtube.com/shorts/dQw4w9WgXcQ?feature=share":
                ("https://www.youtube.com/shorts/dQw4w9WgXcQ", "short", "dQw4w9WgXcQ", ["feature"]),
            "https://m.youtube.com/watch?v=dQw4w9WgXcQ&t=12s":
                ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "video", "dQw4w9WgXcQ", ["t"]),
            "https://youtu.be/dQw4w9WgXcQ?si=abc":
                ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "video", "dQw4w9WgXcQ", ["si"]),
        }
        schema = json.loads(ingest.SCHEMA.read_bytes())["properties"]["link"]
        for text, (url, kind, code, dropped) in cases.items():
            with self.subTest(text):
                post = ingest.link(text)
                self.assertEqual(post, dict(url=url, kind=kind, code=code, dropped=dropped))
                ingest.Draft202012Validator(schema).validate(post)
        for bad in ("https://tiktok.com.evil.com/@u/video/7301234567890123456", "https://www.tiktok.com/@u",
                    "https://www.tiktok.com/@u/photo/7301234567890123456", "https://youtube.com/@channel",
                    "https://www.youtube.com/watch?list=abc", "https://youtu.be/short", "https://youtube.com@evil.com/shorts/dQw4w9WgXcQ",
                    "https://vimeo.com/123456789"):
            with self.subTest(bad), self.assertRaises(ValueError):
                ingest.link(bad)
        good = self.root / "one.mp4"
        clip(good, [Image.new("RGB", (64, 96), "teal")] * 24)
        for url in ("tiktok.com/@u/video/7301234567890123456", "youtu.be/dQw4w9WgXcQ"):
            with self.subTest(url), self.assertRaisesRegex(ValueError, "Нужен локальный MP4"):
                run(url, self.root / "job")
        self.assertEqual(run(good, self.root / "job", "--link", "https://youtube.com/shorts/dQw4w9WgXcQ")[0], 0)
        self.assertIn("youtube.com/shorts/dQw4w9WgXcQ", (self.root / "job/BREAKDOWN.md").read_text("utf-8"))
        self.assertEqual(run(good, self.root / "shared", "--link", "vm.tiktok.com/ZMhAbCd12")[0], 0)
        doc = json.loads((self.root / "shared/reference.json").read_bytes())
        self.assertTrue(any("Короткая ссылка" in w for w in doc["warnings"]))

    def test_refuses_without_local_file(self):
        url = "https://www.instagram.com/reel/ABCDE12/"
        for args in ([], ["--link", url], [url, self.root / "job"], [self.root / "no.mp4", self.root / "job"]):
            with self.subTest(args), self.assertRaisesRegex(ValueError, "Нужен локальный MP4"):
                run(*args)
        good = self.root / "one.mp4"
        clip(good, [Image.new("RGB", (64, 96), "teal")] * 24)
        with self.assertRaisesRegex(ValueError, "вне репозитория"):
            run(good, ingest.ROOT / "job")
        broken = self.root / "broken.mp4"
        for data in (b"", b"not a video" * 99, good.read_bytes()[:-400]):
            broken.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "повреждён"):
                run(broken, self.root / "job")
        # После отказа не остаётся ни готовой, ни временной папки.
        self.assertEqual({p.name for p in self.root.iterdir()}, {"one.mp4", "broken.mp4"})

    def test_job_from_cfr_with_sound(self):
        source, out = self.root / "Мой рилс.MP4", self.root / "job"
        red, blue = (Image.new("RGB", (64, 96), c) for c in ("#c03020", "#2040b0"))
        # Видео начинается через 6/24 с после звука, поэтому смещение отрицательное.
        clip(source, [red] * 30 + [blue] * 18, clicks=[.75, 1.75], lead=6)
        self.assertEqual(run(source, out, "--link", "instagram.com/reel/ABCDE12?igsh=1")[0], 0)
        doc = json.loads((out / "reference.json").read_bytes())
        self.assertEqual((doc["link"]["code"], doc["source"]["name"]), ("ABCDE12", source.name))
        self.assertEqual((out / doc["source"]["file"]).read_bytes(), source.read_bytes())
        self.assertEqual(doc["video"]["cadence"]["kind"], "cfr")
        self.assertAlmostEqual(doc["audio"]["offset_s"], -.25, places=3)
        hits = [o for o in doc["audio"]["onsets"] if o["strength"] > .5]
        self.assertEqual(len(hits), 2)
        for hit, t in zip(hits, (.5, 1.5)):
            self.assertAlmostEqual(hit["t"], t, delta=.03)
        self.assertTrue(any(a < 1 < b for a, b in doc["audio"]["silence"]))
        first, second = (c["measured"] for c in doc["shots"])
        self.assertEqual((first["in"], first["out_exclusive"], second["out_exclusive"]), (0, 30, 48))
        for shot, want in ((first, (192, 48, 32)), (second, (32, 64, 176))):
            got = bytes.fromhex(shot["palette"][0]["hex"][1:])
            self.assertLess(max(abs(a - b) for a, b in zip(got, want)), 6)
        for name in ("frames/00029.jpg", "frames/00030.jpg", "cuts/00030.jpg", "palette.png",
                     "ledger/sheets/00000-00023.jpg"):
            self.assertTrue((out / name).is_file(), name)
        code, text = run("check", out)
        self.assertEqual(code, 2)
        self.assertIn("склейки не подтверждены", text)
        self.assertIn("shot-002: framing, action, left_hand", text)
        with self.assertRaisesRegex(ValueError, "уже существует"):
            run(source, out)

        # Повтор с проверенной склейкой, заполнение и обнаружение подмены.
        out = self.root / "checked"
        run(source, out, "--cuts", 30)
        path = out / "reference.json"
        doc = json.loads(path.read_bytes())
        for card in doc["shots"]:
            card["observed"] = dict.fromkeys(ingest.FIELDS, "нет")
            card["observed"]["frames_seen"] = [card["measured"]["in"]]
        doc["shots"][1]["observed"]["gaze"] = "  "
        path.write_text(json.dumps(doc), "utf-8")
        code, text = run("check", out)
        self.assertEqual((code, "Не заполнено: shot-002: gaze\n" in text), (2, True))
        doc["shots"][1]["observed"]["gaze"] = "в объектив | вниз"
        path.write_text(json.dumps(doc), "utf-8")
        self.assertEqual(run("check", out, "--md")[0], 0)
        page = out / "BREAKDOWN.md"
        self.assertIn("в объектив \\| вниз", page.read_text("utf-8"))
        page.write_text(page.read_text("utf-8").replace("объектив", "пол"), "utf-8")
        with self.assertRaisesRegex(ValueError, "вручную"):
            run("check", out, "--md")
        doc["shots"][1]["observed"]["frames_seen"] = [3]
        path.write_text(json.dumps(doc), "utf-8")
        self.assertIn("вне плана", run("check", out)[1])
        copied = out / doc["source"]["file"]
        copied.write_bytes(copied.read_bytes() + b"x")
        code, text = run("check", out)
        self.assertEqual((code, "SHA-256" in text), (1, True))

    def test_rotated_vfr_silent_with_repeats(self):
        source, out = self.root / "phone.mp4", self.root / "job"
        rng = np.random.default_rng(3)
        noise = Image.fromarray(rng.integers(0, 255, (90, 200, 3), np.uint8)).resize((400, 180))
        images = [noise.crop((8 * k, 0, 8 * k + 160, 96)) for k in range(24) for _ in range(1 + (k % 4 == 3))]
        stamps = [i + (i >= 10) for i in range(len(images))]
        clip(source, images, stamps, rotation=90)
        run(source, out, "--start", 1, "--stop", 29, "--cuts")
        doc = json.loads((out / "reference.json").read_bytes())
        video, shot = doc["video"], doc["shots"][0]["measured"]
        self.assertEqual((video["cadence"]["kind"], video["rotation"], doc["audio"]), ("vfr", 90, {"present": False}))
        self.assertEqual((video["size"], video["display_size"]), ([160, 96], [96, 160]))
        with Image.open(out / "frames/00000.jpg") as image:
            self.assertEqual(image.size, (96, 160))
        self.assertEqual((shot["still_frames"], shot["repeat_period"]), ([3, 8, 13, 18, 23], 5))
        self.assertTrue(any("поворот" in w and "shotmap.py bake" in w for w in doc["warnings"]))
        self.assertTrue(any("Переменная частота" in w for w in doc["warnings"]))

    def test_measurements(self):
        def meta(pts, end):
            return dict(pts=list(map(str, pts)), duration=str(end), fps="VFR")
        # 30 кадр/с в метках по 1 мс остаётся постоянной частотой с округлением.
        rounded = [Fraction(round(i * 1000 / 30), 1000) for i in range(60)]
        self.assertEqual(ingest.cadence(meta(rounded, 2), Fraction(1, 1000))["kind"], "cfr_rounded")
        gap = [t + Fraction(i >= 30, 30) for i, t in enumerate(rounded)]
        self.assertEqual(ingest.cadence(meta(gap, 3), Fraction(1, 1000))["kind"], "vfr")
        self.assertEqual(ingest.onsets(np.zeros(24000, np.float32), [0]), [])
        tone = .3 * np.sin(np.arange(48000) * .115).astype(np.float32)
        self.assertEqual(ingest.onsets(tone, [0]), [])
        rgb = np.repeat([[1, 1, 1], [0, 0, 0], [1, 0, 0]], [60, 30, 10], axis=0).astype(float)
        self.assertEqual(ingest.dominant(rgb), [dict(hex="#ffffff", share=.6), dict(hex="#000000", share=.3),
                                                dict(hex="#ff0000", share=.1)])
        self.assertEqual([ingest.reel.period(r) for r in ([1, 2, 3, 4], [3, 8, 13], [5], [])], [None, 5, None, None])


if __name__ == "__main__":
    unittest.main()
