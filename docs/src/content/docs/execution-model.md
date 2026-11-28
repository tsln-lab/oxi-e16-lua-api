---
title: "Execution model"
description: "How scripts run on the device: managed vs manual controls, 14-bit values, memory limits."
---

- The E16 has **16 encoders, 12 pages, 16 scenes**. A scene may load one Lua script.
- The script reacts to encoder turns, presses, releases and holds, incoming SysEx, page
  changes, variable edits, a **periodic tick** (1.2.0), and since 1.3.0 incoming **Notes
  and CCs** and **clock transport**. It can send MIDI, set the screen header, override
  encoder labels, drive the LED rings, run the internal clock, and persist up to 1 KiB of
  data.
- **All API indices are 1-based**: encoders 1–16, pages 1–12. Firmware converts internally.
- MIDI **output channels are 0-based** (0–15) and **output 0 means "all outputs"**. These
  do *not* follow the 1-based rule. MIDI **input** channels (1.3.0) are 1-based, 1–16, and
  input ports use their own numbering ([midi](/oxi-e16-lua-api/api/midi/)).
- Scripts are created, edited and uploaded with the OXI App.

## Managed vs manual controls

Every script-type encoder is one or the other:

| Mode | Declared by | Who owns the value |
|---|---|---|
| **Managed** (default) | nothing | The firmware calculates and stores the new value, *then* calls your handler with the result in `enc.value` / `enc.scaled`. You can still overwrite it with `controller.set`. |
| **Manual** | `manual=true` in the assignment, or the `manual` prop at runtime | The firmware calculates and stores nothing. The handler gets the raw `enc.increment` **plus the destination's currently stored value** in `enc.value` / `enc.scaled`, and writes the result back with `controller.set(id, "v", …)`. |

**Manual mode affects value processing only.** It does not suppress the configured encoder
label, and it does not stop the script controlling the screen or the LED ring. It does mean
the firmware's own ring drawing goes stale, because nothing is updating the internal value —
either call `leds.update` yourself or write the value back with `controller.set`.

## Value representation

Internally every value is a **14-bit integer, 0–16383**. For a control with a range like
`l=0 h=127`, the firmware maps the internal value into that range and exposes the result as
`enc.scaled`. The unmapped internal value is `enc.value`.

**Numeric arguments accept floats.** Every numeric API argument takes Lua integers or
floating-point numbers; when the firmware stores into an integer-backed field it truncates
the fraction toward zero, and it clamps to the range wherever the endpoint defines one. So
calculated values go straight in — no `math.floor` scattered through the script.

## Script size and memory

**The byte limit is usually not what stops a script — compile memory is.** Scripts are
uploaded as source and **compiled on the device**, and compiling needs a temporary peak
well above what the script uses at run time.

- On 1.3.0 a script fails with **`compile: not enough memory`** (in the App console) when
  its compile peak, as modelled by Vestal's `tools/measure.py`, exceeds roughly
  **28.6–29.2 KB**. 28.7 KB loads and 29.2 KB fails. Scripts of 7,100 and 7,800 bytes load
  fine. *Vestal, hardware and model.*
- A slot's saved variables and store seem to take a little of that budget: the same
  script failed in its old slot and loaded in a fresh one. *Vestal, hardware.*
- **What costs compile memory:** table constructors with many constants (four small
  settings tables cost over 1 KB in one of his scripts), long chained `and` / `or`
  expressions, and large string literals. Parsing one string at startup is far cheaper
  than an equivalent table literal. *Vestal, model.*
- **What costs run-time memory is mostly bytecode, not data:** about 12 bytes per VM
  instruction, including constants and debug info, plus a fixed overhead per function.
  Prefer table-driven code with few functions, and allocate nothing per tick. *Vestal,
  model.*
- The Lua heap is FreeRTOS `heap_4`, a **48 KB pool shared with the firmware**. The VM,
  libraries and API tables take about **12 KB** before a script loads. *Vestal, firmware
  and model.*
- A script that fails to load **fails silently on the device**: the scene shows its default
  title and labels, and nothing responds. On 1.3 the console says why.
