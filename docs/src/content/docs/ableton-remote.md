---
title: "Ableton Live (Remote Mode)"
description: "Driving the E16 from Live through OXI's Remote Mode: no Lua script, RGB and bipolar rings, values in the title."
---

A second way to connect the E16 to Live, alongside the [Lua version](/oxi-e16-lua-api/ableton-live/).
In **Remote Mode** the E16's own firmware hands its display and LED rings to the host over
SysEx, and reports turns and presses as plain MIDI. **No script runs on the E16.** Everything
lives in the Live Remote Script.

:::note[Running on hardware since 2026-11-26]
Linked, drawing and controlling Live 12.4.16 on Windows. Every step of the
[first-run checklist](#first-run-what-to-check) passes, including power-cycle recovery
and exit on quit. Off-line tests: `ableton/tests/`.
:::

| | Lua version | Remote Mode |
|---|---|---|
| E16 side | `scripts/live-device.lua`, uploaded in a scene | Nothing: the stock firmware |
| Live side | `ableton/OXI_E16/` | `ableton/OXI_E16_Remote/` (or `_Pixels`) + `ableton/OXI_E16/` |
| Rings | 0–100 colour index, unipolar | **RGB**, **bipolar** for pan and other symmetric parameters |
| Title | Device name | Device name, and for 1.5 s after a turn, **the parameter's name and value** |
| Modes | E16 pages | Shift (below) |
| Mixer banks | Pages 2–12, so 44 tracks | Unlimited |
| E16 when Live quits | The Lua scene stays, showing `No Live` | Back to whatever scene it was on |

## Controls

| Gesture | Effect |
|---|---|
| Turn | Move the parameter (relative, as in the Lua version) |
| **Shift + turn** | Fine: 1/8 of a step, continuous parameters only |
| **Double-press** an encoder | Reset that parameter to its default |
| **Tap Shift** | Toggle device page ↔ mixer |
| **Shift + press encoder 13 / 16** | Previous / next bank: device parameters, or four tracks |
| **Shift + press encoder 1 / 4** | Previous / next track (device page). Steps through visible tracks, then returns, then the master, as Live's own selection does |
| **Shift + press encoder 5 / 8** | Previous / next device on the track (device page). Top level only: devices inside racks are not visited |

The mixer layout and the device page are the same as the
[Lua version's](/oxi-e16-lua-api/ableton-live/#two-modes-on-e16-pages), because the code
that builds them is shared. `OxiE16Remote` subclasses `OxiE16` and replaces only the
transport.

## Setup

1. Copy `ableton/OXI_E16`, `ableton/OXI_E16_Remote` and `ableton/OXI_E16_Remote_Pixels`
   into Live's User Library `Remote Scripts` folder. The Remote entries import their
   implementation from `OXI_E16`.
2. Restart Live. In **Preferences → Link, Tempo & MIDI**, choose **OXI_E16_Remote** (or
   the experimental **OXI_E16_Remote_Pixels**, [below](#pixel-display-experimental)) as a
   Control Surface, with the E16 as Input and Output. Use the E16's **first** USB port.
3. Turn **Track** off for the E16's input port, so turns and presses are not played into
   armed tracks.
4. Run only one of `OXI_E16`, `OXI_E16_Remote` and `OXI_E16_Remote_Pixels` on the E16.
   `OXI_E16` expects the Lua script, and any two would fight over the device. Switching
   between the Remote entries needs no change on the E16.

The E16 enters Remote Mode within about a second of Live connecting, whatever scene it is
on, and leaves it when Live quits or the surface is deselected.

## The protocol, condensed

From OXI's *E16 Remote Guide*. The local copy is
`/home/mateo/Projects/manuals/sources/E16 REMOTE GUIDE.docx.md`.

**Framing.** `F0 00 21 5B 02 01 [06] <command> <packed payload> F7`. `00 21 5B` is OXI and
`02 01` is the E16. The category byte `06` is required on *enter* and optional inside Remote
Mode. This integration always sends it, so that after a power cycle a stale message is still
addressed to the remote category rather than being read as some other SysEx category.

**Packing.** Payload bytes can be 0–255, so each group of seven is sent as a mask byte
(bit *j* = top bit of byte *j*) followed by the seven bytes with their top bits cleared. A
short final group is not padded. Batched records are concatenated first and packed once.

| Cmd | Payload (raw, before packing) | Reply |
|---|---|---|
| `55` | — (enter; prefix required) | `53` with no payload, **sent prefixed** (below) |
| `00` | — (exit) | none |
| `03` | title (16 bytes, 15 shown) + sixteen 4-byte labels | none |
| `04` | records of `encoder r g b amount_hi amount_lo bipolar` | none |
| `01` | records of `encoder led r g b` (single segments over the ring) | none |
| `02` | 1024 bytes, SSD1306 page layout (full screen) | none |
| `05` | `y` + 16 bytes, bit 7 leftmost (one row) [+ CRC] | ACK/NACK |
| `08` | `x y w h` + rows of `ceil(w/8)` bytes [+ CRC] | ACK/NACK |
| `07` | — (clear pixels) | ACK/NACK |

- **Labels are all or nothing.** There is no per-label command, so one changed label
  resends the title and all sixteen labels (92 packed bytes). Labels and pixels are separate
  layouts: any pixel command switches the screen to the pixel buffer, and labels switch it
  back.
- **Ring amount is split before packing:** `amount >> 7`, `amount & 0x7F`, 0–16383. A ring
  command clears and redraws its whole ring. Single LEDs draw over it, so a marker is
  "redraw the ring, then the marker".
- **Brightness:** RGB accepts 0–255, but the firmware's own colours sit around **1–22 per
  channel**. OXI's examples include soft white 6/6/6, red 20/0/0, green 0/8/0, blue 2/0/12,
  purple 7/3/22 and orange 22/5/2.
- **Replies carry the category byte, contrary to the guide.** The guide says replies are
  always compact (`F0 00 21 5B 02 01 53 F7`). On hardware (firmware 1.3.x, 2026-11-26)
  the entry ACK arrives as `F0 00 21 5B 02 01 06 53 F7`. The parser strips a leading `06`
  and accepts both forms. Whether display ACK/NACKs are prefixed too is not yet seen.
- **Display replies** (pixel commands only) are `53` (ACK) or `54` (NACK) with six packed
  bytes: original command, status, four address bytes (`FF` where unused). Status: `00` ok,
  `01` length, `02` bounds, `03` CRC, `04` remote display inactive, `05` incomplete
  packing group, `06` interrupted. **Keep one update outstanding**, matched by command and
  address, with a timeout.
- **CRC** (scanline and rectangle only, optional): CRC-16/CCITT-FALSE over the command byte
  and raw payload, appended high byte then low before packing.

**Input**, on USB port 1, channel 1. These are ordinary MIDI messages, not SysEx:

| Action | Message |
|---|---|
| Turn encoder *n* (0–15) | CC *n*+1, value = signed increment: `01`…`3F` up, `7F` = −1, `78` = −8 |
| Press / release *n* | Note On *n* velocity 127 / Note Off *n* |
| Shift | Note 16 |

## How the integration uses it

- **Link.** The surface sends *enter* after Live starts, and keeps retrying every 0.5 s
  until the empty `53` arrives. Nothing is drawn, and **no input is acted on**, until then.
  Outside Remote Mode the E16 is running an ordinary scene whose CCs mean something else.
- **Keepalive.** While linked it resends *enter* every 3 s, which the guide says is safe
  while active. A missing ACK within 1 s marks the link down, and it goes back to retrying.
  **Every ACK triggers a full repaint**, about 230 bytes, which covers an E16 that rebooted
  and a re-entry that might reset the screen. Set `KEEPALIVE_TICKS = 0` to turn it off.
- **Input** needs `build_midi_map` to **forward CC 1–16 and notes 0–16 on channel 1**. Live
  delivers nothing to a script that has not forwarded it. `receive_midi` handles every
  message itself inside `component_guard()`. The base dispatcher would log
  `Got unknown message` for each detent, because there are no registered control elements.
- **Output** reuses the base class's coalescing. Listeners mark slots dirty, and each
  ~100 ms tick sends at most **one labels message and one batched rings message**.
- **Colours.** Each track's RGB is normalised so its brightest channel is 20, and green is
  attenuated to about half (the firmware's own balance). Near-greys become soft white.
  Device pages take the selected track's colour. Empty slots are dark. These constants are
  in `remote_protocol.py` and are guesses until seen on the LEDs.
- **Bipolar** is chosen per parameter: any range symmetric around zero (pan, many detune
  and offset parameters).
- **Values in the title** come from Live's own `str_for_value`, so `2.50 kHz` or `-12.0 dB`
  rather than a raw number. The name is truncated to make room for the value, within 15
  characters.

## First run: what to check

**Results, 2026-11-26: all eight steps pass.** The 3 s keepalive causes no visible
flicker. A power-cycled E16 comes back by itself, and quitting Live returns it to its
scene. The E16 does not act on Shift itself: note 16 reaches the script, and presses
arrive with Shift held. Three bugs turned up and are fixed:

- **Prefixed replies.** The entry ACK arrives with the category byte, contrary to the
  guide (see above). Before the fix, no reply ever matched, so the E16 entered Remote
  Mode and stayed dark.
- **Device swap.** Unsubscribing from a device Live has deleted raises
  `Boost.Python.ArgumentError`, a `TypeError`. That aborted the rebind and left the slots
  bound to the dead device. Listener teardown now ignores any error.
- **Banks snapped back to 1.** Live returns a fresh wrapper on every read of
  `selected_device`, so an `is` comparison never matched and every rebind reset the bank.
  It compares with `==` now. This bug was also in the Lua version, which shares the code.

Mixer turns move continuous parameters at `MIXER_SPEED = 2`× the device-page rate,
because 1/256 of the range per detent felt slow; 2× is confirmed as right. `TRACE = True` in `remote_surface.py`
logs the link, every SysEx and press, and the first draws, for bring-up.

1. **Log.txt shows `OXI E16: Remote Mode active`.** If not, the entry ACK isn't arriving.
   Check that the port is USB 1 and that Input is set, not only Output.
2. **The screen shows the device name and sixteen labels.** If the screen changed but is
   blank, the labels command is wrong.
3. **Turning moves the parameter.** If nothing moves but step 1 passed, the MIDI map
   forwarding isn't working. Look for `cannot forward E16 input` in Log.txt.
4. **Colours and brightness.** Tune `BRIGHTNESS` and `GAINS` in `remote_protocol.py`.
5. **The keepalive is invisible.** Watch for a flicker every 3 s. If there is one,
   re-entering resets the screen, and `KEEPALIVE_TICKS` should go up or to 0.
6. **Power-cycle the E16 with Live running.** Within about 4 s Log.txt should say
   `E16 stopped answering`, and the display should come back once the E16 is up.
7. **Quit Live.** The E16 should return to its scene. If it stays in Remote Mode, the exit
   message isn't arriving in `disconnect`.
8. **Does Shift reach the script, or does the E16 also act on it?** The guide lists it as
   note 16 but doesn't say whether the firmware's own Shift functions are suspended in
   Remote Mode.

## Pixel display (experimental)

`OXI_E16_Remote_Pixels` is the same surface, `OxiE16RemotePixels`, with `display =
"pixels"`. It draws the screen itself instead of using the firmware's labels layout. It
runs on hardware but needs more work, so `OXI_E16_Remote` remains the stable entry.

- **Layout** (`remote_display.py`): a **4 x 2 grid of 32 x 32 cells** in Adafruit's
  classic 5x7 font (`font6x8.py`, BSD) — four across, so a cell sits under its encoder
  column. Each cell holds the parameter's name as one or two lines of **4 characters**.
  A turned encoder's cell is inverted, and a banner across the farthest row shows its
  full name and value.
  Holding Shift, or a new device, bank or mixer page, shows a banner with the title, and
  on the device page the bank and the track.
- **Eight cells for sixteen encoders.** The screen shows one half — the top two encoder
  rows or the bottom two — and follows whichever half you touch. Every cell then stands
  for a different encoder, so a half swap sends one full frame rather than eight
  rectangles. A page is two of Live's eight-parameter banks
  ([Lua version](/oxi-e16-lua-api/ableton-live/)), so a half is exactly one bank, and the
  banner names it.

  Eight cells is **twice** the area of sixteen, not four times — 32x32 against 32x16 — so
  it buys lines rather than bigger glyphs: four 8-pixel lines instead of two. A doubled
  font needs a cell 64 wide, which is four cells, not eight.
- **Four characters per line, over two lines** (`cell_lines`). Five characters span 29 of
  the cell's 32 pixels, so neighbouring cells very nearly touch and the grid stops
  reading as cells (hardware, 2026-11-29). Four leaves nine pixels of margin, and a name
  too long for one line gets a second — broken on a word boundary, which is the whole
  reason to have one. Most of Live's parameter names are two words and take a line each:
  `Filter Freq` reads as Fltr/Freq and `Dry/Wet` as Dry/Wet, both clearer than four
  characters of a single line. Three or more words put the last on its own line and
  abbreviate the rest (`Osc 1 Coarse` to Osc1/Cors). A trailing index stays on one line,
  because `Mac1` beats Macr/1. Lines are centred horizontally and the block vertically,
  so one-line and two-line cells both sit in the middle.

  Each line goes through the same `abbreviate` as the labels layout, so a word too long
  for four characters loses its vowels rather than its tail
  ([the rules](/oxi-e16-lua-api/ableton-live/)): `LFO Amount` is LFO/Amnt, not LFO/Amou.
- **Values under the names**, `cell_values` on `OxiE16RemotePixels`, **on since the 4x2
  layout**. `compact_value` fits them to the same 4 characters, keeping two significant
  digits and dropping the unit first (`2.5k`, `-12`). This was off at 32x16, where a name
  and a value were two 8-pixel lines with nothing between them and too much to read at
  once (2026-11-27); at 32x32 the value sits six pixels below the name, which is what the
  eight-cell layout was for. A two-line name plus a value is three lines and 30 of the 32
  pixels, so that combination is the one to watch on the device — set `cell_values =
  False` to go back to names alone. The value of the encoder being turned is in the
  banner either way.
- **Transport.** A full frame (`02`) whenever the whole screen changes, keepalives
  included. Otherwise the script redraws the canvas each tick and sends the cells that
  differ from what the E16 confirmed, as CRC-checked rectangles, one outstanding. The
  next goes out from the ACK handler. A NACK falls back to a full frame; a missing ACK
  (0.5 s) resends that cell.
- **Found on hardware, 2026-11-26.** Rectangle ACKs arrive prefixed too
  (`... 06 53 <packed 08 00 x y w h> F7`). Giving one region priority starves the rest:
  while a parameter turns, it changes again before every ACK. The search for changed
  cells therefore rotates.
- An earlier layout, with an 8-pixel title bar and X11's 5x7 font at six characters per
  cell, was too small to read on the device.

## Not done yet
- **Mute, solo, arm** on mixer presses. Presses are currently reserved for reset-to-default.
- **Single-LED markers**, e.g. a modulation indicator over the value arc.
