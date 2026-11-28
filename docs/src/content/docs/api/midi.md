---
title: "midi"
description: "Send CC, Program Change, generic MIDI, and SysEx; receive Notes and CCs."
---

Every send function takes `output` first — see [The `output` argument](#the-output-argument).
Output channels are **0-based** (0–15), unlike every index in the rest of the API.
[MIDI input](#midi-input), new in 1.3.0, uses **1-based** channels and a different port
numbering. Do not reuse one side's numbers on the other.

## `midi.sendCC(output, channel, cc, value)`

| Param | Range | Note |
|---|---|---|
| `output` | see [table](#the-output-argument) | **0 = all outputs** |
| `channel` | 0–15 | zero-based |
| `cc` | 0–127 | |
| `value` | 0–127 | |

```lua
midi.sendCC(0, 0, 74, 64)  -- CC 74, value 64, channel 1, all outputs
```

## `midi.sendPC(output, channel, program)`

**Since API 1.2.0.** Send a Program Change.

| Param | Range |
|---|---|
| `output` | see [table](#the-output-argument) |
| `channel` | 0–15 |
| `program` | 0–127 |

```lua
midi.sendPC(0, 0, 10)
```

## `midi.sendMidi(output, channel, status, data1, data2)`

**Since API 1.2.0.** Send an arbitrary channel-voice message — notes, aftertouch, pitch
bend, anything the two dedicated helpers do not cover.

| Param | Note |
|---|---|
| `output` | see [table](#the-output-argument) |
| `channel` | 0–15 |
| `status` | **Complete status byte, including its channel nibble** — `0x90` is Note On on channel 1 |
| `data1` | first data byte |
| `data2` | second data byte |

```lua
midi.sendMidi(0, 0, 0x90, 60, 100)  -- Note On, middle C, velocity 100
```

The `channel` argument and the channel nibble baked into `status` are both present, and
the 1.3.0 guide still does not say which wins when they disagree.

:::caution[USB framing may be wrong for anything but notes]
In the 1.2.0 firmware, `sendMidi` **hard-codes USB-MIDI code index 9 (Note On)** in the
USB packet header, whatever the status byte says. That is fine for notes. For CC, pitch
bend, aftertouch or Program Change over **USB**, a strict host may misread or drop the
message. *Vestal, firmware.* Prefer the dedicated `sendCC` / `sendPC` where they exist. TRS
is unaffected, since DIN MIDI has no packet header. Unverified on 1.3
([open question 18](/oxi-e16-lua-api/open-questions/)).
::: Keep them consistent — see
[Open questions](/oxi-e16-lua-api/open-questions/).

For a stop panic, send Note Offs plus CC 123 (All Notes Off) and CC 120 (All Sound Off).
*OXI example.*

## `midi.sendSysex(output, bytes)`

`bytes` must be a table of integers **including** the `0xF0` start and `0xF7` end bytes.
**Maximum 128 bytes per call.**

```lua
midi.sendSysex(0, { 0xF0, 0x7D, 0x01, param, value, 0xF7 })
```

## The `output` argument

**Documented in API 1.3.0.** Every send function uses the same table:

| Value | Output |
|---|---|
| `0` | All outputs |
| `1` | TRS 1 |
| `2` | TRS 2 |
| `3` | USB 1 |
| `4` | USB 2 |
| `5` | USB 3 |
| `6` | Bluetooth MIDI |
| `253` | All outputs except Bluetooth MIDI |
| `254` | All outputs except USB |

It matches the editor's per-destination *Output* list (TRS1, TRS2, USB1, USB2, USB3, BLE,
ALL-BLE, ALL-USB), with the two "all except" groups moved to the top of the byte range.
Our earlier hypothesis, read off that list's order, had `1`–`6` right and put the groups at
`7` and `8`. **That was wrong.** Nothing is documented at `7`–`252`, and there is no "Off"
value.

Port A / Port B are not a separate axis in Lua. TRS 1 and TRS 2 are that A/B split carried
over TRS ([Device context](/oxi-e16-lua-api/device-context/)).

:::note[Measured 2026-08-20: `0` and `3` reach USB 1]
Sending SysEx from a script on index **3** reached Ableton Live with **only USB1 enabled**
in Live's MIDI preferences, so the port was isolated rather than inferred from a global
input indicator. Index **0** arrives the same way. Both agree with the 1.3.0 table.
The guide has now answered what `tests/output_port_probe.lua` was written to find out. The
probe sweeps 0–15, so it would confirm `1`–`6` and show `7`–`15` as dead. It does not
reach `253` / `254`.
:::

## MIDI input

**New in API 1.3.0.** Scripts can receive incoming Notes and Control Changes, for
arpeggiators, chord followers or MIDI learn. **Nothing is delivered until the script calls
`midi.listen()`**, usually in `page.onInit()`.

### `midi.listen(filter)`

Selects which incoming messages reach `midi.onNote` and `midi.onCC`. Messages that do not
match are **dropped by the firmware before Lua runs**, so listen only for what the script
needs. Calling it again **replaces** the previous filter. `midi.listen(false)` stops
listening. Loading a script resets it to off.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `notes` | bool | `false` | Deliver Note On and Note Off to `midi.onNote` |
| `cc` | bool | `false` | Deliver Control Changes to `midi.onCC` |
| `channel` | int or list | all | Channel(s), **1–16** |
| `port` | int or list | all | Input port(s): **1 = TRS/DIN, 2 = USB, 3 = BLE** |

```lua
function page.onInit()
  midi.listen({notes=true, channel=1})              -- notes on channel 1, all ports
  midi.listen({notes=true, cc=true, port={1, 3}})   -- TRS and BLE only (replaces the above)
end
```

:::caution[Input numbering is not output numbering]
Input channels are **1–16** and output channels are **0–15**. Input port `2` is USB, while
output `2` is TRS 2. A script that echoes what it hears must convert both:
`midi.sendCC(out, channel - 1, cc, value)`.
:::

Incoming messages are **still handled by the firmware as usual** (MIDI Thru, feedback).
Listening does not consume them. For an arpeggiator, where the original notes should not
pass through, switch MIDI Thru off in the device settings.

No SysEx, Program Change, pitch bend, aftertouch or clock goes through `listen`. SysEx has
its own callback, [`controller.onSysex`](/oxi-e16-lua-api/callbacks/), and clock has
[`clock`](/oxi-e16-lua-api/api/clock/).

### `midi.onNote(port, channel, note, velocity)`

Called for every Note On and Note Off that passes the filter. **Note Off arrives as
`velocity` 0**, and release velocity is not passed on. `port` and `channel` use the
`listen` numbering.

```lua
local held = {}
function midi.onNote(port, channel, note, velocity)
  held[note] = velocity > 0 or nil
end
```

### `midi.onCC(port, channel, cc, value)`

Called for every Control Change that passes the filter.

```lua
function midi.onCC(port, channel, cc, value)
  if cc == 1 then
    controller.set(1, "v", value * 129)   -- mod wheel drives control 1
  end
end
```

### Keep them short, and guard them

Both callbacks run **while the firmware processes incoming MIDI**, so a slow callback
delays everything else during a burst. **If either raises an error, the firmware stops
listening.** Call `midi.listen()` again to resume. A single `nil` index can therefore
silently deafen a script, the same way an error once killed `system.update()` for good.
