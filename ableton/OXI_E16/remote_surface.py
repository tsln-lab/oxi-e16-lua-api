"""OXI E16 <-> Ableton Live over OXI's Remote Mode. No Lua script on the E16.

Everything about *what* the encoders control is inherited from OxiE16: device page and
mixer pages, banks, Live's curated parameter order, relative nudging, echo suppression,
listener bookkeeping. This class replaces only the transport:

- **Out.** Remote Mode SysEx (`remote_protocol`): one labels message for the title and
  sixteen 4-character labels, and batched RGB ring messages. Rings can be bipolar, so pan
  and other symmetric parameters draw from the centre.
- **In.** Plain MIDI on channel 1: CC 1-16 carry relative turns, notes 0-15 presses, note
  16 Shift. Live only delivers those to a script that forwards them in its MIDI map, so
  `build_midi_map` does.

Because the E16 has no pages of its own in Remote Mode, the modes are driven from here:

    tap Shift                 device page <-> mixer
    Shift + press enc 13/16   previous / next bank (device parameters, or four tracks)
    Shift + turn              fine adjustment, 1/8 step, for continuous parameters
    double-press an encoder   reset that parameter to its default

Turning an encoder shows the parameter's full name and Live's own value text in the
title for a moment ("Frequency 2.50k"), which the Lua version could not do.

UNVERIFIED ON HARDWARE. The protocol layer is tested against the guide's worked examples
(ableton/tests); the Live side has not run yet. See the docs page "Ableton Live (Remote
Mode)" for what to check first.
"""

import time
from contextlib import contextmanager

try:
    import Live  # only exists inside Live
except ImportError:  # pragma: no cover - off-line syntax checks
    Live = None

from . import remote_protocol as rp
from .oxi_e16 import (
    DEVICE_PAGE,
    FIRST_MIXER_PAGE,
    SLOTS,
    STRIPS,
    ControlSurface,
    OxiE16,
    _ascii,
)

# Live's update_display tick is ~100 ms, so tick counts below are tenths of a second.
STARTUP_TICKS = 5           # let Live open the ports before the first message
ENTRY_RETRY_TICKS = 5       # resend "enter Remote Mode" until the E16 answers
# Resend the entry request this often while linked, and treat a missing ACK as the E16
# having gone away (power cycle, cable). The guide says re-entry is safe while active.
# Every entry ACK triggers a full redraw, so even if re-entry resets the display it is
# repainted at once. 0 disables the keepalive.
KEEPALIVE_TICKS = 30
KEEPALIVE_TIMEOUT_TICKS = 10
VALUE_SHOW_TICKS = 15       # how long a turned parameter's value stays in the title
DOUBLE_PRESS_S = 0.4        # two presses this close together reset to default
FINE_DIVISOR = 8            # Shift + turn moves a continuous parameter 1/8 as far
MIXER_SPEED = 2             # mixer turns move continuous parameters this much faster
BANK_PREV_ENCODER = 12      # 0-based: encoder 13, bottom-left
BANK_NEXT_ENCODER = 15      # encoder 16, bottom-right
RING_OFF = (0, 0, 0)
# Bring-up tracing to Log.txt: the first entry requests and draws, every SysEx received,
# and the first TRACE_LIMIT other messages. Turn off once the link is known to work.
TRACE = False
TRACE_LIMIT = 40


def is_bipolar(param):
    """Symmetric around zero, like pan: draw the ring from the centre."""
    try:
        low, high = param.min, param.max
    except (RuntimeError, AttributeError):
        return False
    span = high - low
    return low < 0 < high and abs(low + high) <= span * 1e-6


def value_text(param):
    """Live's own display string for the current value, e.g. "2.50 kHz" or "-12.0 dB"."""
    for read in (lambda: param.str_for_value(param.value), lambda: str(param)):
        try:
            text = _ascii(read(), rp.TITLE_CHARS)
        except Exception:
            continue
        if text:
            return text
    return ""


@contextmanager
def _nothing():
    yield


