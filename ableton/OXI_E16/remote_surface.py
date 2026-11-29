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
    Shift + press enc 1/4     previous / next track (device page)
    Shift + press enc 5/8     previous / next device on the track (device page)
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

from . import remote_display as rd
from . import remote_protocol as rp
from .oxi_e16 import (
    BANK_SIZE,
    DEVICE_PAGE,
    FIRST_MIXER_PAGE,
    SLOTS,
    STRIPS,
    ControlSurface,
    OxiE16,
    _ascii,
    abbreviate,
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
TRACK_PREV_ENCODER = 0      # encoder 1, top-left
TRACK_NEXT_ENCODER = 3      # encoder 4, top-right
DEVICE_PREV_ENCODER = 4     # encoder 5
DEVICE_NEXT_ENCODER = 7     # encoder 8
RING_OFF = (0, 0, 0)
# A rectangle update with no ACK by then is treated as lost, and its region redrawn.
RECT_TIMEOUT_TICKS = 5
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
    """Remote Mode with the firmware's built-in labels layout: 4 characters per encoder."""

    # "labels": the firmware's layout, a 15-character title and one label per encoder.
    # "pixels": the script draws the screen itself (OxiE16RemotePixels).
    display = "labels"
    cell_values = False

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
        # Pixel display. The canvas is what the screen should show, redrawn whole;
        # _region_sent is what the E16 has confirmed (or, after a full frame, been sent),
        # per cell. Whatever differs is sent, a cell at a time.
        self._canvas = rd.Canvas()
        self._region_sent = {}
        self._frame_pending = False
        self._outstanding = None  # (cell, address, tick, bytes): the one update in flight
        self._next_region = 0     # where the next search for a changed cell starts
        self._last_title = None
        self._title_until = 0     # show the device banner until this tick
        # Eight cells, sixteen encoders: the screen shows one half and follows the half
        # being used. 0 is the top two encoder rows, 1 the bottom two.
        self._half = 0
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
        elif reply[0] == "ack":
            _, command, address = reply
            pending = self._outstanding
            if pending is not None and command == rp.CMD_RECT and address == pending[1]:
                self._region_sent[pending[0]] = pending[3]
                self._outstanding = None
                self._pump()  # next region straight away, not on the next tick
        elif reply[0] == "nack":
            _, command, status, address = reply
            self._log("E16 refused command %02X: %s %r" % (
                command, rp.NACK_REASONS.get(status, "status %d" % status), address))
            if command == rp.CMD_RECT and self._outstanding is not None:
                # Whatever went wrong, a full frame resets the screen to a known state.
                # It has no ACK, so this cannot loop on its own.
                self._outstanding = None
                self._frame_pending = True
        elif reply[0] == "other":
            self._trace("rx other", "%r" % (reply,), 20)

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
            self._outstanding = None
            self._region_sent = {}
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
        if self.display == "pixels":
            self._frame_pending = True
        else:
            self._labels_dirty = True

    def _send_value(self, slot):
        if not self._linked:
            return  # the full redraw on linking covers it
        param = self._param_at(slot)
        if param is None:
            return
        value = self._encode(param)
        if self._shown is not None and self._shown[0] == slot:
            self._mark_text(slot)  # the value text in the title follows the ring
        if value == self._sent[slot]:
            return
        self._sent[slot] = value
        self._ring_dirty.add(slot)

    def _flush(self):
        if not self._linked:
            return
        if self._shown is not None and self._ticks >= self._shown[1]:
            self._show(None)
        if self.display == "pixels":
            self._flush_pixels()
        elif self._labels_dirty:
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

    # -- pixel display ------------------------------------------------------------

    def _mark_text(self, region):
        """Labels mode: something in the title or a label may have changed.

        The pixel display needs no marking: it redraws the whole canvas and sends the
        cells that differ from what the E16 shows.
        """
        if self.display != "pixels":
            self._labels_dirty = True

    def _cell_slot(self, cell):
        """The encoder a cell stands for, in the half currently on screen."""
        return self._half * BANK_SIZE + cell

    def _slot_cell(self, slot):
        """The cell showing an encoder, or None while its half is off screen."""
        if slot is None:
            return None
        half, cell = divmod(slot, BANK_SIZE)
        return cell if half == self._half else None

    def _focus(self, slot):
        """Bring the touched encoder's half on screen."""
        if slot is None:
            return
        half = slot // BANK_SIZE
        if half != self._half:
            self._half = half
            # Every cell now stands for a different encoder, so nothing on screen is
            # reusable: a full frame beats eight rectangles.
            self._frame_pending = True

    def _show(self, slot):
        """Put a parameter's name and value on show, and highlight its cell."""
        self._focus(slot)
        self._shown = None if slot is None else (slot, self._ticks + VALUE_SHOW_TICKS)
        self._mark_text(slot)

    def _render(self):
        """Draw the whole screen into the canvas: cells, then any banner over a row."""
        canvas = self._canvas
        canvas.clear()
        shown = self._shown[0] if self._shown is not None else None
        shown_cell = self._slot_cell(shown)
        for cell in rd.regions():
            entry = self._slot_at(self._cell_slot(cell))
            if entry is None:
                continue
            value = (rd.compact_value(value_text(entry.parameter))
                     if self.cell_values else None)
            # Unabbreviated: the cell breaks the name across its lines itself, and that
            # needs the words.
            rd.draw_cell(canvas, cell, entry.name or entry.label,
                         value, cell == shown_cell)
        param = self._param_at(shown) if shown is not None else None
        if param is not None:
            entry = self._slot_at(shown)
            name = entry.name or entry.label
            rd.draw_banner(canvas, rd.banner_row(shown_cell), name, value_text(param))
        elif self._shift or self._ticks < self._title_until:
            # The device page names its track: Shift + 1/4 changes it, and a device
            # name alone does not say which track it is on.
            second = self._track_name() if self._page == DEVICE_PAGE else ""
            bank = self._half_name()
            if bank:
                # With half the encoders on screen, which bank it is matters as much as
                # which track: the labels change under the same sixteen knobs.
                second = ("%s - %s" % (bank, second)) if second else bank
            rd.draw_banner(canvas, 0, self._title, second)

    def _half_name(self):
        """The name of the bank on screen, when the page has one."""
        names = getattr(self, "_bank_names", None)
        if self._page != DEVICE_PAGE or not names or self._half >= len(names):
            return ""
        return names[self._half]

    def _flush_pixels(self):
        heading = (self._title, self._track_name() if self._page == DEVICE_PAGE else "",
                   self._half)
        if heading != self._last_title:
            # A new track, device, bank or mixer page: say which, for a moment.
            self._last_title = heading
            self._title_until = self._ticks + VALUE_SHOW_TICKS
        if self._frame_pending:
            self._frame_pending = False
            self._render()
            message = rp.framebuffer(self._canvas.pages())
            self._trace("tx frame", "%d bytes" % len(message), 3)
            self._send_raw(message)
            # A late ACK for a rectangle sent before this frame matches nothing now.
            self._outstanding = None
            self._region_sent = dict(
                (cell, self._canvas.region_bytes(*rd.region(cell)))
                for cell in rd.regions())
            return
        if self._outstanding is not None and \
                self._ticks - self._outstanding[2] >= RECT_TIMEOUT_TICKS:
            self._log("no reply to rectangle %r; redrawing it" % (self._outstanding[1],))
            self._region_sent.pop(self._outstanding[0], None)
            self._outstanding = None
        self._pump()

    def _pump(self):
        """Send the next cell that differs from the screen, one update outstanding.

        The search starts after the last cell sent, so a cell that changes constantly (a
        turned or automated parameter) cannot starve the others: an earlier version gave
        the title priority, and the cells never updated while turning (hardware,
        2026-11-26).
        """
        if self.display != "pixels" or not self._linked or self._outstanding is not None:
            return
        self._render()
        cells = rd.regions()
        for step in range(len(cells)):
            cell = cells[(self._next_region + step) % len(cells)]
            x, y, width, height = rd.region(cell)
            pixels = self._canvas.region_bytes(x, y, width, height)
            if self._region_sent.get(cell) == pixels:
                continue
            message = rp.rect(x, y, width, height, pixels)
            self._trace("tx rect", "%r, %d bytes" % (cell, len(message)), 5)
            self._send_raw(message)
            self._outstanding = (cell, rp.rect_address(x, y, width, height), self._ticks,
                                 pixels)
            self._next_region = (cell + 1) % len(cells)
            return

    def _ring_record(self, slot):
        entry = self._slot_at(slot)
        if entry is None:
            return rp.ring_record(slot, RING_OFF, 0)
        rgb = rp.scale_rgb(entry.rgb) if entry.rgb is not None else rp.SOFT_WHITE
        amount = self._sent[slot]
        if amount is None:
            amount = self._encode(entry.parameter)
        return rp.ring_record(slot, rgb, amount, is_bipolar(entry.parameter))

    def _display_title(self, width=rp.TITLE_CHARS):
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
        room = width - len(value) - 1
        if not value:
            return name[:width] or self._title
        if room < 1:
            return value[:width]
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
        self._show(encoder)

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
            elif self._page == DEVICE_PAGE and note in (TRACK_PREV_ENCODER,
                                                        TRACK_NEXT_ENCODER):
                self._select_track(-1 if note == TRACK_PREV_ENCODER else 1)
            elif self._page == DEVICE_PAGE and note in (DEVICE_PREV_ENCODER,
                                                        DEVICE_NEXT_ENCODER):
                self._select_device(-1 if note == DEVICE_PREV_ENCODER else 1)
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

    @staticmethod
    def _index_of(items, item):
        """Position by ==, never `is`: Live hands out a fresh wrapper on every read."""
        for index, candidate in enumerate(items):
            if candidate == item:
                return index
        return None

    def _navigable_tracks(self):
        """Tracks in the order Live's track selection steps through them: the visible
        ones (folded group members are skipped), then the returns, then the master."""
        song = self._song()
        tracks = list(getattr(song, "visible_tracks", None) or song.tracks)
        tracks += list(getattr(song, "return_tracks", ()))
        master = getattr(song, "master_track", None)
        if master is not None:
            tracks.append(master)
        return tracks

    def _select_track(self, delta):
        """Select the previous or next track. The selection listener rebinds the page."""
        try:
            song = self._song()
            tracks = self._navigable_tracks()
            current = self._index_of(tracks, song.view.selected_track)
            if not tracks:
                return
            target = 0 if current is None else max(0, min(len(tracks) - 1, current + delta))
            if target != current:
                song.view.selected_track = tracks[target]
        except (RuntimeError, AttributeError, TypeError) as err:
            self._log("cannot change track: %s" % (err,))

    def _select_device(self, delta):
        """Select the previous or next device on the selected track's top level.

        Devices inside racks are not visited: stepping into chains is a separate gesture
        Live itself gives its own controls for.
        """
        try:
            song = self._song()
            track = song.view.selected_track
            devices = list(track.devices)
            if not devices:
                return
            current = self._index_of(devices, track.view.selected_device)
            target = 0 if current is None else max(0, min(len(devices) - 1,
                                                          current + delta))
            if target != current:
                song.view.select_device(devices[target])
        except (RuntimeError, AttributeError, TypeError) as err:
            self._log("cannot change device: %s" % (err,))

    def _track_name(self):
        try:
            return _ascii(self._song().view.selected_track.name, 64)
        except (RuntimeError, AttributeError):
            return ""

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
        self._show(slot)


class OxiE16RemotePixels(OxiE16Remote):
    """Remote Mode with a screen drawn by the script: a name and a value per encoder.

    EXPERIMENTAL. Kept as its own Control Surface entry (OXI_E16_Remote_Pixels), so the
    labels version stays available while this one is worked on.
    """

    display = "pixels"
    # Each cell shows its parameter's name; with this on, the value goes underneath.
    #
    # On since the 4x2 layout. It was off at 32x16, where a name and a value were two
    # 8-pixel lines with nothing between them and too much to read at once (hardware,
    # 2026-11-27). At 32x32 the value sits six pixels under the name, which is what the
    # eight-cell layout was for. A two-line name plus a value is three lines and 30 of
    # the 32 pixels, so that combination is the one to watch on the device; set this
    # False to go back to names alone. The value of the encoder being turned is in the
    # banner either way.
    cell_values = True
