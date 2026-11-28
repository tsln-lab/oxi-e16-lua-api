"""OXI E16 Remote Mode: message builders and parsers.

Pure Python with no Live imports, so it can be unit-tested off-line
(`python3 -m unittest discover -s ableton/tests`).

Transcribed from OXI's *E16 Remote Guide*. In Remote Mode the host draws the E16's
display and LED rings over SysEx, and encoder turns and presses come back as ordinary MIDI
on channel 1, USB port 1:

    turn encoder n (0-15)   CC n+1, value = signed 7-bit increment (0x7F = -1)
    press / release n       Note On n vel 127 / Note Off n
    Shift                   note 16

Every request here uses the CATEGORY-PREFIXED form (`... 06 <command> ...`). Inside Remote
Mode both forms are accepted. Outside it, which is where the E16 lands after a power
cycle, a compact request would be parsed with its command byte read as some other SysEx
category, so prefixing keeps a stale stream addressed to the remote category instead.
"""

HEADER = (0xF0, 0x00, 0x21, 0x5B, 0x02, 0x01)  # OXI manufacturer ID, then E16
CATEGORY = 0x06

CMD_EXIT = 0x00
CMD_LEDS = 0x01         # individual LED segments, 5-byte records
CMD_FRAMEBUFFER = 0x02  # 1024 raw bytes, SSD1306 page layout
CMD_LABELS = 0x03       # title (16) + sixteen 4-byte labels
CMD_RING = 0x04         # value arcs, 7-byte records
CMD_SCANLINE = 0x05
CMD_CLEAR = 0x07
CMD_RECT = 0x08
CMD_ENTER = 0x55        # only with the category prefix

REPLY_ACK = 0x53
REPLY_NACK = 0x54

ENCODERS = 16
MAX_AMOUNT = 16383
TITLE_BYTES = 16        # sent; the firmware shows 15 and terminates the 16th
TITLE_CHARS = 15
LABEL_CHARS = 4

MIDI_CHANNEL = 0        # channel 1
SHIFT_NOTE = 16
FIRST_CC = 1            # CC 1-16 = encoders 0-15

NACK_REASONS = {
    0x00: "accepted",
    0x01: "incorrect decoded length",
    0x02: "invalid coordinates or dimensions",
    0x03: "CRC mismatch",
    0x04: "remote display inactive",
    0x05: "incomplete packing group",
    0x06: "transfer interrupted",
}


def pack7(raw):
    """Move each byte's top bit into a leading mask byte, seven bytes per group.

    Mask bit j holds the top bit of byte j of the group. A short final group is not padded,
    and an empty payload has no mask.
    """
    out = []
    for offset in range(0, len(raw), 7):
        group = raw[offset:offset + 7]
        mask = 0
        for j, byte in enumerate(group):
            if not 0 <= byte <= 255:
                raise ValueError("payload byte out of range: %r" % (byte,))
            mask |= ((byte >> 7) & 1) << j
        out.append(mask)
        out.extend(byte & 0x7F for byte in group)
    return out


def unpack7(packed):
    """Inverse of pack7. Raises ValueError on a lone mask byte with no data after it."""
    out = []
    for offset in range(0, len(packed), 8):
        group = packed[offset:offset + 8]
        if len(group) < 2:
            raise ValueError("incomplete packing group")
        mask = group[0]
        for j, byte in enumerate(group[1:]):
            out.append(byte | (((mask >> j) & 1) << 7))
    return out


def message(command, raw=(), prefixed=True):
    """A complete SysEx request, F0 ... F7."""
    category = (CATEGORY,) if prefixed else ()
    return HEADER + category + (command,) + tuple(pack7(list(raw))) + (0xF7,)


def enter():
    """Enter Remote Mode. Must be prefixed. Safe to resend whether or not it is active."""
    return message(CMD_ENTER, prefixed=True)


def exit_mode():
    """Leave Remote Mode. No acknowledgement."""
    return message(CMD_EXIT)


def _text(text, width):
    clean = "".join(c if 32 <= ord(c) < 127 else " " for c in (text or ""))
    return [ord(c) for c in clean[:width].ljust(width)]


def labels(title, names):
    """Title and sixteen encoder labels, in encoder order (left to right, top to bottom).

    Changing one label means sending all of them: there is no per-label command.
    """
    names = list(names)
    if len(names) != ENCODERS:
        raise ValueError("need exactly 16 labels, got %d" % len(names))
    raw = _text(title, TITLE_CHARS) + [0x20] * (TITLE_BYTES - TITLE_CHARS)
    for name in names:
        raw += _text(name, LABEL_CHARS)
    return message(CMD_LABELS, raw)


def ring_record(encoder, rgb, amount, bipolar=False):
    """One 7-byte ring record. The amount is split into two 7-bit halves *before* packing."""
    if not 0 <= encoder < ENCODERS:
        raise ValueError("encoder out of range: %r" % (encoder,))
    amount = max(0, min(MAX_AMOUNT, int(amount)))
    red, green, blue = (max(0, min(255, int(c))) for c in rgb)
    return [encoder, red, green, blue, (amount >> 7) & 0x7F, amount & 0x7F,
            1 if bipolar else 0]


