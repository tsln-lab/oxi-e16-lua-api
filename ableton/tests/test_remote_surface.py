"""Behaviour of OxiE16Remote against a minimal fake of Live's framework.

    python3 -m unittest discover -s ableton/tests

The fake covers only what the surface touches: a ControlSurface base, a song with tracks,
a selected device with parameters, and listener registration. It cannot tell us whether
Live behaves this way. It does pin down what the surface does with the bytes it gets.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


from fake_live import FakeControlSurface  # noqa: E402,F401  (installs the fake)
from OXI_E16 import remote_protocol as rp  # noqa: E402
from OXI_E16.remote_surface import OxiE16Remote  # noqa: E402
import OXI_E16.remote_surface as rs  # noqa: E402
from OXI_E16 import remote_display as rd  # noqa: E402
from OXI_E16 import oxi_e16  # noqa: E402
from OXI_E16.oxi_e16 import BANK_SIZE, abbreviate  # noqa: E402


class Listenable(object):
    """add_x_listener / remove_x_listener for any x, and notify(x)."""

    def __init__(self):
        self._listeners = {}

    def __getattr__(self, name):
        for prefix, add in (("add_", True), ("remove_", False)):
            if name.startswith(prefix) and name.endswith("_listener"):
                event = name[len(prefix):-len("_listener")]
                bucket = self.__dict__.setdefault("_listeners", {}).setdefault(event, [])

                def change(callback, bucket=bucket, add=add):
                    if add:
                        bucket.append(callback)
                    elif callback in bucket:
                        bucket.remove(callback)
                return change
        raise AttributeError(name)

    def notify(self, event):
        for callback in list(self._listeners.get(event, [])):
            callback()


class Param(Listenable):
    def __init__(self, name, low=0.0, high=1.0, value=0.0, default=None, quantized=False):
        Listenable.__init__(self)
        self.name = self.original_name = name
        self.min, self.max = low, high
        self._value = value
        self.default_value = value if default is None else default
        self.is_quantized = quantized
        self.is_enabled = True

    @property
    def value(self):
        return self._value

    @value.setter
    def value(self, v):
        self._value = v
        self.notify("value")

    def str_for_value(self, v):
        return "%.2f" % v


class Obj(Listenable):
    def __init__(self, **attrs):
        Listenable.__init__(self)
        self.__dict__.update(attrs)


def make_song(params, tracks=4):
    device = Obj(name="Filter", class_name="NoSuchDevice", parameters=params)
    track_list = []
    for n in range(tracks):
        mixer = Obj(volume=Param("Volume", 0, 1, 0.85), panning=Param("Pan", -1, 1, 0),
                    sends=[Param("Send A", 0, 1, 0), Param("Send B", 0, 1, 0)])
        track = Obj(name="Track %d" % (n + 1), color=0xFF0000, mixer_device=mixer,
                    view=Obj(selected_device=device),
                    devices=[device, Obj(name="Delay %d" % (n + 1), class_name="X",
                                         parameters=[])])
        track_list.append(track)
    returns = [Obj(name="A Reverb", view=Obj(selected_device=None), devices=[]),
               Obj(name="B Delay", view=Obj(selected_device=None), devices=[])]
    master = Obj(name="Master", view=Obj(selected_device=None), devices=[])
    view = Obj(selected_track=track_list[0])

    def select_device(target):
        view.selected_track.view.selected_device = target
    view.select_device = select_device
    return Obj(view=view, tracks=track_list, visible_tracks=list(track_list),
               return_tracks=returns, master_track=master), device


class FakeCInstance(object):
    def __init__(self, song):
        self._song = song
        self.sent = []
        self.scheduled = []
        self.logged = []

    def song(self):
        return self._song

    def handle(self):
        return 1

    def request_rebuild_midi_map(self):
        pass

    def log_message(self, text):
        self.logged.append(text)


ENTRY_ACK = rp.HEADER + (rp.CATEGORY, rp.REPLY_ACK, 0xF7)  # as the hardware sends it


class Surface(unittest.TestCase):
    display = "labels"

    def setUp(self):
        # On/off switch first, as on every Live device; SKIP_PARAMS drops it.
        self.params = [Param("Device On", 0, 1, 1, quantized=True)] + [
            Param("Param %d" % i, 0, 1, 0.5) for i in range(1, 21)]
        self.song, self.device = make_song(self.params)
        self.c = FakeCInstance(self.song)
        self.s = (rs.OxiE16RemotePixels if self.display == "pixels" else OxiE16Remote)(self.c)

    def tick(self, n=1):
        for _ in range(n):
            self.s.update_display()

    def sent_with(self, command):
        return [m for m in self.c.sent
                if m[:len(rp.HEADER)] == rp.HEADER and m[len(rp.HEADER) + 1] == command]

    def link(self):
        self.tick(rs.STARTUP_TICKS)
        self.s.receive_midi(ENTRY_ACK)
        self.c.sent[:] = []
        self.tick()

    def labels_raw(self):
        msg = self.sent_with(rp.CMD_LABELS)[-1]
        return bytes(rp.unpack7(list(msg[len(rp.HEADER) + 2:-1])))

    # -- the link

    def test_enters_remote_mode_after_startup(self):
        self.tick(rs.STARTUP_TICKS)
        self.assertIn(rp.enter(), self.c.sent)

    def test_nothing_drawn_before_ack(self):
        self.tick(rs.STARTUP_TICKS + 3)
        self.assertEqual(self.sent_with(rp.CMD_LABELS), [])
        self.assertEqual(self.sent_with(rp.CMD_RING), [])

    def test_retries_entry_until_answered(self):
        self.tick(rs.STARTUP_TICKS + rs.ENTRY_RETRY_TICKS * 2)
        self.assertGreaterEqual(self.c.sent.count(rp.enter()), 3)

    def test_ack_draws_labels_and_all_rings(self):
        self.link()
        self.assertEqual(len(self.sent_with(rp.CMD_LABELS)), 1)
        ring = self.sent_with(rp.CMD_RING)[-1]
        raw = rp.unpack7(list(ring[len(rp.HEADER) + 2:-1]))
        self.assertEqual(len(raw), 7 * 16)

    def test_labels_skip_device_switch(self):
        self.link()
        raw = self.labels_raw()
        self.assertTrue(raw.startswith(b"Filter 1/2"))
        self.assertEqual(raw[16:20], b"Par1")

    def test_ignores_cc_until_linked(self):
        self.tick(rs.STARTUP_TICKS)
        before = self.params[1].value
        self.s.receive_midi((0xB0, 1, 0x01))
        self.assertEqual(self.params[1].value, before)

    def test_missing_keepalive_ack_unlinks(self):
        self.link()
        self.tick(rs.KEEPALIVE_TICKS + rs.KEEPALIVE_TIMEOUT_TICKS + 1)
        self.assertFalse(self.s._linked)
        self.s.receive_midi((0xB0, 1, 0x01))  # ignored now
        self.assertEqual(self.params[1].value, 0.5)

    def test_keepalive_ack_repaints(self):
        self.link()
        self.tick(rs.KEEPALIVE_TICKS)
        self.c.sent[:] = []
        self.s.receive_midi(ENTRY_ACK)
        self.tick()
        self.assertEqual(len(self.sent_with(rp.CMD_LABELS)), 1)

    def test_disconnect_exits(self):
        self.link()
        self.s.disconnect()
        self.assertEqual(self.c.sent[-1], rp.exit_mode())

    # -- input

    def test_turn_moves_parameter_and_ring(self):
        self.link()
        self.s.receive_midi((0xB0, 1, 0x02))  # encoder 1, +2
        self.assertAlmostEqual(self.params[1].value, 0.5 + 2.0 / 256)
        self.c.sent[:] = []
        self.tick()
        self.assertEqual(len(self.sent_with(rp.CMD_RING)), 1)

    def test_turn_shows_name_and_value(self):
        self.link()
        self.s.receive_midi((0xB0, 1, 0x7F))  # -1
        self.tick()
        self.assertTrue(self.labels_raw()[:15].decode().startswith("Param 1 0.50"))

    def test_value_display_reverts(self):
        self.link()
        self.s.receive_midi((0xB0, 1, 0x01))
        self.tick(rs.VALUE_SHOW_TICKS + 1)
        self.assertTrue(self.labels_raw().startswith(b"Filter 1/2"))

    def test_other_channel_ignored(self):
        self.link()
        self.s.receive_midi((0xB1, 1, 0x01))
        self.assertEqual(self.params[1].value, 0.5)

    def test_shift_tap_toggles_mixer(self):
        self.link()
        self.s.receive_midi((0x90, 16, 127))
        self.s.receive_midi((0x80, 16, 0))
        self.tick()
        self.assertEqual(self.s._page, rs.FIRST_MIXER_PAGE)
        self.assertTrue(self.labels_raw().startswith(b"Mix 1-4"))
        self.s.receive_midi((0x90, 16, 127))
        self.s.receive_midi((0x90, 16, 0))   # Note On velocity 0 is a release too
        self.assertEqual(self.s._page, rs.DEVICE_PAGE)

    def test_a_page_is_two_banks_of_eight(self):
        # Sixteen encoders carry two of Live's eight-parameter banks: the top two rows
        # one, the bottom two rows the next. Twenty parameters make three banks, so two
        # pages, with the last bank half empty.
        self.link()
        first = [self.s._label_at(i) for i in range(oxi_e16.SLOTS)]
        self.assertEqual(first[0], abbreviate("Param 1"))
        self.assertEqual(first[oxi_e16.BANK_SIZE], abbreviate("Param 9"),
                         "the bottom half starts the next bank")
        self.assertEqual(first[-1], abbreviate("Param 16"))

        self.s.receive_midi((0x90, 16, 127))
        self.s.receive_midi((0x90, 15, 127))  # encoder 16: next bank
        self.s.receive_midi((0x80, 15, 0))
        self.s.receive_midi((0x80, 16, 0))
        self.tick()
        second = [self.s._label_at(i) for i in range(oxi_e16.SLOTS)]
        self.assertEqual(second[0], abbreviate("Param 17"),
                         "a page step advances by a whole page, not one bank")
        self.assertEqual(second[4:], ["-"] * (oxi_e16.SLOTS - 4),
                         "the short bank pads instead of pulling parameters forward")

    def test_bank_names_are_recorded_for_the_page(self):
        self.link()
        self.assertEqual(len(self.s._bank_names), 2)

    def test_shift_bank_does_not_toggle(self):
        self.link()
        self.s.receive_midi((0x90, 16, 127))
        self.s.receive_midi((0x90, 15, 127))  # encoder 16: next bank
        self.s.receive_midi((0x80, 15, 0))
        self.s.receive_midi((0x80, 16, 0))
        self.assertEqual(self.s._page, rs.DEVICE_PAGE)
        self.assertEqual(self.s._bank, 1)

    def test_shift_turn_is_fine(self):
        self.link()
        self.s.receive_midi((0x90, 16, 127))
        self.s.receive_midi((0xB0, 1, 0x01))
        self.s.receive_midi((0x80, 16, 0))
        self.assertAlmostEqual(self.params[1].value, 0.5 + 1.0 / 256 / rs.FINE_DIVISOR)
        self.assertEqual(self.s._page, rs.DEVICE_PAGE)  # turning used the Shift

    def test_double_press_resets(self):
        self.link()
        self.params[1].value = 0.9
        self.s.receive_midi((0x90, 0, 127))
        self.s.receive_midi((0x80, 0, 0))
        self.assertEqual(self.params[1].value, 0.9)  # one press does nothing
        self.s.receive_midi((0x90, 0, 127))
        self.assertEqual(self.params[1].value, 0.5)

    def test_mixer_pan_is_bipolar_and_coloured(self):
        self.link()
        self.s._set_page(rs.FIRST_MIXER_PAGE)
        self.c.sent[:] = []
        self.tick()
        raw = rp.unpack7(list(self.sent_with(rp.CMD_RING)[-1][len(rp.HEADER) + 2:-1]))
        records = [raw[i:i + 7] for i in range(0, len(raw), 7)]
        pan = records[2 * 4]   # row 3, column 1
        self.assertEqual(pan[0], 8)
        self.assertEqual(pan[6], 1)                 # bipolar
        self.assertEqual(pan[1:4], [rp.BRIGHTNESS, 0, 0])  # red track
        self.assertEqual(records[3 * 4][6], 0)      # volume is not

    def test_swapping_device_survives_dead_listeners(self):
        # Live raises Boost.Python.ArgumentError (a TypeError) when unsubscribing from a
        # device it has already deleted.
        self.link()

        def dead(*args):
            raise TypeError("Python argument types in Device.remove_name_listener")
        for obj in [self.device] + self.params:
            obj.__dict__["_listeners"] = {}
            for name in ("remove_name_listener", "remove_value_listener",
                         "remove_parameters_listener"):
                obj.__dict__[name] = dead
        fresh = [Param("Device On", 0, 1, 1, quantized=True), Param("Cutoff", 0, 1, 0.2)]
        new_device = Obj(name="Reverb", class_name="NoSuchDevice", parameters=fresh)
        self.song.tracks[0].view.selected_device = new_device
        self.s._rebind()
        self.c.sent[:] = []
        self.tick()
        self.assertTrue(self.labels_raw().startswith(b"Reverb"))
        self.s.receive_midi((0xB0, 1, 0x01))
        self.assertGreater(fresh[1].value, 0.2)

    def test_shift_bank_survives_fresh_device_wrappers(self):
        # Live returns a new wrapper object on every read of selected_device; they compare
        # equal, but are not identical.
        class Wrapper(object):
            def __init__(self, device):
                self.__dict__["_d"] = device

            def __getattr__(self, name):
                return getattr(self._d, name)

            def __eq__(self, other):
                return isinstance(other, Wrapper) and other._d is self._d

            def __ne__(self, other):
                return not self == other

        device = self.device

        class View(Obj):
            @property
            def selected_device(self):
                return Wrapper(device)

        self.song.tracks[0].view = View()
        self.s._rebind()
        self.link()
        self.s.receive_midi((0x90, 16, 127))
        self.s.receive_midi((0x90, 15, 127))
        self.s.receive_midi((0x80, 15, 0))
        self.s.receive_midi((0x80, 16, 0))
        self.assertEqual(self.s._bank, 1)
        self.tick()
        self.assertTrue(self.labels_raw().startswith(b"Filter 2/2"))

    def shift_press(self, encoder):
        self.s.receive_midi((0x90, 16, 127))
        self.s.receive_midi((0x90, encoder - 1, 127))
        self.s.receive_midi((0x80, encoder - 1, 0))
        self.s.receive_midi((0x80, 16, 0))

    def test_shift_4_and_1_step_tracks(self):
        self.link()
        self.shift_press(4)
        self.assertIs(self.song.view.selected_track, self.song.tracks[1])
        self.shift_press(1)
        self.shift_press(1)   # already first: stays
        self.assertIs(self.song.view.selected_track, self.song.tracks[0])
        self.assertEqual(self.s._page, rs.DEVICE_PAGE)   # Shift was used: no toggle

    def test_track_steps_reach_returns_and_master(self):
        self.link()
        for _ in range(10):
            self.shift_press(4)
        self.assertIs(self.song.view.selected_track, self.song.master_track)

    def test_shift_8_and_5_step_devices(self):
        self.link()
        track = self.song.tracks[0]
        self.shift_press(8)
        self.assertIs(track.view.selected_device, track.devices[1])
        self.shift_press(8)   # already last: stays
        self.assertIs(track.view.selected_device, track.devices[1])
        self.shift_press(5)
        self.assertIs(track.view.selected_device, track.devices[0])

    def test_track_and_device_steps_only_on_the_device_page(self):
        self.link()
        self.s._set_page(rs.FIRST_MIXER_PAGE)
        self.shift_press(4)
        self.shift_press(8)
        self.assertIs(self.song.view.selected_track, self.song.tracks[0])
        self.assertIs(self.song.tracks[0].view.selected_device, self.device)

    def test_mixer_banks_stop_at_last_track(self):
        self.link()
        self.s._set_page(rs.FIRST_MIXER_PAGE)
        self.s._step(1)   # only 4 tracks: nowhere to go
        self.assertEqual(self.s._page, rs.FIRST_MIXER_PAGE)


def ink(canvas, key):
    """Lit pixels in a region."""
    return sum(bin(b).count("1") for b in canvas.region_bytes(*rd.region(key)))


class PixelSurface(Surface):
    display = "pixels"

    def rect_ack(self, message):
        raw = rp.unpack7(list(message[len(rp.HEADER) + 2:-1]))
        reply = [rp.CMD_RECT, 0] + raw[:4]
        return rp.HEADER + (rp.REPLY_ACK,) + tuple(rp.pack7(reply)) + (0xF7,)

    def screen(self):
        """Rebuild what the E16 shows from the full frame and acknowledged rectangles."""
        canvas = rd.Canvas()
        for m in self.all_sent:
            body = m[len(rp.HEADER) + 1:]
            if body[0] == rp.CMD_FRAMEBUFFER:
                pages = rp.unpack7(list(body[1:-1]))
                for i, byte in enumerate(pages):
                    x, page = i % 128, i // 128
                    for bit in range(8):
                        canvas.pixel(x, page * 8 + bit, bool(byte >> bit & 1))
            elif body[0] == rp.CMD_RECT:
                raw = rp.unpack7(list(body[1:-1]))
                x, y, w, h = raw[:4]
                pixels = raw[4:4 + (w + 7) // 8 * h]
                for row in range(h):
                    for col in range(w):
                        byte = pixels[row * ((w + 7) // 8) + col // 8]
                        canvas.pixel(x + col, y + row, bool(byte & (0x80 >> (col % 8))))
        return canvas

    def setUp(self):
        Surface.setUp(self)
        self.all_sent = []
        real = self.c.sent

        class Recorder(list):
            def append(inner, item):
                self.all_sent.append(item)
                list.append(inner, item)
        self.c.sent = Recorder(real)

    def expected(self, draw):
        canvas = rd.Canvas()
        draw(canvas)
        return canvas

    # Labels-specific behaviour does not apply here.
    def test_labels_skip_device_switch(self):
        pass

    def test_turn_shows_name_and_value(self):
        pass

    def test_value_display_reverts(self):
        pass

    def test_keepalive_ack_repaints(self):
        self.link()
        self.tick(rs.KEEPALIVE_TICKS)
        self.c.sent[:] = []
        self.s.receive_midi(ENTRY_ACK)
        self.tick()
        self.assertEqual(len(self.sent_with(rp.CMD_FRAMEBUFFER)), 1)

    def test_shift_tap_toggles_mixer(self):
        self.link()
        self.s.receive_midi((0x90, 16, 127))
        self.s.receive_midi((0x80, 16, 0))
        self.tick()
        self.assertEqual(self.s._page, rs.FIRST_MIXER_PAGE)
        self.s.receive_midi((0x90, 16, 127))
        self.s.receive_midi((0x90, 16, 0))
        self.assertEqual(self.s._page, rs.DEVICE_PAGE)

    def test_ack_draws_labels_and_all_rings(self):
        self.link()
        ring = self.sent_with(rp.CMD_RING)[-1]
        self.assertEqual(len(rp.unpack7(list(ring[len(rp.HEADER) + 2:-1]))), 7 * 16)

    def test_shift_bank_survives_fresh_device_wrappers(self):
        pass  # covered in labels mode; the bank logic is display-independent

    def test_swapping_device_survives_dead_listeners(self):
        pass  # likewise

    # -- pixels

    def ack_all(self, rounds=40):
        """Answer every rectangle as the E16 would, until nothing more is sent."""
        for _ in range(rounds):
            rects = self.sent_with(rp.CMD_RECT)
            self.c.sent[:] = []
            if not rects:
                return
            for m in rects:
                self.s.receive_midi(self.rect_ack(m))

    def settle(self, ticks=1):
        for _ in range(ticks):
            self.tick()
            self.ack_all()

    def cell(self, canvas, cell):
        return canvas.region_bytes(*rd.region(cell))

    def banner(self, canvas, row):
        """The banner strip itself, which is shorter than the cell row it sits over."""
        y = 0 if row == 0 else rd.SCREEN_HEIGHT - rd.BANNER_HEIGHT
        return canvas.region_bytes(0, y, rd.SCREEN_WIDTH, rd.BANNER_HEIGHT)

    def test_link_sends_one_full_frame_and_no_labels(self):
        self.link()
        self.assertEqual(len(self.sent_with(rp.CMD_FRAMEBUFFER)), 1)
        self.assertEqual(self.sent_with(rp.CMD_LABELS), [])
        frame = self.sent_with(rp.CMD_FRAMEBUFFER)[0]
        self.assertEqual(len(rp.unpack7(list(frame[len(rp.HEADER) + 2:-1]))), 1024)

    def test_frame_shows_cells_and_device_banner(self):
        self.link()
        want = self.expected(lambda c: (
            rd.draw_cell(c, 4, "Param 5"),
            rd.draw_banner(c, 0, "Filter 1/2", "Bank 1 - Track 1")))
        got = self.screen()
        self.assertEqual(self.cell(got, 4), self.cell(want, 4))
        self.assertEqual(self.banner(got, 0), self.banner(want, 0))

    def test_device_banner_goes_away(self):
        self.link()
        self.settle(rs.VALUE_SHOW_TICKS + 2)
        want = self.expected(lambda c: rd.draw_cell(c, 0, "Param 1"))
        self.assertEqual(self.cell(self.screen(), 0), self.cell(want, 0))

    def test_turn_sends_rects_one_at_a_time(self):
        self.s.cell_values = True
        self.link()
        self.settle(rs.VALUE_SHOW_TICKS + 2)
        self.c.sent[:] = []
        self.s.receive_midi((0xB0, 1, 0x40 - 0x30))  # encoder 1 up by 16
        self.tick()
        self.assertEqual(len(self.sent_with(rp.CMD_RECT)), 1)
        first = self.sent_with(rp.CMD_RECT)[0]
        self.c.sent[:] = []
        self.s.receive_midi(self.rect_ack(first))
        self.assertEqual(len(self.sent_with(rp.CMD_RECT)), 1)  # the ACK released the next

    def test_turn_highlights_cell_and_banners_the_value(self):
        self.link()
        self.s.receive_midi((0xB0, 1, 0x7F))
        self.settle(2)
        got = self.screen()
        want = self.expected(lambda c: (rd.draw_cell(c, 0, "Param 1", highlighted=True),
                                        rd.draw_banner(c, 3, "Param 1", "0.50")))
        self.assertEqual(self.cell(got, 0), self.cell(want, 0))
        for cell in (12, 13, 14, 15):
            self.assertEqual(self.cell(got, cell), self.cell(want, cell))

    def test_bottom_encoder_banners_the_top_row(self):
        self.link()
        self.s.receive_midi((0xB0, 14, 0x7F))   # encoder 14, bottom row
        self.settle(2)
        want = self.expected(lambda c: rd.draw_banner(c, 0, "Param 14", "0.50"))
        self.assertEqual(self.banner(self.screen(), 0), self.banner(want, 0))

    def test_the_screen_follows_the_half_being_used(self):
        # Eight cells, sixteen encoders. Touching the bottom half swaps what is on
        # screen; a cell stands for a different encoder afterwards.
        self.link()
        self.assertEqual(self.s._half, 0)
        first = self.cell(self.screen(), 0)

        self.s.receive_midi((0xB0, 9, 0x7F))    # encoder 9: the bottom half
        self.settle(3)
        self.assertEqual(self.s._half, 1)
        self.assertEqual(self.s._cell_slot(0), BANK_SIZE,
                         "cell 0 should now stand for the first encoder of that half")
        self.assertNotEqual(self.cell(self.screen(), 0), first)

        self.s.receive_midi((0xB0, 1, 0x7F))    # encoder 1: back to the top half
        self.settle(3)
        self.assertEqual(self.s._half, 0)
        self.assertEqual(self.s._cell_slot(0), 0)

    def test_a_half_swap_redraws_everything(self):
        # Every cell means something else, so a full frame beats eight rectangles.
        self.link()
        self.c.sent[:] = []
        self.s.receive_midi((0xB0, 9, 0x7F))
        self.tick()   # not settle(): acknowledging clears the record of what was sent
        self.assertEqual(len(self.sent_with(rp.CMD_FRAMEBUFFER)), 1)

    def test_highlight_clears(self):
        self.link()
        self.s.receive_midi((0xB0, 1, 0x7F))
        self.settle(rs.VALUE_SHOW_TICKS + 3)
        got = self.screen()
        want = self.expected(lambda c: rd.draw_cell(c, 0, "Param 1"))
        self.assertEqual(self.cell(got, 0), self.cell(want, 0))
        # Encoder 1 banners the far row, so a cell there says whether it went too.
        want = self.expected(lambda c: rd.draw_cell(c, 4, "Param 5"))
        self.assertEqual(self.cell(got, 4), self.cell(want, 4))

    def test_shift_shows_device_banner(self):
        self.link()
        self.settle(rs.VALUE_SHOW_TICKS + 2)
        self.s.receive_midi((0x90, 16, 127))
        self.settle(2)
        want = self.expected(
            lambda c: rd.draw_banner(c, 0, "Filter 1/2", "Bank 1 - Track 1"))
        self.assertEqual(self.banner(self.screen(), 0), self.banner(want, 0))

    def test_cells_are_not_starved_by_a_changing_cell(self):
        # A continuous turn on encoder 1, while encoder 2's value also changes once.
        # Encoder 2 must get through even though cell 0 is always different again by the
        # time each ACK arrives.
        self.s.cell_values = True   # only then does a turned cell change on every step
        self.link()
        self.settle(rs.VALUE_SHOW_TICKS + 2)
        self.params[2].value = 0.9
        self.s.receive_midi((0xB0, 1, 0x08))
        self.tick()
        sent = []
        for _ in range(12):
            rect = [m for m in self.all_sent if m[len(rp.HEADER) + 1] == rp.CMD_RECT][-1]
            sent.append(tuple(rp.unpack7(list(rect[len(rp.HEADER) + 2:-1]))[:4]))
            self.s.receive_midi((0xB0, 1, 0x08))
            self.s.receive_midi(self.rect_ack(rect))
        self.assertIn(rd.region(1), sent)
        self.assertGreaterEqual(sent.count(rd.region(0)), 3)

    def test_cells_show_names_only_by_default(self):
        self.link()
        self.settle(rs.VALUE_SHOW_TICKS + 2)
        self.params[5].value = 0.9   # a value change alone redraws nothing
        self.c.sent[:] = []
        self.tick(2)
        self.assertEqual(self.sent_with(rp.CMD_RECT), [])
        want = self.expected(lambda c: rd.draw_cell(c, 4, "Param 5"))
        self.assertEqual(self.cell(self.screen(), 4), self.cell(want, 4))

    def test_cell_values_when_asked(self):
        self.s.cell_values = True
        self.link()
        self.settle(rs.VALUE_SHOW_TICKS + 2)
        want = self.expected(lambda c: rd.draw_cell(c, 4, "Param 5", "0.50"))
        self.assertEqual(self.cell(self.screen(), 4), self.cell(want, 4))

    def test_track_change_shows_the_banner(self):
        self.link()
        self.settle(rs.VALUE_SHOW_TICKS + 2)
        self.song.view.selected_track = self.song.tracks[1]   # same device, new track
        self.settle(2)
        want = self.expected(
            lambda c: rd.draw_banner(c, 0, "Filter 1/2", "Bank 1 - Track 2"))
        self.assertEqual(self.banner(self.screen(), 0), self.banner(want, 0))

    def test_unchanged_screen_sends_nothing(self):
        self.link()
        self.settle(rs.VALUE_SHOW_TICKS + 2)
        self.c.sent[:] = []
        self.tick(3)
        self.assertEqual(self.sent_with(rp.CMD_RECT), [])

    def test_lost_rect_is_retried(self):
        self.link()
        self.s.receive_midi((0xB0, 1, 0x7F))
        self.tick()
        self.c.sent[:] = []
        self.tick(rs.RECT_TIMEOUT_TICKS + 1)
        self.assertGreaterEqual(len(self.sent_with(rp.CMD_RECT)), 1)

    def test_nack_falls_back_to_full_frame(self):
        self.link()
        self.s.receive_midi((0xB0, 1, 0x7F))
        self.tick()
        rect = self.sent_with(rp.CMD_RECT)[-1]
        raw = rp.unpack7(list(rect[len(rp.HEADER) + 2:-1]))
        nack = rp.HEADER + (rp.REPLY_NACK,) + tuple(rp.pack7([rp.CMD_RECT, 3] + raw[:4])) \
            + (0xF7,)
        self.c.sent[:] = []
        self.s.receive_midi(nack)
        self.tick()
        self.assertEqual(len(self.sent_with(rp.CMD_FRAMEBUFFER)), 1)


class EntryPoints(unittest.TestCase):
    """Each Control Surface folder builds its own variant."""

    def test_each_entry_builds_its_variant(self):
        import importlib
        for package, display in (("OXI_E16_Remote", "labels"),
                                 ("OXI_E16_Remote_Pixels", "pixels")):
            song, _ = make_song([Param("Device On", 0, 1, 1, quantized=True)])
            surface = importlib.import_module(package).create_instance(FakeCInstance(song))
            self.assertIsInstance(surface, OxiE16Remote)
            self.assertEqual(surface.display, display, package)

if __name__ == "__main__":
    unittest.main()
