---
title: "Custom firmware (E16 SDK)"
description: "Notes on OXI's firmware SDK: the safety rules, the hardware facts it settles, and what they mean for driving the screen."
---

Not the Lua API, and not Remote Mode. OXI publishes an SDK for writing **your own firmware**
for the E16, which replaces the official one entirely — no Lua, no Remote Mode, no stock
behaviour unless you write it.

[OXI-Instruments/E16-SDK](https://github.com/OXI-Instruments/E16-SDK), MIT licensed. Small
C drivers for the hardware, a build system, and startup code that works with the E16's own
bootloader, so custom firmware installs over USB like an official update and **bootloader
mode puts the official firmware back**. Notes below were taken at `2a090c3`.

These are working notes for a direction not yet taken. Nothing here has been built or run.

## Read the safety rules first

The SDK carries its own `AGENTS.md` for coding assistants, and its hazards are real and
mostly irreversible. In summary — read the file itself before writing any of it:

- **Never write or erase the processor's internal flash.** It holds the bootloader, and
  overwriting it leaves an E16 that only a debug probe can repair. This is the one that
  bricks.
- **Only install Bluetooth firmware through the SDK's own updater.** The Bluetooth chip's
  bootloader overwrites itself if handed something too big; the SDK's tools check the size.
- **The external flash holds the user's data from the official firmware** — settings,
  presets, scripts. Writing can destroy it, each sector survives roughly 100,000 erases,
  and the SDK asks that you tell the user before shipping anything that writes there.
  **Write only on an explicit action** such as a save button: no timers, no autosave, not
  a few seconds after an edit. `storage_erase()` refuses erases that come too fast and
  returns false — check it, hold the data in RAM, and do not write a sector whose erase
  was refused.
- **Never back a USB mass-storage drive with that flash**, because the host writes to a
  mounted drive unprompted.
- **Do not touch `external/`** (submodules) or change the TinyUSB version.

## What the SDK settles

Two questions that could not be answered from the Lua API or the Remote Guide.

### The screen is not a bottleneck

`bsp/include/display.h`: the panel is a **128x64 monochrome OLED, SSD1306 compatible**,
organised as 8 pages of 128 bytes, one byte to a column of 8 pixels, bit 0 at the top.
Writes block, and **a full screen takes about 0.5 ms** — call it 2000 frames a second of
bus time. `display_contrast()` sets brightness, 143 at init, and raw controller commands
are available.

That closes the worry that an I²C panel at 400 kHz would cap the refresh near 40 fps. It
would not: the display is effectively free.

### Nor is USB

`bsp/include/usb.h`: the E16's USB core has endpoint 0 plus **three endpoints each
direction, and MIDI only uses EP1 — EP2 and EP3 are free.** `usb_add_function()` takes a
TinyUSB class driver, so a bulk endpoint of your own sits alongside MIDI rather than
replacing it, and the device still looks like a MIDI controller to a DAW. Up to two such
functions, and `usb_reconnect()` re-enumerates if the set changes at run time.

The empirical proof is `examples/usb_cam`: it streams **160x120 video at 20 fps while also
being a MIDI device**, roughly 384 kB/s. A whole E16 framebuffer is 1 kB.

Two shapes to design around rather than discover:

- **The RX FIFO is 224 bytes, shared by every OUT endpoint** (56 of the core's 320 words).
  A frame does not fit, so host-to-device streaming means 64-byte packets copied into a
  buffer of your own. IN endpoints have 928 bytes between them, which matters for the
  other direction.
- **USB runs in interrupt at NVIC priority 6, alongside the LED DMA**, with encoders at 7,
  and the header asks that callbacks stay short. So: copy in the interrupt, and do
  decompression or drawing in the main loop. Unpacking frames in the callback would make
  the encoders feel late.

## What this means for animating the screen

Measured over the **stock** Remote Mode SysEx path, for comparison:

| | bytes | at 10 fps | at 30 fps | at 60 fps |
|---|---|---|---|---|
| Full frame (1024 raw + 15% packing) | 1180 | 11.8 kB/s | 35.4 kB/s | 70.8 kB/s |
| One 32x32 cell | 163 | | | |

Stacking the limits:

| Layer | Ceiling |
|---|---|
| OLED panel | ~2000 fps. Not a limit |
| A custom bulk endpoint | Far above 60 fps; `usb_cam` carries 20× the data |
| MIDI SysEx + 7-bit packing | Workable; 15% wasted, plus USB-MIDI's own packetisation |
| **The host** | **~10 fps, and firmware cannot change it** |

A Live Remote Script is called roughly every 100 ms, so about ten updates a second is all
*that* path will give. Every hardware layer can do 60. **The host is the only real
ceiling**, which points at one conclusion:

**Send a display list, not pixels.** Have the host send intent at 10 Hz — meter values,
labels, "start this transition" — and let the firmware render motion at 60 Hz from its own
loop: easing, VU ballistics, scrolling. Roughly 20 bytes a frame instead of 1180, and the
host's tick rate stops mattering. The SDK makes this the natural shape rather than a trick:
`examples/display` is already a framebuffer with pixels, rectangles and text over
`display_write`, and a 0.5 ms screen write leaves plenty of room for a main loop to animate.

:::note[The 100 ms is the Remote Script's, not Live's — Max for Live is the other route]
Max's scheduler is millisecond-scale, so a Max for Live device can send at 30–60 Hz, and
`live.path` / `live.object` / `live.observer` give it full Live Object Model access — it
could read parameters and selection itself rather than being fed by a Remote Script.
Jitter is a real graphics engine, so drawing into a matrix and packing it to SSD1306 pages
fits naturally.

So there are **two independent routes** to smooth motion, and they are alternatives rather
than partners:

| | Max for Live | Custom firmware + display list |
|---|---|---|
| Host rate | 30–60 Hz | stays ~10 Hz |
| Firmware | stock | your own, with the risks above |
| Animation runs | on the host | on the device |
| Costs | a Max licence, and a **device in a Set** rather than a global control surface — it loads per Set, must be present, and the controller goes dark without it | firmware risk, and no way back except bootloader mode |

Three things to check before counting on the Max route, none of them tested:

- **Port exclusivity.** Windows MIDI ports are generally exclusive to one application, so
  a Max device may be unable to open a port a Remote Script already holds. The E16's
  several USB ports ([midi](/oxi-e16-lua-api/api/midi/#the-output-argument)) are the likely
  way out: the script on one, Max on another.
- **Split brain.** If a Remote Script keeps the state and Max streams the screen, the two
  have to agree on what is displayed. The clean version is Max doing all of it.
- **Large SysEx out of Max** at frame rates, which is a different thing from sending a
  handful of bytes.

Even at 60 Hz, this is ~1180-byte frames through host MIDI for a mono 128x64 screen. It
raises the ceiling; it does not make streaming pixels the better design.
:::

Streaming pixels then becomes the escape hatch for what only the host can know — a
waveform, an envelope curve, a layout computed in Live. Worth doing properly when it comes
up:

1. **A bulk endpoint, not MIDI**, which drops the packing tax and the MIDI framing.
2. **Delta then run-length encode.** Mono UI frames are hugely redundant; a frame where one
   meter moved compresses to tens of bytes. Send a periodic keyframe to resync.
3. **Double buffer with an explicit present**, or frames tear as they stream in.
4. **A credit window, not one outstanding.** Remote Mode sends one rectangle and waits for
   an acknowledgement, and that starves other regions while a parameter is turning
   ([Ableton Live (Remote Mode)](/oxi-e16-lua-api/ableton-remote/)). Sequence numbers with
   several in flight, or fire-and-forget with periodic resync.

## The rest of the hardware, in brief

| Header | Gives you |
|---|---|
| `display.h` | The OLED, above |
| `leds.h` | **16 rings of 16 LEDs**, RGB per LED, `leds_set` / `leds_set_ring` / `leds_show` |
| `enc.h` | 16 encoders: `enc_read`, `enc_pressed`, `enc_shift_pressed` |
| `midi.h` | Ports, byte and message level read/write; SysEx up to 256 bytes |
| `storage.h` | External flash, 256-byte pages in 4096-byte sectors — see the rules above |
| `system.h` | `system_millis`, delays, entering the bootloader, power off |
| `usb.h` | Added USB functions, above |
| `board.h`, `ble_update.h` | Board setup, and the Bluetooth updater |

Per-LED RGB across 256 LEDs is worth noting next to the Lua API's single 0–100 colour per
ring ([leds](/oxi-e16-lua-api/api/leds/)): custom firmware has far more to work with than a
script does.

## What is still unknown

- **Whether the MCU can sustain decode plus draw at 60 fps** alongside USB, LEDs and
  encoders. The budget is plausible, not measured.
- **How much RAM is free** for a double buffer plus a decode scratch — two framebuffers is
  2 kB, which sounds fine, but nothing here states the limit.
- Nothing in these notes has been **built, flashed or measured**. The 0.5 ms and the
  `usb_cam` figures are the SDK's own claims, not our readings.
