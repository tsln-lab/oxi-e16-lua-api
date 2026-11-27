---
title: "clock"
description: "Start and stop the internal clock, and receive transport and pulse callbacks. New in 1.3.0."
---

**New in API 1.3.0.** Controls the E16's internal clock and delivers transport and pulse
callbacks. Scripts can sync sequencers, animations or MIDI to the internal **or an
external** clock. Before 1.3.0 incoming clock was invisible to a script.

**There is one internal clock.** Lua and the **Internal Clock** alt action control the same
one. Starting it from Lua does not create a separate clock for the script.

## Listening

### `clock.listen(enabled [, resolution])`

Enables or disables **all** clock callbacks: `onStart`, `onStop`, `onContinue`, `onPulse`.
`enabled` **must be a boolean**. Listening is off when a script loads.

`resolution` selects how often `onPulse` runs. It defaults to `16`, and unsupported numeric
values also fall back to `16`.

| Resolution | Pulse interval | Per quarter note | At 120 BPM |
|---|---|---|---|
| `4` | Quarter note | 1 | 2 per second |
| `8` | Eighth note | 2 | 4 per second |
| `16` | Sixteenth note | 4 | 8 per second |
| `32` | Thirty-second note | 8 | 16 per second |
| `96` | One MIDI clock tick | 24 | 48 per second |

Callback frequency is `BPM / 60 × resolution / 4`. Resolution changes the callback rate and
position units only, not the tempo or the 24-PPQN MIDI clock rate.

```lua
clock.listen(true, 16)   -- transport events and sixteenth-note pulses
clock.listen(false)      -- callbacks off; the clock keeps running
```

Enabling listening **does not start the clock** or replay earlier transport events.
Changing resolution does not restart transport. The next pulse position uses the new
units, so reset any sequence comparison in your script when you change it.

## Controlling the internal clock

### `clock.startInternal()`

Starts the internal clock at its configured tempo. Set the tempo with `setInternalBpm`
first if needed.

- Transport stopped → starts from **position zero**.
- An internal clock already running → **no change** to position or source, and no second
  `onStart`.
- External transport active → the E16 **stops following it** and starts internally from
  zero. Listeners get `onStop(0)` then `onStart(2)`.

The first internal pulse fires on the next clock-processing pass, without waiting a full
tick. With listening on, `onStart` arrives before that first pulse.

:::caution[The takeover argument does nothing yet]
The binding accepts an optional boolean intended to control external takeover. The guide
says it **currently has no effect**, so do not rely on `clock.startInternal(false)` to
block external transport. External MIDI **Stop can stop a Lua-started clock**. External
Start and Continue do not replace an already running internal clock.
:::

### `clock.stopInternal()`

Stops the internal clock, **including one started by the alt action or the recorder**. Does
not stop external transport, and does nothing if no clock is active.

```lua
clock.setInternalBpm(120)
clock.startInternal()
-- later, e.g. from an encoder callback:
clock.stopInternal()
```

**Loading or clearing a script** disables its clock callbacks and stops an internal clock
whose source is Lua. It leaves running a clock started by the alt action or the recorder.

### `clock.setInternalBpm(bpm)`

Sets the shared internal tempo: **20–300 BPM, fractions allowed**. Out-of-range numbers
are **ignored**, not clamped. A missing or non-numeric argument **raises a Lua error**.
Applies to a running clock without resetting its position. It does not start the clock,
or change an external source's tempo.

```lua
clock.setInternalBpm(123.5)
```

## Reading

### `clock.getBpm()`

The active clock's tempo. Internal → the configured BPM. External → an **estimate** from
incoming ticks, which can wobble slightly.

**Returns `1` when no clock is active.** It is neither the configured internal tempo nor a
running flag. Track transport state from `onStart` / `onStop` yourself.

### `clock.getPosition(resolution)`

Current transport position at `resolution` (**required**: `4`, `8`, `16`, `32` or `96`,
falling back to `16`). Starts at zero. At `16` a quarter note advances it by 4, and at `96`
it counts MIDI ticks. Returns `0` when no clock is active.

```lua
local sixteenth = clock.getPosition(16)
local tick      = clock.getPosition(96)
```

## Callbacks

Every clock callback receives a numeric `source`:

| Value | Source |
|---|---|
| `0` | External MIDI transport |
| `1` | Internal clock started by the firmware: alt action or recorder |
| `2` | Internal clock started by Lua |

For `onStop`, `source` identifies **the stop event**, not who started the clock. A Lua stop
reports `2` even if the alt action started it.

### `clock.onStart(source)`

Transport started. A fresh start resets position to zero. For external transport, the
**first MIDI clock tick after Start** produces the position-zero pulse.

### `clock.onStop(source)`

Transport stop notification. **Repeated external Stops produce repeated callbacks**, even
when already stopped, so make the handler idempotent.

During an external → internal handover this receives `0` before the internal start.
Start or stop requests made **inside that handover's stop callback have no effect**.

### `clock.onContinue(source)`

External MIDI Continue resumed stopped transport. **Position is preserved**, not reset, and
the next incoming tick advances it.

### `clock.onPulse(boundary, position, source)`

Called at the `listen` resolution.

- `boundary` is the **largest note boundary at this tick**, as a resolution number: `4`
  for a quarter note, otherwise `8`, `16`, `32` or `96`. At resolution `16` boundaries
  repeat `4, 16, 8, 16`. The pulse at position zero has boundary `4`. This marks quarter
  notes, **not bars**. There is no time signature.
- `position` is zero-based, in units of the listening resolution. During the callback
  `clock.getPosition(resolution)` returns the same value.
- `source` is as above.

**External ticks without active external transport** (no Start received) produce no pulses
and do not advance position, though they can still update the tempo estimate.

Keep it short. At high resolutions, printing every pulse can overflow the console queue.
**An error ends that invocation but does not disable listening**, unlike `system.update()`
and the MIDI input callbacks.

## MIDI clock output

**There is no Lua function to choose where clock is sent.** The internal clock uses the
output last selected when it was started through the **Internal Clock alt action**. That
selection persists after stopping, and is **Off** initially. To send clock from a
Lua-started clock:

1. Configure the output on the Internal Clock alt action.
2. Start the clock with that action, which applies the output selection.
3. Stop it, then start it from Lua.

The selected output gets MIDI Start, 24-PPQN ticks, and Stop, whatever the Lua listening
resolution.

## Example — start, stop, and log beats

From the guide. Open the App console before loading. Encoder 1 restarts the clock and
encoder 2 stops it. Only quarter notes print.

```lua
local sources = {[0] = "External", [1] = "Firmware", [2] = "Lua"}

function page.onInit()
  page.setTitle("Clock Test")
  clock.listen(true, 16)
  clock.setInternalBpm(120)
  clock.startInternal()
end

function clock.onStart(source) print("Start:", sources[source]) end
function clock.onStop(source)  print("Stop:",  sources[source]) end

function clock.onContinue(source)
  print("Continue:", sources[source], "Position:", clock.getPosition(16))
end

function clock.onPulse(boundary, position, source)
  if boundary == 4 then
    print(string.format("%s | position=%d | BPM=%.1f",
      sources[source], position, clock.getBpm()))
  end
end

function controller.onEncoderTurn(enc)
  if enc.increment == 0 then return end
  if enc.index == 1 then
    clock.startInternal()
  elseif enc.index == 2 then
    clock.stopInternal()
  end
end
```

Note that the encoder handler identifies encoders by `enc.index`, so it reacts to any
control on those positions, ordinary ones included (`enc.id == 255`).
