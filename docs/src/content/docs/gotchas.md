---
title: "Gotchas"
description: "The traps that cause silent bugs, ranked by likelihood."
---

Ranked by how likely they are to cause a silent bug.

1. **`leds.reset(index)` no longer releases a `leds.update(id, …)` ring** — changed in
   API 1.3.0. ID overrides now live in their own store, keyed by script ID, and only
   `leds.resetById(id)` clears them. A 1.2.0-era "colour it, then `leds.reset` it" leaves
   the colour stuck, with no error ([leds](/oxi-e16-lua-api/api/leds/)).
2. **`leds.update` takes a script ID, not an encoder index** (since 1.2.0).
   `leds.update(enc.index, …)` addresses whatever destination happens to carry that ID,
   or nothing. Use `leds.updateByIndex` for position. A position override also **beats**
   an ID override on the same ring, whatever order they were set in.
3. **MIDI input and output are numbered differently.** Output channels are **0–15**, while
   `midi.listen` / `onNote` / `onCC` channels are **1–16**. Output `2` is TRS 2, while
   input port `2` is USB. Echoing what you hear without converting both lands on the wrong
   channel and port ([midi](/oxi-e16-lua-api/api/midi/#midi-input)).
4. **`enc.is_held` is always `false`.** Still reserved in 1.3.0. Every branch on it takes
   the false path forever. Track held state from `onEncoderPress` / `onEncoderRelease`
   ([Callbacks](/oxi-e16-lua-api/callbacks/)).
5. **A script control's numeric readout paints over its label while turning — unless the
   assignment sets `dis`.** With no `dis` key the firmware draws a number the moment the
   encoder moves, beating `abbr` and anything written with `controller.set(id, "n", …)`.
   Adding **`dis=0`** silences it and keeps a normal unipolar ring. A `slots.update`
   overlay also beats the readout, but only once `enc.index` is known — so `dis=0` is the
   fix that works from load ([Assignments (--@assign)](/oxi-e16-lua-api/assignments/), [slots](/oxi-e16-lua-api/api/slots/)).
6. **`onEncoderTurn` fires for controls your script never claimed.** Ordinary controls
   raise it too (with `enc.id == 255`), and so do recorder playback, Random, and group
   moves. A handler that does not check `enc.id` before acting will act on strangers. One
   that dispatches on `enc.index` alone, as OXI's clock example does, will too
   ([Callbacks](/oxi-e16-lua-api/callbacks/)).
7. **An error in `midi.onNote` / `midi.onCC` stops listening.** All MIDI input stops,
   silently, until `midi.listen` is called again. An error in `system.update()` likewise
   stops the tick until the rate is set again. Clock callbacks are the exception: an
   error ends that one call only.
8. **Press events lack `increment` and `is_held`.** Reading them in `onEncoderPress`
   yields `nil`, not an error. In press, release and hold events, `enc.id` is the **push
   action's** ID, not the turn destination's.
9. **Position overlays survive page changes.** `leds.updateByIndex` and `slots.update` are
   keyed by physical position, not page. Reset them in `page.onPageChange` or they leak
   onto the next page. (`leds.update(id, …)` is the opposite: it follows its ID, so
   resetting it on page change is neither needed nor done by `leds.reset`.)
10. **`store.data` is saved only on scene exit, and a failed save keeps the old data.**
    Overfill the 1 KiB, or put a function in it, and the *previous* save silently remains.
    The error only reaches the console. Check `store.size()` while developing
    ([store](/oxi-e16-lua-api/api/store/)).
11. **`store.use("shared")` must be at top level.** Inside `page.onInit` or any other
    function it is invalid, and the script keeps using the per-scene store.
12. **A store written by one script is invisible to another.** The per-scene store only
    goes back to the script that saved it. Swap the scene's script and it starts empty.
13. **`clock.getBpm()` returns `1` when no clock is running.** It is not the configured
    tempo and not a usable running flag. Track `onStart` / `onStop`
    ([clock](/oxi-e16-lua-api/api/clock/)).
14. **`clock.setInternalBpm` ignores out-of-range values** (outside 20–300) instead of
    clamping them, but **raises an error** on a missing or non-numeric argument. A `nil`
    from `var.get` or `controller.get` passed straight in kills the callback.
15. **`clock.onStop` can repeat** for repeated external Stops, even when already stopped.
16. **`enc.value` (0–16383) is not `enc.scaled` (0–`h`).** Sending `enc.value` as a MIDI
    data byte sends garbage.
17. **A duplicated script `id` writes to every destination holding it.** `controller.set`
    searches all pages and both destinations and updates all matches. `controller.get`
    returns only the first ([controller](/oxi-e16-lua-api/api/controller/)).
18. **`controller.setByIndex` only reaches destination 1.** On a control with two
    destinations, the other one is unreachable by index. Address it by ID.
19. **`i` is ignored by `set()` and `setByIndex()`.** 1.0.0 documented it for
    `setControls` only, and 1.2.0 and 1.3.0 drop it from the property table.
20. **`var.register` will not overwrite** an existing value or type. To change a type you
    must `var.delete` first.
21. **`var.get` and `controller.get` return `nil` for unknown names and IDs.** The `nil`
    propagates silently into arithmetic, and errors much later.
22. **`midi.sendMidi` wants the channel nibble baked into `status`** as well as taking a
    `channel` argument. Which wins when they disagree is undocumented, so keep them equal.
    Over USB it may also frame every message as a note
    ([midi](/oxi-e16-lua-api/api/midi/)). *Vestal, firmware.*

## Reported by others

From [third-party sources](/oxi-e16-lua-api/#third-party-findings). Not re-checked here.

- **Compile memory, not byte size, is what stops a large script.** A 7.8 KB script can
  load while a smaller one with big table literals fails with `compile: not enough memory`
  ([Execution model](/oxi-e16-lua-api/execution-model/#script-size-and-memory)).
  *Vestal, hardware and model.*
- **`string.format("%.1f", …)` may print nothing.** The same goes for `tostring` on a
  float. Format by hand. *Vestal, hardware.*
- **Numbers are 32-bit floats.** Integers above 2^24 lose precision when they pass
  through float arithmetic. *Vestal, firmware.*
- **There is no `os`, `io` or `coroutine`**, so no `os.time` / `os.clock`. *Vestal,
  firmware.*
- **32 variables per scene, and they outlive script changes.** A new script version can
  find the slots full of the old version's names. Version-stamp and `var.deleteAll()`
  ([var](/oxi-e16-lua-api/api/var/)). *Vestal, firmware and model.*
- **A script that fails to load does so silently on the device.** Default title, default
  labels, nothing responds. Open the App console first. *Vestal, hardware.*
- **`page.setTitle` from a callback can freeze the header.** *OXI example, unverified.*
- **During `onPageChange(prev, curr)`, use `curr`**, not `controller.getPage()`, which may
  not have updated yet. *Vestal, precaution.*
