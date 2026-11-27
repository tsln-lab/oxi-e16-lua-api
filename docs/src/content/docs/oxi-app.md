---
title: "OXI App files and upload"
description: "Where the OXI App keeps scenes and scripts, the scene JSON, and the USB SysEx protocol it uses to upload them."
---

Everything on this page is from [Charles Vestal's field notes](/oxi-e16-lua-api/#third-party-findings).
He captured it by logging the App's CoreMIDI traffic on macOS, mostly on firmware 1.2.0 and
App 1.3. **None of it is documented by OXI, and none of it has been checked here.** It is
recorded because it makes a build-and-upload loop possible without dragging files around
the App.

## Files on disk

The App's E16 folder is chosen under **Scenes → Assign PC/Mac folder**. It contains:

| Path | Contents |
|---|---|
| `Scripts/*.e16script` | Plain Lua, **CRLF** line endings |
| `Scenes/*.oxie16` | JSON |

In a scene's JSON:

- `code.code` is the **minified script that is uploaded**, so editing it changes exactly
  what the device runs.
- `code.fullScript` is the full source, and `code.scriptName` is the name the App matches
  against its library.
- `pages[p].encoders[i].turn_actions[0]` with **`type` 11 = Script** and a `scriptId`.
  `push_action` with **`type` 12 = Script** and a `scriptId`. `type` 0 = off.

To upload from the App: **Scenes**, click **Refresh Views**, then drag the scene from *On
Computer* onto a slot under *On Device*.

## USB SysEx protocol

Every message starts **`F0 00 21 5B 02 01`**: OXI's manufacturer ID (`00 21 5B`), then
`02 01` for the E16. OXI's *E16 Remote Guide* (Remote Mode) uses the same prefix.

| Purpose | Send | Reply |
|---|---|---|
| Firmware version | `03 00` | `03 00 …` (layout not decoded) |
| Read a slot's scene name | `07 00 <slot 0–15> 00 00 00 00 00 00` | `08 00 <slot> 00` + packed data containing the name |
| Upload | `08 <kind> <slot 0–15> <index>` + packed data | `08 53` (ACK) per message |

An App upload sends **kind 0** (scene header, 80-byte body), then **kind 1** for pages
0–11 (976 bytes each), then **kind 4**: the minified script, padded with zeros to **8192
bytes**, in one ~9.4 KB SysEx message, with no chunking.

**Kind 4 on its own replaces just the script.** The scene's pages, wiring and variables
stay as they are, and the new code runs the next time the scene is opened. That is the
fast edit loop.

### Packed data

`total length` (u32 big-endian, body + 8), `11`, `body length` (u16 big-endian), `00`, the
body, then a CRC (u32 big-endian). The whole thing is converted to 7-bit form: each group
of 7 bytes becomes one byte of high bits (bit *j* = byte *j*), followed by the 7 bytes with
their top bit cleared.

**CRC:** STM32 hardware CRC-32 of the body: polynomial `0x04C11DB7`, init `0xFFFFFFFF`,
fed as 32-bit little-endian words (zero-padded), no reflection, no final XOR.

### Bodies

- **Header (80 bytes):** title (16, NUL-padded), icon bitmap (32: 16×16, 2 bytes per row,
  MSB left), colour, transmitMode, pcOnEntry, bankOnEntry (u16 BE), recentPage,
  recentPreset, transmitOnSceneEntry, transmitOnPageSwitch, transmitOnPresetLoad,
  smartTransmit, outputOnEntry, holdMode, acceleration, script name (18). Most of these
  were zero in the captures, so the order of the zero fields is inferred from the JSON.
- **Page (976 bytes):** title (12), 0, channel, output, 0, then 16 encoders of 60 bytes
  each: name (8), abbr (4), colour, the push action (14 bytes: instrument, parameter, type,
  display, mode, channel, lower u16, upper u16, nr1, nr2, output, scriptId), two turn
  actions (the same plus `defaultValue` u16 after upper, 16 bytes each), and colour2. u16
  values are big-endian.

## Tools

Vestal's repo has working implementations (MIT, Python):

- `tools/e16push.py`: `list` slots, `push SLOT FILE` to replace only the script, and
  `scene SLOT FILE` to upload a whole scene the way the App does. It needs `mido` and
  `python-rtmidi`. The App must not hold the port at the same time.
- `tools/make_scene.py`: build a wired `.oxie16` from a script's `--@assign` lines and
  any exported scene as a template. It includes his minifier.
- `test/e16mock.lua`: a desktop mock of API 1.3.0, covering clock, transport, push release
  and the store, for unit-testing scripts off-device. Run it under a Lua built with
  `LUA_32BITS`.

This project uses none of these yet. Under WSL there is no direct USB-MIDI access, so
`e16push.py` would have to run on the Windows side.
