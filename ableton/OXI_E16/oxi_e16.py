"""OXI E16 <-> Ableton Live: parameters of the selected device on the sixteen encoders.

Live watches whichever device is selected, abbreviates each parameter name to the four
characters the E16 screen allows, and pushes name + value to the controller over SysEx.
Turning an encoder sets the parameter back in Live.

SysEx in both directions is deliberate. Names are text, and SysEx is the only inbound
path to a Lua script that carries text (1.3.0 added Note/CC input, but only 7-bit). It
also keeps this side simple: Live forwards SysEx to a control surface unconditionally,
whereas each CC would have to be registered with `forward_midi_cc` in `build_midi_map`
before `receive_midi` ever saw it.

Pairs with `scripts/live-device.lua`. `remote_surface.py` reuses everything here except
the transport, for OXI's Remote Mode, which needs no Lua script at all. Protocol reference:
https://tsln-lab.github.io/oxi-e16-lua-api/ableton-live/
"""

import importlib
import logging
import re
from collections import namedtuple

try:
    # Live 10 and later.
    from ableton.v2.control_surface import ControlSurface
except ImportError:  # pragma: no cover - Live 9 and earlier
    from _Framework.ControlSurface import ControlSurface

# Curated parameter banks: the hand-picked eight per device that Push shows instead of raw
# parameter order. Imported from the running Live rather than copied in, so it matches the
# installed version and none of Ableton's data is vendored.
#
# Two tables exist, and Push's is the better one. `Push2/custom_bank_definitions.py` is
# what push2.py actually wires up, and it is roughly twice the size of the generic
# defaults, with option controls and conditional slots the defaults do not carry. Whether
# it imports from a User Library script depends on Live putting its own Remote Scripts
# folder on sys.path, which is undocumented — hence the fallback, and BANK_SOURCE, which is
# logged once at startup so Log.txt says which one was found.
BANK_DEFINITIONS = {}
BANK_SOURCE = "none"

try:
    from ableton.v2.control_surface import BANK_FORMAT, BANK_PARAMETERS_KEY
except ImportError:  # pragma: no cover - no Live at all
    BANK_PARAMETERS_KEY = "Parameters"
    BANK_FORMAT = "Bank %d"

for _module_name, _label in (
    ("Push2.custom_bank_definitions", "Push 2"),
    ("ableton.v3.control_surface.default_bank_definitions", "Live defaults"),
):
    try:
        _module = importlib.import_module(_module_name)
        BANK_DEFINITIONS = _module.BANK_DEFINITIONS
        BANK_SOURCE = _label
        break
    except Exception:  # pragma: no cover - absent, or raised while building its table
        continue

# Flip to True and restart Live to trace the inbound path in Live's Log.txt. Every message
# the script receives is logged raw, and every parameter write reports what it did. That
# separates the three ways this direction can fail: nothing reaches Live at all, something
# reaches it but is not our message, or ours arrives and the write is refused.
DEBUG = False

SYSEX_ID = 0x7D  # reserved for non-commercial use

# Live -> E16
CMD_DEVICE = 0x01  # device name, for the header
CMD_PARAM = 0x02   # slot, value, name -- a full slot refresh
CMD_VALUE = 0x03   # slot, value -- parameter moved in Live
CMD_CLEAR = 0x04   # this script is going away

# E16 -> Live
CMD_HELLO = 0x11   # page -- send me this page's state
CMD_NUDGE = 0x12   # page, slot, increment -- encoder turned, biased by NUDGE_BIAS
CMD_BANK = 0x13    # page, delta -- bank button pressed, biased the same way

# Increments are signed and SysEx data bytes are not, so they travel biased.
NUDGE_BIAS = 64
NUDGE_LIMIT = NUDGE_BIAS - 1

# How many increments of 1 cross a continuous parameter's full range. Relative encoding
# means resolution is no longer capped by what fits in a MIDI data byte, so this is a free
# choice rather than a constraint: 256 is twice the old absolute resolution, and the E16's
# acceleration still sends +/-8 on a fast turn, so a full sweep stays about 32 quick
# detents.
#
# Live's own scripts scale sensitivity per parameter too, but their numbers feed Live's
# internal relative-CC handling rather than a value delta, so they are not reusable here.
# The structure is borrowed; the numbers are not.
CONTINUOUS_STEPS = 256

# Live puts the device on/off switch at parameters[0] on every device. It is not worth one
# of sixteen encoders, so the slots start after it. Set to 0 to include it again.
SKIP_PARAMS = 1

# The E16's sixteen encoders are a 4x4 grid numbered left to right, top row first, so a
# column is {1, 5, 9, 13} and so on. Mixer mode uses each column as one channel strip.
STRIPS = 4         # channel strips across the grid = tracks visible per bank
ROWS = 4           # volume, pan, send A, send B -- top to bottom
SENDS = ROWS - 2

SLOTS = STRIPS * ROWS  # encoders on an E16

