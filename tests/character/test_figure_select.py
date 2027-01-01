from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))
import cast, collection, design

class FigureSelection(unittest.TestCase):
    def test_phrases(self):
        for words,expected in zip(["женщина", "стройная женщина", "спортивная девушка", "полная женщина",
                                  "мужчина", "качок", "плечистый мужчина", "толстый мужчина"],
                                 [row[0] for row in collection.GROUPS], strict=True):
            self.assertEqual(design.figure_for(words), expected)
        self.assertEqual(set(design.FIGURES), {row[0] for row in collection.GROUPS})
        self.assertEqual(design.figure_for("женщина в толстовке"),"woman")
        self.assertEqual(design.figure_for("мужчина с широкими плечами"),"man_broad")


class Brief(unittest.TestCase):
    """Разбор описания: слово меняет то, к чему относится, и не меняет соседнее."""
    def read(self, brief):
        spec = cast.read(design.DEFAULT)
        design.interpret(spec, brief, fresh=True)
        design.validate_recipe(spec)
        return spec

    def colours(self, brief, **expected):
        """expected: ключ палитры -> цвет; None: остался тем, что даёт описание без этих слов."""
        palette, plain = self.read(brief)["palette"], self.read("девушка")["palette"]
        for key, rgb in expected.items():
            with self.subTest(brief=brief, key=key):
                if rgb is not None:
                    self.assertEqual(palette[key], rgb)
                elif key != "coat":     # цвет одежды по умолчанию зависит от самого текста
                    self.assertEqual(palette[key], plain[key])

    def test_clothes_do_not_paint_the_skin(self):
        for brief in ("девушка в чёрной кожаной куртке", "девушка в куртке из чёрной кожи",
                      "woman in a black leather jacket", "девушка в кожаной куртке чёрного цвета",
                      "девушка в кожаной чёрной куртке"):
            self.colours(brief, coat=design.BLACK, skin=None)
        self.colours("девушка в сапогах из чёрной кожи", boots=design.BLACK, skin=None)
        self.colours("девушка, чёрные кожаные брюки, рыжие волосы", pants=design.BLACK, hair="#bc5424", skin=None)

    def test_skin_in_every_ending(self):
        dark = design.SKIN["черн"]
        for brief in ("девушка с чёрной кожей", "чёрная кожа", "с чёрной кожи", "кожа чёрная", "чернокожая девушка",
                      "black skin woman", "black-skinned girl", "у девушки кожа чёрного цвета"):
            self.colours(brief, skin=dark)
        self.colours("с тёмной кожей", skin=design.SKIN["темн"])
        self.colours("темнокожий мужчина", skin=design.SKIN["темн"])
        self.colours("смуглая кожа", skin=design.SKIN["смугл"])
        self.colours("с бледной кожей", skin=design.SKIN["бледн"])

    def test_eyes_in_every_ending(self):
        grey, brown = "#92969b", "#5c3027"
        for brief in ("с серыми глазами", "серые глаза", "глаза серые", "сероглазая девушка", "grey eyes",
                      "gray-eyed girl", "глаза серого цвета", "глаза у неё серые"):
            self.colours(brief, eyes=grey)
        for brief in ("глаза карего цвета", "с карими глазами", "кареглазая девушка", "карие глаза", "brown eyes"):
            self.colours(brief, eyes=brown)
        for brief in ("девушка в красной куртке, сердитые глаза", "красные губы и сердитые глаза"):
            self.colours(brief, eyes=None)
        self.colours("красивые серо-голубые глаза", eyes="#6cbedb")

    def test_hair(self):
        for brief, rgb in (("рыжие волосы", "#bc5424"), ("с рыжими волосами", "#bc5424"), ("волосы рыжие", "#bc5424"),
                           ("волосы длинные рыжие", "#bc5424"), ("рыжеволосая девушка", "#bc5424"),
                           ("red-haired girl", "#d23434"), ("блондинка", "#ebcb93"), ("брюнетка", design.BLACK),
                           ("волосы цвета каштана", "#5c3027"), ("лысый старик с седой бородой", "#d2d3d0")):
            self.colours(brief, hair=rgb)
        self.colours("синтетические волосы", hair=None)

    def test_hairstyle_words_are_whole_words(self):
        default = self.read("woman")["face"]["hair"]
        for brief in ("woman in a crop top", "woman in a red crop top", "woman in a cropped jacket",
                      "девушка, глаза карего цвета", "девушка в карете"):
            with self.subTest(brief=brief):
                self.assertIn(self.read(brief)["face"]["hair"], ("bob", "bun"))
        for brief, style in (("girl with short hair", "crop"), ("с короткими рыжими волосами", "crop"),
                             ("cropped hair", "crop"), ("рыжее каре", "bob"), ("волосы собраны в пучок", "bun"),
                             ("с пучком на голове", "bun"), ("лысый мужчина", "bald"), ("ирокез", "crest")):
            with self.subTest(brief=brief):
                self.assertEqual(self.read(brief)["face"]["hair"], style)
        self.assertNotEqual(self.read("короткие шорты и длинные волосы, женщина")["face"]["hair"], "crop")
        self.assertEqual(self.read("woman in a red crop top")["palette"]["coat"], "#d23434")
        self.assertIn(default, ("bob", "bun"))

    def test_men_and_women(self):
        for brief in ("лысый старик с седой бородой", "мальчик в синей футболке", "старый дед", "дедушка в свитере",
                      "юноша в куртке", "пацан", "отец в рубашке", "a boy in a blue shirt", "old man", "grandpa",
                      "рыбак с бородой", "мужик в куртке", "парень"):
            with self.subTest(brief=brief):
                self.assertTrue(design.figure_for(brief).startswith("man"), design.figure_for(brief))
        for brief in ("старушка", "бабушка в платке", "девочка", "мама", "сестра", "a lady in red", "grandmother",
                      "женская куртка", "девушка и её дед", "девушка в мужской рубашке", "художница"):
            with self.subTest(brief=brief):
                self.assertTrue(design.figure_for(brief).startswith("woman"), design.figure_for(brief))
        self.assertEqual(design.figure_for("художница"), "woman")
        self.assertEqual(design.figure_for("девушка в худи"), "woman")
        self.assertEqual(design.figure_for("худая девушка"), "woman_slim")

    def test_other_words_do_not_trigger(self):
        tall = self.read("девушка")["cm"]
        for brief in ("девушка с высоким хвостом", "девушка в высоких сапогах", "брюки с высокой талией",
                      "woman in tall boots"):
            with self.subTest(brief=brief):
                self.assertEqual(self.read(brief)["cm"], tall)
        self.assertEqual(self.read("высокая девушка")["cm"], 190)
        self.assertLess(self.read("девушка без улыбки")["face"]["smile"], .5)
        self.assertEqual(self.read("девушка с улыбкой")["face"]["smile"], .86)
        self.assertEqual(self.read("девушка в джинсах")["clothes"]["pants"], "long")

    def test_correct_briefs_keep_their_meaning(self):
        self.colours("красная куртка, белые полосы, чёрные ботинки", coat="#d23434", accent="#fff6e3",
                     boots=design.BLACK)
        self.colours("куртка чёрная, а штаны белые", coat=design.BLACK, pants="#fff6e3")
        self.colours("глаза серые куртка красная", eyes="#92969b", coat="#d23434")
        self.colours("белая футболка и красная куртка", coat="#d23434")
        self.colours("blue eyes, red hair, green jacket", eyes="#2e568e", hair="#d23434", coat="#478050")
        self.colours("тёмно-синяя куртка", coat="#2e568e")
        spec = cast.read(design.DEFAULT)
        design.interpret(spec, spec["brief"])
        default = cast.read(design.DEFAULT)
        self.assertEqual(spec["face"], default["face"])
        self.assertEqual(spec["clothes"], default["clothes"])
        self.assertEqual(spec["figure"], default["figure"])
        self.assertEqual(spec["palette"]["coat"], default["palette"]["coat"])