class OxiE16Remote(OxiE16):

    def __init__(self, c_instance, *a, **k):
        # Set before the base __init__, which already rebinds and so reaches the
        # overrides below.
        self._linked = False
        self._ticks = 0
        self._last_entry = None   # tick the last entry request went out
        self._awaiting = False    # an entry request is waiting for its ACK
        self._ring_dirty = set()
        self._labels_dirty = False
        self._shown = None        # (slot, until_tick): parameter value in the title
        self._shift = False
        self._shift_used = False  # Shift was combined with something, so no mode toggle
        self._last_press = {}
        self._mixer_page = FIRST_MIXER_PAGE
        self._traced = {}         # kind -> count, for TRACE
        OxiE16.__init__(self, c_instance, *a, **k)
        # The base class subscribes to `received_midi` for its SysEx. This class handles
        # receive_midi itself (see there), so drop that subscription to rule out double
        # handling should the base dispatch ever run.
        if not self._own_midi_dispatch:
            try:
                self.remove_received_midi_listener(self._on_received_midi)
            except Exception:
                pass
        self._own_midi_dispatch = True
        self._trace("init", "Remote surface loaded")
        try:
            self._c.request_rebuild_midi_map()
        except Exception as err:
            self._log("cannot request a MIDI map: %s" % (err,))

    # -- Live plumbing ----------------------------------------------------------

    def build_midi_map(self, midi_map_handle):
        """Forward the E16's turns and presses to this script.

        Live delivers a CC or note to a control surface only if the MIDI map forwards it.
        This script registers no control elements, so it forwards the raw messages itself:
        CC 1-16 and notes 0-16 on channel 1, which is everything Remote Mode sends.
        """
        try:
            ControlSurface.build_midi_map(self, midi_map_handle)
        except Exception as err:
            self._log("base build_midi_map failed: %s" % (err,))
        if Live is None:
            return
        try:
            handle = self._c.handle()
            for encoder in range(rp.ENCODERS):
                Live.MidiMap.forward_midi_cc(handle, midi_map_handle, rp.MIDI_CHANNEL,
                                             rp.FIRST_CC + encoder)
            for note in range(rp.SHIFT_NOTE + 1):
                Live.MidiMap.forward_midi_note(handle, midi_map_handle, rp.MIDI_CHANNEL,
                                               note)
        except Exception as err:
            self._log("cannot forward E16 input: %s" % (err,))

    def receive_midi(self, midi_bytes):
        self._trace("call", "receive_midi")
        self._dispatch((midi_bytes,))

    def receive_midi_chunk(self, midi_chunk):
        self._trace("call", "receive_midi_chunk (%d)" % len(midi_chunk))
        self._dispatch(midi_chunk)

    def _trace(self, kind, text, limit=TRACE_LIMIT):
        if not TRACE:
            return
        count = self._traced.get(kind, 0)
        if count >= limit:
            return
        self._traced[kind] = count + 1
        self._log("trace %s: %s" % (kind, text))

    @staticmethod
    def _hex(midi_bytes, limit=24):
        text = " ".join("%02X" % b for b in list(midi_bytes)[:limit])
        return text + (" ..." if len(midi_bytes) > limit else "")

    def _dispatch(self, messages):
        """Handle everything here, never in the base class.

        The base dispatcher looks each CC and note up in its registry of control elements,
        finds none, and logs "Got unknown message" for every detent. component_guard()
        keeps what the base path would have given: parameter writes batched, and MIDI-map
        rebuilds held back until the handler returns.
        """
        guard = getattr(self, "component_guard", None)
        with (guard() if callable(guard) else _nothing()):
            for midi_bytes in messages:
                self._handle_midi(midi_bytes)

    def _handle_midi(self, midi_bytes):
        try:
            if not midi_bytes:
                return
            if midi_bytes[0] == 0xF0:
                reply = rp.parse_reply(midi_bytes)
                self._trace("rx sysex", "%s -> %r" % (self._hex(midi_bytes), reply), 1000)
                self._on_reply(reply)
                return
            if midi_bytes[0] & 0xE0 == 0x80:  # notes: presses and Shift, always traced
                self._trace("rx note", "%s (shift=%s)" % (self._hex(midi_bytes), self._shift),
                            1000)
            else:
                self._trace("rx", "%s (linked=%s)" % (self._hex(midi_bytes), self._linked))
            if len(midi_bytes) != 3 or (midi_bytes[0] & 0x0F) != rp.MIDI_CHANNEL:
                return
            if not self._linked:
                # Outside Remote Mode the E16 is running an ordinary scene, whose CCs
                # mean something else entirely. Do not act on them.
                return
            kind, number, value = midi_bytes[0] & 0xF0, midi_bytes[1], midi_bytes[2]
            if kind == 0xB0:
                encoder = number - rp.FIRST_CC
                if 0 <= encoder < rp.ENCODERS:
                    self._on_turn(encoder, rp.relative(value))
            elif kind == 0x90 and value > 0:
                self._on_press(number)
            elif kind == 0x80 or kind == 0x90:
                self._on_release(number)
        except Exception as err:
            self._log("bad input %r: %s" % (midi_bytes, err))

    def _send_raw(self, message):
        try:
            self._send_midi(tuple(message))
        except Exception as err:
            self._log("send failed: %s" % (err,))

    # -- the link ---------------------------------------------------------------

    def _send_entry(self):
        self._last_entry = self._ticks
        self._awaiting = True
        self._trace("tx enter", "tick %d, linked=%s" % (self._ticks, self._linked), 5)
        self._send_raw(rp.enter())

    def _on_reply(self, reply):
        if reply is None:
            return
        if reply[0] == "entered":
            self._awaiting = False
            if not self._linked:
                self._log("Remote Mode active")
                self._linked = True
            # Repaint on every ACK, keepalives included: cheap (~230 bytes), and it covers
            # a re-entry that resets the display, and an E16 that rebooted in between.
            self._request_full()
        elif reply[0] == "nack":
            _, command, status, address = reply
            self._log("E16 refused command %02X: %s %r" % (
                command, rp.NACK_REASONS.get(status, "status %d" % status), address))

    def _tick_link(self):
        if self._ticks < STARTUP_TICKS:
            return
        since = None if self._last_entry is None else self._ticks - self._last_entry
        if not self._linked:
            if since is None or since >= ENTRY_RETRY_TICKS:
                self._send_entry()
            return
        if self._awaiting and since >= KEEPALIVE_TIMEOUT_TICKS:
            self._log("E16 stopped answering; re-entering Remote Mode")
            self._linked = False
            self._awaiting = False
            self._shift = False
            return
        if KEEPALIVE_TICKS and not self._awaiting and since >= KEEPALIVE_TICKS:
            self._send_entry()

    def _announce_disconnect(self):
        # Hand the E16 back to its own firmware. There is no acknowledgement to wait for.
        self._send_raw(rp.exit_mode())

    # -- output -----------------------------------------------------------------

    def update_display(self):
        self._ticks += 1
        try:
            self._tick_link()
        except Exception as err:
            self._log("link tick failed: %s" % (err,))
        OxiE16.update_display(self)  # full state or dirty values, via the overrides
        try:
            self._flush()
        except Exception as err:
            self._log("flush failed: %s" % (err,))

    def _rebind(self):
        self._shown = None
        OxiE16._rebind(self)

    def _send_full_state(self):
        if not self._linked:
            self._pending_full = True  # the base cleared it; keep it for when we link
            return
        self._dirty = set()
        for slot in range(SLOTS):
            param = self._param_at(slot)
            self._sent[slot] = self._encode(param) if param is not None else None
        self._ring_dirty = set(range(SLOTS))
        self._labels_dirty = True

    def _send_value(self, slot):
        if not self._linked:
            return  # the full redraw on linking covers it
        param = self._param_at(slot)
        if param is None:
            return
        value = self._encode(param)
        if self._shown is not None and self._shown[0] == slot:
            self._labels_dirty = True  # the value text in the title follows the ring
        if value == self._sent[slot]:
            return
        self._sent[slot] = value
        self._ring_dirty.add(slot)

    def _flush(self):
        if not self._linked:
            return
        if self._shown is not None and self._ticks >= self._shown[1]:
            self._shown = None
            self._labels_dirty = True
        if self._labels_dirty:
            self._labels_dirty = False
            message = rp.labels(self._display_title(),
                                [self._label_at(slot) for slot in range(SLOTS)])
            self._trace("tx labels", "%d bytes: %s" % (len(message), self._hex(message)), 3)
            self._send_raw(message)
        if self._ring_dirty:
            records = [self._ring_record(slot) for slot in sorted(self._ring_dirty)]
            self._ring_dirty = set()
            message = rp.rings(records)
            self._trace("tx rings", "%d bytes: %s" % (len(message), self._hex(message)), 3)
            self._send_raw(message)

    def _ring_record(self, slot):
        entry = self._slot_at(slot)
        if entry is None:
            return rp.ring_record(slot, RING_OFF, 0)
        rgb = rp.scale_rgb(entry.rgb) if entry.rgb is not None else rp.SOFT_WHITE
        amount = self._sent[slot]
        if amount is None:
            amount = self._encode(entry.parameter)
        return rp.ring_record(slot, rgb, amount, is_bipolar(entry.parameter))

    def _display_title(self):
        """The page title, or for a moment after a turn, that parameter and its value."""
        if self._shown is None:
            return self._title
        param = self._param_at(self._shown[0])
        if param is None:
            return self._title
        try:
            name = _ascii(param.name, 64)
        except (RuntimeError, AttributeError):
            name = ""
        value = value_text(param)
        room = rp.TITLE_CHARS - len(value) - 1
        if not value:
            return name[:rp.TITLE_CHARS] or self._title
        if room < 1:
            return value[:rp.TITLE_CHARS]
        return name[:room] + " " + value

    # -- input ------------------------------------------------------------------

    def _on_turn(self, encoder, increment):
        if self._shift:
            self._shift_used = True
        entry = self._slot_at(encoder)
        if entry is None or not increment:
            return
        if not entry.quantized:
            if self._page != DEVICE_PAGE:
                increment *= MIXER_SPEED
            if self._shift:
                increment = increment / float(FINE_DIVISOR)
        self._nudge(encoder, increment)
        self._shown = (encoder, self._ticks + VALUE_SHOW_TICKS)
        self._labels_dirty = True

    def _on_press(self, note):
        if note == rp.SHIFT_NOTE:
            self._shift = True
            self._shift_used = False
            return
        if not 0 <= note < rp.ENCODERS:
            return
        if self._shift:
            self._shift_used = True
            if note == BANK_PREV_ENCODER:
                self._step(-1)
            elif note == BANK_NEXT_ENCODER:
                self._step(1)
            self._trace("bank", "page %d bank %d" % (self._page, self._bank), 1000)
            return
        now = time.time()
        last = self._last_press.get(note)
        self._last_press[note] = now
        if last is not None and now - last <= DOUBLE_PRESS_S:
            del self._last_press[note]
            self._reset_to_default(note)

    def _on_release(self, note):
        if note == rp.SHIFT_NOTE:
            if self._shift and not self._shift_used:
                self._toggle_mode()
            self._shift = False

    def _toggle_mode(self):
        if self._page == DEVICE_PAGE:
            self._set_page(self._mixer_page)
        else:
            self._mixer_page = self._page
            self._set_page(DEVICE_PAGE)

    def _step(self, delta):
        """Shift + bottom corners: banks on the device page, four tracks on the mixer."""
        if self._page == DEVICE_PAGE:
            self._shift_bank(delta)
            return
        page = max(FIRST_MIXER_PAGE, min(self._last_mixer_page(), self._page + delta))
        self._mixer_page = page
        self._set_page(page)

    def _last_mixer_page(self):
        try:
            count = len(list(self._song().tracks))
        except (RuntimeError, AttributeError):
            count = 0
        return FIRST_MIXER_PAGE + max(0, (count - 1) // STRIPS)

    def _reset_to_default(self, slot):
        param = self._param_at(slot)
        if param is None:
            return
        try:
            if not getattr(param, "is_enabled", True):
                return
            param.value = param.default_value
        except (RuntimeError, AttributeError, TypeError) as err:
            self._log("cannot reset slot %d: %s" % (slot, err))
            return
        self._shown = (slot, self._ticks + VALUE_SHOW_TICKS)
        self._labels_dirty = True
