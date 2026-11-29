"""Parameter names squeezed into four characters, for the labels and the pixel cells.

    python3 -m unittest discover -s ableton/tests
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_live  # noqa: E402,F401  (the package imports Live's framework)
from OXI_E16 import remote_display as rd  # noqa: E402
from OXI_E16.oxi_e16 import abbreviate, squeeze  # noqa: E402


class Squeeze(unittest.TestCase):

    def test_a_word_that_fits_is_untouched(self):
        for word in ("Gain", "Pan", "", "Freq"):
            self.assertEqual(squeeze(word, 4), word)

    def test_vowels_go_before_the_tail(self):
        # The end of the word is what distinguishes it, so it is the last thing to go.
        for word, want in [
            ("Amount", "Amnt"),
            ("Filter", "Fltr"),
            ("Volume", "Volm"),
            ("Reverb", "Rvrb"),
            ("Release", "Rels"),
            ("Threshold", "Thrs"),
            ("Transpose", "Trns"),
            ("Spread", "Sprd"),
            ("Width", "Wdth"),
            ("Delay", "Dely"),
        ]:
            self.assertEqual(squeeze(word, 4), want, word)

    def test_the_leading_character_stays_even_if_it_is_a_vowel(self):
        self.assertEqual(squeeze("Envelope", 4), "Envl")
        self.assertEqual(squeeze("Amount", 4), "Amnt")
        self.assertTrue(squeeze("Oscillator", 4).startswith("O"))

    def test_too_few_vowels_falls_back_to_truncation(self):
        # "Frequency" gives up all three and is still too long.
        self.assertEqual(squeeze("Frequency", 4), "Frqn")
        self.assertEqual(squeeze("Strength", 4), "Strn")

    def test_under_three_characters_is_just_the_first_letters(self):
        # A two-character skeleton reads as noise, so "Filter Freq" stays "FiFr".
        self.assertEqual(squeeze("Filter", 2), "Fi")
        self.assertEqual(squeeze("Filter", 1), "F")


class Abbreviate(unittest.TestCase):

    def test_overrides_win(self):
        # Where the skeleton reads badly, the table is the escape hatch.
        self.assertEqual(abbreviate("Frequency"), "Freq")
        self.assertEqual(abbreviate("Resonance"), "Reso")
        self.assertEqual(abbreviate("Attack"), "Attk")
        self.assertEqual(abbreviate("Dry/Wet"), "D/W")

    def test_two_words_split_the_width(self):
        self.assertEqual(abbreviate("Filter Freq"), "Freq")     # by override
        self.assertEqual(abbreviate("LFO Amount"), "LFAm")

    def test_a_trailing_index_is_kept_and_the_word_truncated(self):
        # Three characters or fewer is too few for a skeleton: "Mac1" beats "Mcr1".
        self.assertEqual(abbreviate("Macro 1"), "Mac1")
        self.assertEqual(abbreviate("Macro 16"), "Ma16")

    def test_initials_for_three_or_more_words(self):
        self.assertEqual(abbreviate("Osc 1 Coarse"), "O1Co")

    def test_a_wider_budget_squeezes_the_second_word(self):
        self.assertEqual(abbreviate("Filter Frequency", 6), "FilFrq")


class CellLines(unittest.TestCase):

    def test_examples(self):
        for name, want in [
            ("Frequency", ["Freq"]),
            ("Filter Freq", ["Fltr", "Freq"]),
            ("Dry/Wet", ["Dry", "Wet"]),
            ("Macro 1", ["Mac1"]),
            ("Osc 1 Coarse", ["Osc1", "Cors"]),
            ("LFO Amount", ["LFO", "Amnt"]),
            ("S/C EQ On", ["SCEQ", "On"]),
            ("Bass Gtr", ["Bass", "Gtr"]),
            ("", []),
        ]:
            self.assertEqual(rd.cell_lines(name), want, name)

    def test_never_more_than_two_lines_of_four(self):
        for name in ("A Very Long Parameter Name", "Oscillator Frequency Coarse",
                     "Supercalifragilistic"):
            lines = rd.cell_lines(name)
            self.assertLessEqual(len(lines), rd.CELL_LINES, name)
            self.assertTrue(all(len(line) <= rd.CELL_CHARS for line in lines), name)

    def test_two_lines_and_a_value_stay_inside_the_cell(self):
        # Three rows is 30 of the cell's 32 pixels: the tightest the layout gets.
        canvas = rd.Canvas()
        rd.draw_cell(canvas, 5, "Filter Freq", "2.5k")
        x, y, w, h = rd.region(5)
        lit = {(xx, yy) for yy in range(64) for xx in range(128) if canvas.get(xx, yy)}
        self.assertEqual(len(rd.cell_lines("Filter Freq")), 2)
        self.assertTrue(lit)
        self.assertTrue(all(x <= xx < x + w and y <= yy < y + h for xx, yy in lit))


if __name__ == "__main__":
    unittest.main()
