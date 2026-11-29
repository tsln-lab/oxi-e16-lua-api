---
title: "Ableton Live"
description: "Driving the selected device's parameters from the E16, over a SysEx link to a Live Remote Script."
---

:::note[There is also a Remote Mode version]
[Ableton Live (Remote Mode)](/oxi-e16-lua-api/ableton-remote/) drives the E16 with no Lua
script, through OXI's Remote Mode. It shares this page's device and mixer logic and adds
RGB rings, bipolar rings, and values in the title. It passed its first run on hardware on
2026-11-26.
:::

Two halves of one integration:

| Part | Path | Runs on |
|---|---|---|
| Device script | [`src/live-device.lua`](https://github.com/tsln-lab/oxi-e16-lua-api/blob/main/src/live-device.lua) → `scripts/live-device.lua` | the E16 |
| Remote Script | [`ableton/OXI_E16/`](https://github.com/tsln-lab/oxi-e16-lua-api/tree/main/ableton/OXI_E16) | Live (Python) |

Live abbreviates names to four characters and pushes name + value to the sixteen encoders.
The name lands on the screen, the value lands on the LED ring, and turning an encoder sends
the value back.

## Two modes, on E16 pages

Pages are the device's own mode mechanism, so no toggle had to be invented — and
`onPageChange` already fired a resync:

| Page | Shows |
|---|---|
| 1 | The selected device's parameters, in order |
| 2 | The mixer: tracks 1–4 |
| 3 | The mixer: tracks 5–8, and so on up to page 12 |

**Drop the same sixteen assignments onto every page you want to use.** Sharing script IDs
across pages is deliberate: `controller.set` writes to *every* destination holding an ID
([controller](/oxi-e16-lua-api/api/controller/)), so one repaint covers all of them, and
only the page you are looking at is visible anyway. Each page change repaints for that page.

### The mixer layout

The E16's encoders are a 4×4 grid numbered left to right, top row first, so a column is
`{1, 5, 9, 13}`. Each column is one track — sends at the top, then pan, fader at the
bottom:

| Row | Encoders | Control |
|---|---|---|
| Top | 1–4 | Send A — labelled from the return track |
| | 5–8 | Send B |
| | 9–12 | Pan |
| Bottom | 13–16 | Volume — labelled with the track name |

The order is a plain list in `_mixer_slots`, so moving a control is reordering a line.

### Stepping through a big device

Sixteen knobs do not cover an Operator. **The bottom row steps between banks** — press
encoder 13 for the previous, encoder 16 for the next, so back and forward read left to
right. A push is a separate action from an encoder's turn destination, so neither costs a
parameter; drop `Bank -` and `Bank +` onto those two encoders.

The header counts them, `Operator 2/3`, since the labels change but nothing else says how
far through the device you are. A device that fits on one page shows no counter.

The bank belongs to the device: selecting a different one starts at its first bank, while
staying on one keeps your place across a rename, a value move, or a trip to the mixer and
back. Bank presses are ignored on mixer pages, which bank by page instead.

:::caution[A Special function eats the push]
The per-encoder *Special* setting — Snapshot Morph, Looper, Random, Swap Destination —
consumes the push action, and a script never sees it
([device context](/oxi-e16-lua-api/device-context/)). If a bank button does nothing, check
that first.
:::

### Ring colours

Each column is tinted with its track's colour in Live, so a strip reads as one track. This
is the one place the script takes a ring over: colour is only reachable through
`leds.update`, which overrides the ring **for that script ID** until `leds.resetById`
([leds](/oxi-e16-lua-api/api/leds/)). Two consequences, both handled in
`src/live-device.lua`:

- The script draws those rings itself on every value change, because the firmware has
  stopped drawing them from the value.
- Every coloured ID is released with `leds.resetById` on every page change. Since 1.3.0
  ID state **follows the ID onto every page**, and every page here uses IDs 1–16, so a
  mixer page's colours would otherwise carry onto the device page. Live's reply to the
  page-change hello re-colours whatever the new page wants.

:::caution[Changed in 1.3.0]
Under 1.2.0 the override belonged to the physical ring and was released with
`leds.reset(index)`, which relied on assignment *N* sitting on encoder *N*. Since 1.3.0
`leds.reset` clears only position overrides, so the old code would have left colours
stuck. The script now uses `leds.resetById`, which also removes the position dependency.
:::

Device pages send no colour and leave the rings to the firmware, so nothing is owned there.

:::note[The colour mapping, and why it snaps]
API 1.2.0 redefines `color` as a **0–100 rotation**, replacing 1.0.0's 0–15 palette index.
Scrubbing the range on hardware confirms it behaves like a real hue wheel, so mapping RGB
to hue is right in kind ([open question 1](/oxi-e16-lua-api/open-questions/)).

What the same test showed is that **stepping is perceptually uneven** — some single steps
jump, some are invisible. So `e16_color()` does not send the hue directly: it snaps to
`COLOR_ANCHORS` (8) evenly spaced values, because telling two tracks apart matters more
here than reproducing either one exactly. Live's 70 track colours land on eight distinct
rings. Raise the constant for finer distinctions, lower it if any two still read alike.

`TRACK_COLORS = False` disables the feature and returns every ring to the firmware.

**Desaturated tracks keep the firmware's ring.** Live's track palette has 70 entries, of
which 13 are too close to grey for a hue to mean anything and 5 are pure grey — and every
grey has a hue of exactly 0, so mapping them anyway would paint a grey track *red*. Below
`MIN_SATURATION` the mapping returns `NO_COLOR` and that ring is left alone. Checked
against the palette in the decompiled scripts (`Akai_Force_MPC/live_colors.py`).
:::

Send labels drop Live's leading letter designator, since "A Reverb" would spend half of
four characters on a letter the row already tells you. Columns with no track are blank.

Mixer controls are `DeviceParameter`s exactly like device parameters, so reading, writing,
listening and echo suppression are shared — only the binding and labelling differ.

### Four characters: vowels go first

`abbreviate` has four characters and most of Live's names are longer, so something has to
give. It drops **vowels before it truncates**, because the end of a word is what
distinguishes it: `Amount` is `Amnt` rather than `Amou`, `Filter` is `Fltr`, `Reverb` is
`Rvrb`, `Release` is `Rels`. The leading character always stays, vowel or not, and the
rightmost vowel goes first so the opening of the word survives longest.

A word with too few vowels to give up is still truncated — `Frequency` loses all three
and is `Frqncy`, so it ends up `Frqn`. That is what `NAME_OVERRIDES` is for: a handful of
names (`Frequency`, `Resonance`, `Attack`, `Feedback`, `Sustain`, `Density`, `Position`)
have a spelling there, and anything that reads badly on the device belongs in the table
rather than in the rules.

The other rules are unchanged. Two words give two characters each (`LFO Amount` to
`LFAm`) — at two characters a consonant skeleton is noise, so those stay the first two
letters. A trailing index is always kept and its word truncated, since three characters
leave nothing to skeletonise and `Macro 1` reads better as `Mac1` than `Mcr1`. Three or
more words fall back to initials padded from the last word (`Osc 1 Coarse` to `O1Co`).

The pixel display shares all of this, one line at a time
([Remote Mode](/oxi-e16-lua-api/ableton-remote/)).

## Why SysEx, in both directions

Until API 1.3.0 **`controller.onSysex` was the only inbound callback the firmware
offered** ([Callbacks](/oxi-e16-lua-api/callbacks/)), so parameter names and values could
only arrive as SysEx. 1.3.0 added [`midi.listen` / `midi.onCC`](/oxi-e16-lua-api/api/midi/#midi-input),
so values *could* now come in as CC. They would be 7-bit only, though, where this protocol
carries 14, and names are text, which only SysEx can carry. SysEx inbound is still the
right call, and now it is a choice rather than forced.

Using SysEx for the return path too is the choice, and it pays off on the Live side: no
MIDI map. Each CC would have to be registered with `forward_midi_cc` inside
`build_midi_map` before `receive_midi` ever saw it, and rebuilt whenever the mapping
changed. SysEx needs none of that. One framing, both directions.

:::caution[`ableton.v2` routes SysEx only to registered elements — subscribe to `received_midi`]
`ableton.v2`'s `ControlSurface` dispatches SysEx to registered control elements and
discards anything else with a `Got unknown sysex message` warning in Log.txt.
`receive_midi_chunk` does *not* fall through to `receive_midi`, so a script that registers
no elements — as this one does deliberately — receives nothing at all: the messages arrive,
Live logs them, and the handler never runs.

The supported hook is the `received_midi` event. `SimpleControlSurface` declares
`__events__ = ('received_midi', 'disconnect')`, and **both** `_do_receive_midi` and
`_do_receive_midi_chunk` fire it before dispatching:

```python
self.add_received_midi_listener(self._on_received_midi)

def _on_received_midi(self, *midi_bytes):   # separate arguments, not one sequence
    ...
```

Better than overriding the entry points, for three reasons:

- both the single-message and chunked paths reach it, with no duplication;
- the base class's `component_guard()` still wraps the handling, so parameter writes are
  batched and MIDI-map rebuilds suppressed — an override skips that;
- `process_midi_bytes` warns only when `received_midi_listener_count()` is zero, so
  registering a listener is exactly what silences the log spam.

Verified against the decompiled Live 12 scripts
([gluon/AbletonLive12_MIDIRemoteScripts](https://github.com/gluon/AbletonLive12_MIDIRemoteScripts),
`ableton/v2/control_surface/control_surface.py`), after the behaviour was first observed on
hardware 2026-08-20.
:::

## Why `controller.set` does the whole display

Two properties cover both halves, and both are addressed by **script ID**, so they work from
`onInit` — before any encoder has been touched, and whatever page the user is looking at:

| Call | Effect |
|---|---|
| `controller.set(id, "n", label)` | the four characters under the encoder |
| `controller.set(id, "v", value)` | the internal 14-bit value — which the firmware *already* draws as the ring |

Neither overlay API is a better fit. `slots.update` cannot do the label half at all: it
takes an encoder **position**, which a script only learns from `enc.index` on a turn, so it
cannot paint a control nobody has touched yet ([slots](/oxi-e16-lua-api/api/slots/)) — and a
display that only appears after you fiddle with it is not a display.

`leds.update` *could* do the ring half, since it takes a script ID. There is still no
reason to use it for value. Writing `"v"` is needed anyway so the next turn continues from
where Live actually is, the firmware draws the ring from that value for free, and an ID
override has to be released explicitly with `leds.resetById`. Colour is the one thing
that justifies it.

So: no position dependency, no page dependency, and nothing to tear down in `onPageChange`
— which is exactly where overlays leak, being keyed by physical encoder position rather
than by page. Parameter slot *N* is script ID *N*.

Every assignment carries `dis=0`, without which the firmware paints a numeric readout over
the parameter name the moment you turn ([Assignments](/oxi-e16-lua-api/assignments/)).

## Turns from controls the script never claimed

Since API 1.2.0 `onEncoderTurn` fires for **ordinary controls too**, and for recorder
playback, the Random special function and group moves. An ordinary control has no meaningful
`enc.id`, so a handler that trusts it acts on strangers
([Gotchas](/oxi-e16-lua-api/gotchas/)) — here, sending someone else's value to Live under
whatever parameter slot the stray id happened to name.

The handler range-checks first:

```lua
local id = enc.id
if not id or id < 1 or id > SLOTS then return end
```

An ordinary control reports **`enc.id == 255`** regardless of any Script ID stored on it
(1.2.0 release notes, 1.3.0 guide), so the check rejects it. The old worry, a *stale* id
landing inside 1–16, is ruled out by that documentation. Ordinary CC controls can share
this script's page.

## Setup

**Live** — copy the `OXI_E16` folder into your User Library:

| OS | Path |
|---|---|
| macOS | `~/Music/Ableton/User Library/Remote Scripts/OXI_E16` |
| Windows | `%USERPROFILE%\Documents\Ableton\User Library\Remote Scripts\OXI_E16` |

Restart Live, then in **Preferences → Link, Tempo & MIDI** set a Control Surface slot to
**OXI_E16** with the E16 as both Input and Output. Needs Live 11 or later (Python 3).

**E16** — build with `mise exec -- lua build.lua`, upload the generated
`scripts/live-device.lua` in the OXI App, and drop parameters `Param 1`–`Param 16` onto
encoders 1–16. The built script is about 2.6 KB of the 8192-byte budget.

Select a device in Live. The header shows the device name and the encoders show its
parameters.

## Protocol

Every message is `F0 7D <command> … F7`. `0x7D` is the SysEx ID reserved for
non-commercial use. Values are 14-bit, split MSB-first into two 7-bit bytes
(`v >> 7`, `v & 0x7F`), because SysEx data bytes cannot have the top bit set.

**Live → E16**

| Cmd | Payload | Meaning |
|---|---|---|
| `0x01` | name (≤15 ASCII) | Device name, for the header |
| `0x02` | slot, hi, lo, name (≤4 ASCII) | Full slot refresh — sent 16 at a time |
| `0x03` | slot, hi, lo | A parameter moved in Live |
| `0x04` | — | Live disconnected; the E16 shows `No Live` |

**E16 → Live**

| Cmd | Payload | Meaning |
|---|---|---|
| `0x12` | page, slot, increment | Encoder turned, by this much |
| `0x13` | page, delta | Bank button pressed |
| `0x11` | page | Send me this page's state |

`slot` is 0-based (script ID − 1). The E16 sends `0x11` from `onInit` and on every page
change, because it may well boot after Live has already sent its state — asking beats
waiting, and flipping pages doubles as a manual resync.

**Both E16 messages carry the page**, which is what makes the mode switch safe rather than
merely convenient. Slot 3 is a device parameter on page 1 and a track's pan on page 2, so a
turn that overtakes a page change would otherwise be applied to the wrong thing entirely.
Live drops a turn whose page does not match what it has bound, and catches up.

Neither side acts on its own outbound commands, so a MIDI loopback cannot make the script
talk to itself. Nor can an inbound value: the guide states that `controller.set` is a direct
setter and **does not raise `onEncoderTurn`**
([controller](/oxi-e16-lua-api/api/controller/)), so writing a value from Live cannot bounce
straight back out as a turn.

## Relative, not absolute

The encoders are `manual=true` and report **how far they were turned**, not where they
ended up. Live decides what one increment is worth. Three things follow.

**Resolution stops being a wire problem.** An absolute value has to fit in MIDI data bytes;
an increment does not, so the step is a free choice. A continuous parameter crosses its
range in `CONTINUOUS_STEPS` (256) increments — twice the old resolution — while the E16's
acceleration still sends ±8 on a fast turn, keeping a full sweep at roughly 32 quick
detents. [Open question 12](/oxi-e16-lua-api/open-questions/), on how a detent's step size
relates to `l`/`h`, stops mattering here: the script never uses `enc.scaled`.

**Stepped parameters land cleanly.** One increment is one option, so a five-way selector
takes five detents rather than scrubbing through a range.

**Nothing jumps.** An absolute encoder and a parameter can disagree — after automation
moves it, or on switching pages — and the next touch snaps the value to wherever the knob
happened to be. A relative encoder has no position of its own to disagree with.

The cost is that nothing moves until Live answers, roughly one 100 ms tick. In manual mode
the firmware maintains no value, so both the value and the ring come back over the wire.

Live's own scripts scale sensitivity per parameter too, but those numbers feed Live's
internal relative-CC handling rather than a value delta, so they are not reusable here.
The structure is borrowed — continuous versus stepped, a fine-grain factor — the numbers
are not, and this does not claim to match Push's feel.

## Feedback and flooding

Two problems, both handled on the Live side.

**Stepped parameters.** `parameter.is_quantized` does not catch everything: some devices
have parameters that step without declaring it — Glue Compressor's Ratio, Attack and
Release among them. Live's own scripts carry a table of the exceptions keyed by
`device.class_name`, vendored here from `ableton/v3/live/util.py`, and it is consulted
alongside the declared flag when deciding whether to round.

**Echo.** Setting a parameter fires Live's own value listener, which would push the value
straight back. The script records what the controller asked for and drops the echo if the
value is unchanged. When Live *snaps* the value — quantized parameters do — the encoded
result differs, the correction is sent, and the ring shows where the parameter actually
landed. The suppression is exact rather than time-based, so there is no window in which a
real move gets swallowed.

**Flooding.** Parameter listeners only mark a slot dirty; messages go out from
`update_display`, Live's ~100 ms tick. Sending from the listener instead would put a SysEx
message on the wire for every automation frame of every visible parameter.

The E16 direction needs no equivalent, because a managed control's callback fires **only
when the mapped output value changes** ([Callbacks](/oxi-e16-lua-api/callbacks/)) — at most
128 messages for a full sweep, not one per detent. If it ever does,
[`system.update()`](/oxi-e16-lua-api/api/system/) can now coalesce turns onto a tick.

## Limits and what is not done yet

- **Live → E16 verified on hardware, 2026-08-20.** SysEx over USB reaches
  `controller.onSysex` with framing intact and `0x7D` unaltered, and Live's control-surface
  output arrives by that same path: moving a parameter in Live raised `onSysex` on the
  device, which also means device selection had bound the parameter listeners
  ([Callbacks](/oxi-e16-lua-api/callbacks/)). Not yet exercised on hardware: the display
  itself, and the **E16 → Live** direction. If something misbehaves, run
  [`tests/sysex_in_probe.lua`](https://github.com/tsln-lab/oxi-e16-lua-api/blob/main/tests/sysex_in_probe.lua)
  in a spare scene — it counts inbound messages in the header, which separates "nothing is
  arriving" from "the protocol is wrong".
- **Sixteen parameters, in Live's curated order.** Raw `device.parameters` order is close
  to arbitrary on a large device, so the page uses Live's own hand-picked banks — the
  eight-per-device that Push shows — taking them in order, then appending whatever is left
  so no encoder is wasted. Devices with no curated bank keep raw order. The on/off switch
  at `parameters[0]` is dropped either way (`SKIP_PARAMS`).

  The banks are **imported from the running Live**, not copied into this repo:

  ```python
  from ableton.v3.control_surface.default_bank_definitions import BANK_DEFINITIONS
  ```

  The script runs inside Live, so the table is right there — always matching the installed
  version, and none of Ableton's data is redistributed. Missing on older installs, where
  the fallback is raw order.

  **Two tables exist, and Push's is the better one.** `Push2/custom_bank_definitions.py`
  is what `push2.py` itself wires up, and it is roughly twice the size of the generic
  defaults. It is tried first; the generic table is the fallback.

  **Confirmed on hardware 2026-11-29: Push's table imports from a User Library script.**
  Live puts its own Remote Scripts folder on `sys.path`, which nothing documents, so this
  could only be found by trying it — `curated banks: Push 2 (68 devices)` on Live 12.4.16,
  macOS. The fallback and the log line stay: another Live version, or a stripped install,
  may not have it, and the line says which table a given install actually got.

  **A page is two of Live's banks.** Live's banks hold eight, which is also what Push
  shows at once, so sixteen encoders carry two: the top two rows one bank, the bottom two
  rows the next. The bank buttons step a whole page.

  Positions inside a bank are kept, **padding included** — a bank with fewer than eight
  entries pads, and closing those gaps would slide every later parameter onto the wrong
  encoder. A parameter that appears in **more than one bank** is shown in both, as Push
  does: filter frequency is in the main bank and the filter bank, and deduplicating across
  them would empty a slot Push fills. Parameters no bank mentions follow in banks of their
  own, so no encoder is wasted.

  **Bank slots are not all parameter names.** Most of Push's are `use(...)` objects
  (`ParameterSlotDescription`), and they do two things a string cannot: point at a
  different parameter depending on the device's own state, so one encoder can cover a
  device whose controls change with its mode; and override the displayed name, so a label
  reads as Push shows it rather than as the parameter is called. They resolve only once
  bound to the device — `str()` on an unbound slot raises — which is the same two steps
  Live takes in `device_parameter_bank.py`. Treating them as strings would have dropped
  most of Push's table into the leftovers, the same way renamed rack macros were.

  Bank entries are matched against `parameter.original_name`, not `name`: **mapping a rack
  macro renames it**, so a mapped `Macro 1` reports something like `Frequency` and would
  miss its own bank entry — pushing every mapped macro out of the curated order and behind
  the unmapped ones. Live's own bank resolution matches on `original_name` for the same
  reason. Labels still come from `name`, so a mapped macro reads as what Live shows.

  **Renames follow automatically**, by two routes. The device's `parameters` list is the
  documented signal — it is what Live's own components watch, and nothing finer — and it
  fires when a device's shape changes, a rack gaining macros or a Simpler becoming a
  Sampler. Alongside it the script attaches a `name` listener to each bound parameter,
  which catches a plain rename. **No Live script listens to a parameter's name**, so
  whether `DeviceParameter` supports it is unverified; attaching costs nothing and is
  skipped with a note under `DEBUG` if the method is absent. Check Log.txt for
  `cannot listen for name` to find out which route is doing the work. Beyond the first sixteen there is still no device banking;
  Parameters past the first sixteen are reached with the bank buttons above.
- **Names, not values.** An encoder has one 4-character label, so the name is on the screen
  and the value is on the ring. Since 1.2.0 it could do both:
  [`slots`](/oxi-e16-lua-api/api/slots/) documents a `system.update()` countdown that shows
  a value while turning and reverts to the label afterwards. Worth pairing with Live's
  `str_for_value`, which would put a real `2.5k` or `-12` on the screen instead of a raw
  0–127 — at the cost of a per-value string on the wire and an overlay to tear down on page
  change.
- **Selected device, not the blue hand.** Live's "appointed device" is a separate
  mechanism; this follows the device you click.
- **No press actions.** `p=true` assignments plus `onEncoderPress` would give
  reset-to-default via Live's `parameter.default_value`, and mute or solo in mixer mode —
  `track.mute` and `track.solo` are plain booleans. Note that a per-encoder *Special*
  function consumes the push ([device context](/oxi-e16-lua-api/device-context/)).
- **Pan rings are unipolar.** `dis=4` would draw a bipolar ring, but `dis` is fixed at
  assignment time and those encoders are ordinary parameters on the device page. `dis` is
  not in the runtime property table, so it cannot be switched per page.
