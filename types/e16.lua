---@meta
--- Editor-only stubs for the OXI E16 Lua scripting API (API 1.3.0).
--- Transcribed from OXI Instruments' "OXI E16 Lua Scripting API Guide v1.3.0",
--- which supersedes section 6 of "The OXI E16 Manual" (pp. 85-109).
---
--- This file is never uploaded to the device — it exists so the language server
--- knows the globals the firmware injects.
---
--- Conventions:
---   * All indices are 1-based: encoders 1-16, pages 1-12.
---   * Values are stored internally as 14-bit integers (0-16383). A managed
---     control maps that to the l/h range from its assignment; the mapped
---     result is what `enc.scaled` gives you.
---   * MIDI OUTPUT channels are 0-15. MIDI INPUT channels (midi.listen, midi.onNote,
---     midi.onCC) are 1-16. Output and input ports are numbered differently too —
---     see MidiOutput and MidiInPort.
---   * Numeric arguments accept floats. The firmware truncates toward zero when
---     storing into an integer field, and clamps to the endpoint's range, so
---     calculated values need no math.floor().
---   * print() goes to the OXI App console (Scripts tab), and only while a console
---     is open.
---   * Reported by third parties (C. Vestal, firmware 1.2.0; see docs index):
---     numbers are 32-bit floats; only base/math/string/table are loaded (no os, io,
---     coroutine, utf8, debug); string.format("%f") and tostring() on floats may
---     render nothing on the device.

--------------------------------------------------------------------------------
-- Shared types
--------------------------------------------------------------------------------

---Persistent variable types, fixed at registration time.
---@alias VarType
---| '"int"'   # integer
---| '"bool"'  # boolean
---| '"float"' # floating point

---Encoder acceleration mode. 0 = Div8 (slowest), 3 = Acc0 (default), 6 = Acc3 (fastest).
---@alias AccelMode
---| 0 # Div8 - slowest
---| 1 # Div4
---| 2 # Div2
---| 3 # Acc0 - default
---| 4 # Acc1
---| 5 # Acc2
---| 6 # Acc3 - fastest

---The `output` argument of every midi.send* function.
---@alias MidiOutput
---| 0   # All outputs
---| 1   # TRS 1
---| 2   # TRS 2
---| 3   # USB 1
---| 4   # USB 2
---| 5   # USB 3
---| 6   # Bluetooth MIDI
---| 253 # All outputs except Bluetooth MIDI
---| 254 # All outputs except USB

---Input port numbering used by midi.listen / midi.onNote / midi.onCC.
---NOT the same numbering as MidiOutput.
---@alias MidiInPort
---| 1 # TRS/DIN
---| 2 # USB
---| 3 # BLE

---Clock resolution: callbacks per whole note / 4 per quarter-note unit.
---Unsupported numeric values fall back to 16.
---@alias ClockResolution
---| 4  # quarter note
---| 8  # eighth note
---| 16 # sixteenth note (default)
---| 32 # thirty-second note
---| 96 # one MIDI clock tick (24 per quarter note)

---Who drove a transport event.
---@alias ClockSource
---| 0 # External MIDI transport
---| 1 # Internal clock started by the firmware (Internal Clock alt action, recorder)
---| 2 # Internal clock started by Lua

---Event payload passed to `controller.onEncoderPress` and `onEncoderHold`.
---@class Encoder
---@field id integer     Script ID of the destination (turn) or push action (press). Ordinary non-Script controls report 255, whatever Script ID they may have stored.
---@field index integer  Encoder position on the page (1-16)
---@field page integer   Current page (1-12)
---@field value integer  Internal 14-bit value (0-16383)
---@field scaled integer Output value mapped to the destination's l/h range

