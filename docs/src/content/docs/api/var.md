---
title: "var"
description: "Per-scene variables that persist in flash across power cycles."
---

Persistent script state stored **in flash**. Unlike Lua locals (recreated on reload) and
module-scope tables (destroyed when the Lua VM dies on scene exit), variables survive
scene exits and power cycles.

- Each variable has a **name** and a **type** (`"int"`, `"bool"`, `"float"`), fixed at
  registration.
- Variables are **per scene** — two scenes can each have a `"cutoff"` without interfering.
- The store is loaded from flash **before the script runs**, so persisted values are
  already present when `page.onInit` is called.
- The user edits them at runtime via the device's variable menu: hold an encoder and tap
  Shift to open the control editor, press Shift + encoder 3 for the Scene tab, then choose
  *Script Variables*. *Vestal, hardware.*

## `var.register(name, type, default)`

| Param | Note |
|---|---|
| `name` | identifier, **max 16 characters** |
| `type` | `"int"`, `"bool"`, or `"float"` |
| `default` | used **only** on first registration |

The first call seeds the default; **subsequent calls with the same name are a silent
no-op**, so re-running the script (hot reload) preserves the stored value.

Edge cases: registrations past the per-scene capacity are **dropped**. Re-registering an
existing name with a different type does **not** update the type — the original wins.

**The capacity is 32 variables per scene**, each stored as a 32-bit value. The guide never
gives the number. *Vestal, firmware (1.2.0).*

:::caution[Variables outlive the script that registered them]
They belong to the **scene**, not the script. Names an older version of a script
registered keep occupying the 32 slots, so a new version's registrations can silently fail.
Its `var.get` then returns `nil`, and `onInit` errors out partway. *Vestal, model;
suspected on hardware.* Stamp a layout version and wipe on mismatch:

```lua
local LAYOUT = 3
function page.onInit()
  var.register("ver", "int", 0)
  if var.get("ver") ~= LAYOUT then
    var.deleteAll()
    var.register("ver", "int", LAYOUT)
  end
  var.register("channel", "int", 1)
  -- ...
end
```

The same applies across *different* scripts loaded into one scene.
:::

Variables live **outside the Lua heap**, and `var.set` only writes RAM, so it is cheap
enough to call on every edit. That makes them a way to hold state without spending script
memory. *Vestal, firmware.* Packed values have been kept below 2^24 in OXI's example,
probably because of 32-bit float precision. *OXI example.*

## `var.get(name)`

Returns the value typed appropriately (integer / boolean / float), or **`nil` if never
registered**. Fast enough for hot paths — names are interned firmware-side.

The LuaLS stub types this as `any` rather than a union of the three. A union makes every
call site a type error the moment the value is used in arithmetic or passed to a typed
parameter, and the real type is only knowable from the matching `var.register` call.
Guard the `nil` case yourself — `var.get("channel") or 1`.

## `var.set(name, value)`

Updates an already-registered variable; the value is coerced to the registered type.
No-op returning `nil` if the name was never registered.
**Does not fire `page.onVarChange`** — script writes are silent, so handlers can call it
without recursing.

## `var.delete(name)` / `var.deleteAll()`

Remove one variable (subsequent `var.get` returns `nil`) or wipe the whole store.
`deleteAll` resets to empty regardless of what was persisted.

## Full example

OXI's example, as given. The `%.1f` line may render blank on the device
([Execution model](/oxi-e16-lua-api/execution-model/#runtime-environment)). The
`sendCC` call also passes the 1-based `channel` variable straight through as a 0-based
MIDI channel.

```lua
function page.onInit()
  var.register("channel", "int",   1)
  var.register("base_cc", "int",   20)
  var.register("scale",   "float", 1.0)
  var.register("muted",   "bool",  false)
  page.setTitle("Voices")
  refresh()
end

function refresh()
  slots.update(13, "ch:" .. var.get("channel"))
  slots.update(14, "cc:" .. var.get("base_cc"))
  slots.update(15, string.format("x%.1f", var.get("scale")))  -- may print nothing: see note
  slots.update(16, var.get("muted") and "MUTE" or "LIVE")
end

function controller.onEncoderTurn(enc)
  if var.get("muted") then return end
  if enc.id >= 1 and enc.id <= 4 then
    local v = math.floor(enc.scaled * var.get("scale"))
    if v < 0   then v = 0   end
    if v > 127 then v = 127 end
    midi.sendCC(0, var.get("channel"), var.get("base_cc") + (enc.id - 1), v)
  end
end

function page.onVarChange(name)
  refresh()
end
```
