# e16

Lua scripts for the **OXI E16** MIDI controller. Scripts run on the device firmware, are
uploaded via the OXI App, and are constrained by tight memory limits.

## Before writing or reviewing any E16 Lua code

Read the API reference in [`docs/src/content/docs/`](docs/src/content/docs/) — the full
firmware API (nine globals: `controller`, `page`, `midi`, `leds`, `slots`, `var`,
`system`, `clock`, `store`), transcribed from OXI's *Lua Scripting API Guide v1.3.0* and
corrected against hardware. These Markdown files are the authoritative source for this
project; do not guess at API surface.

OXI's *E16 Remote Guide* (Remote Mode: the host drives the display and rings over SysEx,
no Lua) is at `/home/mateo/Projects/manuals/sources/E16 REMOTE GUIDE.docx.md`.

The upstream Lua guide lives at
`/home/mateo/Projects/manuals/output/OXI_E16_Lua_API_Guide.md` (v1.3.0, Markdown only; the
superseded 1.2.0 PDF and its conversion are kept alongside). It supersedes section 6 of
the user manual, which is still the source for non-API device behaviour.

Start with `gotchas.md` — it lists the traps that cause silent bugs. Then the page for
whatever you are touching: `assignments.md`, `callbacks.md`, or `api/<global>.md`.
`open-questions.md` records what is still unverified; do not present anything there as
settled.