# What one encoder is bound to. `quantized` is resolved once at bind time because it needs
# the owning device, which the slot table does not otherwise keep. `color` is the Lua
# side's 0-100 ring colour; `rgb` is the owning track's raw 0xRRGGBB, for Remote Mode,
# which takes real RGB. `name` is the full source name the label was abbreviated from,
# for displays with room for more than four characters. Both default to None so older
# call sites stay valid.
# Live's banks hold eight parameters, which is also what Push shows at once and what the
# pixel display can render legibly (see ableton-remote.md). Sixteen encoders therefore
# carry two banks: the top two rows one, the bottom two rows the next.
BANK_SIZE = 8
BANKS_PER_PAGE = SLOTS // BANK_SIZE

Slot = namedtuple("Slot", "parameter label color quantized step rgb name")
Slot.__new__.__defaults__ = (None, None)


def step_for(parameter, quantized):
    """How far one increment of 1 moves this parameter."""
    try:
        span = parameter.max - parameter.min
    except (RuntimeError, AttributeError, TypeError):
        return 0.0
    if span <= 0:
        return 0.0
    # Quantized parameters are integer-valued between min and max, so one increment is
    # one option -- which is what makes a selector land cleanly instead of scrubbing.
    return 1.0 if quantized else span / float(CONTINUOUS_STEPS)

# E16 page 1 shows the selected device; pages 2 and up are mixer banks of STRIPS tracks.
# Pages are the device's own mode mechanism, and onPageChange already fires a resync.
DEVICE_PAGE = 1
FIRST_MIXER_PAGE = 2

# Colour each mixer column with its track's colour. Set False to leave every ring drawn by
# the firmware, which is the safer default if the mapping below turns out to be wrong.
TRACK_COLORS = True

# Sent in place of a colour to mean "firmware draws this ring". 0-100 are real colours, so
# the sentinel has to sit outside that range but stay inside a 7-bit SysEx data byte.
NO_COLOR = 127

# Below this, a colour is too close to grey for its hue to mean anything. Chosen against
# Live's own track palette, where 13 of 70 entries fall below it.
MIN_SATURATION = 0.25

# How many colours the ring is allowed to use, spread evenly around the rotation.
#
# Observed on hardware 2026-08-21: stepping the 0-100 scale by one is perceptually uneven —
# some steps jump, some are subtle, some look identical. That is what a genuine hue wheel
# does, since hue is not perceptually uniform, but it means neighbouring values are not
# reliably distinguishable. Snapping to a few well-separated anchors keeps two different
# track colours from landing on rings that look the same, whatever the LEDs do between
# them. Raise it for finer distinctions, lower it if any two still read alike.
COLOR_ANCHORS = 8
MAX_14 = 16383     # the E16's internal value range is 14-bit
TITLE_CHARS = 15   # page.setTitle limit
LABEL_CHARS = 4    # encoder label limit
BLANK_LABEL = "-"  # shown on a slot the device has no parameter for
NO_DEVICE_TITLE = "No Device"
NO_TRACKS_TITLE = "No Tracks"

# Names whose automatic abbreviation is poor. Values must be <= 4 characters.
NAME_OVERRIDES = {
    "Device On": "On",
    "Dry/Wet": "D/W",
    "Chorus On": "Chor",
    "Filter Freq": "Freq",
    "Filter Res": "Res",
    "Filter Type": "Type",
    # Words with too few consonants to survive the squeeze below, or with a spelling
    # everyone already knows.
    "Attack": "Attk",
    "Density": "Dens",
    "Feedback": "Fdbk",
    "Frequency": "Freq",
    "Position": "Pos",
    "Resonance": "Reso",
    "Sustain": "Sust",
}

VOWELS = "aeiouAEIOU"


def _ascii(text, limit):
    """SysEx data bytes are 7-bit, so anything outside printable ASCII has to go."""
    clean = "".join(c if 32 <= ord(c) < 127 else " " for c in (text or ""))
    return clean.strip()[:limit]


def squeeze(word, width):
    """Shorten one word to `width`, dropping vowels before it resorts to truncation.

    "Amount" -> "Amnt" and "Filter" -> "Fltr" read better than the first four letters,
    which is the point: a consonant skeleton keeps the end of the word, and the end is
    what distinguishes "Amount" from "Amp". The leading character always stays, vowel or
    not, and the rightmost vowel goes first so the opening survives longest ("Release"
    loses three vowels to reach "Rels"). A word with too few vowels to give up is then
    truncated as before ("Frequency" -> "Frqncy" -> "Frqn"); where that reads badly, the
    name belongs in NAME_OVERRIDES.

    Under three characters there is nothing to read into a skeleton, so two characters
    stay the first two letters and "Filter Freq" stays "FiFr".
    """
    if len(word) <= width:
        return word
    if width < 3:
        return word[:width]
    out = list(word)
    # Rightmost vowel first, and never the leading character. Deleting from the right
    # leaves the indices still to visit unchanged.
    for index in range(len(out) - 1, 0, -1):
        if len(out) <= width:
            break
        if out[index] in VOWELS:
            del out[index]
    return "".join(out)[:width]


