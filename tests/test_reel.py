"""Покадровый разбор, поворот VFR и контроль сравнения."""
import argparse
import contextlib
import csv
import io
from fractions import Fraction
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import av
import numpy as np
from PIL import Image


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "reel.py"
sys.path.insert(0, str(SCRIPT.parent))
import reel


def clip(path, frames=6, value=0):
    with av.open(str(path), "w") as container:
        video = container.add_stream("libx264", rate=24)
        video.codec_context.width = video.codec_context.height = 64
        video.codec_context.pix_fmt = "yuv420p"
        pcm = container.add_stream("pcm_s16le", rate=48000)
        pcm.codec_context.layout = "mono"
        for i in range(frames):
            frame = av.VideoFrame.from_image(Image.new("RGB", (64, 64), "teal"))
            frame.pts, frame.time_base = i, Fraction(1, 24)
            container.mux(video.encode(frame))
            samples = np.full((1, 2000), value, dtype=np.int16)
            audio = av.AudioFrame.from_ndarray(samples, format="s16", layout="mono")
            audio.pts, audio.time_base, audio.sample_rate = i * 2000, Fraction(1, 48000), 48000
            container.mux(pcm.encode(audio))
        container.mux(video.encode())
        container.mux(pcm.encode())


def film(path, images, pts=None, unit=Fraction(1, 24), tag=None, rate=24):
    """Ролик без звука. pts в единицах unit, tag — номер матрицы цвета."""
    with av.open(str(path), "w", options={"video_track_timescale": str(unit.denominator), "movflags": "+faststart"}) as box:
        video = box.add_stream("libx264", rate=rate, options={"crf": "8"})
        code = video.codec_context
        code.width, code.height = images[0].size
        code.pix_fmt, code.time_base = "yuv420p", unit
        if tag:
            code.colorspace, code.color_range = tag, 1
        for i, image in enumerate(images):
            frame = av.VideoFrame.from_image(image)
            frame = frame.reformat(format="yuv420p", dst_colorspace="ITU709", dst_color_range="MPEG")
            frame.pts, frame.time_base = pts[i] if pts else i, unit
            box.mux(video.encode(frame))
        box.mux(video.encode())


def call(*args):
    done = subprocess.run([sys.executable, "-B", SCRIPT, *map(str, args)], capture_output=True, encoding="utf-8")
    return done.returncode, done.stdout + done.stderr


