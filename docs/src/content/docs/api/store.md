---
title: "store"
description: "1 KiB of Lua data per scene, plus 1 KiB shared, kept across scene changes and power cycles. New in 1.3.0."
---

**New in API 1.3.0.** `store.data` keeps script data across scene changes and power cycles:
a synth's last patch, sequencer patterns, MIDI-learn mappings, script state.

- **Each scene has its own 1 KiB store**, plus one **1 KiB shared store** across all
  scenes. The shared store does not reduce the scene stores' capacity.
- It is **not** user-editable on the device. That is what [`var`](/oxi-e16-lua-api/api/var/)
  is for, and the two are saved together.

```lua
function page.onInit()
  if store.data.patch then
    midi.sendSysex(1, {store.data.patch:byte(1, -1)})  -- bring the synth back in sync
  end
end

function controller.onSysex(bytes)
  if is_patch_dump(bytes) then
    store.data.patch = string.char(table.unpack(bytes))  -- raw bytes as a string
  end
end
```

## What can be stored

`store.data` is a normal Lua table. Use any keys and nesting, with **numbers, strings
(binary included), booleans and tables** as values. **Functions cannot be stored.**

It can also be **a single string**, stored byte for byte with no overhead. Use that with
`string.pack()` for the tightest layout.

## Loading and saving

- `store.data` is **ready in `page.onInit()`**. On first run, or when nothing is saved, it
  is an empty table.
- It is **saved automatically when the scene is exited**, together with the variables.
  **There is no save call.**
- If it does not fit, or contains a value that cannot be stored, **the previously saved
  data is kept** and an error is logged to the console. The failure surfaces only on scene
  exit, so check `store.size()` during development.

What happens on power loss *without* leaving the scene is not stated. Since saving happens
on scene exit, assume data written since the scene was entered is lost
([Open questions](/oxi-e16-lua-api/open-questions/)).

## Defaults

Fill missing values in `page.onInit()`. **Use `== nil`, not `or`**, so a saved `false`
is not replaced:

```lua
function page.onInit()
  if store.data.root    == nil then store.data.root    = 60   end
  if store.data.enabled == nil then store.data.enabled = true end
end
```

## Per scene or shared

By default each scene has its own store, and it **only goes back to the script that saved
it**. A different script loaded into the scene starts with an empty table.

Call **`store.use("shared")` at the top level of the script**, not inside a function, to
use the single store shared by all scenes instead. Scripts sharing it should keep their
data under their own key:

```lua
store.use("shared")

function page.onInit()
  store.data.jv1080 = store.data.jv1080 or {}
end
```

## Size

| Stored as | Cost |
|---|---|
| Integer 0–127 | 1 byte |
| Larger integer | 2–5 bytes |
| String | its length + 2 bytes |
| Table key | stored with its name |

For many values, **lists** (`{60, 62, 64}`) or **packed strings** are the most compact.
Named keys pay for their names on every entry.

**In the Lua heap, loaded tables take several times their stored size.** A store near
1 KiB costs real script memory once loaded. That matters on large editors, which are
already memory-bound ([Execution model](/oxi-e16-lua-api/execution-model/)).

## Functions

### `store.use(which)`

`"scene"` (default) or `"shared"`. **Only valid while the script loads**, at top level.

### `store.size()`

The number of bytes `store.data` currently takes when saved. Returns **`nil` plus an error
message** if it holds a value that cannot be stored.

```lua
local n, err = store.size()
print(n and (n .. " / " .. store.capacity()) or err)
```

### `store.capacity()`

The maximum size: **1024 bytes**.
