---
title: "leds"
description: "Take over the LED rings, by script ID or by position, and how the two override stores interact."
---

By default the firmware draws each ring from the control's internal value. Override it to
show quantized steps, a custom colour, or an independent visualization.

There are **two independent override stores**:

| API | What it remembers | On page changes |
|---|---|---|
| `leds.update(id, value, color)` | One value/colour **per script ID**, shared by every matching active destination | Each ring shows its active destination's stored ID state |
| `leds.updateByIndex(index, value, color)` | One value/colour **for that physical ring**, independent of ID | Stays on the same physical ring, and **takes priority** |

:::caution[Changed in API 1.3.0: `leds.reset` no longer releases an ID override]
Up to 1.2.0 both update functions took ownership of a *physical ring* until
`leds.reset(index)`. Since 1.3.0, `leds.update(id, …)` stores state **against the ID**, and
`leds.reset(index)` removes **only the position override** on that ring. A 1.2.0 script
that coloured rings with `leds.update` and gave them back with `leds.reset` now leaves
the colour in place, silently. Use the new **`leds.resetById(id)`**.

The upside is that ID-based rings no longer need any `onPageChange` bookkeeping.
:::

:::note[Observed on hardware, 2026-08-21: it behaves like a real hue wheel]
Scrubbing 0–100 one value at a time with
[`led_colour_scrub_probe.lua`](../led_colour_scrub_probe.lua): **stepping is perceptually
uneven** — some single steps jump, some are subtle, and some look identical. The overall
impression is a wheel with big jumps in it.

That is what a genuine hue rotation looks like, because hue is not perceptually uniform:
greens span a wide arc with little apparent change while red through yellow moves fast in a
narrow one. A small palette stretched over 0–100 would instead give evenly sized plateaus
and no subtle steps at all, so this argues for a rotation and against the 1.0.0-style
palette.

**Practical consequence: neighbouring values are not reliably distinguishable.** Anything
that colour-codes more than a few things should spread its colours widely around the scale
rather than trusting adjacent numbers to differ — the
[Live integration](/oxi-e16-lua-api/ableton-live/) snaps track colours to eight evenly
spaced anchors for this reason.

Still open: how many distinct colours there actually are, and where each band starts.
:::

