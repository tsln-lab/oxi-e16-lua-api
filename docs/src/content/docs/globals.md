---
title: "Global objects"
description: "The nine globals the firmware injects into every script."
---

Nine globals are injected by the firmware. `system` is new in API 1.2.0; `clock` and
`store` are new in 1.3.0.

| Object | Purpose |
|---|---|
| [`controller`](/oxi-e16-lua-api/api/controller/) | Configure and read controls, read page index, attach encoder/SysEx callbacks. |
| [`page`](/oxi-e16-lua-api/api/page/) | Set the header title, attach init / page-change / var-change callbacks. |
| [`midi`](/oxi-e16-lua-api/api/midi/) | Send CC, Program Change, generic MIDI, and SysEx messages; receive Notes and CCs. |
| [`leds`](/oxi-e16-lua-api/api/leds/) | Take over LED rings from the firmware. |
| [`slots`](/oxi-e16-lua-api/api/slots/) | Override the text labels shown under each encoder. |
| [`var`](/oxi-e16-lua-api/api/var/) | Declare and read persistent, user-editable script variables. |
| [`system`](/oxi-e16-lua-api/api/system/) | Configure and receive periodic script updates. |
| [`clock`](/oxi-e16-lua-api/api/clock/) | Control the internal clock; receive transport and pulse callbacks. |
| [`store`](/oxi-e16-lua-api/api/store/) | Keep script data (tables or bytes) across scene changes and power cycles. |

Standard Lua `print()` also works: output goes to the OXI App's console, and only while a
console is open ([Execution model](/oxi-e16-lua-api/execution-model/#console-and-print)).
