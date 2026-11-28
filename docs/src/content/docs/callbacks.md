---
title: "Callbacks"
description: "Every callback the firmware calls, and the payloads they carry."
---

Functions **you define** on the global objects; the firmware calls them. This page covers
the encoder, SysEx, page and tick callbacks. The other two families live with their
globals: [`midi.onNote` / `midi.onCC`](/oxi-e16-lua-api/api/midi/#midi-input) and
[`clock.onStart` / `onStop` / `onContinue` / `onPulse`](/oxi-e16-lua-api/api/clock/).

| Callback | Since | Fires on |
|---|---|---|
| `page.onInit()` | 1.0 | script load |
| `controller.onEncoderTurn(enc)` | 1.0 | a turn destination's value update |
| `controller.onEncoderPress(enc)` | 1.0 | Script push pressed down |
| `controller.onEncoderRelease(enc)` | **1.3** | that push released |
| `controller.onEncoderHold(enc)` | **1.3** | that push held past `setHoldTime` |
| `controller.onSysex(bytes)` | 1.0 | incoming SysEx |
| `page.onPageChange(prev, new)` | 1.0 | page switch |
| `page.onVarChange(name)` | 1.0 | user edits a variable on the device |
| `system.update()` | 1.2 | periodic tick |
| `midi.onNote` / `midi.onCC` | **1.3** | incoming Note / CC, after `midi.listen` |
| `clock.on*` | **1.3** | transport and pulses, after `clock.listen` |

**An error ends that one callback invocation, not the script** — other callbacks keep
running. The exceptions are noted where they apply: `system.update()` and the MIDI input
callbacks switch themselves off after an error. Errors are shown, with the callback's name,
in the App console ([Execution model](/oxi-e16-lua-api/execution-model/#console-and-print)).

## `page.onInit()`

Called once after the script loads and the Lua environment is ready. Use it to set the
title, initialise state, register variables, enable periodic updates, and request data from
external gear.

```lua
function page.onInit()
  page.setTitle("Synth Edit")
  midi.sendSysex(0, {0xF0, 0x7D, 0x02, 0xF7})  -- request current values
end
```

## `controller.onEncoderTurn(enc)`

Called when a **turn destination receives a value update**. A physical turn is the normal
source, but recorder playback, the Random special function, group moves, and other internal
value processing also fire it.

:::note[Ordinary controls fire it too — with `enc.id == 255`]
Since API 1.2.0 it is not limited to script-assigned encoders. A script on the scene can
observe every encoder on the page, not just the ones its assignments claim. An ordinary
control reports **`enc.id` = 255** (`0xFF`) regardless of any Script ID stored on it —
documented in the 1.3.0 guide and the 1.2.0 firmware release notes. Identify it by
`enc.page` and `enc.index`. The turn-action editor allows Script IDs 0–254, so 255 never
collides with a real one.
:::

With two destinations enabled, each destination is handled independently. With Change
Destination enabled, only the active one is handled.

**When it fires depends on the mode:**

| Control | Timing | What `value`/`scaled` hold |
|---|---|---|
| Ordinary, or managed Script | *after* the value is stored, and **only when the mapped output value changes** | the newly committed value |
| Manual Script | *before* any automatic value change, on **every** turn — including at the ends of the range, where `enc.increment` still shows the direction though the value cannot move (fixed in 1.3.0) | the currently stored value |

That "only when the mapped output changes" rule is useful rather than annoying: on a
control declared `l=0 h=4`, several detents of physical movement produce one callback per
option, not one per detent.

| Field | Type | Description |
|---|---|---|
| `enc.id` | int | Script ID for a Script destination (0–254). **255** for an ordinary control |
| `enc.index` | int | Encoder position on the page (1–16) |
| `enc.page` | int | Current page (1–12) |
| `enc.increment` | int | Raw physical turn direction and speed, normally ±1, ±2, ±4 or ±8. **An independent input signal, not the provenance of `enc.value`** — it is `0` when no physical increment exists, e.g. on a group slave turn |
| `enc.value` | int | Internal 14-bit value (0–16383) |
| `enc.scaled` | int | `enc.value` mapped to this destination's `l`/`h` range |
| `enc.is_held` | bool | **Reserved; currently always `false`.** See below |

```lua
function controller.onEncoderTurn(enc)
  if enc.id == 1 then
    midi.sendCC(0, 1, 74, enc.scaled)
  end
end
```

:::danger[`enc.is_held` does not work]
Still documented in 1.3.0 as *"reserved for held-turn detection; currently always
`false`"*. Any branch on it takes the false path, always, with no error. Track held state
yourself from `onEncoderPress` / `onEncoderRelease` instead — see
[Patterns](/oxi-e16-lua-api/patterns/).
:::

## `controller.onEncoderPress(enc)`

Called **as soon as** an encoder with the Script push type is pressed down. (On 1.2.0 it
arrived on *release*. *Vestal, hardware.*) `enc` carries
**only** `id`, `index`, `page`, `value`, `scaled` — **no `increment`, no `is_held`.** Here
`id` is the **push action's** Script ID, not the turn destination's.

## `controller.onEncoderRelease(enc)`

**New in API 1.3.0.** Called when an encoder that sent `onEncoderPress` is released.
**Every press gets exactly one release**, even if the firmware used the press for something
else in the meantime (push-turn, group mode). `enc` has the press fields plus:

| Field | Type | Description |
|---|---|---|
| `enc.held_ms` | int | How long the encoder was held down, in milliseconds |

`id` and `page` are **the values from the press**, even if the page changed while the
encoder was held.

```lua
function controller.onEncoderRelease(enc)
  if enc.held_ms < 300 then
    -- short click
  end
end
```

## `controller.onEncoderHold(enc)`

**New in API 1.3.0.** Called **once per press** when the encoder has been held for the time
set with [`controller.setHoldTime(ms)`](/oxi-e16-lua-api/api/controller/), while it is still
held. **Off until the script arms it**, and loading a script disarms it. `enc` has the same
fields as `onEncoderPress`. `onEncoderRelease` still follows when the encoder is let go.

```lua
function page.onInit()
  controller.setHoldTime(500)  -- 30–3000 ms; 0 disarms
end

function controller.onEncoderHold(enc)
  -- held for 500 ms
end
```

The hold time is global — it applies to every Script push encoder.

## `controller.onSysex(bytes)`

Called when the E16 receives a SysEx message. `bytes` is a table of raw integer byte
values **including** the `0xF0` and `0xF7` framing bytes.

:::tip[Confirmed on hardware, 2026-08-20]
**SysEx sent from a computer over USB does reach the script.** Neither document says which
input `onSysex` listens on. (Until 1.3.0 this was the only callback that received MIDI at
all; [Note and CC input](/oxi-e16-lua-api/api/midi/#midi-input) and
[clock](/oxi-e16-lua-api/api/clock/) have since joined it.)

Measured with [`sysex_in_probe.lua`](../sysex_in_probe.lua), sending
`F0 7D 01 48 69 F7` from a host SysEx utility:

- The message arrives, and successive messages accumulate — the script's counter went 1, 2.
- `bytes` **does** include the framing, as documented: a four-data-byte message reports
  `#bytes == 6`, so `bytes[2]` is the manufacturer ID and `bytes[3]` the first payload byte.
- `0x7D` survives the trip unaltered, so dispatching on the ID byte works.

**A DAW control surface's output arrives the same way.** Confirmed separately with
Ableton Live driving the E16 through a Remote Script: moving a parameter in Live raised
`onSysex` on the device. So a script can be fed by an ordinary host application, not only
by a dedicated SysEx utility.

Still unmeasured: whether the other transports in the `output` list — TRS, BLE — deliver
inbound SysEx too. Only USB has been tried.
:::

```lua
function controller.onSysex(bytes)
  if bytes[2] ~= 0x7D then return end  -- check manufacturer ID
  local msg_type = bytes[3]
  if msg_type == 0x11 then
    local param = bytes[4]
    local value = bytes[5]
  end
end
```

## `page.onPageChange(previous_page, new_page)`

Called when the user switches pages. Both arguments are 1-based page indices.

What survives a page change depends on how an overlay is addressed:

| Overlay | On page change |
|---|---|
| `leds.update(id, …)` — by script ID | **Follows the ID.** Each ring shows the state stored for its active destination's ID; nothing to repaint (1.3.0) |
| `leds.updateByIndex(i, …)` — by position | **Stays on ring *i*** and covers whatever is there |
| `slots.update(i, …)` — by position | **Stays on slot *i*** |
| `page.setTitle` | Stays until `page.resetTitle` |

Tear down the position-keyed overlays here, and build the new page's.

```lua
function page.onPageChange(prev, curr)
  for i = 1, 16 do
    leds.reset(i)    -- clears position overrides only; ID state is kept
    slots.reset(i)
  end
  if curr == 1 then
    for i = 1, 16 do slots.update(i, my_labels[i]) end
  end
end
```

## `page.onVarChange(name)`

Called when the **firmware** changes a registered variable — typically the user editing it
via the device's variable menu. `name` is the registered variable name (string).

**Not** called for script-initiated `var.set`, so a handler can write variables without
recursing.

## `system.update()`

**New in API 1.2.0.** Called periodically once `system.setUpdateRate(ms)` has enabled
polling, at 5–1000 ms intervals (20–1000 before 1.3.0). Takes no arguments.

It is what makes animation, timeouts and reverting labels possible. The firmware calls the
global `system.update` once **more than** the interval has passed, on a 10 kHz tick, so the
real period is at least `ms + 0.1` plus main-loop latency. *Vestal, firmware (1.2.0).* For
an even free-running tempo, choose a rate that makes each step a whole number of ticks
rather than carrying a remainder. **If it raises an error
the firmware disables periodic updates** until the script is reloaded or the rate is set
again. See [`system`](/oxi-e16-lua-api/api/system/).

```lua
function page.onInit()
  system.setUpdateRate(20)
end

function system.update()
  -- roughly every 20 ms
end
```