---Event payload passed to `controller.onEncoderTurn`.
---Adds the two fields that only exist for turn events.
---@class EncoderTurn : Encoder
---@field increment integer Raw physical turn direction and speed, normally +/-1, 2, 4 or 8. An independent input signal, not the provenance of `value`: it is 0 when no physical increment exists, e.g. on a group slave turn. Manual controls still receive it at the ends of the range, where the value cannot move.
---@field is_held boolean   RESERVED — the firmware always sets this to false. Track held state from onEncoderPress / onEncoderRelease instead.

---Event payload passed to `controller.onEncoderRelease`.
---`id` and `page` are those of the press, even if the page changed while held.
---@class EncoderRelease : Encoder
---@field held_ms integer How long the encoder was held down, in milliseconds

---Properties settable via `controller.set` / `setByIndex` / `setControls`, and
---readable via `controller.get`.
---`v`, `l`, `h`, `manual` and `accel` are stored per turn destination; `n` writes
---the encoder's single shared label, so both destinations always show the same one.
---@class ControlProps
---@field v integer?        Destination's stored internal value (0-16383)
---@field l integer?        Lower bound of the output range
---@field h integer?        Upper bound of the output range
---@field n string?         Shared encoder label (writes to control.abbr, max 4 chars)
---@field manual boolean?   If true, the script owns the value; firmware won't auto-increment
---@field accel AccelMode?  Acceleration mode
---@field i integer?        Script ID — documented in API 1.0.0 as honoured only by `setControls`, and absent from the 1.2.0 and 1.3.0 property tables.

---One entry in a batched `leds.update` / `leds.updateByIndex` call:
---{script_id_or_index, value, color?}.
---@alias LedBatchEntry [integer, integer, number?]

---Filter passed to `midi.listen`.
---@class MidiListenFilter
---@field notes boolean?                 Deliver Note On / Note Off to midi.onNote (default false)
---@field cc boolean?                    Deliver Control Changes to midi.onCC (default false)
---@field channel integer|integer[]?     Channel(s) 1-16 — ONE-based, unlike output. Default all
---@field port MidiInPort|MidiInPort[]?  Input port(s). Default all

--------------------------------------------------------------------------------
-- controller — control configuration, page index, encoder & sysex callbacks
--------------------------------------------------------------------------------

-- Callbacks are declared as @field rather than defined as functions, so that assigning
-- them in a script is not flagged as a duplicate definition.

---@class E16Controller
---@field onEncoderTurn fun(enc: EncoderTurn) Called when a turn destination receives a value update — ordinary controls (enc.id == 255) as well as Script ones, and internal sources such as recorder playback, Random and group moves. Managed/ordinary: after the value is stored, only when the mapped output changes. Manual: before any change, carrying the stored value, on every turn including at the range ends.
---@field onEncoderPress fun(enc: Encoder) Called as soon as an encoder with the Script push type is pressed down. `enc.id` is the push action's Script ID. No `increment` or `is_held`.
---@field onEncoderRelease fun(enc: EncoderRelease) (API 1.3.0) Called when an encoder that sent onEncoderPress is released — exactly once per press, even if the firmware used the press for something else meanwhile. Carries `held_ms`.
---@field onEncoderHold fun(enc: Encoder) (API 1.3.0) Called once per press after the encoder has been held for `controller.setHoldTime` ms, while still held. Off until armed with setHoldTime. onEncoderRelease still follows.
---@field onSysex fun(bytes: integer[]) Called on incoming SysEx. `bytes` includes the 0xF0 and 0xF7 framing bytes.
controller = {}

---Set one property on every Script turn destination carrying this script ID,
---across all pages and both destinations. A direct setter, not a simulated turn:
---it does not trigger another `onEncoderTurn`.
---@param id integer Script ID from the destination's assignment
---@param key string Property name — see ControlProps
---@param value number|string|boolean
---@overload fun(id: integer, props: ControlProps)
function controller.set(id, key, value) end

---Read one property of the Script turn destination with this ID. (API 1.3.0)
---Accepts the same keys as `controller.set`. If the ID is assigned more than once,
---the first match is returned.
---@param id integer Script ID
---@param key '"v"'|'"l"'|'"h"'|'"n"'|'"manual"'|'"accel"'
---@return number|string|boolean|nil value `nil` for an unknown ID or key
function controller.get(id, key) end