:::tip[Likely explanation: `color` indexes the App's 100-colour picker]
Vestal reports that `color` is an **index into the OXI App's 10×10 encoder colour
picker**, read left to right, top to bottom, from 0. It is not a hue rotation. It is
absolute, so the scene's own encoder colours do not shift it. His examples: **6** dark
blue, **18** light blue, **34** white, **50** pink. *Vestal, hardware.*

That fits our scrub result better than a hue wheel does. Adjacent cells of a picker grid
can be near-identical or very different, and the end of each 10-cell row jumps to the
start of the next. To confirm it, open the picker in the App, and check that cell *n*
matches what `tests/led_colour_scrub_probe.lua` shows at *n*.
:::

## `leds.update(id, value [, color])`

:::caution[Conflicting 1.2.0 reports]
Vestal found that on 1.2.0 **`leds.update(id, …)` did not show in the normal encoder
view**, only on the settings page, and used `leds.updateByIndex` throughout. *Vestal,
hardware.* Our 1.2.0-era scrub probe and the Live script's track colours both use
`leds.update(id, …)`. 1.3.0 documents ID state as visible in the normal view. Check it
once on 1.3 hardware ([open question 20](/oxi-e16-lua-api/open-questions/)).
:::

| Param | Range | Note |
|---|---|---|
| `id` | 0–255 | **Script ID** from `--@assign`. Invalid IDs are ignored |
| `value` | 0–16383 | Ring fill; 16383 = full ring |
| `color` | 0–100 | Colour rotation. Optional, defaults to 0 |

Remembers a ring value and colour **for that script ID**. Every ring whose *active* turn
destination is Script with that ID shows the shared state, in managed or manual mode.

- **Retained off-page.** The state is kept while the ID is on another page, or not
  currently assigned at all, and appears automatically when you navigate to it. No
  `onPageChange` repaint and no polling is needed.
- **Follows the active destination.** If a ring swaps to a different ID, or to a
  non-Script destination, the previous ID's state leaves that ring.
- **Mirrors.** Two rings carrying the same ID show the same state.

```lua
leds.update(201, 8192, 10)
```

## `leds.updateByIndex(index, value [, color])`

Overrides a physical ring directly, by encoder position 1–16. It stays on that ring
**across pages** and does not mirror to other rings.

In the normal encoder view a **position override beats an ID override**, whatever order
they were set in. Menus and other special views may temporarily draw their own ring state.

```lua
leds.updateByIndex(15, 8192, 10)
```

## Batch forms

Both functions accept an array of entries instead of positional arguments, so a whole
page's rings can be set in one call:

```lua
leds.update({
  {201, 8192, 10},
  {204, 4096,  4},
  {205, 12000},      -- color defaults to 0
})

leds.updateByIndex({
  {1, 8192, 10},
  {3, 4096,  4},
  {4, 12000},
})
```

Entries that are not tables, or that lack numeric target and value fields, are **ignored
silently**. Values and colours are clamped to their valid ranges rather than rejected.

## `leds.reset(index)`

Removes the **position** override on ring `index` (1–16). The ring then shows its active
ID override if it has one, otherwise normal firmware rendering. **Does not clear ID
state.**

```lua
leds.reset(15)   -- reveals ID-based state, or normal rendering
```

## `leds.resetById(id)`

**New in API 1.3.0.** Removes the stored override for a script ID (0–255). Every matching
ring returns to normal firmware rendering, unless a position override covers it. Other IDs
are unaffected.

```lua
leds.resetById(201)
```

## How the two stores interact

- An ID update still changes the remembered value **while a position override covers
  it**. Removing the position override reveals the **latest** ID value, not the one that was
  showing when it was covered.
- Neither LED call changes the control's MIDI or internal value.
- Resetting an ID restores normal firmware rendering. That is not necessarily an empty
  ring, because the firmware draws the control's value.
- Loading or clearing a script clears **both** stores, along with slot labels and the title
  override. Neither is saved in presets.

OXI's worked example, with script ID 201 on the active destination of rings 1 and 2:

```lua
leds.update(201, 4096, 10)      -- both rings quarter-full, same colour
leds.updateByIndex(1, 16383, 35) -- ring 1 full; ring 2 still quarter-full
leds.update(201, 8192, 10)      -- ring 1 stays full; ring 2 becomes half-full
leds.reset(1)                   -- both now half-full in the ID's colour
leds.resetById(201)             -- both back to normal firmware rendering
```

These are successive steps. Run in one callback, only the final state may be visible. OXI
states these checks were verified on-device during development. They have not been
re-checked here.

## Colors

`color` is documented in 1.2.0 as a **0–100 rotation**, the same numeric range as the
control editor's color setting (manual p.21).

**The palette table below was measured on the pre-1.2.0 firmware**, when `color` was
documented as a 0–15 index and `leds.update` took a position. It is kept because the
observations were real, but treat it as **stale**: it says nothing about what values 16–100
now render as, and the 1.0.0 firmware may have been interpreting the argument differently
from the current one.

| Index | Color | | Index | Color |
|---|---|---|---|---|
| 0 | purple | | 8 | light peach |
| 1 | blue | | 9 | peach |
| 2 | blue, slightly darker | | 10 | red |
| 3 | blue, lighter | | 11 | pink |
| 4 | blue, lighter | | 12 | magenta |
| 5 | pink | | 13 | blue |
| 6 | light yellow | | 14 | cyan |
| 7 | yellow | | 15 | green |

Measured 2026-08-09 with `tests/led_color_probe.lua`, since updated for
the 1.2.0 signature. Colour was independent of `value` — rings held their color across the
full fill sweep, which is the one finding likely to survive.

Two things that argued against the old 0–15 index being a slice of a hue ramp still stand:
the sequence was not monotonic, and the control editor's own "color spectrum" figure is
**11 discrete swatches at 10-step intervals**, not a gradient:

| Setting | 0 | 10 | 20 | 30 | 40 | 50 | 60 | 70 | 80 | 90 | 100 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Swatch | `#5A58FF` | `#60DBFF` | `#BBFAFE` | `#D6C3FF` | `#75FF42` | `#FCABFF` | `#EF004C` | `#CB37FF` | `#5EF3FF` | `#93FF00` | `#70FFA1` |
| | blue | cyan | pale cyan | lavender | green | pale pink | red | purple | cyan | yellow-green | mint |

Extracted from the PDF's vector fills. Printed CMYK approximates LED output poorly, so
these are indicative of hue only, and the manual never says whether the setting accepts all
101 values or only the 11 labelled steps. Now that Lua and the editor share a 0–100 range,
**re-running the probe should settle whether they are the same scale** — see
[Open questions](/oxi-e16-lua-api/open-questions/).

## Example

```lua
-- Show 4 discrete steps on the control with script ID 1
local step = (enc.scaled * 4) // 128
if step > 3 then step = 3 end
leds.update(1, step * 16383 // 3)
```
