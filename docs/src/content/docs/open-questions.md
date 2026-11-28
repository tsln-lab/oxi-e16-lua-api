---
title: "Open questions"
description: "Questions the documentation does not settle, and what it would take to answer each."
---

Things the guide (now v1.3.0) does not settle. Resolve by testing on hardware before
relying on them. Numbers are stable, because other pages link to them. Closed items stay
in place, marked closed.

## Opened or reopened by 1.2.0

1. **LED `color` is now a 0–100 rotation — partly answered 2026-08-21.** Scrubbing the
   range on hardware shows it behaves like a **real hue wheel**: stepping by one is
   perceptually uneven, some steps jumping, some subtle, some indistinguishable, which is
   what non-uniform hue does and is not what a stretched palette would do
   ([leds](/oxi-e16-lua-api/api/leds/)). The working consequence is already actionable —
   neighbouring values cannot be trusted to differ, so colour-coding should spread widely
   around the scale.
   Still unknown: how many distinct colours there are and where each band begins, whether
   the Lua scale and the editor's 0–100 color setting are the same scale, and whether the
   old 16-entry table on [leds](/oxi-e16-lua-api/api/leds/) relates to it at all.
   **Likely answer, from Vestal:** `color` indexes the App's 10×10 encoder colour picker,
   left to right, top to bottom, from 0 (*hardware*). That would explain the uneven
   stepping. The cheapest test is to compare picker cell *n* against the scrub probe at *n*
   for a dozen values, including both ends of a row.
   **Re-run `tests/led_color_probe.lua`** — updated for the new
   signature; it sweeps 0–100 across the sixteen rings in six passes.
   [`tests/led_colour_scrub_probe.lua`](../led_colour_scrub_probe.lua) is the slower
   companion and the better one for writing the answer down: one knob scrubs the colour of
   one ring, one value per detent, with the number on screen, so the point where each
   colour starts can be read off directly. A third knob scales the fill, to check whether
   colour survives a partial ring as it did under 1.0.0.
2. **Does writing `v` transmit?** Whether `controller.setByIndex(page, index, "v", …)`
   makes the firmware send an ordinary control's configured MIDI message, or only stores
   the value — and whether it reaches non-script controls at all. This decides whether a
   script-driven LFO can modulate a CC knob the user configured in the editor, or must
   know and send every CC itself ([Patterns](/oxi-e16-lua-api/patterns/)). The guide is
   silent and its examples always send explicitly, hinting at "stores only".
   **Probe: `tests/write_transmit_probe.lua`**, about five minutes with a loopback cable.