---Set one property on TURN DESTINATION 1 of a control, addressed by page and
---encoder position. Destination 2 is not reachable this way — use `controller.set`
---when the exact destination matters, especially with destination swapping.
---@param page integer  Page index (1-12)
---@param index integer Encoder position on that page (1-16)
---@param key string    Property name — see ControlProps
---@param value number|string|boolean
---@overload fun(page: integer, index: integer, props: ControlProps)
function controller.setByIndex(page, index, key, value) end

---Bulk-configure all 16 encoders on the current page.
---Array position maps to encoder index (1-16).
---
---UNVERIFIED: the 1.2.0 and 1.3.0 guides both name this function once in passing
---but give it no signature. This signature is the 1.0.0 one. Prefer `set` /
---`setByIndex`.
---@param controls ControlProps[]
function controller.setControls(controls) end

---@return integer page Current page index (1-based)
function controller.getPage() end

---Arm `controller.onEncoderHold`. (API 1.3.0) Applies to all Script push encoders.
---Clamped to 30-3000 ms; 0 disarms. Loading a script resets it to off.
---@param milliseconds integer
function controller.setHoldTime(milliseconds) end

--------------------------------------------------------------------------------
-- page — header title, lifecycle callbacks
--------------------------------------------------------------------------------

---@class E16Page
---@field onInit fun() Called once after the script loads and the Lua environment is ready. store.data and var values are already loaded.
---@field onPageChange fun(previous_page: integer, new_page: integer) Called on page switch, 1-based. ID-based LED overrides follow their IDs automatically; position-based LED overrides and slot labels do NOT — reset or replace them here.
---@field onVarChange fun(name: string) Called when the firmware changes a registered variable. NOT called for `var.set`.
page = {}

---Set the header text at the top of the screen. Max 15 characters.
---Redrawn immediately and kept across page changes until `page.resetTitle`.
---@param text string
function page.setTitle(text) end

---Revert the header to the default (scene name + page name).
function page.resetTitle() end

--------------------------------------------------------------------------------
-- midi — message output and (API 1.3.0) Note / CC input
--------------------------------------------------------------------------------

---@class E16Midi
---@field onNote fun(port: MidiInPort, channel: integer, note: integer, velocity: integer) (API 1.3.0) Note On/Off passing the midi.listen filter. Note Off arrives as velocity 0. `channel` is 1-16. An error stops listening until midi.listen is called again.
---@field onCC fun(port: MidiInPort, channel: integer, cc: integer, value: integer) (API 1.3.0) Control Change passing the midi.listen filter. `channel` is 1-16. An error stops listening until midi.listen is called again.
midi = {}

---Send a MIDI Control Change message.
---@param output MidiOutput
---@param channel integer MIDI channel (0-15)
---@param cc integer      Controller number (0-127)
---@param value integer   Value (0-127)
function midi.sendCC(output, channel, cc, value) end

---Send a MIDI Program Change message.
---@param output MidiOutput
---@param channel integer MIDI channel (0-15)
---@param program integer Program number (0-127)
function midi.sendPC(output, channel, program) end

---Send a generic MIDI message.
---Firmware 1.2.0 frames every USB packet as Note On (CIN 9) regardless of status
---(third-party disassembly) — prefer sendCC/sendPC for those messages over USB.
---@param output MidiOutput
---@param channel integer MIDI channel (0-15)
---@param status integer  Complete status byte INCLUDING its channel nibble — 0x90 is Note On on channel 1
---@param data1 integer   First data byte
---@param data2 integer   Second data byte
function midi.sendMidi(output, channel, status, data1, data2) end

---Send a raw SysEx message. Maximum 128 bytes per call.
---@param output MidiOutput
---@param bytes integer[] Full message including the 0xF0 start and 0xF7 end bytes
function midi.sendSysex(output, bytes) end