class ReelTest(unittest.TestCase):
    def test_audio_and_pairs(self):
        with TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp)
            source, changed = root / "source.mov", root / "changed.mov"
            ledger, review = root / "ledger", root / "review"
            clip(source)
            clip(changed, value=5)
            args = argparse.Namespace(source=source, out=ledger, start=0, stop=None,
                                      seconds=Fraction(1, 4), cuts=[], threshold=24, sheets=False)
            reel.scan(args)
            args = argparse.Namespace(source=source, ledger=ledger, render=source, out=review,
                                      audio=True, strict_dark=False, threshold=None, sheets=True)
            self.assertEqual(reel.audit(args), 0)
            report = json.loads((review / "audit.json").read_bytes())
            self.assertEqual(report["pcm"]["source"]["samples"], 12000)
            self.assertEqual(report["visual_review"], "pending")
            # Частичный сэмпл у каждой границы окна не округляем до целого кадра.
            partial = reel.pcm_signature(source, {"video_origin": "1/96000", "duration": "1/30000"})
            self.assertEqual((partial["samples"], partial["first_pts"]), (2, "1/96000"))
            self.assertTrue((review / "pairs" / "00000-00005.jpg").is_file())
            self.assertEqual(report["static_shots"], [0])
            args.render, args.out = changed, root / "mismatch"
            self.assertEqual(reel.audit(args), 1)
            self.assertEqual(json.loads((args.out / "audit.json").read_bytes())["errors"], ["pcm"])
            args.source, args.out = changed, root / "alien"
            with self.assertRaisesRegex(ValueError, "Исходник"):
                reel.audit(args)

    def test_status_speaks_about_time_only(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, other = root / "source.mp4", root / "other.mp4"
            film(source, [Image.new("RGB", (64, 64), "teal")] * 6)
            film(other, [Image.new("RGB", (64, 64), "red")] * 6)
            self.assertEqual(call("scan", source, root / "ledger", "--cuts")[0], 0)
            code, text = call("audit", source, root / "ledger", other, root / "qa")
            report = json.loads((root / "qa/audit.json").read_bytes())
            # Чужая картинка с верным временем: код прежний, обещания сходства нет.
            self.assertEqual((code, report["timing_status"], report["picture"]), (0, "timing_matched", "not_compared"))
            self.assertIn("картинка не сравнивалась", text)

    def test_cut_between_similar_shots(self):
        calm = [3.5, 2.9, 3.2, 3.6, 3.1, 2.8, 3.4]
        found = lambda rows, threshold=24: reel.edges({"difference": [0, *rows]}, threshold)
        # Похожие тёплые планы: скачок ниже порога, но в разы выше соседних шагов.
        self.assertEqual(found([*calm, 23.4, *calm]), [8])
        self.assertEqual(found([*calm, 9.5, *calm]), [])
        self.assertEqual(found([*calm, 23.4, *calm], 255), [])
        # Вспышка на кадр, поза через 3–6 кадров и резкое движение не становятся склейкой.
        self.assertEqual(found([*calm, 18, 18, *calm]), [])
        for hold in (2, 3, 6):
            self.assertEqual(found(([0] * (hold - 1) + [12]) * 6), [])
        self.assertEqual(found([3, 5, 9, 14, 20, 15, 9, 5, 3]), [])
        self.assertEqual(found([12]), [])

    def test_cut_through_black(self):
        down, up = [90, 75, 60, 45, 30, 15], [18, 33, 48, 63, 78, 90]
        self.assertEqual(reel.fades([90] * 5 + down + [2] + up + [90] * 5), [12])
        # Чёрная пауза принадлежит уходящему плану, новый начинается с подъёма.
        self.assertEqual(reel.fades([90, *down, 1, 0, 0, 1, *up]), [11])
        # Жёсткие границы чёрного плана находит обычный порог, повторно их не предлагаем.
        for levels in ([90] * 4 + [0] * 6 + [90] * 4, [90, 90, 0, 0, *up], [*down, 0, 0, 90, 90],
                       down + [0] * 5, [0] * 5 + up, [30, 20, 10, 5, 10, 20, 30]):
            self.assertEqual(reel.fades(levels), [], levels)
        with TemporaryDirectory() as tmp:
            source, ledger = Path(tmp) / "fade.mp4", Path(tmp) / "ledger"
            levels = [150] * 6 + [150 - 15 * i for i in range(1, 11)] + [12 * i for i in range(1, 11)] + [120] * 6
            film(source, [Image.new("RGB", (64, 64), (v, v, v)) for v in levels])
            self.assertEqual(call("scan", source, ledger)[0], 0)
            self.assertEqual(json.loads((ledger / "timing.json").read_bytes())["candidates"], [16])
            # Подтверждённая склейка через чёрное больше не считается пропуском при сверке с самим собой.
            self.assertEqual(call("scan", source, ledger / "sure", "--cuts", 16)[0], 0)
            self.assertEqual(call("audit", source, ledger / "sure", source, ledger / "qa")[0], 0)

    def test_rounded_clock_is_not_vfr(self):
        ms, n = Fraction(1, 1000), 60
        def kind(pts, tick, end=None):
            step = pts[-1] - pts[-2]
            return reel.rhythm(pts, end or pts[-1] + step, tick)
        for rate in (Fraction(24000, 1001), 24, 25, Fraction(30000, 1001), 30, 50, Fraction(60000, 1001), 60):
            exact = [i / Fraction(rate) for i in range(n)]
            self.assertEqual(kind(exact, ms), ("cfr", rate))
            for tick in (ms, Fraction(1, 600)):
                rounded = [round(t / tick) * tick for t in exact]
                if rounded != exact:
                    self.assertEqual(kind(rounded, tick), ("cfr_rounded", rate))
        rounded = [round(Fraction(i, 30) / ms) * ms for i in range(n)]
        self.assertEqual(kind([t + Fraction(i > 30, 30) for i, t in enumerate(rounded)], ms)[0], "vfr")
        # Последний кадр вдвое длиннее: для точной копии это не постоянная частота.
        self.assertEqual(kind(rounded, ms, rounded[-1] + Fraction(1, 15))[0], "vfr")
        # Шаг контейнера равен кадру: «24 в сетке 30» — настоящая неравномерность.
        pulled = [Fraction(i * 5 // 4, 30) for i in range(n)]
        self.assertEqual(kind(pulled, Fraction(1, 30))[0], "vfr")
        with TemporaryDirectory() as tmp:
            source, ledger = Path(tmp) / "ms.mp4", Path(tmp) / "ledger"
            film(source, [Image.new("RGB", (64, 64), "teal")] * 30, [round(i * 1000 / 30) for i in range(30)], ms, rate=30)
            text = call("scan", source, ledger, "--cuts")[1]
            meta = json.loads((ledger / "timing.json").read_bytes())
            self.assertEqual((meta["fps"], meta["cadence"], meta["pts"][1]), ("30", "cfr_rounded", "33/1000"))
            self.assertIn("30 fps, метки округлены контейнером", text)

    def test_untagged_hd_is_bt709(self):
        want = (224, 112, 48)
        with TemporaryDirectory() as tmp:
            for name, size, tag in (("hd", (720, 1280), None), ("tagged", (720, 1280), 1), ("sd", (360, 640), None)):
                source = Path(tmp) / f"{name}.mp4"
                film(source, [Image.new("RGB", size, want)] * 2, tag=tag)
                call("scan", source, Path(tmp) / name, "--cuts", "--sheets")
                with Image.open(next((Path(tmp) / name / "sheets").iterdir())) as sheet:
                    got = sheet.getpixel((94, 140))
                error = max(abs(a - b) for a, b in zip(got, want))
                # Малый кадр без метки по-прежнему читается как BT.601.
                self.assertTrue(error <= 4 if name != "sd" else error > 6, (name, got))

    def test_busy_folder_stops_before_decoding(self):
        with TemporaryDirectory() as tmp:
            busy = Path(tmp)
            (busy / "timing.json").write_text("{}", "utf-8")
            common = dict(source=busy / "no.mp4", out=busy, threshold=24, sheets=False)
            with patch.object(reel, "inspect", side_effect=AssertionError("декодирование")), \
                 patch.object(reel, "digest", side_effect=AssertionError("чтение")):
                with self.assertRaisesRegex(FileExistsError, "новую папку"):
                    reel.scan(argparse.Namespace(**common, start=0, stop=None, seconds=None, cuts=None))
                with self.assertRaisesRegex(FileExistsError, "новую папку"):
                    reel.audit(argparse.Namespace(**common, ledger=busy, render=busy / "no.mp4",
                                                  audio=False, strict_dark=False))

    def test_repeated_frames_and_period(self):
        noise = np.random.default_rng(7).integers(0, 255, (40, 40, 3), np.uint8)
        wide = np.asarray(Image.fromarray(noise).resize((640, 320), Image.Resampling.BICUBIC))
        # Каждый пятый кадр повторяет предыдущий, затем неподвижный план и живой.
        moving = [Image.fromarray(wide[:160, 6 * k:6 * k + 160]) for k in range(16) for _ in range(1 + (k % 4 == 3))]
        still = [Image.fromarray(255 - wide[160:, :160])] * 6
        live = [Image.fromarray(wide[160:, 6 * k + 300:6 * k + 460]) for k in range(8)]
        with TemporaryDirectory() as tmp:
            source, ledger = Path(tmp) / "twos.mp4", Path(tmp) / "ledger"
            film(source, moving + still + live)
            code, text = call("scan", source, ledger, "--cuts", 20, 26)
            meta = json.loads((ledger / "timing.json").read_bytes())
            self.assertEqual(meta["repeats"], [4, 9, 14, 19, 21, 22, 23, 24, 25])
            self.assertIn("Повторы кадров: 9", text)
            self.assertIn("план 1: 4, 9, 14, 19, шаг 5", text)
            self.assertIn("план 2: 21–25, план неподвижен", text)
            self.assertNotIn("план 3", text)
            call("audit", source, ledger, source, ledger / "qa")
            report = json.loads((ledger / "qa/audit.json").read_bytes())
            self.assertEqual(report["repeats"], dict(missing=[], extra=[]))

    def test_damaged_frames_are_reported(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            good, bad = root / "good.mp4", root / "bad.mp4"
            noise = np.random.default_rng(5).integers(0, 255, (24, 16, 16, 3), np.uint8)
            film(good, [Image.fromarray(x).resize((256, 256)) for x in noise])
            data = bytearray(good.read_bytes())
            with av.open(str(good)) as box:
                pos = [p.pos for p in box.demux(video=0) if p.size][20]
            # Обрываем один срез кадра, остаток места занимает пустой блок. Контейнер цел.
            size = int.from_bytes(data[pos:pos + 4], "big")
            data[pos:pos + 4] = (size // 2).to_bytes(4, "big")
            rest = pos + 4 + size // 2
            data[rest:rest + 5] = (size - size // 2 - 4).to_bytes(4, "big") + b"\x0c"
            bad.write_bytes(data)
            code, text = call("scan", bad, root / "ledger", "--cuts")
            meta = json.loads((root / "ledger/timing.json").read_bytes())
            self.assertTrue(meta["damaged"])
            self.assertEqual(code, 2)
            self.assertIn(f"Повреждены кадры: {meta['damaged'][0]}", text)
            (root / "cut.mp4").write_bytes(good.read_bytes()[:len(data) * 2 // 3])
            self.assertRegex(call("scan", root / "cut.mp4", root / "no")[1], "повреждён")
            self.assertEqual(call("scan", good, root / "clean", "--cuts")[0], 0)
            self.assertEqual(json.loads((root / "clean/timing.json").read_bytes())["damaged"], [])
            # Готовый рендер с повреждением не проходит сверку, даже если метки целы.
            meta["sha256"] = reel.digest(good)
            (root / "ledger/timing.json").write_text(json.dumps(meta), "utf-8")
            self.assertEqual(call("audit", good, root / "ledger", bad, root / "qa")[0], 1)
            self.assertIn("damaged", json.loads((root / "qa/audit.json").read_bytes())["errors"])

    def test_boundaries_and_manual_cuts(self):
        with TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp)
            source, shorter = root / "source.mov", root / "short.mov"
            clip(source)
            clip(shorter, frames=4)
            for options in (dict(start=6), dict(stop=7), dict(stop=0), dict(start=-1),
                            dict(seconds=Fraction(1, 40)), dict(seconds=Fraction(1, 2))):
                with self.subTest(options=options), self.assertRaises(ValueError):
                    reel.inspect(source, **options)
            for cuts in ([0], [4], [2, 2], [3, 1]):
                with self.subTest(cuts=cuts), self.assertRaises(ValueError):
                    reel.check_cuts(cuts, 4)
            ledger = root / "ledger"
            scan = argparse.Namespace(source=source, out=ledger, start=1, stop=5, seconds=None,
                                      cuts=None, threshold=24, sheets=False)
            reel.scan(scan)
            with self.assertRaises(FileExistsError):
                reel.scan(scan)
            audit = argparse.Namespace(source=source, ledger=ledger, render=shorter, out=root / "qa",
                                       audio=True, strict_dark=False, threshold=None, sheets=False)
            self.assertEqual(reel.audit(audit), 2)
            audit.render, audit.out = source, root / "wrong-length"
            self.assertEqual(reel.audit(audit), 1)
            errors = json.loads((audit.out / "audit.json").read_bytes())["errors"]
            self.assertTrue({"count", "pts", "duration"} <= set(errors))

    def test_short_dark_insert(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, ledger = root/'source.mp4', root/'ledger'
            # Обрезанные концы, короткие затемнения и длинный чёрный план.
            values = [180, 0, 180, 0, 180, 5, 5, 180, 0, 0, 0, 0, 180, 0]
            with av.open(str(source), 'w') as container:
                stream = container.add_stream('libx264', rate=24)
                stream.codec_context.width = stream.codec_context.height = 64
                stream.codec_context.pix_fmt = 'yuv420p'
                for level in values:
                    frame = av.VideoFrame.from_image(Image.new('RGB', (64, 64), (level,)*3))
                    container.mux(stream.encode(frame))
                container.mux(stream.encode())

            def run(*args, code=0):
                result = subprocess.run([sys.executable, '-B', SCRIPT, *args], capture_output=True)
                self.assertEqual(result.returncode, code, result.stdout + result.stderr)

            run('scan', source, ledger, '--start', '1', '--cuts', '6')
            meta = json.loads((ledger/'timing.json').read_bytes())
            self.assertEqual(meta['cuts'], [6])
            self.assertIn(4, meta['candidates'])
            self.assertEqual(meta['short_dark'], [[2, 3], [4, 6]])
            # Сохраняем затемнения даже без склеек и с высоким порогом.
            ledger = root/'uncut'
            run('scan', source, ledger, '--threshold', '255', '--cuts')
            before = (ledger/'timing.json').read_bytes()
            runs = [[1, 2], [3, 4], [5, 7]]
            for strict in (False, True):
                out = root/str(strict)
                run('audit', source, ledger, source, out,
                    *(['--strict-dark'] if strict else []), code=2 if strict else 0)
                report = json.loads((out/'audit.json').read_bytes())
                self.assertEqual(report['expected'], [])
                self.assertEqual(report['candidates'], [])
                self.assertEqual(report['short_dark'], {'source': runs, 'render': runs})
                self.assertEqual(report['timing_status'], 'review' if strict else 'timing_matched')
            self.assertEqual(before, (ledger/'timing.json').read_bytes())
            run('audit', source, ledger, source, root/'failed', '--strict-dark', '--audio', code=1)

    def test_rotated_range(self):
        with TemporaryDirectory() as tmp:
            source, ledger = Path(tmp)/'source.mp4', Path(tmp)/'ledger'
            with av.open(str(source), 'w') as container:
                stream = container.add_stream('libx264', rate=30)
                codec = stream.codec_context
                codec.width, codec.height = 640, 360
                codec.pix_fmt = 'yuv420p'
                stream.set_display_rotation(90)
                split = Image.new('RGB', (640, 360), 'red')
                split.paste('blue', (320, 0, 640, 360))
                solid = Image.new('RGB', split.size, 'lime')
                for i in range(27):
                    frame = av.VideoFrame.from_image(solid if 9 <= i < 17 else split)
                    frame.time_base = Fraction(1, 30)
                    frame.pts = i + (i >= 12)
                    container.mux(stream.encode(frame))
                container.mux(stream.encode())

            subprocess.run([sys.executable, '-B', SCRIPT, 'scan', source, ledger,
                            '--start', '1', '--stop', '26', '--cuts', '8', '16', '--sheets'],
                           check=True)
            meta = json.loads((ledger/'timing.json').read_text(encoding='utf-8'))
            self.assertEqual((meta['fps'], meta['cadence']), ('VFR', 'vfr'))
            self.assertEqual(meta['pts'], [str(Fraction(i + (i >= 11), 30)) for i in range(25)])
            self.assertEqual(meta['candidates'], [8, 16])
            with (ledger/'frames.csv').open(encoding='utf-8-sig', newline='') as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([int(r['frame']) for r in rows if r['cut'] == '1'], [8, 16])
            self.assertEqual(rows[8]['source_frame'], '9')
            self.assertEqual(rows[8]['local_frame'], '0')
            self.assertTrue(all(r['contact'] == r['review'] == '' for r in rows))
            cards = json.loads((ledger / 'continuity.json').read_bytes())['shots']
            self.assertEqual([card['out_exclusive'] for card in cards], [8, 16, 25])
            sheets = sorted((ledger/'sheets').glob('*.jpg'))
            self.assertEqual([p.name for p in sheets], ['00000-00023.jpg', '00024-00024.jpg'])
            for page in sheets:
                with Image.open(page) as image:
                    # После поворота правая половина становится верхней.
                    self.assertGreater(image.getpixel((94, 50))[2], 220)
                    self.assertGreater(image.getpixel((94, 240))[0], 220)


if __name__ == '__main__':
    unittest.main()
