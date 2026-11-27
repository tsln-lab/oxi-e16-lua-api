---
title: OXI E16 Lua Scripting API
description: "Firmware API reference for OXI E16 Lua scripts, transcribed from OXI's official documentation and corrected against hardware."
---

**API version 1.3.0** (firmware 1.3.x). Condensed from OXI Instruments' *OXI E16 Lua
Scripting API Guide v1.3.0*, which supersedes section 6 of
[*The OXI E16 Manual*](https://drive.google.com/file/d/1yZn1i96nRkosn2o6eDlj5wzuErPQEe9N/view?usp=sharing).
The manual is still the source for everything outside the API — control anatomy, ports,
special functions — on [Device context](/oxi-e16-lua-api/device-context/).

Machine-readable stubs of the same API live in `types/e16.lua` — keep the two in sync.

Findings marked with a date were **measured on hardware** and, in a few places, correct
what the documentation says.

### Third-party findings

Some pages cite **Charles Vestal's field notes**
([charlesvestal/oxi-e16-lua](https://github.com/charlesvestal/oxi-e16-lua),
`docs/e16-lua-notes.md`, MIT, read at commit `050c8df`, 2026-11-01). They come from
building six sequencer scripts, mostly on firmware 1.2.0. They are tagged by how he
established each one:

| Tag | Meaning |
|---|---|
| **Vestal, hardware** | He observed it on a device. Not re-checked here |
| **Vestal, firmware** | He found it by disassembling the 1.2.0 firmware image. Precise, but may have changed in 1.3 |
| **Vestal, model** | Measured with his heap model of the device (`test/e16host.c`) |
| **OXI example** | From the header notes of OXI's `step_sequencer.e16script`, as he reports them |

None of these are ours. Where one conflicts with something we measured, both are shown.

## What changed in 1.3.0

- **Two new globals.** [`clock`](/oxi-e16-lua-api/api/clock/) starts and stops the
  internal clock and delivers transport and pulse callbacks, so scripts can finally sync to
  tempo. [`store`](/oxi-e16-lua-api/api/store/) keeps up to 1 KiB of Lua data per scene
  (plus 1 KiB shared) across scene changes and power cycles.
- **[MIDI input](/oxi-e16-lua-api/api/midi/#midi-input)** — `midi.listen` plus
  `midi.onNote` / `midi.onCC`. `onSysex` is no longer the only way in. **Input channels are
  1–16, output channels 0–15.**
- **[Press, release and hold](/oxi-e16-lua-api/callbacks/)** — `onEncoderRelease` (with
  `held_ms`) and `onEncoderHold`, armed by `controller.setHoldTime`. `enc.is_held` is still
  always `false`, but held state can now be tracked.
- **[`controller.get(id, key)`](/oxi-e16-lua-api/api/controller/)** reads a destination's
  value and settings back.
- **[`leds.update` state is remembered per script ID](/oxi-e16-lua-api/api/leds/)** and
  follows that ID across pages. **`leds.reset(index)` no longer clears it** — use the new
  `leds.resetById(id)`. This silently breaks 1.2.0 scripts that colour rings.
- **[The `output` argument is documented](/oxi-e16-lua-api/api/midi/#the-output-argument)**
  — `0` all, `1`/`2` TRS, `3`–`5` USB, `6` BLE, `253` all but BLE, `254` all but USB.
- **Ordinary controls report `enc.id == 255`** in `onEncoderTurn`.
- **`system.setUpdateRate` goes down to 5 ms** (was 20), and an error no longer kills the
  tick for good — setting the rate again revives it.
- **The size limit is 8192 bytes**, and the App has a **live-loading console** with
  `print()` — see [Execution model](/oxi-e16-lua-api/execution-model/).

## What changed in 1.2.0

- **[`system`](/oxi-e16-lua-api/api/system/) is a new global** — `system.setUpdateRate(ms)`
  plus a `system.update()` tick. The API finally has a timer.
- **[`leds.update`](/oxi-e16-lua-api/api/leds/) takes a script ID, not an encoder index**,
  and `color` is now a 0–100 rotation. `leds.updateByIndex` is the old behaviour, and both
  gained batch forms. **This silently breaks 1.0.0 scripts.**
- **[`enc.is_held` is always `false`](/oxi-e16-lua-api/callbacks/)** — declared reserved. The
  hold-and-turn idea built on it does not work.
- **[`midi.sendPC` and `midi.sendMidi`](/oxi-e16-lua-api/api/midi/)** join `sendCC` and
  `sendSysex`.
- **[`onEncoderTurn` fires for ordinary controls too](/oxi-e16-lua-api/callbacks/)**, not
  just script-assigned ones, and only when the *mapped* value changes.
- The script size limit was given as 8000 bytes (now 8192).

## Start here

- [Execution model](/oxi-e16-lua-api/execution-model/) — managed vs manual controls, 14-bit values, the
  memory limit that shapes large editors.
- [Assignments](/oxi-e16-lua-api/assignments/) — the `--@assign` directives that declare your parameters.
- [Callbacks](/oxi-e16-lua-api/callbacks/) — the functions the firmware calls, and what they carry.
- [Gotchas](/oxi-e16-lua-api/gotchas/) — read before writing anything; these are the traps that fail
  silently.
- [Patterns](/oxi-e16-lua-api/patterns/) — stepped option selectors, two parameters on
  one encoder, LFOs.

## The nine globals

| Object | Purpose |
|---|---|
| [`controller`](/oxi-e16-lua-api/api/controller/) | Configure controls, read page index, attach encoder/SysEx callbacks. |
| [`page`](/oxi-e16-lua-api/api/page/) | Set the header title, attach init / page-change / var-change callbacks. |
| [`midi`](/oxi-e16-lua-api/api/midi/) | Send CC, Program Change, generic MIDI, and SysEx messages; receive Notes and CCs. |
| [`leds`](/oxi-e16-lua-api/api/leds/) | Take over LED rings from the firmware. |
| [`slots`](/oxi-e16-lua-api/api/slots/) | Override the text labels shown under each encoder. |
| [`var`](/oxi-e16-lua-api/api/var/) | Declare and read persistent script variables. |
| [`system`](/oxi-e16-lua-api/api/system/) | Configure and receive periodic script updates. |
| [`clock`](/oxi-e16-lua-api/api/clock/) | Control the internal clock; receive transport and pulse callbacks. |
| [`store`](/oxi-e16-lua-api/api/store/) | Keep script data across scene changes and power cycles. |

## Two rules worth knowing up front

1. **Put `dis=0` on every `--@assign`.** Without it the firmware paints a numeric readout
   over your label whenever the encoder moves. See [Assignments](/oxi-e16-lua-api/assignments/).
2. **For a fixed set of options, declare `l=0 h=<count-1>`** and let the firmware quantize
   — `enc.scaled` then arrives as the option index, one detent per option.

[Open questions](/oxi-e16-lua-api/open-questions/) lists what the documentation does not settle, and what
it would take to answer each.