---Choose which incoming messages reach midi.onNote / midi.onCC. (API 1.3.0)
---Nothing is delivered until this is called. Calling again replaces the filter;
---`false` stops listening. Loading a script resets it to off. Incoming messages
---are still handled by the firmware as usual (MIDI Thru, feedback).
---@param filter MidiListenFilter|false
function midi.listen(filter) end

--------------------------------------------------------------------------------
-- clock — internal clock control and transport callbacks (API 1.3.0)
--------------------------------------------------------------------------------

---@class E16Clock
---@field onStart fun(source: ClockSource) Transport started. A fresh start resets position to zero.
---@field onStop fun(source: ClockSource) Transport stop notification. Can repeat for repeated external Stops. The source names the stop event, not who started the clock.
---@field onContinue fun(source: ClockSource) External MIDI Continue resumed stopped transport; position is preserved.
---@field onPulse fun(boundary: ClockResolution, position: integer, source: ClockSource) Called at the resolution chosen in clock.listen. `boundary` is the largest note boundary at this tick (4 = quarter note). `position` is zero-based, in units of the listening resolution. An error ends that call but does NOT disable listening.
clock = {}

---Enable or disable all clock callbacks. Off when a script loads. Does not start
---the clock or replay earlier transport events.
---@param enabled boolean Must be a boolean
---@param resolution ClockResolution? onPulse rate; default 16
function clock.listen(enabled, resolution) end

---Start the internal clock at its configured tempo. No-op if an internal clock is
---already running. Takes over from active external transport (onStop(0), then
---onStart(2)). Accepts an optional boolean that currently has no effect.
---@param takeover boolean? Documented as currently ignored — do not rely on it
function clock.startInternal(takeover) end

---Stop the internal clock, whoever started it. Does not stop external transport.
function clock.stopInternal() end

---Set the shared internal tempo, 20-300 BPM, fractions allowed. Out-of-range
---values are ignored; a missing or non-numeric argument raises an error.
---Applies to a running internal clock without resetting its position.
---@param bpm number
function clock.setInternalBpm(bpm) end

---Tempo of the active clock. For external sources this is an estimate.
---Returns 1 when no clock is active — not a usable running-state flag.
---@return number bpm
function clock.getBpm() end

---Current transport position at the given resolution; 0 when no clock is active.
---@param resolution ClockResolution Required
---@return integer position
function clock.getPosition(resolution) end

--------------------------------------------------------------------------------
-- leds — LED ring override
--------------------------------------------------------------------------------

leds = {}

---Remember a ring value and color for this script ID. Every ring whose ACTIVE turn
---destination is Script with that ID shows it, on any page — the state is retained
---while the ID is off-page and appears when you navigate to it. No page-change
---repaint is needed. Released with `leds.resetById`, NOT `leds.reset`.
---Position overrides from `leds.updateByIndex` take priority over this.
---@param id integer     Script ID (0-255; invalid IDs are ignored)
---@param value integer  Ring fill amount (0-16383, where 16383 is a full ring)
---@param color number?  Color 0-100, defaults to 0. Clamped. Documented as a rotation;
---reported (third party, hardware) to index the App's 10x10 colour picker instead.
---@overload fun(batch: LedBatchEntry[])
function leds.update(id, value, color) end

---Override a physical ring by encoder position. Stays on that physical ring across
---pages and takes priority over ID overrides until `leds.reset(index)`.
---@param index integer  Encoder position (1-16)
---@param value integer  Ring fill amount (0-16383)
---@param color number?  Color rotation (0-100), defaults to 0
---@overload fun(batch: LedBatchEntry[])
function leds.updateByIndex(index, value, color) end

---Remove the POSITION override on this ring. The ring then shows its active ID
---override if there is one, otherwise normal firmware rendering. Does not clear ID state.
---@param index integer Encoder position (1-16)
function leds.reset(index) end

