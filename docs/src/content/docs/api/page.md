---
title: "page"
description: "Set and reset the screen header."
---

## `page.setTitle(text)`

Sets the header text at the top of the screen. **Max 15 characters.**

The override is redrawn immediately and **survives page changes** — it stays until
`page.resetTitle()`. Unlike LED and slot overrides, there is nothing to tear down per page,
so a title set in `page.onInit` is correct everywhere.

Loading or clearing a script drops the title override together with all LED-ring and
slot-label overrides.

**Short titles are centred.** Pad with spaces to keep text left-aligned. Icon codes
128–153 work here as in [slot labels](/oxi-e16-lua-api/api/slots/#what-the-screen-can-show).
*OXI example; icons Vestal, hardware.*

:::caution[Reported: setting the title from a callback can freeze the header]
OXI's example sequencer warns that calling `page.setTitle` from a callback can freeze the
header. Its workaround is to call `page.resetTitle()`, then set the new text on the next
`system.update()` tick. *OXI example, unverified.* Vestal's scripts set the title from
callbacks routinely, and `src/live-device.lua` does it from `onSysex`
([open question 19](/oxi-e16-lua-api/open-questions/)).
:::

## `page.resetTitle()`

Reverts to the default header (scene name + page name).

## Callbacks

`page` also carries [`onInit`, `onPageChange` and `onVarChange`](/oxi-e16-lua-api/callbacks/).
