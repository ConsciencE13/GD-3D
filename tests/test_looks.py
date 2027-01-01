"""Styles, captions, plates, crowd and keyed lamps. Engine tests need GODOT4, pixel tests also need a display."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import captions
import looks

GODOT = os.environ.get("GODOT4") or os.environ.get("GODOT")
SRT = """1
00:00:00,200 --> 00:00:01,900
Она живёт *через стену*
и молчит.

2
00:00:02,000 --> 00:00:03,000
Завтра ужин!
"""


def texts(book):
    return [" ".join(w["text"] for w in c["words"]) for c in book["cues"]]


class CaptionTests(unittest.TestCase):
    def test_srt_phrase(self):
        book, notes = captions.bake(SRT, "yellow", fps=30)
        self.assertEqual(texts(book), ["Она живёт через стену и молчит.", "Завтра ужин!"])
        first = book["cues"][0]
        self.assertEqual((first["in"], first["out"]), (.2, 1.9))
        self.assertEqual([bool(w.get("key")) for w in first["words"]], [0, 0, 1, 1, 0, 0])
        self.assertTrue(first["words"][4]["break"])
        self.assertEqual(notes, [])  # время слов в режиме фразы не используется

    def test_chunks_keep_accent_and_cover_time(self):
        book, notes = captions.bake(SRT, "pop", "chunk", fps=30)
        self.assertEqual(texts(book), ["Она живёт", "через стену", "и молчит.", "Завтра ужин!"])
        for a, b in zip(book["cues"][:2], book["cues"][1:]):
            self.assertEqual(a["out"], b["in"])
        for c in book["cues"]:
            for k in ("in", "out"):
                self.assertAlmostEqual(c[k]*30, round(c[k]*30), places=3)
        self.assertTrue(any("оценка" in n for n in notes))

    def test_exact_words_and_silence(self):
        words = [dict(text="Он", at=0, end=.2), dict(text="пришёл.", at=.2, end=.6), dict(text="Тишина", at=3, end=3.5)]
        book, notes = captions.bake([dict(words=words)], "phrase", "chunk")
        self.assertEqual([(c["in"], c["out"]) for c in book["cues"]], [(0, .95), (3, 3.5)])
        self.assertEqual(notes, [])
        book, _ = captions.bake([dict(words=words)], "words")
        self.assertEqual(book["styles"]["words"]["mode"], "word")
        self.assertEqual(book["cues"][0]["words"][1]["at"], .2)

    def test_overlap_style_and_badges(self):
        rows = [dict(at=0, end=1, text="раз"), dict(at=.8, end=2, text="два"), dict(at=0, end=5, text="Заголовок", style="headline")]
        book, notes = captions.bake(dict(cues=rows, badges=[dict(kind="calendar", top="ДЕНЬ", main="1", bottom="ИЗ 15", **{"in": .5, "out": 3})]))
        self.assertEqual(book["cues"][-1]["out"] if texts(book)[-1] == "раз" else next(c for c in book["cues"] if c["words"][0]["text"] == "раз")["out"], .8)
        self.assertEqual(len(notes), 1)
        self.assertEqual(captions.check(book), 3)

    def test_rejects(self):
        bad = [([dict(at=1, end=1, text="а")], "at < end"), ([dict(at=0, end=1, text="*а б")], "Не закрыто"),
               ([dict(at=0, end=1, text="а", style="нет")], "нет стиля"), ([dict(at=0, end=1, text="а б", key=["в"])], "нет в тексте"),
               ([dict(words=[dict(text="а", at=1, end=2), dict(text="б", at=.5, end=3)])], "назад"), ("текст", "нет строки времени")]
        for source, message in bad:
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                captions.bake(source)
        with self.assertRaisesRegex(ValueError, "сам на себя"):
            captions.styles({"a": {"base": "b"}, "b": {"base": "a"}})

    def test_fonts_are_free_and_cyrillic(self):
        folder = ROOT/"assets/looks/fonts"
        fonts = sorted(folder.glob("*.ttf"))
        self.assertEqual([f.stem for f in fonts], ["bold", "pixel", "serif"])
        self.assertLess(sum(f.stat().st_size for f in fonts), 200_000)
        for f in fonts:
            licence = (folder/(f.stem+".OFL.txt")).read_text("utf8")
            self.assertIn("SIL OPEN FONT LICENSE Version 1.1", licence)
        for s in captions.styles().values():
            for name in (s["font"], s["key"].get("font", "bold")):
                self.assertTrue((folder/(name+".ttf")).is_file())
        try:
            from fontTools.ttLib import TTFont
        except ImportError:
            return
        for f in fonts:
            known = TTFont(f).getBestCmap()
            self.assertFalse([c for c in map(chr, range(0x410, 0x450)) if ord(c) not in known] + [c for c in "Ёё«»—№" if ord(c) not in known])


class SpecTests(unittest.TestCase):
    def project(self, connect=True):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        p = Path(temp.name)/"проект"
        shutil.copytree(ROOT/"assets/template", p)
        shutil.copyfile(ROOT/"tests/looks_set.gd", p/"bench.gd")
        take = dict(version="0.1", set="bench", width=360, height=640, fps=24, duration=2.0, look={}, actors=[],
                    shots=[dict(at=0, eye=[0, 1.5, 3], aim=[0, 1.4, 0], fov=40)])
        (p/"take.json").write_text(json.dumps(take), "utf8")
        if connect:
            looks.install(p, True)
        return p, take

    def test_presets_are_valid(self):
        self.assertEqual(set(looks.presets()), {"ps2_hd", "lowpoly_night", "soft_plastic", "warm_island"})
        for name, row in looks.presets().items():
            looks.style({**row, "preset": name})
            if "lights" in row:
                looks.lights(row["lights"])

    def test_install_connects_once(self):
        p, _ = self.project()
        text = (p/"film.gd").read_text("utf8")
        self.assertEqual(text.count("looks/look.gd"), 2)
        self.assertEqual(looks.connect(text), text)
        with self.assertRaisesRegex(ValueError, "--refresh"):
            looks.install(p)
        looks.install(p, True, "ps2_hd", refresh=True)
        self.assertEqual(json.loads((p/"take.json").read_text("utf8"))["look"]["preset"], "ps2_hd")
        self.assertNotIn("looks", (ROOT/"assets/template/film.gd").read_text("utf8").split("func ")[0])

    def test_take_validation(self):
        from timeline import validate
        p, take = self.project(connect=False)
        validate(take, p)
        take["look"] = {"preset": "ps2_hd"}
        with self.assertRaisesRegex(ValueError, "не установлены"):
            validate(take, p)
        looks.install(p, True)
        validate(take, p)
        lamp = dict(id="a", pos=[0, 1, 0])
        bad = [(dict(look={"preset": "ps3"}), "нет стиля"), (dict(look={"preset": "ps2_hd", "finish": {"sof": 1}}), "нет настройки"),
               (dict(lights=[dict(id="a", kind="spot", pos=[0, 1, 0])]), "aim"), (dict(lights=[lamp, lamp]), "свой id"),
               (dict(lights=[dict(lamp, energy=[[1, 0], [.5, 1]])]), "растёт"), (dict(lights=[dict(lamp, color=[[0, "red"]])]), "#rrggbb"),
               (dict(plates=[dict(id="sky", file="../x.png", depth=9)]), "нет картинки"), (dict(crowd=[dict(id="c", count=5, area=[1, 0, 0, 1])]), "area"),
               (dict(captions="нет.json"), "нет файла")]
        for change, message in bad:
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                validate({**take, **change}, p)

    def test_default_shader_text_is_untouched(self):
        """Без GD_LOOK препроцессор оставляет прежний код: все правки внутри своих веток."""
        depth, text = [], []
        for line in (ROOT/"assets/template/skin.gdshader").read_text("utf8").splitlines():
            word = line.strip()
            if word.startswith("#if"):
                depth.append("GD_LOOK" in word and "!defined" not in word)
            elif word.startswith("#el"):
                depth[-1] = False
            elif word == "#endif":
                depth.pop()
            elif not any(depth):
                text.append(line)
        self.assertEqual(depth, [])
        self.assertNotIn("look_", "\n".join(text))

    @unittest.skipUnless(GODOT, "GODOT4 не задан")
    def test_engine_logic(self):
        from PIL import Image
        p, take = self.project()
        Image.new("RGBA", (64, 32), (90, 140, 200, 255)).save(p/"sky.png")
        source = dict(cues=[dict(at=0, end=.9, text="Очень длинная строка, которая *обязана* перенестись и остаться в полях"),
                            dict(at=1, end=1.9, text="СВЕРХДЛИННОЕСЛОВОБЕЗПРОБЕЛОВ", style="hit")])
        take.update(captions=captions.bake(source, fps=24)[0], look={"preset": "lowpoly_night"}, air=dict(density=.05),
                    lights=[dict(id="stop", node="bench", energy=1)],
                    plates=[dict(id="far", file="sky.png", depth=20), dict(id="glued", file="sky.png", depth=10, parallax=0)],
                    crowd=[dict(id="fans", count=60, seed=7, area=[-3, -6, 3, -2], keep_out=[[0, -4, 1]])])
        def probe(**change):
            job = p/"job.json"
            job.write_text(json.dumps(dict(take={**take, **change}, times=[0, .5, 1, 1.5, .5])), "utf8")
            log = subprocess.run([GODOT, "--headless", "--path", str(p), "--script", str(ROOT/"tests/looks_probe.gd"), "--", str(job)],
                                 capture_output=True, encoding="utf8", errors="replace", timeout=120)
            line = next((x for x in log.stdout.splitlines() if x.startswith("LOOKS_PROBE ")), None)
            self.assertIsNotNone(line, log.stdout[-800:]+log.stderr[-2000:])
            self.assertNotIn("SCRIPT ERROR", log.stderr+log.stdout)
            return json.loads(line[12:])
        self.assertIn("нет лампы", probe()["problem"])
        lamps = [dict(id="stop", pos=[-1.25, 2.1, -.9], lens="Lens", color=[[0, "#ff0000"], [1, "#00ff00"]], ease="step", energy=2),
                 dict(id="flash", pos=[0, 2, 1], energy=0, pulses=[dict(at=1, peak=6, fall=.2)]),
                 dict(id="ramp", pos=[0, 1, 1], energy=[[0, 0], [1, 4]])]
        out = probe(lights=lamps)
        self.assertEqual(out["problem"], "")
        self.assertEqual([len(x) for x in out["text"]], [1, 1, 1, 1, 1])
        for left, top, right, bottom in out["boxes"]:
            self.assertGreaterEqual(left, .06*360-1)
            self.assertLessEqual(right, .94*360+1)
            self.assertLessEqual(bottom, .83*640+1)
        self.assertGreater(out["boxes"][0][3]-out["boxes"][0][1], 40)  # перенос на несколько строк
        stop, flash, ramp = zip(*out["lamp"])
        self.assertEqual([x[1] for x in stop], ["ff0000", "ff0000", "00ff00", "00ff00", "ff0000"])
        self.assertFalse(flash[1][2])
        self.assertTrue(flash[2][2] or flash[3][2])
        self.assertEqual([round(x[0], 3) for x in ramp], [0, 2, 4, 4, 2])
        # Возврат к t=0.5 даёт то же состояние, что и первый проход.
        for name in ("text", "lamp", "plate"):
            self.assertEqual(out[name][1], out[name][4])
        far, glued = zip(*out["plate"])
        self.assertEqual(len({x[1] for x in far}), 1)
        self.assertGreater(glued[3][1], glued[0][1])
        self.assertEqual(len(out["crowd"]), len({tuple(x) for x in out["crowd"]}))
        self.assertTrue(all(x*x+(z+4)**2 >= 1-1e-3 for x, _, z in out["crowd"]))
        self.assertEqual(out["crowd"], probe(lights=lamps)["crowd"])


if __name__ == "__main__":
    unittest.main()