OXI's firmware SDK — writing your own firmware, replacing Lua and Remote Mode entirely —
is [OXI-Instruments/E16-SDK](https://github.com/OXI-Instruments/E16-SDK), MIT licensed.
`custom-firmware.md` holds our notes, including its safety rules: **its `AGENTS.md` is
required reading before writing any firmware code**, since writing the internal flash
bricks the device and the external flash holds the user's presets and scripts. A local
clone may be at `/home/user/oxi-sdk`.

Some pages cite **third-party findings** (Charles Vestal's field notes, firmware 1.2.0,
from [charlesvestal/oxi-e16-lua](https://github.com/charlesvestal/oxi-e16-lua)). They
are tagged *Vestal, hardware / firmware / model* or *OXI example*. Keep that tagging when
adding more, and never fold them into our own hardware findings. A local clone may be at
`/home/mateo/Projects/oxi-e16-lua`.

## Layout

| Path | Purpose |
|---|---|
| `docs/src/content/docs/` | **API reference — authoritative.** Plain Markdown, one page per topic |
| `docs/` | Astro Starlight project wrapping those pages — config, deps, build output |
| `src/*.lua` | Per-synth script sources — **edit these** |
| `src/lib/*.lua` | Shared code, textually inlined at build time |
| `build.lua` | Inlines includes and hoists assignments, `src/` → `scripts/` |
| `scripts/*.lua` | **Generated. Do not edit.** Upload these to the device |
| `tests/*.lua` | Hardware probes that answer entries in `open-questions.md` |
| `ableton/OXI_E16/` | Ableton Live Remote Script (Python) — the other half of `src/live-device.lua`; also holds `remote_protocol.py` / `remote_surface.py` for Remote Mode |
| `ableton/OXI_E16_Remote/` | Live entry point for the Remote Mode version (no Lua); imports from `OXI_E16` |
| `ableton/OXI_E16_Remote_Pixels/` | Same, with the experimental script-drawn pixel display |
| `ableton/tests/` | Off-line tests: Remote Mode protocol vs the guide, surface vs a fake Live |
| `types/e16.lua` | `---@meta` LuaLS stubs of the API, for editor completion |
| `.luarc.json` | Points the language server at `types/`, declares the firmware globals |
| `mise.toml` | Pins Lua for the local syntax checker (not the device runtime) |
| `.github/workflows/deploy-docs.yml` | Builds and publishes `docs/` to GitHub Pages on push to `main` |

`docs/` is both the Astro project root and the home of the reference. Content lives only
in `docs/src/content/docs/`; everything else there is scaffolding. `docs/CLAUDE.md` and
`docs/AGENTS.md` are Astro's own template instructions, not project rules.

`types/e16.lua` and the pages in `docs/src/content/docs/` describe the same API —
**change both together.**

Cross-page links must be absolute **and include the base path**:
`/oxi-e16-lua-api/api/slots/`. The site deploys to GitHub Pages as a project site, so
everything is served under `/oxi-e16-lua-api/`, and Astro does **not** prefix links
written in Markdown. A link missing the prefix 404s in production while looking fine in a
casual read. Run a build and check for dead links after editing:

```bash
cd docs && npm run build
grep -rho 'href="/oxi-e16-lua-api/[a-z0-9/-]*/"' dist | sort -u \
  | sed 's|href="/oxi-e16-lua-api||;s|"||' \
  | while read u; do [ -f "dist${u}index.html" ] || echo "DEAD $u"; done
```

Callbacks in `types/e16.lua` are declared as `@field` on a class, not defined as
functions — keep it that way when adding new callbacks. `duplicate-set-field` is also
disabled in `.luarc.json`, because firmware callbacks are meant to be assigned by scripts
and the `@field` form alone did not silence it for `controller.*`.

## Conventions

- `snake_case` for locals and functions; the firmware globals are given.
- Always `local` — a bare assignment silently creates a global.
- Target **Lua 5.4** (device runtime), not the locally installed interpreter.

## Writing device scripts

Two rules established on hardware, both non-obvious and both cheap to get wrong:

- **Put `dis=0` on every `--@assign`.** Without a `dis` key the firmware paints a numeric
  readout over your label whenever the encoder moves, so the label you set is not the
  label the user sees. `dis=0` silences it and keeps a normal unipolar ring.
- **For a parameter with a fixed set of options, declare `l=0 h=<count-1>`** and let the
  firmware quantize. `enc.scaled` then arrives as the option index, one detent per option,
  already clamped — no `manual=true`, no accumulator, no rounding. Look up the outgoing
  value and the label from parallel arrays. `scripts/nts-1.lua` is the worked example.

Encoder labels are **4 characters**, and each encoder has only one. A control cannot show
its parameter name and its current value at the same time — pick one per script.

### Sharing code between scripts

The device has no module system — a scene loads exactly one file and there is nothing to
`require()` from. Sharing is textual inlining, done by `build.lua`:

```lua
--!include lib/stepped.lua    -- path relative to src/
```

Includes are emitted before the including file's body, so their locals are in scope.
`--@assign` directives are hoisted to the top of the output, where the App expects them.
Library files must not declare assignments and cannot include each other.

A shared helper costs bytes in **every** script that inlines it, so keep `lib/` lean —
the budget is 8192 bytes of uploaded size per built script.

Anything a `lib/` file exposes to source files needs adding to `diagnostics.globals` in
`.luarc.json`, or the language server flags it as undefined in `src/`.

## Checking work

```bash
mise exec -- lua build.lua                # src/ -> scripts/, reports size vs the limit
mise exec -- luac -p scripts/nts-1.lua    # syntax check the built output
python3 -m unittest discover -s ableton/tests   # Remote Mode protocol + surface
cd docs && npm run dev                   # preview the docs site
cd docs && npm run build                 # render to docs/dist/
```

Use the `mise exec --` form: `mise.toml` pins Lua for this directory, but a bare `luac`
is not on PATH in a non-interactive shell.

This project has no way to run device scripts locally: the firmware globals do not exist
off-device. Syntax check plus the language server are the only automated verification it
uses. (A third-party desktop mock of API 1.3.0 exists, `test/e16mock.lua` in Vestal's
repo, but it is not adopted here. See `docs/src/content/docs/oxi-app.md`.)

Byte size is not the only load limit. Scripts compile on the device, and a large compile
peak fails with `compile: not enough memory` well under 8192 bytes. `build.lua` flags
scripts over 6000 bytes for this.

Everything else has to be confirmed on hardware. When a question can only be answered that
way, write a probe in `tests/`, tell the user exactly what to look at, and record the
result on the relevant page under `docs/src/content/docs/` — do not guess, and do not try
to answer it from the manual, which is silent on all the remaining open questions.
