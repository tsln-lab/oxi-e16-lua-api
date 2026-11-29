"""The pixel canvas, layout and pixel commands, against the guide's examples.

    python3 -m unittest discover -s ableton/tests
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_live  # noqa: E402,F401  (the package imports Live's framework)
from OXI_E16 import remote_display as rd  # noqa: E402
from OXI_E16 import remote_protocol as rp  # noqa: E402


def body(message):
    """Raw payload of a prefixed request."""
    return rp.unpack7(list(message[len(rp.HEADER) + 2:-1]))


class Crc(unittest.TestCase):

    def test_check_value(self):
        # "The check value for ASCII 123456789 is 0x29B1."
        self.assertEqual(rp.crc16(b"123456789"), 0x29B1)

    def test_rect_crc_covers_command_and_raw(self):
        raw = body(rp.rect(24, 16, 16, 8, [0xFF] * 16))
        self.assertEqual(len(raw), 4 + 16 + 2)
        crc = rp.crc16([rp.CMD_RECT] + raw[:-2])
        self.assertEqual(raw[-2:], [crc >> 8, crc & 0xFF])


class Commands(unittest.TestCase):

    def test_framebuffer_size_from_guide(self):
        # "The packed payload is 1171 bytes; the complete compact SysEx message is 1179."
        message = rp.framebuffer([0] * 1024)
        self.assertEqual(len(message), 1179 + 1)  # +1 for the category prefix

    def test_rect_without_crc_from_guide(self):
        raw = body(rp.rect(24, 16, 16, 8, [0xFF] * 16, crc=False))
        self.assertEqual(raw, [24, 16, 16, 8] + [0xFF] * 16)

    def test_rect_bounds(self):
        with self.assertRaises(ValueError):
            rp.rect(120, 0, 16, 8, [0] * 16)
        with self.assertRaises(ValueError):
            rp.rect(0, 0, 10, 2, [0] * 2)  # needs ceil(10/8) * 2 = 4

    def test_clear(self):
        self.assertEqual(rp.clear(), rp.HEADER + (rp.CATEGORY, rp.CMD_CLEAR, 0xF7))


class CanvasLayout(unittest.TestCase):

    def test_page_layout_matches_guide(self):
        # A horizontal line at Y = 10: byte index x + (10 // 8) * 128, bit 10 % 8.
        canvas = rd.Canvas()
        canvas.fill(0, 10, 128, 1)
        pages = canvas.pages()
        self.assertEqual(pages[128:256], [1 << 2] * 128)
        self.assertEqual(sum(pages), (1 << 2) * 128)

    def test_rect_layout_bit7_leftmost(self):
        canvas = rd.Canvas()
        canvas.pixel(0, 0)
        canvas.pixel(7, 0)
        self.assertEqual(canvas.region_bytes(0, 0, 8, 1), [0x81])

    def test_regions_tile_the_screen(self):
        covered = set()
        for key in rd.regions():
            x, y, w, h = rd.region(key)
            self.assertEqual((x % 8, w % 8), (0, 0))
            cells = {(xx, yy) for xx in range(x, x + w) for yy in range(y, y + h)}
            self.assertFalse(covered & cells)
            covered |= cells
        self.assertEqual(len(covered), 128 * 64)

    def test_cell_text_stays_inside_cell(self):
        canvas = rd.Canvas()
        rd.draw_cell(canvas, 5, "WWWWWWWW", "88888888")
        x, y, w, h = rd.region(5)
        lit = {(xx, yy) for yy in range(64) for xx in range(128) if canvas.get(xx, yy)}
        self.assertTrue(lit)
        self.assertTrue(all(x <= xx < x + w and y <= yy < y + h for xx, yy in lit))

    def test_name_only_is_centred(self):
        canvas = rd.Canvas()
        rd.draw_cell(canvas, 0, "Pan")           # 3 glyphs: 17 pixels wide, 7 tall
        lit = [(x, y) for y in range(rd.CELL_HEIGHT) for x in range(rd.CELL_WIDTH)
               if canvas.get(x, y)]
        xs, ys = [x for x, _ in lit], [y for _, y in lit]
        self.assertEqual((min(xs) + max(xs)) // 2, rd.CELL_WIDTH // 2 - 1)
        # Expressed against the cell, so a change of layout moves this rather than
        # breaking it. The glyph is 7 tall in an 8-pixel line.
        top = (rd.CELL_HEIGHT - rd.LINE) // 2
        self.assertIn(min(ys), (top, top + 1))
        self.assertLessEqual(max(ys), top + rd.LINE - 1)

    def test_highlight_inverts(self):
        plain, lit = rd.Canvas(), rd.Canvas()
        rd.draw_cell(plain, 0, "Freq", "2.5k")
        rd.draw_cell(lit, 0, "Freq", "2.5k", highlighted=True)
        self.assertEqual([b ^ 0xFF for b in plain.region_bytes(*rd.region(0))],
                         lit.region_bytes(*rd.region(0)))


class CompactValue(unittest.TestCase):

    def test_examples(self):
        # The default width is CELL_CHARS, which is four: five characters span almost the
        # whole cell and the grid stops reading as cells. The banner carries the full
        # value for whichever encoder is being turned, so a cell only has to be a glance.
        for text, want in [
            ("0.50", "0.50"),
            ("2.50 kHz", "2.5k"),      # the SI prefix outlasts a decimal place
            ("-12.0 dB", "-12"),       # at four, the digits beat the unit
            ("-inf dB", "-inf"),
            ("100 %", "100%"),         # the space goes before anything meaningful
            ("12.5 ms", "12ms"),
            ("1250.00 Hz", "1250"),
            ("+12 st", "+12"),
            ("Lowpass", "Lowp"),
            ("C3", "C3"),
            ("", ""),
        ]:
            self.assertEqual(rd.compact_value(text), want, text)

    def test_never_too_wide(self):
        self.assertEqual(len(rd.compact_value("Something Very Long")), rd.CELL_CHARS)


if __name__ == "__main__":
    unittest.main()