3. **What `enc.id` holds for an ordinary control — closed by documentation: `255`.**
   The 1.2.0 firmware release notes ("send script id 255 when onEncoderTurn is triggered
   by non script type encoder") and the 1.3.0 guide both say ordinary controls report
   `255` (`0xFF`) regardless of any stored Script ID, and the turn-action editor caps real
   IDs at 254. Not yet observed on hardware, but no longer a guess. A one-line `print` in
   any script confirms it.
4. **Does `controller.setControls` still exist?** The 1.2.0 and 1.3.0 guides both name it
   once as a runtime configuration option but give it no section. Its `i` key is gone from the property table. Probe: call it and see whether the
   page reconfigures.
5. **`midi.sendMidi` channel precedence.** The call takes a `channel` argument *and* a
   `status` byte that already contains a channel nibble. Which wins when they disagree is
   still unstated in 1.3.0. Probe: send `sendMidi(0, 5, 0x90, 60, 100)` and read the channel on the
   MIDI monitor of a receiving device.
6. **Whether `system.update()` can starve encoder handling — partly answered by 1.3.0.**
   The guide now says the tick runs in the firmware's main loop and that **MIDI
   processing and the UI wait while it runs**. So yes, a slow tick delays everything. The
   floor also dropped from 20 ms to 5 ms. Still unstated: whether ticks that fall due during
   a long handler are dropped or queued.

## Carried over, still open

7. **Lua `output` port numbering — closed by the 1.3.0 guide.** `0` All, `1` TRS 1,
   `2` TRS 2, `3` USB 1, `4` USB 2, `5` USB 3, `6` BLE, `253` all except BLE, `254` all
   except USB ([midi](/oxi-e16-lua-api/api/midi/#the-output-argument)). The hypothesis
   read off the editor's list had `0`–`6` right and was **wrong about the two groups**,
   which it placed at `7` and `8`. The 2026-08-20 measurement (`3` = USB 1) agrees with the
   guide.
8. **`dis` — resolved 2026-08-09, as far as it is observable.** Setting `dis` suppresses
   the numeric readout; omitting it lets the firmware draw numbers over the label. `dis=4`
   gives a bipolar ring, eight values give a unipolar ring, seven blank it ([Assignments (--@assign)](/oxi-e16-lua-api/assignments/)).
   1.2.0 still documents `dis` only as "display mode for the turn/push action" with no
   mapping, so the hardware findings remain the only source.
   Remaining sub-question: whether the readout suppression is per-control or per-scene —
   put a plain CC control on a spare encoder **inside the script's scene** and turn it.
   Numbers appear → per-control. Nothing → attaching a script suppresses readouts
   scene-wide, which would be a significant gotcha for mixed pages.
9. **Per-scene variable capacity — answered by disassembly: 32.** Vestal found 32 slots per
   scene, each a 32-bit value, in the 1.2.0 firmware image. The guide still does not give a
   number. Variables also outlive script changes ([var](/oxi-e16-lua-api/api/var/)).
   Reconfirming on 1.3 needs a 33-registration loop and a `print(var.get(...))`.
10. **`accel` beyond 6.** Whether the large-step modes (`LSp2`/`LSp4`/`LSp6`) are reachable
   with higher `accel` values, or not at all from Lua.

## Raised by the Live integration

11. **Does SysEx over USB reach `controller.onSysex`? — resolved 2026-08-20: yes.**
   Measured with [`sysex_in_probe.lua`](../sysex_in_probe.lua). A message sent from a host
   utility arrives, successive messages accumulate, the `bytes` table includes the `0xF0` /
   `0xF7` framing as documented, and `0x7D` passes through unaltered so dispatching on the
   ID byte works. Recorded on [Callbacks](/oxi-e16-lua-api/callbacks/); it is what makes
   [Ableton Live](/oxi-e16-lua-api/ableton-live/) possible at all.
   A DAW control surface's output arrives by the same path, confirmed separately with
   Ableton Live: moving a parameter in Live raised `onSysex` on the device.
   Remaining sub-question: whether TRS and BLE also deliver inbound SysEx. Only USB has
   been tried. `midi.listen` has a `port` filter for Notes and CCs, but `onSysex` has none,
   and the guide does not say which inputs feed it.
12. **How does a detent's step size relate to a destination's `l`/`h` range?** Two
   hypotheses, with opposite consequences for high-resolution control:
   - *The step scales to the range* — one detent is one output step, so `h=16383` needs
     16383 detents for a full sweep and is unusable.
   - *The step is a fixed internal amount* set by `accel` — so a full sweep is roughly the
     same number of detents whatever `h` is, and raising `h` past the detent count buys no
     extra distinct values, only a finer scale to express them on.

   The `accel` table describes its modes as dividing *resolution* (`Div8` = "resolution
   divided by 8"), which leans toward the second — meaning script-side 14-bit output is not
   reachable by raising `h` alone. Either way `l=0 h=127` behaves as documented; the
   question is only whether anything finer is available.
   Test: two otherwise identical controls, `h=127` and `h=16383`, and count the detents
   each needs to travel end to end. `onEncoderTurn` firing only when the mapped value
   changes ([Callbacks](/oxi-e16-lua-api/callbacks/)) makes the count easy to read off.
   Sidestepped rather than answered by the [Live integration](/oxi-e16-lua-api/ableton-live/),
   which went `manual=true` and reports `enc.increment` instead of reading `enc.scaled` —
   worth knowing that a script needing resolution has that option regardless of how this
   resolves.

## Opened by 1.3.0

13. **Does `onEncoderTurn` fire while the encoder is held down?** This decides whether
    hold-and-turn is now buildable from `onEncoderPress` / `onEncoderRelease`
    ([Patterns](/oxi-e16-lua-api/patterns/)). The guide hints that the firmware may claim
    the gesture itself: a release follows "even if the firmware used the press for
    something else (for example push-turn or group mode)". Probe: a Script push and a
    Script turn on one encoder, then `print` from both callbacks while holding and turning.
    Check whether turns arrive, whether `enc.increment` is sane, and whether anything else
    (the ring, a group) reacts.
14. **Does `store.data` survive power loss without a scene exit?** The guide says it is
    saved "automatically when the scene is exited". Whether switching off mid-scene saves
    or discards it is unstated. Probe: write a counter in `onEncoderPress`, power-cycle
    without changing scene, read it back.
15. **Which input does `midi.listen` port `2` (USB) cover?** Output has three USB ports
    (`3`–`5`), but input has one. Does it merge all three virtual cables, or only the first?
    It matters for a DAW sending on cable 2 or 3.
16. **Which match is "first" for `controller.get`** when an ID is assigned more than once:
    lowest page, destination 1 before 2, or creation order? Only matters for scripts that
    reuse IDs across pages deliberately, as [Ableton Live](/oxi-e16-lua-api/ableton-live/)
    does, but there the stored values are kept equal anyway.

## Raised by third-party findings

From [Vestal's field notes](/oxi-e16-lua-api/#third-party-findings) and the OXI example
he quotes. Each was observed once or found in code, so it is worth confirming before it
shapes a script.

17. **Does float formatting really fail?** One `%.1f` produced a blank header on 1.2.0.
    Isolate it with a probe that prints `string.format("%.1f", 1.5)`, `tostring(1.5)`, and
    `1.5 .. ""` to the console, and separately to a slot label.
18. **Does `midi.sendMidi` mis-frame non-note messages over USB?** The 1.2.0 firmware sets
    the USB-MIDI code index to 9 (Note On) for every message. Send
    `sendMidi(3, 0, 0xB0, 74, 64)` to a host MIDI monitor, and check whether a CC arrives.
19. **Does `page.setTitle` from a callback freeze the header?** OXI's example says so.
    `src/live-device.lua` sets it from `onSysex` on every device change in Live, so watch
    the header while switching devices quickly.
20. **Does `leds.update(id, …)` show in the normal encoder view?** Vestal saw it only on
    the settings page on 1.2.0. 1.3.0 documents it as normal-view, following the ID across
    pages. The Live script's mixer colours depend on it.
21. **What Script IDs are usable?** Vestal confirmed 1–49 for turns and pushes on
    hardware. The 1.3.0 guide says the turn editor allows 0–254. Push IDs above 100 are
    untested.

## Closed by 1.3.0

- **`enc.id` for ordinary controls** is `255` (question 3).
- **Output numbering** is documented (question 7).
- **Script size limit** is **8192** bytes. The editor counter reads `uploaded-size / 8192`.
- **Whether a script can receive Notes, CCs or clock** — it can, via
  [`midi.listen`](/oxi-e16-lua-api/api/midi/#midi-input) and
  [`clock`](/oxi-e16-lua-api/api/clock/).
- **Whether a script can read a control's value back** — `controller.get(id, key)`, for
  Script destinations.
- **Whether a release event exists** — `onEncoderRelease`, with `held_ms`.

## Closed by 1.2.0

- **Script size limit** — given as 8000 bytes, from the editor counter
  `uploaded-size / 8000`. Superseded by 1.3.0's 8192.
- **Whether the API has any timer** — it does now: `system.update()`.
- **Whether `is_held` works** — it does not. It is reserved and always `false`, which
  1.3.0 still says.