- `build.lua` only estimates byte size. For a compile-peak figure, Vestal's
  [`tools/measure.py`](https://github.com/charlesvestal/oxi-e16-lua/blob/main/tools/measure.py)
  runs a 32-bit heap model under Node's WASI. It needs a wasi-sdk and a Lua source tree
  built with `LUA_32BITS`.

### Byte size

- The App minifies before upload (LuaSrcDiet, extended for Lua 5.3/5.4 operators
  `// << >> & | ~` and the `<const>` / `<close>` attributes). Comments and `--@assign`
  directives are stripped and do **not** count toward the limit.
- **The limit is 8192 bytes** of uploaded size. The 1.3.0 guide documents the editor's
  live counter as `uploaded-size / 8192`, red and save-blocking when over. 1.2.0 gave
  8000, and the old manual 4000 (p.88). Both are superseded.
- A warning sign beside the counter means minification failed, which almost always means a real
  Lua syntax error. The device will not run it either — fix the syntax.
- **Large editors:** big Lua tables cost substantial memory. For hundreds of parameters,
  pack per-parameter data into a **single string literal as a fixed-stride byte table**
  and read fields arithmetically with `string.byte` instead of walking nested tables. One
  string replaces dozens of table objects and lookup stays fast.

## Scripts in the App

**Live loading and the console are new with API 1.3.0** (App plus firmware 1.3.x).

- The **Scripts tab** creates, edits and deletes scripts, like the scene tab.
- The **script panel** in the control editor picks which script a scene uses and is where
  assignments are dragged onto encoders. Scripts can also be edited and created from here.
- **Load** (Scripts tab editor) sends the editor's contents to the **active scene** and
  restarts the script. It *temporarily* replaces the running script and does not change
  the script saved in the device's scene. **Save** keeps the source in the App library. To
  make it permanent, assign it to the scene and upload the scene as usual. A successful
  Load means the device accepted the upload. Compile and runtime errors show in the
  console. If Load times out, check USB and stop SysEx traffic from other apps.
- Live loading and the console are available **from the Scripts tab** only. The scene
  editor's embedded script editor keeps its regular options.
- Downloading a scene back from the device matches the script **by name** against the local
  library. If it is not found the dropdown shows red — assignments and source are only
  available when the script exists locally, because neither is stored on the device.

## Runtime environment

- Lua **5.4** (the minifier handles `<const>` / `<close>`, which are 5.4 features).
- **Numbers are 32-bit** (`LUA_32BITS`): floats are single precision, about 7 significant
  digits, so integers above 2^24 lose precision once they pass through a float. 14-bit
  values are safe. *Vestal, firmware.*
- **Only `base`, `math`, `string` and `table` are loaded.** There is no `os`, `io`,
  `coroutine`, `utf8` or `debug`, so **no clock or time function**. Time comes from
  counting `system.update()` ticks or [`clock`](/oxi-e16-lua-api/api/clock/) pulses.
  *Vestal, firmware.*
- `collectgarbage` works, and the GC runs in **generational** mode. *Vestal, firmware.*
- **Formatting a float may print nothing.** A `%.1f` in `string.format` produced a blank
  header on his device, while whole-number formatting worked. The likely cause is a printf
  without float support. Format tenths by hand (`x // 10 .. "." .. x % 10`), and avoid
  `tostring` or `..` on floats. *Vestal, hardware, from one symptom, not isolated.* OXI's
  own `var` example uses `%.1f`.

## Console and `print()`

Open the console (the terminal button in the Scripts-tab editor, **before** clicking Load
to catch startup messages) and `print()` goes there:

```lua
function page.onInit()
  print("Script ready")
end

function controller.onEncoderTurn(enc)
  print("Encoder", enc.index, "value", enc.scaled)
end
```

A standalone console for whatever script is running, with no editor open, sits in the
Scripts tab toolbar, immediately left of the open-folder arrow.

- **Output is sent only while a console is open.**
- The console shows **Lua errors, with the failing callback's name**.
- A **"messages dropped"** notice means the device could not queue all the output. Print
  less, or less often. Avoid printing every high-frequency event, such as every clock
  pulse or every tick.
- **An error stops that callback invocation, not the script.** Other callbacks keep
  running. `system.update()` and the MIDI input callbacks switch themselves off after an
  error ([Callbacks](/oxi-e16-lua-api/callbacks/)).

This replaces the `slots.update(i, tostring(x))` trick the hardware probes in `tests/`
have relied on for reading values back.

## On-device debugging (manual)

The manual says to set the control-view **Hold** menu to *Lua Debug* (page view → hold
`[Shift]` → Knob 3), after which holding `[Shift]` in control view shows diagnostic
information, saved per scene (p.10).

**On firmware 1.2.0 that option is not offered.** The Hold menu reads Off / Looper / Off,
even though "Lua Debug" is among the firmware's strings. *Vestal, hardware and
firmware.* Use the App console on 1.3.
