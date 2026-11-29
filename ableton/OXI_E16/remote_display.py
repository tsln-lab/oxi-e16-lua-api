"""The Remote Mode pixel screen: a 128x64 canvas and the layout drawn on it.

Pure Python with no Live imports, so it can be tested off-line.

Layout, in pixels: a 4 x 4 grid of 32 x 16 cells, in encoder order (left to right, top
to bottom), in a 6x8 font. Each cell holds the parameter's name, up to five characters,
centred; or, if the surface asks for values too, two lines:

    line 1   the parameter's name
    line 2   its value

A cell can be drawn inverted, to mark the encoder last touched. A *banner* can be laid
over one row of cells: two lines of 21 characters, inverted, for whatever needs more room
than a cell (the touched parameter's full name and value, or the device and bank).

The surface draws the whole screen, then compares cell by cell with what the E16 already
shows, so cells are the unit of update whatever was drawn over them.

The canvas keeps pixels in the horizontal layout that rectangle updates use (rows of
bytes, bit 7 leftmost), and converts to the SSD1306 page layout only for a full frame.
"""

import re

from . import font6x8 as font
from .oxi_e16 import abbreviate
from .remote_protocol import SCREEN_HEIGHT, SCREEN_WIDTH

ROW_BYTES = SCREEN_WIDTH // 8

# Eight cells, not sixteen: four across to sit under the encoder columns, two down. Half
# the encoders are on screen at a time and the display follows the half being used.
#
# Eight cells is twice the area of sixteen, not four times -- 32x32 against 32x16 -- so it
# buys lines, not bigger glyphs: four of them instead of two, which is what makes a name
# and a value legible together. A doubled font needs a cell 64 wide, and that is four
# cells, not eight.
COLUMNS = 4
ROWS = 2
CELL_WIDTH = SCREEN_WIDTH // COLUMNS    # 32
CELL_HEIGHT = SCREEN_HEIGHT // ROWS     # 32
LINE = font.HEIGHT                      # 8
# Four, not the five that fit. Five characters span 29 of the 32 pixels, so neighbouring
# cells very nearly touch and the grid stops reading as cells (hardware, 2026-11-29). Four
# leaves nine pixels, and a name too long for one line gets a second.
CELL_CHARS = 4
CELL_LINES = 2                          # at most, for a name
BANNER_CHARS = SCREEN_WIDTH // font.ADVANCE     # 21
BANNER_HEIGHT = 2 * LINE                # two lines, not a whole 32-pixel cell row

_GAP = 6                                # between the name and the value


def region(cell):
    """(x, y, width, height) of a cell. x and width are byte-aligned."""
    column, row = cell % COLUMNS, cell // COLUMNS
    return (column * CELL_WIDTH, row * CELL_HEIGHT, CELL_WIDTH, CELL_HEIGHT)


def regions():
    return list(range(COLUMNS * ROWS))