---Remove the stored override for a script ID. (API 1.3.0) Matching rings return to
---normal firmware rendering unless a position override covers them.
---@param id integer Script ID (0-255)
function leds.resetById(id) end

--------------------------------------------------------------------------------
-- slots — screen label override
--------------------------------------------------------------------------------

slots = {}

---Override the label shown under an encoder. Max 4 characters displayed;
---longer strings are truncated. Takes precedence over the configured label and
---over the firmware's numeric readout, until `slots.reset`. Not page-specific.
---@param index integer Encoder position (1-16)
---@param text string
function slots.update(index, text) end

---Remove the override and revert to the control's default label (control.abbr).
---@param index integer Encoder position (1-16)
function slots.reset(index) end

--------------------------------------------------------------------------------
-- var — persistent, per-scene script variables
--------------------------------------------------------------------------------
-- Stored in flash: survives scene exits and power cycles, and is loaded before
-- your script runs, so values are already present when page.onInit is called.
-- Variables are per-scene, so two scenes can each have a "cutoff" independently.

var = {}

---Declare a variable. The first call seeds the default; later calls with the
---same name are a silent no-op, so hot-reloading preserves the stored value.
---Re-registering an existing name with a different type does NOT change the
---type — the original wins. Registrations past the per-scene capacity (32, per
---disassembly of firmware 1.2.0) are dropped. Variables belong to the scene and outlive
---script changes, so an old version's names can fill the slots.
---@param name string    Identifier, max 16 characters
---@param type VarType   Fixed at registration time
---@param default number|boolean Used only on first registration
function var.register(name, type, default) end

---Read a variable's current value, typed according to its registration.
---Fast enough for hot paths — names are interned firmware-side.
---@param name string
---@return any value Typed per registration: integer for "int", number for "float",
---boolean for "bool". `nil` if the name was never registered.
---Deliberately `any` rather than a union — a union makes every call site a type error
---the moment the value is used in arithmetic or passed to a typed parameter, and the
---real type is only knowable from the matching `var.register` call.
function var.get(name) end

---Update an already-registered variable. The value is coerced to the registered
---type. No-op (returns nil) if the name was never registered.
---Does NOT fire `page.onVarChange`.
---@param name string
---@param value number|boolean
function var.set(name, value) end

---Remove a single variable. `var.get` returns nil until it is re-registered.
---@param name string
function var.delete(name) end

---Wipe the entire variable store for this scene.
function var.deleteAll() end

--------------------------------------------------------------------------------
-- store — 1 KiB of script data kept across scene changes and power cycles (API 1.3.0)
--------------------------------------------------------------------------------

---@class E16Store
---@field data table|string Ready in page.onInit; an empty table on first run. Numbers, strings (binary too), booleans and nested tables — no functions. May instead be a single string, stored byte for byte. Saved automatically on scene exit; if it does not fit or holds an unstorable value, the previous save is kept and an error is logged.
store = {}

---Select the per-scene store (default) or the one shared by all scenes.
---Only valid at the script's top level, while it loads — not inside a function.
---@param which '"scene"'|'"shared"'
function store.use(which) end

---Bytes `store.data` currently takes when saved.
---@return integer|nil size `nil` plus an error message if it holds an unstorable value
---@return string? err
function store.size() end

---@return integer capacity Always 1024
function store.capacity() end

--------------------------------------------------------------------------------
-- system — periodic script updates
--------------------------------------------------------------------------------

---@class E16System
---@field update fun() Called every `setUpdateRate` milliseconds once polling is enabled. Takes no arguments. Runs in the firmware main loop — MIDI and UI wait while it runs. If it raises an error, periodic updates are disabled until the script is reloaded or the rate is set again.
system = {}

---Set the interval for `system.update()`. Valid intervals are 5-1000 ms
---(nominally up to 200 Hz); anything outside that range, including 0, disables
---periodic updates.
---@param milliseconds integer
function system.setUpdateRate(milliseconds) end
