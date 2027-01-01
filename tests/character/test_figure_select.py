from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))
import design, collection

class FigureSelection(unittest.TestCase):
    def test_phrases(self):
        for words,expected in zip(["женщина", "стройная женщина", "спортивная девушка", "полная женщина",
                                  "мужчина", "качок", "плечистый мужчина", "толстый мужчина"],
                                 [row[0] for row in collection.GROUPS], strict=True):
            self.assertEqual(design.figure_for(words), expected)
        self.assertEqual(set(design.FIGURES), {row[0] for row in collection.GROUPS})
        self.assertEqual(design.figure_for("женщина в толстовке"),"woman")
        self.assertEqual(design.figure_for("мужчина с широкими плечами"),"man_broad")