class Canvas(object):

    def __init__(self):
        self.rows = [bytearray(ROW_BYTES) for _ in range(SCREEN_HEIGHT)]

    def pixel(self, x, y, on=True):
        if not (0 <= x < SCREEN_WIDTH and 0 <= y < SCREEN_HEIGHT):
            return
        mask = 0x80 >> (x & 7)
        if on:
            self.rows[y][x >> 3] |= mask
        else:
            self.rows[y][x >> 3] &= ~mask & 0xFF

    def get(self, x, y):
        return bool(self.rows[y][x >> 3] & (0x80 >> (x & 7)))

    def fill(self, x, y, width, height, on=True):
        for yy in range(max(0, y), min(SCREEN_HEIGHT, y + height)):
            for xx in range(max(0, x), min(SCREEN_WIDTH, x + width)):
                self.pixel(xx, yy, on)

    def clear(self):
        for row in self.rows:
            row[:] = bytearray(ROW_BYTES)

    def text(self, x, y, text, chars, on=True):
        """Draw up to `chars` characters; clipped to the screen, never wrapped."""
        for index, char in enumerate((text or "")[:chars]):
            left = x + index * font.ADVANCE
            for column, bits in enumerate(font.glyph(char)):
                for bit in range(font.HEIGHT):
                    if bits >> bit & 1:
                        self.pixel(left + column, y + bit, on)

    def region_bytes(self, x, y, width, height):
        """The rectangle-update payload for a byte-aligned region."""
        if x % 8 or width % 8:
            raise ValueError("region must be byte-aligned")
        first, count = x // 8, width // 8
        out = []
        for row in self.rows[y:y + height]:
            out.extend(row[first:first + count])
        return out

    def pages(self):
        """The full-frame payload: SSD1306 pages, byte = 8 vertical pixels, bit 0 on top."""
        out = []
        for page in range(SCREEN_HEIGHT // 8):
            for x in range(SCREEN_WIDTH):
                byte = 0
                for bit in range(8):
                    if self.get(x, page * 8 + bit):
                        byte |= 1 << bit
                out.append(byte)
        return out


def cell_lines(name):
    """A parameter name as one or two lines of at most CELL_CHARS.

    Four characters is the readable limit per line, so a second line is where the rest
    goes — and breaking on a word boundary is the whole point of having one. Most of
    Live's names are two words, which take a line each: "Filter Freq" reads as Fltr/Freq
    and "Dry/Wet" as Dry/Wet, both better than the four characters a single line allows.

    Each line goes through `abbreviate`, so a word too long for four characters loses
    vowels rather than its tail ("LFO Amount" is LFO/Amnt, not LFO/Amou) and a name with
    an override keeps its usual spelling.

    An index stays with its name on one line, because "Mac1" beats "Macr" over "1".
    """
    words = [w for w in re.split(r"[^A-Za-z0-9]+", name or "") if w]
    if not words:
        return []
    if len(words) == 1:
        return [abbreviate(words[0], CELL_CHARS)]
    if words[-1].isdigit():
        return [abbreviate(name, CELL_CHARS)]
    if len(words) == 2:
        return [abbreviate(words[0], CELL_CHARS), abbreviate(words[1], CELL_CHARS)]
    # Three or more: the last word earns its own line, the rest share the first.
    return [abbreviate(" ".join(words[:-1]), CELL_CHARS),
            abbreviate(words[-1], CELL_CHARS)]


def _centred(canvas, x, width, y, text, ink):
    text = (text or "")[:CELL_CHARS]
    # The last glyph's trailing blank column does not count towards the width.
    used = max(0, len(text) * font.ADVANCE - 1)
    canvas.text(x + (width - used) // 2, y, text, CELL_CHARS, ink)


def draw_cell(canvas, cell, name, value=None, highlighted=False):
    """A cell: one or two lines of name, optionally a value under them.

    Takes the name unabbreviated — the line breaks need the words.
    """
    x, y, width, height = region(cell)
    canvas.fill(x, y, width, height, highlighted)
    ink = not highlighted
    lines = cell_lines(name)[:CELL_LINES]
    if not lines and value is None:
        return

    rows = len(lines) + (1 if value is not None else 0)
    block = rows * LINE + (_GAP if value is not None and lines else 0)
    top = y + max(0, (height - block) // 2)
    for index, line in enumerate(lines):
        _centred(canvas, x, width, top + index * LINE, line, ink)
    if value is not None:
        _centred(canvas, x, width,
                 top + len(lines) * LINE + (_GAP if lines else 0), value, ink)


def draw_banner(canvas, row, first, second=""):
    """Two inverted lines across the top or the bottom of the screen.

    Sixteen pixels, not a whole cell row: at 32 pixels a row of solid inverted block is
    heavy enough to read as a fault rather than a banner.
    """
    y = 0 if row == 0 else SCREEN_HEIGHT - BANNER_HEIGHT
    canvas.fill(0, y, SCREEN_WIDTH, BANNER_HEIGHT, True)
    canvas.text(1, y, first, BANNER_CHARS, False)
    canvas.text(1, y + LINE, second, BANNER_CHARS, False)


def banner_row(cell):
    """Where a banner about `cell` goes: the row farthest from it, so it stays visible."""
    return ROWS - 1 if cell is not None and cell // COLUMNS < ROWS // 2 else 0


_NUMBER = re.compile(r"^([-+]?(?:\d+(?:\.\d*)?|\.\d+|inf))([kM]?)(.*)$")


def _decimals(number, keep):
    """`number` with at most `keep` fractional digits, truncated, not rounded."""
    if "." not in number:
        return number
    whole, fraction = number.split(".", 1)
    return whole + ("." + fraction[:keep] if keep > 0 else "")


def compact_value(text, width=CELL_CHARS):
    """Fit Live's value text into a cell, keeping the number readable before the unit.

    "2.50 kHz" -> "2.50k", "-12.0 dB" -> "-12dB", "1250.00 Hz" -> "1250", "-inf dB"
    -> "-inf". Spaces go first. A unit is dropped before precision falls below two
    significant digits, and text that is not a number is simply truncated.
    """
    text = (text or "").strip()
    if len(text) <= width:
        return text
    text = text.replace(" ", "")
    if len(text) <= width:
        return text
    match = _NUMBER.match(text)
    if not match:
        return text[:width]
    number, prefix, unit = match.groups()
    whole_digits = len(number.lstrip("+-").split(".")[0])
    places = len(number.split(".", 1)[1]) if "." in number else 0
    candidates = []
    # 1. The unit, with at least one decimal place where there is one.
    candidates += [_decimals(number, keep) + prefix + unit
                   for keep in range(places, 0, -1)]
    # 2. Whole numbers with the unit, if that still leaves two significant digits.
    if whole_digits >= 2 or places == 0:
        candidates.append(_decimals(number, 0) + prefix + unit)
    # 3. Drop the unit (an SI prefix stays with the number), then precision.
    candidates += [_decimals(number, keep) + prefix for keep in range(places, -1, -1)]
    for candidate in candidates:
        if len(candidate) <= width:
            return candidate
    return text[:width]