def abbreviate(name, width=LABEL_CHARS):
    """Squeeze a Live parameter name into the four characters the E16 can show.

    Live's names are mostly one or two words, so the rules are shaped around those:
    a single word is squeezed to the width ("Frequency" -> "Freq" by override,
    "Feedback" -> "Fdbk", "Amount" -> "Amnt"), two words give two characters each
    ("Filter Freq" -> "FiFr"), a trailing number is always kept ("Macro 1" -> "Mac1"),
    and anything longer falls back to initials padded from the last word ("Osc 1 Coarse"
    -> "O1Co"). Add entries to NAME_OVERRIDES where that reads badly.

    `width` widens the budget for the Remote Mode pixel display, which fits six. The
    same rules scale: two words split the width, and a short first word gives its unused
    share to the second ("A Reverb" -> "ARever"). NAME_OVERRIDES are four-character
    spellings, so they apply only at the default width.
    """
    name = _ascii(name, 64)
    if width == LABEL_CHARS and name in NAME_OVERRIDES:
        return NAME_OVERRIDES[name][:width]
    words = [w for w in re.split(r"[^A-Za-z0-9]+", name) if w]
    if not words:
        return BLANK_LABEL
    if len(words) == 1:
        return squeeze(words[0], width)
    if words[-1].isdigit():
        # The number eats the budget, leaving three characters or fewer for the word —
        # too few for a skeleton to help, and "Macro 1" reads better as "Mac1" than
        # "Mcr1".
        num = words[-1][:width]
        return (words[0][: width - len(num)] + num)[:width]
    if len(words) == 2:
        if width == LABEL_CHARS:
            return (squeeze(words[0], 2) + squeeze(words[1], 2))[:width]
        first = min(len(words[0]), width // 2)
        return (words[0][:first] + squeeze(words[1], width - first))[:width]
    initials = "".join(w[0] for w in words)[:width]
    # Pad a short set of initials from the tail of the last word: "Osc 1 Coarse"
    # reads better as "O1Co" than "O1C".
    return (initials + words[-1][1:])[:width]


# Some devices have parameters that step like quantized ones but do not declare it, so
# `parameter.is_quantized` alone is wrong for them. Verbatim from the decompiled Live 12
# scripts, ableton/v3/live/util.py — Live's own control surfaces carry the same table.
UNDECLARED_QUANTIZED_PARAMETERS = {
    "AutoFilter": ("LFO Sync Rate",),
    "AutoPan": ("Sync Rate",),
    "BeatRepeat": ("Gate", "Grid", "Interval", "Offset", "Variation"),
    "Corpus": ("LFO Sync Rate",),
    "Flanger": ("Sync Rate",),
    "FrequencyShifter": ("Sync Rate",),
    "GlueCompressor": ("Ratio", "Attack", "Release"),
    "MidiArpeggiator": ("Offset", "Synced Rate", "Repeats", "Ret. Interval",
                        "Transp. Steps"),
    "MidiNoteLength": ("Synced Length",),
    "MidiScale": ("Base",),
    "MultiSampler": ("L 1 Sync Rate", "L 2 Sync Rate", "L 3 Sync Rate"),
    "Operator": ("LFO Sync",),
    "OriginalSimpler": ("L Sync Rate",),
    "Phaser": ("LFO Sync Rate",),
}


def bank_name(parameter):
    """The name a bank definition refers to a parameter by.

    Not the displayed name: mapping a rack macro **renames** it, so a mapped "Macro 1"
    reports something like "Frequency" and no longer matches its bank entry. Live's own
    bank resolution matches on `original_name` for this reason
    (`ableton/v2/control_surface/device_parameter_bank.py`). Matching on the displayed name
    instead pushes every mapped macro out of the curated order and into the leftovers,
    which lands them after the unmapped ones.
    """
    for attribute in ("original_name", "name"):
        try:
            value = getattr(parameter, attribute)
        except (RuntimeError, AttributeError):
            continue
        if value:
            return value
    return None


def resolve_slot(slot, device):
    """A bank slot -> (parameter name to match, display-name transformer or None).

    Bank slots are not all plain strings. Most of Push's are `ParameterSlotDescription`
    objects, built by `use(...)`, and they do two things a string cannot:

    - **Point somewhere conditionally.** `use("A").if_parameter("B").has_value("C")`
      resolves to a different parameter depending on the device's own state, which is how
      one encoder covers a device whose controls change with its mode.
    - **Override the displayed name**, through `with_name` / `with_name_transformer`, so a
      label can read differently from the parameter driving it.

    A slot only resolves once bound to a device: `set_parameter_host` computes its content,
    and `str()` on an unbound slot raises because that content is still `None`. Live takes
    the same two steps in `device_parameter_bank.py`.
    """
    if isinstance(slot, str):
        return slot or None, None
    binder = getattr(slot, "set_parameter_host", None)
    if not callable(binder):
        # Not a slot description. Anything at all stringifies to its repr, which would
        # then be matched against parameter names as though it were one.
        return None, None
    try:
        binder(device)
    except (RuntimeError, AttributeError, TypeError):
        pass
    try:
        name = str(slot)
    except (RuntimeError, AttributeError, TypeError):
        return None, None       # unbound, or not a slot description at all
    if not name:
        return None, None
    return name, getattr(slot, "display_name_transformer", None)


def display_name(parameter, transformer):
    """What to show for a parameter, honouring a slot's override."""
    try:
        own = parameter.name
    except (RuntimeError, AttributeError):
        return ""
    if transformer is None:
        return own
    try:
        return transformer(own) or own
    except Exception:
        return own


def parameter_banks(device):
    """Live's banks for a device: `[(bank name, [entry or None] * BANK_SIZE), ...]`.

    Each entry is `(parameter, shown name)`, or `None` where the bank has no parameter in
    that position. Raw `device.parameters` order is close to arbitrary on a large device;
    Live keeps hand-picked banks per device class for exactly this reason.

    Two things are deliberate here, and both differ from flattening the banks into one
    list:

    - **Positions are kept, padding included.** A bank with fewer than eight entries pads,
      and dropping those pads would slide every later parameter onto the wrong encoder.
    - **A parameter may appear in more than one bank.** Push shows filter frequency in both
      the main bank and the filter bank, so deduplicating across banks would silently
      empty a slot that Push fills.

    Parameters no bank mentions follow in their own banks, so no encoder is wasted.
    """
    try:
        params = [p for p in device.parameters]
    except (RuntimeError, AttributeError):
        return []

    definitions = BANK_DEFINITIONS.get(getattr(device, "class_name", None))
    banks, placed = [], set()

    if definitions:
        by_name = {}
        for param in params:
            key = bank_name(param)
            if key is not None:
                by_name.setdefault(key, param)

        for name, definition in definitions.items():
            entries = []
            for slot in definition.get(BANK_PARAMETERS_KEY, ())[:BANK_SIZE]:
                resolved, transformer = resolve_slot(slot, device)
                param = by_name.get(resolved) if resolved else None
                if param is None:
                    entries.append(None)
                    continue
                placed.add(id(param))
                entries.append((param, display_name(param, transformer)
                                if transformer is not None else None))
            entries.extend([None] * (BANK_SIZE - len(entries)))
            if any(entry is not None for entry in entries):
                banks.append((_ascii(str(name), TITLE_CHARS), entries))

    rest = [param for param in params[SKIP_PARAMS:] if id(param) not in placed]
    for start in range(0, len(rest), BANK_SIZE):
        entries = [(param, None) for param in rest[start:start + BANK_SIZE]]
        entries.extend([None] * (BANK_SIZE - len(entries)))
        banks.append((BANK_FORMAT % (len(banks) + 1), entries))
    return banks


def is_quantized(parameter, device):
    """Whether a parameter steps, including the ones Live does not declare."""
    try:
        if parameter.is_quantized:
            return True
        undeclared = UNDECLARED_QUANTIZED_PARAMETERS.get(
            getattr(device, "class_name", None), ())
        return parameter.name in undeclared
    except (RuntimeError, AttributeError):
        return False


def e16_color(rgb):
    """Map a Live track colour to the E16's 0-100 ring colour.

    **Unverified.** API 1.2.0 redefines `leds.update`'s `color` as a "0-100 rotation",
    replacing the 0-15 palette index of 1.0.0 — and the sixteen-entry palette measured on
    hardware predates that change, so it no longer describes what the argument does. The
    word "rotation" suggests a hue wheel, which is what this assumes: hue in degrees,
    scaled to 0-100.

    Returns NO_COLOR for anything too desaturated to have a hue, leaving that ring to the
    firmware.

    If the probe shows otherwise, this function is the only thing that has to change.
    See open question 1, and `tests/led_color_probe.lua`, which sweeps the full range.
    """
    red = ((rgb >> 16) & 0xFF) / 255.0
    green = ((rgb >> 8) & 0xFF) / 255.0
    blue = (rgb & 0xFF) / 255.0
    high, low = max(red, green, blue), min(red, green, blue)
    if high <= 0 or (high - low) / high < MIN_SATURATION:
        # No meaningful hue to rotate to, so leave the ring to the firmware rather than
        # inventing one. This is not a defensive edge case: of the 70 colours in Live's
        # track palette, 13 fall below this threshold and 5 are pure grey, and every grey
        # has a hue of exactly 0 — so without this a grey track would show a red ring.
        return NO_COLOR
    span = high - low
    if high == red:
        hue = ((green - blue) / span) % 6
    elif high == green:
        hue = (blue - red) / span + 2
    else:
        hue = (red - green) / span + 4

    rotation = hue * 60.0 / 360.0 * 100.0
    # Snap to the nearest anchor rather than using the hue directly: neighbouring values on
    # this scale are not reliably distinguishable, and telling two tracks apart matters
    # more here than reproducing their exact colour.
    spacing = 100.0 / COLOR_ANCHORS
    anchor = int(round(rotation / spacing)) % COLOR_ANCHORS
    return int(round(anchor * spacing)) % 100


def track_rgb(track):
    """A track's raw 0xRRGGBB colour, or None."""
    try:
        return int(track.color)
    except (RuntimeError, AttributeError, TypeError, ValueError):
        return None


def track_color(track):
    if not TRACK_COLORS:
        return NO_COLOR
    try:
        return e16_color(int(track.color))
    except (RuntimeError, AttributeError, TypeError, ValueError):
        return NO_COLOR


def send_label(name, index):
    """Label a send from its return track, dropping Live's leading letter designator.

    Live names return tracks "A Reverb", "B Delay". That first letter is the send letter,
    already implied by which row the encoder is in, and it would eat two of the four
    characters available.
    """
    words = [w for w in re.split(r"[^A-Za-z0-9]+", _ascii(name, 64)) if w]
    if len(words) > 1 and len(words[0]) == 1 and words[0].isalpha():
        return abbreviate(" ".join(words[1:]))
    if words:
        return abbreviate(name)
    return "Snd" + chr(ord("A") + index)


class OxiE16(ControlSurface):

    def __init__(self, c_instance, *a, **k):
        ControlSurface.__init__(self, c_instance, *a, **k)
        self._c = c_instance
        self._page = DEVICE_PAGE
        self._bank = 0            # which window of the device's parameters is showing
        self._banks = 1
        self._bound_device = None
        self._bank_names = []
        # One entry per encoder: (parameter, label, colour), or None where the page has
        # nothing.
        # Mixer controls are DeviceParameters too, so everything downstream -- reading,
        # writing, listening, echo suppression -- is identical for both modes.
        self._slots = [None] * SLOTS
        self._title = NO_DEVICE_TITLE
        self._bound = []       # listeners belonging to the current page
        self._song_bound = []  # listeners that outlive a page change
        self._sent = [None] * SLOTS  # last 14-bit value pushed, per slot
        self._dirty = set()
        self._pending_full = False
        self._rebind_pending = False
        self._own_midi_dispatch = True
        # One line, not gated on DEBUG: whether Push's richer table is reachable from a
        # User Library script is undocumented, and this is the only way to find out.
        self._log("curated banks: %s (%d devices)"
                  % (BANK_SOURCE, len(BANK_DEFINITIONS)))
        self._connect_midi()
        self._connect_song()
        self._rebind()
        # Live is still wiring up ports during __init__; give it a few ticks before the
        # first push so the opening burst is not sent into a port that is not open yet.
        self.schedule_message(5, self._request_full)

    # -- Live plumbing ----------------------------------------------------------

    def _song(self):
        song = getattr(self, "song", None)
        if callable(song):  # _Framework exposes song() as a method
            return song()
        if song is not None:  # ableton.v2 exposes it as a property
            return song
        return self._c.song()

    def disconnect(self):
        if not self._own_midi_dispatch:
            try:
                self.remove_received_midi_listener(self._on_received_midi)
            except (RuntimeError, AttributeError):
                pass
        self._release(self._bound)
        self._release(self._song_bound)
        self._announce_disconnect()
        ControlSurface.disconnect(self)

    def _announce_disconnect(self):
        # Tell the E16 the link is down, so it shows "No Live" rather than a stale
        # device's parameters that no longer control anything.
        self._send(CMD_CLEAR, [])

    def refresh_state(self):
        inherited = getattr(ControlSurface, "refresh_state", None)
        if inherited is not None:
            inherited(self)
        self._request_full()

    def update_display(self):
        """Live's ~100ms tick, and the only place outgoing value updates are sent.

        Parameter listeners just mark a slot dirty. Sending straight from the listener
        would put a SysEx message on the wire for every automation frame of every
        visible parameter; coalescing here caps it at sixteen messages per tick.
        """
        ControlSurface.update_display(self)
        try:
            if self._pending_full:
                self._pending_full = False
                self._send_full_state()
            elif self._dirty:
                dirty, self._dirty = sorted(self._dirty), set()
                for slot in dirty:
                    self._send_value(slot)
        except Exception as err:  # never let the tick die
            self._log("update_display failed: %s" % (err,))

    def _log(self, message):
        """Write to Live's Log.txt, and never raise.

        `ControlSurface.log_message` exists in `_Framework` but not in `ableton.v2`, where
        logging moved to the standard `logging` module. This is called from `except`
        blocks, so it has to survive both — a logger that raises substitutes its own error
        for the one being reported, and the original is lost.
        """
        text = "OXI E16: " + message
        try:
            self._c.log_message(text)
            return
        except Exception:
            pass
        try:
            logging.getLogger(__name__).info(text)
        except Exception:
            pass

    def _debug(self, message):
        if DEBUG:
            self._log(message)

    def _connect_midi(self):
        """Subscribe to raw inbound MIDI through the event the base class provides.

        `ableton.v2` routes SysEx only to registered control elements; anything else is
        dropped with a "Got unknown sysex message" warning, and `receive_midi_chunk` does
        **not** fall through to `receive_midi`. This script registers no elements by
        design, so it has to get the bytes some other way.

        `SimpleControlSurface` declares `__events__ = ('received_midi', ...)`, and both
        `_do_receive_midi` and `_do_receive_midi_chunk` fire it before dispatching. That
        is the supported hook, and it is better than overriding the entry points:

        - both the single-message and chunked paths reach it, with no duplication;
        - the base class's `component_guard()` still wraps the handling, so parameter
          writes are batched and MIDI-map rebuilds suppressed, which an override skips;
        - registering a listener makes `received_midi_listener_count()` non-zero, which
          is exactly the condition that suppresses the warning — so Log.txt stays quiet.

        Older frameworks have no such event, hence the fallback.
        """
        if callable(getattr(self, "add_received_midi_listener", None)):
            try:
                self.add_received_midi_listener(self._on_received_midi)
                self._own_midi_dispatch = False
                return
            except Exception as err:
                self._log("cannot subscribe to received_midi: %s" % (err,))
        self._own_midi_dispatch = True
        self._debug("no received_midi event; dispatching inbound MIDI directly")

    def _on_received_midi(self, *midi_bytes):
        # The event passes the bytes as separate arguments, not as one sequence.
        self._handle_midi(midi_bytes)

    def _handle_midi(self, midi_bytes):
        if DEBUG:
            self._debug("rx %s" % " ".join("%02X" % b for b in midi_bytes))
        if (
            len(midi_bytes) >= 4
            and midi_bytes[0] == 0xF0
            and midi_bytes[1] == SYSEX_ID
        ):
            try:
                self._handle_sysex(midi_bytes)
            except Exception as err:
                self._log("bad sysex %r: %s" % (midi_bytes, err))
        # Anything else is ignored on purpose: this script defines no control elements,
        # so there is nothing for the base class to dispatch a CC or note to.

    def receive_midi(self, midi_bytes):
        if self._own_midi_dispatch:
            self._handle_midi(midi_bytes)
        else:
            ControlSurface.receive_midi(self, midi_bytes)

    def receive_midi_chunk(self, midi_chunk):
        self._debug("rx chunk of %d" % len(midi_chunk))
        if self._own_midi_dispatch:
            for midi_bytes in midi_chunk:
                self._handle_midi(midi_bytes)
            return
        inherited = getattr(ControlSurface, "receive_midi_chunk", None)
        if inherited is not None:
            inherited(self, midi_chunk)
        else:
            for midi_bytes in midi_chunk:
                self.receive_midi(midi_bytes)

    # -- listeners --------------------------------------------------------------

    def _listen(self, subject, event, callback, permanent=False):
        """Attach a listener and remember how to detach it.

        Live raises if the underlying object has gone away, and every subject here can:
        tracks are deleted, devices replaced, return tracks removed. Failing to attach is
        not fatal -- that slot simply will not update -- so it is logged, not raised.
        """
        try:
            getattr(subject, "add_%s_listener" % event)(callback)
        except (RuntimeError, AttributeError) as err:
            self._debug("cannot listen for %s: %s" % (event, err))
            return
        (self._song_bound if permanent else self._bound).append(
            (subject, event, callback))

    def _release(self, store):
        for subject, event, callback in store:
            try:
                getattr(subject, "remove_%s_listener" % event)(callback)
            except Exception:
                # Teardown must finish whatever happened to the subject. A deleted device
                # (swapped, or removed) raises Boost.Python.ArgumentError, a TypeError,
                # not RuntimeError; letting it escape aborts the rebind halfway and
                # leaves every slot bound to the dead device's parameters.
                pass
        del store[:]

    def _connect_song(self):
        song = self._song()
        try:
            view = song.view
        except (RuntimeError, AttributeError) as err:
            self._log("cannot reach the song view: %s" % (err,))
            return
        # Selection only matters on the device page, but the listeners are cheap and
        # keeping them attached means switching back to it is already up to date.
        self._listen(view, "selected_track", self._on_selection_changed, permanent=True)
        # Adding or removing a track shifts every strip after it, so the mixer has to
        # rebind rather than just refresh values.
        self._listen(song, "tracks", self._on_tracks_changed, permanent=True)

    def _schedule_rebind(self):
        """Rebuild the slot table on the next tick.

        Deferred rather than immediate because these callbacks are Live listeners, and a
        rebind detaches listeners — including, sometimes, the one currently running.
        Collapsing repeats also matters: renaming a track fires per keystroke.
        """
        if not self._rebind_pending:
            self._rebind_pending = True
            self.schedule_message(1, self._deferred_rebind)

    def _deferred_rebind(self):
        self._rebind_pending = False
        self._rebind()

    def _on_selection_changed(self):
        if self._page == DEVICE_PAGE:
            self._schedule_rebind()

    def _on_tracks_changed(self):
        if self._page != DEVICE_PAGE:
            self._schedule_rebind()

    def _on_appearance_changed(self):
        # Labels and colours are read when the slot table is built, so a refresh would
        # re-send exactly what was sent before. The table itself has to be rebuilt.
        self._schedule_rebind()

    def _make_listener(self, slot):
        def _mark_dirty():
            self._dirty.add(slot)

        return _mark_dirty

    # -- what each page shows ---------------------------------------------------

    def _set_page(self, page):
        if page < DEVICE_PAGE:
            page = DEVICE_PAGE
        if page != self._page:
            self._page = page
            self._rebind()

    def _rebind(self):
        """Rebuild the slot table for the current page and listen to what is in it."""
        self._release(self._bound)
        if self._page == DEVICE_PAGE:
            slots, title = self._device_slots()
        else:
            slots, title = self._mixer_slots(self._page - FIRST_MIXER_PAGE)
        self._slots = slots
        self._title = title
        for slot, entry in enumerate(slots):
            if entry is not None:
                self._listen(entry[0], "value", self._make_listener(slot))
        self._request_full()

    def _device_slots(self):
        slots = [None] * SLOTS
        try:
            track = self._song().view.selected_track
        except (RuntimeError, AttributeError):
            track = None
        if track is None:
            return slots, NO_DEVICE_TITLE
        self._listen(track.view, "selected_device", self._on_selection_changed)
        try:
            device = track.view.selected_device
        except (RuntimeError, AttributeError):
            device = None
        if device is None:
            self._bound_device = None
            self._bank = 0
            self._banks = 1
            return slots, NO_DEVICE_TITLE
        # Selecting a different device starts at its first bank; staying on one keeps the
        # bank across a rename, a value move, or a trip to the mixer and back.
        # Compare with ==, not `is`: Live hands out a fresh Python wrapper on every read
        # of selected_device, so identity never matches and every rebind looked like a
        # new device, snapping back to bank 0 (seen on hardware 2026-11-26). Live's
        # wrappers compare equal when they refer to the same device.
        if self._bound_device is None or device != self._bound_device:
            self._bound_device = device
            self._bank = 0
        self._listen(device, "name", self._on_appearance_changed)
        # The parameter list itself can change under a device — a rack gaining macros, a
        # Simpler becoming a Sampler. Live's own components watch this and nothing finer.
        self._listen(device, "parameters", self._schedule_rebind)
        rgb = track_rgb(track)
        banks = parameter_banks(device)
        self._banks = max(1, (len(banks) + BANKS_PER_PAGE - 1) // BANKS_PER_PAGE)
        self._bank = max(0, min(self._banks - 1, self._bank))
        first = self._bank * BANKS_PER_PAGE
        window = banks[first:first + BANKS_PER_PAGE]
        # Worth showing where there is room: the pixel display has a banner, the
        # firmware's own label layout does not.
        self._bank_names = [name for name, _ in window]
        for half, (_name, entries) in enumerate(window):
            for position, entry in enumerate(entries):
                if entry is None:
                    continue    # this bank has nothing here; leave the encoder blank
                param, shown = entry
                # Device pages leave the rings to the firmware: there is no track colour
                # that belongs to an individual parameter, and not owning them means
                # nothing to reset on the way out.
                # Renaming a rack macro should reach the encoder. No Live script listens
                # to a parameter's name, so whether DeviceParameter supports it is
                # unverified — `_listen` logs and skips if the method is absent, which
                # costs nothing and says so under DEBUG. The device-level `parameters`
                # listener above is the documented signal, and covers a rename that
                # rebuilds the list.
                self._listen(param, "name", self._on_appearance_changed)
                quantized = is_quantized(param, device)
                # `shown` is the bank slot's own label where it overrides the
                # parameter's, so the four characters and the Remote banner both read as
                # Push does.
                shown = shown or param.name
                slots[half * BANK_SIZE + position] = Slot(
                    param, abbreviate(shown), NO_COLOR, quantized,
                    step_for(param, quantized), rgb, _ascii(shown, 64))
        try:
            title = _ascii(device.name, TITLE_CHARS) or NO_DEVICE_TITLE
            if self._banks > 1:
                # Which bank you are on is not otherwise visible: the labels change but
                # nothing says how far through the device they are.
                counter = " %d/%d" % (self._bank + 1, self._banks)
                title = (_ascii(device.name, TITLE_CHARS - len(counter))
                         or NO_DEVICE_TITLE) + counter
        except (RuntimeError, AttributeError):
            title = NO_DEVICE_TITLE
        return slots, title

    def _mixer_slots(self, bank):
        """One channel strip per column: volume, pan, send A, send B, top to bottom."""
        slots = [None] * SLOTS
        try:
            tracks = list(self._song().tracks)
        except (RuntimeError, AttributeError):
            tracks = []
        first = max(0, bank) * STRIPS
        visible = tracks[first:first + STRIPS]
        if not visible:
            return slots, NO_TRACKS_TITLE

        labels = self._send_labels()
        for column, track in enumerate(visible):
            try:
                mixer = track.mixer_device
                sends = list(mixer.sends)
            except (RuntimeError, AttributeError):
                continue
            self._listen(track, "name", self._on_appearance_changed)
            self._listen(track, "color", self._on_appearance_changed)
            color = track_color(track)
            rgb = track_rgb(track)

            # Top-down: the sends in A-to-B order, then pan, then the fader at the
            # bottom. Reorder these lines to move a control; nothing else depends on it.
            strip = []
            for send in range(SENDS):
                strip.append((sends[send], labels[send], self._send_names[send])
                             if send < len(sends) else None)
            strip.append((mixer.panning, "Pan", "Pan"))
            strip.append((mixer.volume, abbreviate(track.name), _ascii(track.name, 64)))

            # The whole column carries the track's colour, so a strip reads as one track.
            for row, entry in enumerate(strip[:ROWS]):
                if entry is not None:
                    param, label, name = entry
                    quantized = is_quantized(param, None)
                    entry = Slot(param, label, color, quantized,
                                 step_for(param, quantized), rgb, name)
                slots[row * STRIPS + column] = entry

        return slots, "Mix %d-%d" % (first + 1, first + len(visible))

    def _send_labels(self):
        try:
            returns = list(self._song().return_tracks)
        except (RuntimeError, AttributeError):
            returns = []
        labels = []
        self._send_names = []  # full return-track names, beside the abbreviated labels
        for send in range(SENDS):
            if send < len(returns):
                self._listen(returns[send], "name", self._on_appearance_changed)
                labels.append(send_label(returns[send].name, send))
                self._send_names.append(_ascii(returns[send].name, 64))
            else:
                labels.append("Snd" + chr(ord("A") + send))
                self._send_names.append("Send " + chr(ord("A") + send))
        return labels

    def _slot_at(self, slot):
        if 0 <= slot < SLOTS:
            return self._slots[slot]
        return None

    def _param_at(self, slot):
        entry = self._slot_at(slot)
        return entry.parameter if entry is not None else None

    def _label_at(self, slot):
        entry = self._slot_at(slot)
        return (entry.label or BLANK_LABEL) if entry is not None else BLANK_LABEL

    def _color_at(self, slot):
        entry = self._slot_at(slot)
        return entry.color if entry is not None else NO_COLOR

    # -- protocol ---------------------------------------------------------------

    def _handle_sysex(self, midi_bytes):
        command = midi_bytes[2]
        if command == CMD_HELLO and len(midi_bytes) >= 5:
            self._set_page(midi_bytes[3])
            self._request_full()
        elif command == CMD_NUDGE and len(midi_bytes) >= 7:
            page, slot = midi_bytes[3], midi_bytes[4]
            if page != self._page:
                # The E16 changed page and this turn beat the hello. Catch up and drop
                # it: the slot means something different on each page, so applying it
                # would move whatever the previous page had bound there.
                self._debug("turn from page %d, expected %d" % (page, self._page))
                self._set_page(page)
                return
            self._nudge(slot, midi_bytes[5] - NUDGE_BIAS)
        elif command == CMD_BANK and len(midi_bytes) >= 6:
            page = midi_bytes[3]
            if page != self._page:
                self._set_page(page)
                return
            self._shift_bank(midi_bytes[4] - NUDGE_BIAS)
        else:
            self._debug("unhandled command %02X, %d bytes" % (command, len(midi_bytes)))

    def _send(self, command, payload):
        try:
            self._send_midi(tuple([0xF0, SYSEX_ID, command] + list(payload) + [0xF7]))
        except Exception as err:
            self._log("send failed: %s" % (err,))

    def _request_full(self):
        self._pending_full = True

    def _send_full_state(self):
        self._send(CMD_DEVICE, [ord(c) for c in _ascii(self._title, TITLE_CHARS)])

        self._dirty = set()
        for slot in range(SLOTS):
            param = self._param_at(slot)
            value = self._encode(param)
            label = _ascii(self._label_at(slot), LABEL_CHARS) or BLANK_LABEL
            self._sent[slot] = value if param is not None else None
            self._send(
                CMD_PARAM,
                [slot, value >> 7, value & 0x7F, self._color_at(slot)]
                + [ord(c) for c in label],
            )

    def _send_value(self, slot):
        param = self._param_at(slot)
        if param is None:
            return
        value = self._encode(param)
        if value == self._sent[slot]:
            return  # unchanged at the E16's resolution, including our own echo
        self._sent[slot] = value
        self._send(CMD_VALUE, [slot, value >> 7, value & 0x7F])

    def _encode(self, param):
        """Parameter value -> 0..16383, the E16's internal range."""
        if param is None:
            return 0
        try:
            low, high = param.min, param.max
            if high <= low:
                return 0
            fraction = (param.value - low) / float(high - low)
        except (RuntimeError, AttributeError, TypeError):
            return 0
        return max(0, min(MAX_14, int(round(fraction * MAX_14))))

    def _shift_bank(self, delta):
        """Step the device page through the parameters that do not fit on sixteen knobs."""
        if self._page != DEVICE_PAGE:
            # The mixer banks by page, so its window is not the script's to move.
            self._debug("bank change ignored on page %d" % self._page)
            return
        if not delta or self._banks <= 1:
            return
        bank = max(0, min(self._banks - 1, self._bank + delta))
        if bank != self._bank:
            self._bank = bank
            self._rebind()

    def _nudge(self, slot, increment):
        """Move a parameter by a turn of the encoder.

        The controller sends how far it was turned, not where it ended up, so resolution
        is set here rather than by what fits in a MIDI data byte — and there is no jump
        when a parameter's value and the encoder's position disagree, because the encoder
        no longer has a position of its own.
        """
        entry = self._slot_at(slot)
        param = entry.parameter if entry is not None else None
        if param is None:
            self._debug("nothing bound to slot %d on page %d" % (slot, self._page))
            return
        if not increment or not entry.step:
            return
        try:
            if not getattr(param, "is_enabled", True):
                # e.g. a macro-mapped parameter, which Live will not let us set
                self._debug("%r is not enabled, ignoring" % (param.name,))
                return
            low, high = param.min, param.max
            value = param.value + increment * entry.step
            if entry.quantized:
                value = round(value)
            param.value = max(low, min(high, value))
            self._debug("nudged %r by %d to %s" % (param.name, increment, param.value))
        except (RuntimeError, AttributeError, TypeError) as err:
            self._log("cannot move slot %d: %s" % (slot, err))
        # No echo suppression here, unlike an absolute write: the controller does not know
        # where the parameter landed, so it needs the value back to draw its ring.
