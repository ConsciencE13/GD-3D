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
            args.source = changed
            with self.assertRaisesRegex(ValueError, "Исходник"):
                reel.audit(args)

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
                self.assertEqual(report['timing_status'], 'review' if strict else 'matched')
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
            self.assertEqual(meta['fps'], 'VFR')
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
