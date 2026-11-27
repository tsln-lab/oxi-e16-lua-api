"""Checks against the worked examples in OXI's E16 Remote Guide.

    python3 -m unittest discover -s ableton/tests

No Live needed: remote_protocol has no Live imports.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "OXI_E16"))
import remote_protocol as rp  # noqa: E402


def hexes(text):
    return tuple(int(b, 16) for b in text.split())


class Packing(unittest.TestCase):

    def test_guide_example(self):
        # "Raw: 03 C8 96 64 60 39 01 / Packed: 06 03 48 16 64 60 39 01"
        raw = list(hexes("03 C8 96 64 60 39 01"))
        self.assertEqual(tuple(rp.pack7(raw)), hexes("06 03 48 16 64 60 39 01"))

    def test_round_trip(self):
        raw = list(range(256)) + [0xFF, 0x80, 0x7F]
        self.assertEqual(rp.unpack7(rp.pack7(raw)), raw)

    def test_short_final_group_is_not_padded(self):
        self.assertEqual(len(rp.pack7([1, 2, 3])), 4)

    def test_empty_payload_has_no_mask(self):
        self.assertEqual(rp.pack7([]), [])

    def test_labels_pack_to_92_bytes(self):
        # "An 80-byte payload packs into 92 bytes"
        msg = rp.labels("EQ BANDS 1-4", ["SH%d" % i for i in range(16)])
        body = msg[len(rp.HEADER) + 2:-1]   # after category + command, before F7
        self.assertEqual(len(body), 92)

    def test_all_data_bytes_are_7_bit(self):
        msg = rp.rings([rp.ring_record(3, (200, 150, 100), 12345, True)])
        self.assertTrue(all(b < 0x80 for b in msg[1:-1]))


class Messages(unittest.TestCase):

    def test_ring_matches_guide_compact(self):
        # Encoder 3, RGB (200, 150, 100), amount 12345, bipolar:
        # "F0 00 21 5B 02 01 04 06 03 48 16 64 60 39 01 F7"
        raw = rp.ring_record(3, (200, 150, 100), 12345, True)
        self.assertEqual(rp.message(rp.CMD_RING, raw, prefixed=False),
                         hexes("F0 00 21 5B 02 01 04 06 03 48 16 64 60 39 01 F7"))

    def test_ring_prefixed_inserts_category_only(self):
        raw = rp.ring_record(3, (200, 150, 100), 12345, True)
        self.assertEqual(rp.rings([raw]),
                         hexes("F0 00 21 5B 02 01 06 04 06 03 48 16 64 60 39 01 F7"))

    def test_enter_and_exit(self):
        self.assertEqual(rp.enter(), hexes("F0 00 21 5B 02 01 06 55 F7"))
        self.assertEqual(rp.exit_mode(), hexes("F0 00 21 5B 02 01 06 00 F7"))

    def test_amount_is_clamped(self):
        self.assertEqual(rp.ring_record(0, (0, 0, 0), 99999)[4:6], [0x7F, 0x7F])
        self.assertEqual(rp.ring_record(0, (0, 0, 0), -5)[4:6], [0, 0])

    def test_labels_need_sixteen(self):
        with self.assertRaises(ValueError):
            rp.labels("x", ["a"] * 15)

    def test_title_is_padded_to_16(self):
        msg = rp.labels("Hi", ["-"] * 16)
        raw = rp.unpack7(list(msg[len(rp.HEADER) + 2:-1]))
        self.assertEqual(len(raw), 80)
        self.assertEqual(bytes(raw[:16]), b"Hi" + b" " * 14)
        self.assertEqual(bytes(raw[16:20]), b"-   ")

    def test_non_ascii_becomes_space(self):
        msg = rp.labels("Café", ["µs"] + ["-"] * 15)
        raw = rp.unpack7(list(msg[len(rp.HEADER) + 2:-1]))
        self.assertEqual(bytes(raw[:4]), b"Caf ")
        self.assertEqual(bytes(raw[16:20]), b" s  ")


class Replies(unittest.TestCase):

    def test_entry_ack(self):
        self.assertEqual(rp.parse_reply(hexes("F0 00 21 5B 02 01 53 F7")), ("entered",))

    def test_entry_ack_prefixed_as_seen_on_hardware(self):
        # Firmware 1.3.x answers with the category byte, contrary to the guide.
        self.assertEqual(rp.parse_reply(hexes("F0 00 21 5B 02 01 06 53 F7")), ("entered",))

    def test_prefixed_display_ack(self):
        reply = rp.parse_reply(hexes("F0 00 21 5B 02 01 06 53 38 05 00 0A 7F 7F 7F F7"))
        self.assertEqual(reply, ("ack", 0x05, (0x0A, 0xFF, 0xFF, 0xFF)))

    def test_scanline_ack_from_guide(self):
        # "Wire message: F0 00 21 5B 02 01 53 38 05 00 0A 7F 7F 7F F7"
        reply = rp.parse_reply(hexes("F0 00 21 5B 02 01 53 38 05 00 0A 7F 7F 7F F7"))
        self.assertEqual(reply, ("ack", 0x05, (0x0A, 0xFF, 0xFF, 0xFF)))

    def test_nack(self):
        raw = [0x08, 0x03, 24, 16, 16, 8]
        wire = rp.HEADER + (rp.REPLY_NACK,) + tuple(rp.pack7(raw)) + (0xF7,)
        self.assertEqual(rp.parse_reply(wire), ("nack", 0x08, 0x03, (24, 16, 16, 8)))

    def test_foreign_sysex(self):
        self.assertIsNone(rp.parse_reply(hexes("F0 7D 11 01 F7")))


class Input(unittest.TestCase):

    def test_relative_from_guide(self):
        # "01 means +1 ... 7F means -1, 7E means -2, and 78 means -8"
        self.assertEqual(rp.relative(0x01), 1)
        self.assertEqual(rp.relative(0x02), 2)
        self.assertEqual(rp.relative(0x7F), -1)
        self.assertEqual(rp.relative(0x7E), -2)
        self.assertEqual(rp.relative(0x78), -8)


class Colour(unittest.TestCase):

    def test_grey_is_soft_white(self):
        self.assertEqual(rp.scale_rgb(0x808080), rp.SOFT_WHITE)
        self.assertEqual(rp.scale_rgb(0x000000), rp.SOFT_WHITE)

    def test_saturated_normalised_to_brightness(self):
        self.assertEqual(rp.scale_rgb(0xFF0000), (rp.BRIGHTNESS, 0, 0))
        self.assertEqual(rp.scale_rgb(0x400000), (rp.BRIGHTNESS, 0, 0))

    def test_green_is_attenuated(self):
        red, green, blue = rp.scale_rgb(0x00FF00)
        self.assertLess(green, rp.BRIGHTNESS)
        self.assertGreater(green, 0)


if __name__ == "__main__":
    unittest.main()