def rings(records):
    """Several rings in one message. Each record is a ring_record() list.

    Pack the concatenated records once, not each record separately.
    """
    raw = []
    for record in records:
        raw.extend(record)
    return message(CMD_RING, raw)


def leds(records):
    """Individual segments: records of (encoder, led, r, g, b), drawn over the ring."""
    raw = []
    for encoder, led, red, green, blue in records:
        raw.extend([encoder, led, red, green, blue])
    return message(CMD_LEDS, raw)


def is_reply(midi_bytes):
    """Whether this is SysEx from the E16, whatever the command."""
    return (len(midi_bytes) >= len(HEADER) + 2
            and tuple(midi_bytes[:len(HEADER)]) == HEADER
            and midi_bytes[-1] == 0xF7)


def parse_reply(midi_bytes):
    """Classify an E16 reply, compact or category-prefixed.

    Returns one of:
        ("entered",)                       the empty entry ACK
        ("ack", command, address)          display update accepted
        ("nack", command, status, address) display update refused
        ("other", command)                 anything else from the E16
        None                               not an E16 reply at all
    """
    if not is_reply(midi_bytes):
        return None
    body = list(midi_bytes[len(HEADER):-1])
    # The guide says replies are always compact, but firmware 1.3.x on hardware answers
    # entry with the category prefix: F0 00 21 5B 02 01 06 53 F7. No reply command is 06,
    # so a leading 06 is always the prefix; accept both forms.
    if len(body) >= 2 and body[0] == CATEGORY:
        body = body[1:]
    command, payload = body[0], body[1:]
    if command == REPLY_ACK and not payload:
        return ("entered",)
    if command in (REPLY_ACK, REPLY_NACK) and payload:
        try:
            raw = unpack7(payload)
        except ValueError:
            return ("other", command)
        if len(raw) < 2:
            return ("other", command)
        original, status, address = raw[0], raw[1], tuple(raw[2:6])
        if command == REPLY_ACK and status == 0:
            return ("ack", original, address)
        return ("nack", original, status, address)
    return ("other", command)


def relative(value):
    """CC value -> signed increment: 1-63 up, 65-127 down (0x7F = -1, 0x78 = -8)."""
    return value if value < 64 else value - 128


# LED brightness. The firmware's own colours sit around 1-22 per channel, and OXI's
# examples run green at roughly half the level of red and blue for the same apparent
# brightness (green 0/8/0 against red 20/0/0). These are starting points, not
# measurements; tune them on hardware.
BRIGHTNESS = 20
GAINS = (1.0, 0.45, 1.0)
SOFT_WHITE = (6, 6, 6)
MIN_SATURATION = 0.25


def scale_rgb(color):
    """Live's 0xRRGGBB colour -> an E16 ring colour at firmware-like brightness.

    Saturated colours are normalised so their brightest channel lands on BRIGHTNESS, which
    keeps a dark track colour as visible as a light one. Anything too close to grey to read
    as a colour becomes soft white.
    """
    red, green, blue = (color >> 16) & 0xFF, (color >> 8) & 0xFF, color & 0xFF
    high, low = max(red, green, blue), min(red, green, blue)
    if high == 0 or (high - low) / float(high) < MIN_SATURATION:
        return SOFT_WHITE
    scale = BRIGHTNESS / float(high)
    return tuple(int(round(channel * scale * gain))
                 for channel, gain in zip((red, green, blue), GAINS))


# -- pixel display -------------------------------------------------------------------------

SCREEN_WIDTH = 128
SCREEN_HEIGHT = 64


def crc16(data):
    """CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection, no final XOR."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1) & 0xFFFF
    return crc


def _with_crc(command, raw):
    crc = crc16([command] + list(raw))
    return list(raw) + [crc >> 8, crc & 0xFF]


def framebuffer(pages):
    """Replace the whole screen: 1024 bytes in SSD1306 page layout (see Canvas.pages).

    No CRC and no ACK. Selects the pixel display.
    """
    pages = list(pages)
    if len(pages) != SCREEN_WIDTH * SCREEN_HEIGHT // 8:
        raise ValueError("a framebuffer is 1024 bytes, got %d" % len(pages))
    return message(CMD_FRAMEBUFFER, pages)


def rect(x, y, width, height, pixels, crc=True):
    """Replace one region: rows of ceil(width/8) bytes, bit 7 leftmost. ACK/NACK reply."""
    if not (0 <= x < SCREEN_WIDTH and 0 <= y < SCREEN_HEIGHT and width >= 1 and height >= 1
            and x + width <= SCREEN_WIDTH and y + height <= SCREEN_HEIGHT):
        raise ValueError("rectangle %r does not fit the screen" % ((x, y, width, height),))
    pixels = list(pixels)
    if len(pixels) != (width + 7) // 8 * height:
        raise ValueError("rectangle needs %d pixel bytes, got %d"
                         % ((width + 7) // 8 * height, len(pixels)))
    raw = [x, y, width, height] + pixels
    return message(CMD_RECT, _with_crc(CMD_RECT, raw) if crc else raw)


def rect_address(x, y, width, height):
    """The address an ACK/NACK for this rectangle carries."""
    return (x, y, width, height)


def clear():
    """Black pixel screen. Selects the pixel display. ACK/NACK reply."""
    return message(CMD_CLEAR)
