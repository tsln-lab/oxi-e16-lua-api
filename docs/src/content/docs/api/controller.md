---
title: "controller"
description: "Configure and read controls by script ID or position, read the current page, arm hold events."
---

Controls are addressed two ways:

- **By script ID** — the primary method. Uses the `id` from the assignment and searches
  across all pages, regardless of where the control sits.
- **By index** — page index + encoder position on that page.

## A script ID names a destination, not an encoder

**Clarified in API 1.2.0.** A Script ID belongs to a *destination assignment*, not to the
physical encoder as a whole. Destination 1 and destination 2 of one encoder may carry
different IDs. Three consequences:

- ID-based calls locate and modify the destination carrying that ID.
- If several destinations share an ID, the call applies to **all of them**. That is a usable
  feature — one `controller.set` can move a value on every page it appears on — but it is
  also how a stray duplicate ID produces action at a distance.
- `v`, `l`, `h`, `manual` and `accel` are stored **per destination**. `n` is not: it writes
  the encoder's single shared label, so both destinations always show the same one.

## `controller.set(id, key, value)` / `controller.set(id, props)`

Set properties on every Script turn destination with the given ID, across all pages and
both destinations.

```lua
controller.set(1, "v", 8192)
controller.set(1, {l=0, h=63, n="Cutoff"})
```

**It is a direct setter, not a simulated encoder turn — it does not trigger another
`onEncoderTurn`.** So writing a value back from inside the handler cannot recurse.

## `controller.setByIndex(page, index, key, value)` / `controller.setByIndex(page, index, props)`

Set properties on **turn destination 1** of a control, by page and encoder position.
Destination 2 is not reachable this way — use `controller.set(id, …)` when the exact
destination matters, especially on controls that use destination swapping.

```lua
local pg = controller.getPage()
controller.setByIndex(pg, 1, "v", 8192)
controller.setByIndex(pg, 1, {l=0, h=127, manual=true})
```

## `controller.get(id, key)`

**New in API 1.3.0.** Read a property of the Script turn destination with this ID. Accepts
the same keys as `set`: `v` (internal 0–16383), `l`, `h`, `n`, `manual`, `accel`.

```lua
local cutoff = controller.get(1, "v")
local label  = controller.get(1, "n")
```

- If the ID is assigned more than once, the **first match** is returned. Which one counts
  as first is not specified.
- Returns **`nil`** for an unknown ID or key, so guard it before doing arithmetic.
- It addresses Script destinations by ID only. There is no `getByIndex`, so an ordinary
  control's value still has to be shadowed from `onEncoderTurn`.

This closes the old "nothing reads a value back" gap for script controls. A script no longer
has to mirror every value it hands to `controller.set`.

## `controller.setHoldTime(milliseconds)`

**New in API 1.3.0.** Arms [`controller.onEncoderHold`](/oxi-e16-lua-api/callbacks/). The
time applies to **all** Script push encoders. Clamped to **30–3000 ms**; `0` disarms.
Loading a script resets it to off.

```lua
controller.setHoldTime(600)  -- onEncoderHold fires after 600 ms
controller.setHoldTime(0)    -- no hold events
```

## `controller.setControls(controls)`

Bulk-configure all 16 encoders on the current page. Array position maps to encoder index
1–16.

```lua
controller.setControls({
  {i=1, n="AR",  l=0, h=31},
  {i=2, n="D1R", l=0, h=31},
  {i=3, n="D2R", l=0, h=31},
  {i=4, n="RR",  l=1, h=15},
})
```

:::caution[Undocumented since 1.2.0]
The 1.2.0 and 1.3.0 guides both name `setControls` once, in passing, as a way to configure
controls at runtime, but give it no section, no signature and no argument description.
Their property tables omit the `i` key entirely. The signature above is the 1.0.0 one and
is **unverified against current firmware**. Prefer `set` / `setByIndex`, which are fully
specified.
:::

## `controller.getPage()`

Returns the current page index (1-based).

## Property reference

Used by `set`, `setByIndex` and `get`.

| Field | Type | Description |
|---|---|---|
| `v` | int | Destination's stored internal value (0–16383) |
| `l` | int | Lower bound of the output range |
| `h` | int | Upper bound of the output range |
| `n` | string | The encoder's **shared** label (writes to `control.abbr`, max 4 chars) |
| `manual` | bool | If true, script owns the value; firmware won't auto-increment |
| `accel` | int | Acceleration mode (0=Div8 … 3=Acc0 default … 6=Acc3) |
| `i` | int | Script ID — 1.0.0 documented this as honoured **only** by `setControls`. Absent from the 1.2.0 and 1.3.0 property tables |

Numeric arguments accept floats as well as integers; the firmware truncates toward zero
when storing into an integer field and clamps to the endpoint's range. Calculated values
can be passed straight in without `math.floor`.
