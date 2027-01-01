<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — websockets documentation
-->

# WebSocket Endpoints

The table lists ten WebSocket endpoints for real-time streaming. All endpoints follow the same connection pattern:

1. Client opens a WebSocket connection to the endpoint path.
2. Server calls `accept()` on the connection.
3. Client and server exchange JSON messages. The client sends a JSON object with an `"action"` field; the server responds with a JSON object containing a `"type"` field.
4. Connection remains open until the client disconnects or an error occurs.

All endpoints return `{"type": "error", "msg": "..."}` for unknown actions. A frame that is no JSON text, or whose JSON is not an object, is answered the same way (`expected a JSON text message`, `message must be an object`), and the socket stays open. `/ws/breath-pacer`, `/ws/closedloop`, `/ws/devices`, `/ws/entrainment`, `/ws/evs`, `/ws/group`, `/ws/lazarus`, `/ws/notifications`, `/ws/orchestrator` and `/ws/scpn` also answer a command longer than 2 097 152 characters that way (`message is longer than 2097152 characters`).

**Module directory:** `src/fluctara/ws/`

## Endpoints

| Path                | Module             | Purpose                             |
|---------------------|--------------------|-------------------------------------|
| `/ws/closedloop`    | `closedloop.py`    | Closed-loop adaptation events       |
| `/ws/devices`       | `devices.py`       | Device control and EEG/HR streaming |
| `/ws/entrainment`   | `entrainment.py`   | Real-time protocol phase streaming  |
| `/ws/evs`           | `evs.py`           | Real-time EVS scoring               |
| `/ws/orchestrator`  | `orchestrator.py`  | Autonomous session orchestrator     |
| `/ws/scpn`          | `scpn.py`          | Real-time UPDE phase evolution      |
| `/ws/ssgf`          | `ssgf.py`          | Real-time SSGF geometry evolution   |
| `/ws/notifications` | `notifications.py` | Real-time notification delivery     |
| `/ws/group`         | `group_session.py` | Group session synchronisation       |
| `/ws/cymatics`      | `cymatics.py`      | Cymatics pattern streaming          |

## Sockets of a paid plan

`/ws/cymatics` needs Premium, `/ws/ssgf` and `/ws/scpn` need Pro. Without
the plan the socket accepts, sends an `error` frame with the code
`membership_required`, the `feature` and its `minimum_tier`, and closes
with 1008; do not reconnect. `/ws/closedloop` stays open and refuses `start` of
the own loop. When the plan of a running loop ends, the loop stops, and the
next `ingest`, or `ingest_frame` on `/ws/devices`, is refused with the same
frame. `start` with `demo: true` is open. A frame `membership_unavailable`
with close code 1013 means that the plan could not be confirmed; try again
later.

## Number of sensor sockets

An account may hold 20 sockets of `/ws/devices`, `/ws/closedloop` and
`/ws/evs` open at a time, counted together. The web client opens at most two in a tab, and one
socket carries all sensors of its tab. One more socket receives this frame and
closes with 1013:

``` json
{"type": "error", "code": "socket_limit_reached", "limit": 20, "msg": "..."}
```

`msg` is a sentence for the person. A place is free again when a socket has
closed and its devices are disconnected. The server counts in its own process;
a deployment with several processes allows 20 in each.

## Compatibility sockets

The compatibility sockets retain settings by signed-in account and
optional client ID in the server process. Reconnecting with the same
account and ID reuses the state. Disconnecting does not delete it.
An account keeps 16 sessions of each kind. A further ID takes the place of
the session used longest ago, which starts anew when it is used again. A
message and a session may each hold at most 65536 bytes as JSON. A change
beyond that is refused, and the session stays as it was.

- `/ws/biometrics` and `/ws/simulate-biometrics` accept `update` or
  `biometric_update`. Simulation uses the ID `simulate` by default.
- `/ws/adaptation` accepts `sample` or `biometric_update` for the
  same readings. Both interfaces accept a `data` or `biometrics`
  object. Send `coherence` and `stress_index` as numbers from 0 to 1.
  An invalid value rejects the entire update.
- `/ws/audio` manages playback settings. For `play_chakra`, supply
  an integer ID or an integer string. Booleans and fractions are invalid.
- Each of these four paths also accepts a `/{client_id}` suffix.
  The literal `/ws/audio/sessions` and `/ws/connections` list counts
  of retained sessions for the caller, including disconnected sessions.

Readings and audio biofeedback require the separate `PUR-BIOMETRIC`
choice. Withdrawal drops the readings and derived adaptation but preserves
timing and audio settings.

Send a JSON text object with a string `action` or the legacy `type`.
All numbers must be finite, including nested settings. Malformed frames
return an error without closing the connection. Send `ping` to check
the connection or `status` to read the retained state.

## Handshake Origin

Authenticated endpoints refuse a browser handshake whose `Origin` header is not
one of the CORS origins the application admits (`FLUCTARA_CORS_ORIGINS`, or the
production defaults). The refusal closes with 1008 before any message, even when
the access cookie or `?token=` is valid. A client that sends no `Origin` header,
such as a native or server-side client, is not affected; it still needs a valid
token.

## /ws/closedloop

Streams closed-loop adaptation events from the `ClosedLoopCoordinator`. The coordinator manages a `ClosedLoopController` (Rust-backed) that adjusts entrainment parameters in real time based on biometric feedback.

### Actions

| Action    | Client sends                     | Server responds                                                                                                                                 |
|-----------|----------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------|
| `start`   | `{"action": "start"}`            | `{"type": "started"}` on success, or `{"type": "error", "msg": "Rust engine not available"}` if the native closed-loop engine cannot be loaded. |
| `start` (demonstration) | `{"action": "start", "demo": true}` | As `start`, but the connection now drives a separate demonstration loop of the account: `demo_ingest` feeds it, `ingest` is refused, and `status`, `history` and `stop` answer for it. A later plain `start` returns the connection to the own loop (since 2026-11-22). |
| `demo_ingest` | `{"action": "demo_ingest", "coherence": 0.8, "step": 1}` | Demonstration loops only: the server makes the step's R-R interval and a 300-sample EEG frame from `coherence` (0–1) and `step` (an integer from 1) — no other key — and answers like `ingest` data, with `source: "synthetic"` and the `rr_ms` it made. No reading is received, so no choice is needed. |
| `stop`    | `{"action": "stop"}`             | `{"type": "stopped"}`                                                                                                                           |
| `status`  | `{"action": "status"}`           | `{"type": "status", ...}` with coordinator state fields (running, iteration count, current parameters).                                         |
| `history` | `{"action": "history", "n": 20}` | `{"type": "history", "events": [...]}` with the last *n* adaptation events (default 20).                                                        |
| `ingest`  | `{"action": "ingest", "frame": {...}}` or `{"action": "ingest", "data": {...}}` | Validates canonical `fluctara.frame.v1` `SignalFrame` (or legacy `data` when `control_admission_off` is not latched), runs `ControlTrustGate` + `SensorBusRouter`, and returns `{"type": "ingested", ...}` when no rule fired or `{"type": "adaptation", "event": {...}}` (+ `{"type": "frequency_update", "target_hz": ...}` for finite `adjust_frequency:<hz>`). |
| `attach_kuramoto` | `{"action": "attach_kuramoto", "objective": "phase_synchronisation", "channel_bindings": [...]}` | Compiles and attaches a `CompiledKuramotoBridge` so Tier-1 sensor channels drive live $H_{ik}$ phase observations; answers `{"type": "kuramoto_attached", ...}`. |
| `unplug_sensor` | `{"action": "unplug_sensor", "stream_id": "ble.hr"}` | Detaches `stream_id` and zeroes bound Kuramoto observation slots (`{"type": "sensor_unplugged", ...}`). |
| `sensor_summary` | `{"action": "sensor_summary"}` | Returns `{"type": "sensor_summary", "data": {...}}` with active streams, Tier 1/2 states and Tier-3 `PLV`/`wPLI` pairs. |

A message that is not a JSON object, a `history` count outside 1–200, ingest data that is not an object or holds
more than 256 channels, 65 536 samples of a channel or 4 096 heart intervals, a
`demo` flag that is not a boolean, `demo_ingest` settings outside their ranges or outside a demonstration loop, or
`ingest` inside one is answered with `{"type": "error", "msg": ...}`; the socket stays open.

The server checks every `channel_bindings` entry before applying `attach_kuramoto`.
If any entry is invalid, it returns an error and keeps the previous bridge and
all channel settings. You can correct the request on the same socket. On success,
other connections sharing the coordinator see the bridge and the supplied bindings
together. Channels omitted from the request keep their settings.

The values of own-loop `ingest` `data` and every `frame` are heart or brain readings, so they need the explicit
`PUR-BIOMETRIC` choice (since 2026-11-22). Without it the socket answers `{"type": "error", "code":
"privacy_choice_required", "purpose": "PUR-BIOMETRIC", "reason": "<reason>"}` (where `<reason>` is the
`ProcessingGate` denial code — `missing_grant`, `withdrawn`, `expired`, `restricted`, or `objected`, matching REST
403 `privacy_choice_required`), takes nothing in, and stays open.
`ingest` with empty `data` and the demonstration loop need no choice.

## /ws/devices

Controls device connections (EEG headbands, HR monitors) and streams real-time data via the `DeviceOrchestrator`. Once a device is connected, the server pushes `eeg_data` frames continuously as they arrive from the device adapter.

Send one JSON object per text frame. Use a string `action` and a non-empty string
`device_id` for `disconnect`. Binary frames, malformed JSON and invalid command
fields produce an error reply. The connection stays open and existing devices keep
streaming. The `connect` action uses the same input checks as the REST device
endpoint, including a JSON boolean for `allow_unqualified_device`.

### Actions

| Action | Client sends | Server responds |
|---|---|---|
| `connect` | ``` text<br>{<br>  "action": "connect",<br>  "device_type": "synthetic_eeg",<br>  "serial_port": null,<br>  "mac_address": null,<br>  "eeg_frequency_hz": 10.0,<br>  "hr_bpm": 72<br>} | `{"type": "connected", ...}` with device ID and adapter info. After connection, the server begins pushing `{"type": "eeg_data", ...}` frames automatically. Returns `{"type": "error", "msg": "..."}` if the device type is unknown or connection fails. |
| `disconnect` | `{"action": "disconnect", "device_id": "dev_abc"}` | `{"type": "disconnected", "device_id": "dev_abc"}`. Returns `{"type": "error", "msg": "Not found: dev_abc"}` if the device is not connected. |
| `status` | `{"action": "status"}` | `{"type": "status", ...}` with connected device list, adapter states, and queue depth. |
| `ingest_frame` | `{"action": "ingest_frame", "frame": {...}}` | Validates a canonical `fluctara.frame.v1` `SignalFrame` (`1–4000 Hz`), runs `AcquisitionMonitor` + `ControlTrustGate` + `SensorBusRouter` (an invalid channel that the loop does not read switches off only itself), and responds with `{"type": "frame_ingested", "admitted": ..., "projection": ..., "adaptation": ...}`. |
| `configure_sensor_bus` | `{"action": "configure_sensor_bus", "stream_id": "...", "channel_index": 0, ...}` | Configures per-channel phase-estimator mode, centre frequency, transport latency/jitter, and optional Kuramoto `obs_idx` (`{"type": "sensor_bus_configured", ...}`). |
| `unplug_sensor_stream` | `{"action": "unplug_sensor_stream", "stream_id": "..."}` | Hot-unplugs `stream_id` and zeroes bound Kuramoto observation slots (`{"type": "sensor_stream_unplugged", ...}`). |
| `sensor_bus_summary` | `{"action": "sensor_bus_summary"}` | Returns `{"type": "sensor_bus_summary", "data": {...}}` with active streams and Tier-3 empirical shrinkage pairs. |

The `device_type` value must be a valid `DeviceType` enum member (e.g., `synthetic_eeg`, `muse_2`, `neurosity_crown`, `polar_h10`). The `eeg_frequency_hz` and `hr_bpm` fields are only used with synthetic device types for test/demo purposes.

Connecting a physical device (`device_type` other than `synthetic_eeg` or `synthetic_hr`) requires the explicit `PUR-DEVICE` choice (since 2026-11-25); without it the socket answers `{"type": "error", "code": "privacy_choice_required", "purpose": "PUR-DEVICE", "reason": "<reason>"}` (carrying the `ProcessingGate` denial code: `missing_grant`, `withdrawn`, `expired`, `restricted`, or `objected`) and stays open, and withdrawing `PUR-DEVICE` disconnects physical connections held by both the REST and WebSocket device managers (check-then-connect is non-atomic as on REST, and withdrawal disconnects established physical connections). Every `ingest_frame` payload targets the account's own closed-loop coordinator and requires the explicit `PUR-BIOMETRIC` choice regardless of client-supplied `frame.source.simulated` (since 2026-11-25); without it the socket answers `{"type": "error", "code": "privacy_choice_required", "purpose": "PUR-BIOMETRIC", "reason": "<reason>"}` with the same gate denial code, updates nothing, and stays open (matching `/ws/closedloop`). Server-generated synthetic devices (`synthetic_eeg`, `synthetic_hr`) need no `PUR-DEVICE` choice.

### Limits on sensor streams

The loop of an account follows the frames of up to 128 stream names and projects up to 64 streams at a time. A frame
beyond either number, over this socket or `/ws/closedloop`, is answered with `{"type": "error", "msg": "sensor stream
name capacity (128) exhausted"}` or `{"type": "error", "msg": "sensor projector stream capacity (64) exhausted"}`. The
socket stays open and the streams that are known already go on. Unplugging a stream makes room among the 64, not among
the names, so give a sensor the same `stream_id` each time.

### Server-pushed frames

Once a device is connected, the server continuously pushes data frames:

``` json
{
  "type": "eeg_data",
  "device_id": "dev_abc",
  "timestamp": 1711382400.123,
  "channels": [0.12, -0.34, 0.56, 0.78],
  "sample_rate": 256
}
```

## /ws/entrainment

Streams real-time protocol phase updates from the `ProtocolRunner`. Used to drive the session player UI with live phase transitions, progress, and audio parameter snapshots.

### Actions

| Action | Client sends | Server responds |
|---|---|---|
| `start` | `{"action": "start", "protocol_id": "instant_calm"}` | ``` text<br>{<br>  "type": "started",<br>  "protocol_id": "instant_calm",<br>  "name": "Instant Calm",<br>  "duration_s": 600,<br>  "snapshot": {...}<br>} |
| `tick` | `{"action": "tick", "dt_s": 0.5}` | ``` text<br>{<br>  "type": "phase_update",<br>  "state": "running",<br>  "progress": 0.42,<br>  "phase_name": "theta_descent",<br>  "snapshot": {...}<br>} |
| `pause` | `{"action": "pause"}` | `{"type": "paused"}` |
| `resume` | `{"action": "resume"}` | `{"type": "resumed"}` |
| `stop` | `{"action": "stop"}` | `{"type": "stopped", "state": "idle"}` |
| `snapshot` | `{"action": "snapshot"}` | Same as `tick` response (`phase_update`) but without advancing the clock. Returns the current state and audio parameters. |

All actions except `start` return `{"type": "error", "msg": "no active session"}` if no protocol is running, except `stop`, which is idempotent and returns the `idle` state. `start` requires a string `protocol_id` and reports unknown protocols as errors. `tick` accepts only a finite, positive numeric `dt_s`; omitted `protocol_id` and `dt_s` values default to `instant_calm` and `0.5`. Non-object messages are rejected without terminating the connection.

## /ws/evs

Real-time Entrainment Verification Scoring. The client streams EEG voltage samples; the server computes running EVS metrics (spectral power ratio, phase-locking value, temporal stability) and emits periodic snapshots.

For the theory behind EVS, see [EVS — Entrainment Verification Score](../theory/evs.md).

The voltages of `baseline_data` and `samples` are EEG readings, so both need the explicit `PUR-BIOMETRIC` choice (since 2026-11-21). Without it the socket answers `{"type": "error", "code": "privacy_choice_required", "purpose": "PUR-BIOMETRIC", "reason": "<reason>"}` (carrying the `ProcessingGate` denial code: `missing_grant`, `withdrawn`, `expired`, `restricted`, or `objected`), drops the connection's scorer with every voltage it already holds, and stays open. Withdrawing the choice drops the scorer of every open `/ws/evs` socket of the account at once, so a following `baseline_finalize` or `stop` answers `not configured`.

Every number of a frame has a range, and a frame outside it is answered with an error that names the field; see [the ranges](evs.md#websocket).

### Actions

| Action | Client sends | Server responds |
|---|---|---|
| `configure` | <div id="cb1" class="sourceCode"><br>``` sourceCode<br>{<br>  "action": "configure",<br>  "sample_rate": 256.0,<br>  "window_seconds": 5.0,<br>  "update_interval_ms": 500,<br>  "target_hz": 10.0<br>}<br></div> | `{"type": "configured", "target_hz": 10.0, "sample_rate": 256.0}` (`sample_rate` in 64–4 096 Hz is required; omitted rate or `baseline_start`/`start` before `configure` returns `code: "sample_rate_required"`, invalid rate returns `code: "invalid_sample_rate"`) |
| `baseline_start` | `{"action": "baseline_start"}` | `{"type": "baseline_started"}` |
| `baseline_data` | `{"action": "baseline_data", "voltages": [0.1, -0.2, ...]}` | `{"type": "baseline_data_received", "count": 256}` |
| `baseline_finalize` | `{"action": "baseline_finalize"}` | `{"type": "baseline_finalized", "baseline": {...}}` with the computed baseline power spectrum. |
| `start` | `{"action": "start", "target_hz": 10.0}` | `{"type": "session_started"}` |
| `samples` | `{"action": "samples", "voltages": [0.1, -0.2, ...]}` | One or more `{"type": "evs_snapshot", "data": {...}}` followed by `{"type": "batch_complete", "snapshots": N, "samples": M}` |
| `stop` | `{"action": "stop"}` | `{"type": "session_summary", "data": {...}}` with aggregate EVS metrics for the completed session. |
| `reset` | `{"action": "reset"}` | `{"type": "reset"}` |

### EVS snapshot data

Each `evs_snapshot` contains the metrics computed over the most recent analysis window:

``` text
{
  "type": "evs_snapshot",
  "data": {
    "evs_score": 0.73,
    "spectral_ratio": 0.81,
    "plv": 0.65,
    "temporal_stability": 0.74,
    "target_hz": 10.0,
    "dominant_hz": 10.2,
    "window_start": 45.0,
    "window_end": 50.0
  }
}
```

## /ws/orchestrator

The autonomous session orchestrator manages the full lifecycle of an entrainment session: baseline measurement, protocol execution with closed-loop adaptation, and cooldown. It coordinates the entrainment engine, device manager, and closed-loop controller.

### Actions

| Action | Client sends | Server responds |
|---|---|---|
| `start` | <div id="cb1" class="sourceCode"><br>``` sourceCode<br>{<br>  "action": "start",<br>  "goal": "focus",<br>  "protocol_id": "gamma_40hz",<br>  "device_type": "synthetic_eeg",<br>  "baseline_duration_s": 30.0,<br>  "target_duration_s": 600.0,<br>  "cooldown_s": 30.0<br>}<br></div> | `{"type": "session_started", ...}` with session ID, resolved protocol, and initial state. Returns `{"type": "error", "msg": "..."}` if configuration is invalid. |
| `abort` | `{"action": "abort"}` | `{"type": "session_aborted", ...}` with partial session summary. |
| `status` | `{"action": "status"}` | `{"type": "status", ...}` with current orchestrator state (`idle`, `baseline`, `running`, `cooldown`, `complete`), progress, and active phase. |
| `telemetry` | `{"action": "telemetry", "n": 50}` | `{"type": "telemetry", "events": [...]}` with the last *n* orchestrator events (phase transitions, adaptation events, biometric summaries). `n` is an integer from 1 to 200 (default 50); anything else answers an error frame. |
| `tick` | `{"action": "tick", "data": {...}}` | `{"type": "tick_result", ...}` with the event produced by advancing the orchestrator one step. The `data` field carries biometric readings for closed-loop processing, so a tick with data needs the `PUR-BIOMETRIC` choice (the `privacy_choice_required` error frame without it). If no event is produced, returns `{"type": "tick_result", "state": "<current_state>"}`. A `data` that is not an object answers an error frame. |

Supported `goal` values: `relax`, `focus`, `sleep`, `meditate`, `create`, `flow`.

## /ws/scpn

Real-time UPDE (Universal Phase Dynamics Equation) evolution streaming. The client initializes an SCPN bridge, then steps the simulation forward and receives phase snapshots and audio parameter mappings.

The classic `init` command requires `fluctara_engine` on the server.
On success the server sends `initialized`. Without the extension
it sends `type` equal to `error`, `code` equal to
`scpn_engine_unavailable` and an explanation in `msg`. Display the
message and stop the simulation controls. The server keeps the socket
open and leaves any active compiled programme in place.

For the theory behind SCPN, see [SCPN — Self-Consistent Phenomenological Network](../theory/scpn.md).

### Actions

| Action | Client sends | Server responds |
|---|---|---|
| `init` | `{"action": "init", "dt": 0.01, "field_pressure": 0.1, "noise_amplitude": 0.05}` | `{"type": "initialized"}` on success. |
| `step` | `{"action": "step", "n_steps": 10}` | `upde_snapshot` with the 16 phases under `data.theta`, then `audio_mapping` with the current sound parameters. |
| `run` | `{"action": "run", "n_steps": 100, "emit_every": 10}` | Multiple `{"type": "upde_snapshot", "data": {...}}` messages emitted every `emit_every` steps, followed by a final `{"type": "run_complete", "total_steps": 100, "audio_mapping": {...}}`. |
| `sec` | `{"action": "sec", "dt": 0.01}` | `{"type": "sec_snapshot", "data": {...}}` with the SEC functional and its change between evaluations. |
| `audio` | `{"action": "audio"}` | `{"type": "audio_mapping", "data": {...}}` with the current SCPN-to-audio parameter mapping. |
| `reset` | `{"action": "reset"}` | `{"type": "reset"}` |

For classic `step` requests, read `upde_snapshot` followed by
`audio_mapping`. Read the extra topology reply only when requested.
For `run`, read snapshots until `run_complete`. The final frame
contains `audio_mapping`. A compiled programme sends
`compiled_snapshot` in place of `upde_snapshot`. If any operation
returns `error`, handle `msg` before waiting for more frames.

### UPDE snapshot data

The classic snapshot has four fields under `data`.

- `theta` holds 16 layer angles in radians.
- `t` measures elapsed simulation time in seconds.
- `r_global` gives the Kuramoto order parameter from zero to one.
- `step_count` counts integration steps, including earlier advances.

Each `run` snapshot covers at most `emit_every` steps. The final
batch can be shorter. Send `step`, `run`, `sec` or `audio`
only after a successful `init` or `compile`. On a fresh socket
without a solver these actions return `error` with `msg` equal
to `not initialized`.

## /ws/ssgf

The Spectral Sampling Gradient Field streams an experimental compiled 16-layer
simulation. PGBO means Phase–Geometry Bridge Operator. Logs expose spectral,
coherence and cost observables; no Ricci curvature, geodesic data or phase vector
is included in this protocol. See [SSGF theory, units and lifetime](../theory/ssgf.md).

### Actions

| Action | Client sends | Server responds |
|---|---|---|
| `init` | `{"action":"init","n":16,"lr_z":0.01,"n_micro":10,"noise_amp":0.02,"pgbo_enabled":true,"seed":42}` | `initialized` with `r_global` and `step_count: 0`. |
| `step` | `{"action":"step","n_outer":5}` | Five `ssgf_step_log` frames, followed by `step_complete` with `steps: 5` and the same advancement's `audio_mapping`. |
| `audio` | `{"action":"audio"}` | `audio_mapping` with all seventeen native fields under `data`. |
| `reset` | `{"action":"reset"}` | `{"type":"reset"}`; further step/audio actions require a new init. |

Each authenticated connection owns its own transient engine; it shares neither
another connection nor the account's REST geometry. Reconnect starts without
initialisation. The shared access-cookie/query-token authentication checks
expiry at upgrade, and the account epoch guard stops stale sessions on input/output.

Initialisation permits only `n:16`, finite `lr_z`/`noise_amp` from 0 to 1,
integer `n_micro` from 1 to 100, a boolean `pgbo_enabled`, and an unsigned 64-bit
integer seed. JSON types are strict; unsupported fields/actions are refused.
`n_outer` is an integer from 1 to 100, default 1. At most 200 cumulative outer
cycles run per initialised geometry. A request exceeding the remaining allowance
runs no cycles. Reset/reinit releases its previous retained native log.

### Deliberate error frames

Errors use `{"type":"error","code":"...","msg":"..."}`. Messages are authored
constants, without request or exception interpolation. `invalid_request` means
an invalid JSON command/type/parameter; `not_initialized` means init is required;
`session_limit` requires smaller work or a fresh geometry; `native_unavailable`
means the actual compiled engine must be installed. These refusals preserve valid
geometry, including a rejected reinit. Unexpected exceptions use the framework's
generic failed-connection handling and are not formatted into a frame.

### Step log example

One actual first outer-cycle projection for the default seed 42 follows. Values
depend on the configuration and kernel revision; `step` is zero-based. All
numerical observables in this twelve-field log are dimensionless model values.

```json
{
  "type": "ssgf_step_log",
  "data": {
    "step": 0,
    "r_global": 0.27956167129398213,
    "fiedler_value": 0.9928209390218301,
    "spectral_gap": 0.9904766609085377,
    "u_total": 1.857764406334602,
    "c_micro": 0.7204383287060179,
    "gate_open": false,
    "refusal": false,
    "tcbo_p_h1": 0.0,
    "tcbo_gate_open": false,
    "pgbo_u_norm": 0.0,
    "pgbo_h_frob": 0.0
  }
}
```

The completion/audio projection contains `r_global`, `entrainment_intensity`,
`beat_hz`, `pulse_hz`, `spatial_angle_deg`, `brainwave_band`, `fiedler_stability`,
`spectral_gap`, `geometry_density`, `l16_gate_open`, `l16_refusal`, `tcbo_p_h1`,
`tcbo_gate_open`, `pgbo_u_norm`, `pgbo_h_frob`, `high_coherence_mode` and
`coherence_boost_factor`. Frequency fields use Hz and the angle uses degrees;
other numbers/flags represent the simulation, not measured biological effects.

## /ws/notifications

Authenticated clients can read and update their durable inbox. Subscribe to receive live notifications on the connection. The server sends live events to the account's subscriptions on its own worker and relays them to other workers when Redis is configured.

A notification's `context` and the `metadata` of a direct send must
contain only finite numbers, including in nested objects and lists.
The socket returns an `error` frame and stays open. The v1 and v3
HTTP send routes return 422. No notification is stored or delivered
on refusal. In earlier messages each non-finite number is read as
`null` without changing the stored record or its other fields.

The socket and REST API share the same database inbox, alert rules and
preferences. For direct sends and alerts, `NotificationCenter` renders the
message without adding it to its local inbox. Enabled channels and muted
categories filter each record's channel metadata. Quiet hours and digest
frequency are stored as configuration.

### Actions

| Action | Client sends | Server responds |
|---|---|---|
| `subscribe` | `{"action": "subscribe", "user_id": "u1"}` | `{"type": "subscribed", "user_id": "u1", "unread_count": 3}`. Registers this connection for live notifications to the authenticated account. A different `user_id` returns an error frame. |
| `list` | `{"action": "list", "limit": 50, "status": "delivered"}` | `{"type": "notifications", "items": [...]}`. Returns up to `limit` notifications (an integer from 1 to 200, default 50), optionally filtered by status (`delivered`, `read`, `dismissed`); another `limit`, or a `status` that is not a string, answers an error frame. |
| `send` | `{"action": "send", "template_id": "system_alert", "target_user_id": "u1", "context": {"alert_title": "Test", "alert_body": "Hello"}}` | Persists the notification, broadcasts `{"type": "notification", "data": {...}}` to the account's subscribed connections and returns `{"type": "sent", "notification_id": "abc123"}`. Omit `target_user_id` to use the authenticated account. A different target returns an error frame. Because `context` is stored as the notification's metadata, any key named like a body reading at any depth (`heart_rate`, `HRV`, a `pulse` inside a list …) needs the explicit `PUR-BIOMETRIC` choice; without it the socket answers `{"type": "error", "code": "privacy_choice_required", "purpose": "PUR-BIOMETRIC", "reason": "<reason>"}` (carrying the `ProcessingGate` denial code such as `missing_grant`, `withdrawn`, `expired`, `restricted`, or `objected`), stores nothing, and stays open (since 2026-11-24). |
| `mark_read` | `{"action": "mark_read", "notification_id": "abc123"}` | `{"type": "marked_read", "ok": true}` |
| `mark_all_read` | `{"action": "mark_all_read"}` | `{"type": "all_read", "count": 5}` with the number of notifications transitioned from `delivered` to `read`. |
| `dismiss` | `{"action": "dismiss", "notification_id": "abc123"}` | `{"type": "dismissed", "ok": true}` |
| `stats` | `{"action": "stats"}` | `{"type": "stats", "total": 12, "unread": 3, "read": 7, "dismissed": 2}` |
| `evaluate_rules` | `{"action": "evaluate_rules", "metrics": {"evs": 0.85}}` | Evaluates alert rules against the provided finite numeric metrics (JSON booleans and non-finite values are ignored). Fires matching rules (respecting cooldowns) and broadcasts resulting notifications. Returns `{"type": "rules_evaluated", "fired_count": 1}`. Any metric key named like a body reading (`hrv_rmssd`, `Heart_Rate`, `hr`, … at any depth) needs the explicit `PUR-BIOMETRIC` choice; without it the socket answers the `privacy_choice_required` error frame, fires nothing, and stays open (since 2026-11-24). |

Built-in notification templates: `session_complete`, `evs_milestone`, `device_disconnect`, `system_alert`.

## /ws/group

Real-time group session synchronisation. Multiple clients join a shared room, start synchronised entrainment sessions, exchange EVS scores, and chat. The host creates the room and controls session start/end.

The host can end a waiting, active or paused room. The first completion
sets `ended_at`. Retrying the end request keeps the original timestamp
and returns the latest room state, including any later check-ins visible
to the host. If the host leaves first, that departure sets the end time.
The REST and WebSocket routes share the same stored room.

Participants can join until the room ends, subject to capacity and
invitation rules. Each participant controls score sharing. A group
average requires at least three sharers and follows the release rules below.

An EVS score is computed from EEG, so `evs_update` needs the explicit `PUR-BIOMETRIC` choice (since 2026-11-22). Without it the socket answers `{"type": "error", "code": "privacy_choice_required", "purpose": "PUR-BIOMETRIC", "reason": "<reason>"}` (carrying the `ProcessingGate` denial code: `missing_grant`, `withdrawn`, `expired`, `restricted`, or `objected`), stores and broadcasts nothing, and stays open. Withdrawing the choice clears the account's score and sharing choice in every room it belongs to; membership and display name stay.

A score or a wider sharing choice belongs to the biometric decision in force
when the server accepted the request. Both the room socket and the REST
sharing route check that decision again on each write attempt. Withdrawal
also invalidates a pending first score when the seat was still empty. If
a newer grant replaces the decision before the write, the server refuses
the old request with `privacy_choice_required` and reason `choice_changed`.
Submit a new request only after confirming your current choice. Switching
to `none` remains available without a grant.

**Who sees a score (since 2026-11-22).** Each participant chooses with the `share` action (or `POST /api/v1/sessions/group/rooms/{room_id}/share`) whom their own score goes to: `none` (the default — nobody else), `aggregate` (only into the group average), `host` (the host) or `room` (every member). Anything but `none` needs the same choice. A score is a number from 0 to 100 (the session EVS scale); anything else answers `{"type": "error", "msg": "evs_score must be a number from 0 to 100"}` and stores nothing. An `evs_update` reaches the sender and whom they share with; the other members get `{"type": "group_update", "group_avg": …}` instead, only when the sender's score counts towards the average, meets a band the room was not told of yet (whoever released it — a read, a share change or a private member's score), and there is an average for them — an update from a participant who shares with nobody reaches nobody else, and nobody is told of each update. The **group average** is taken over the participants who share at all and have a score, exists from **three** of them, and is withheld from a viewer for whom exactly one of those scores is hidden (the viewer could otherwise subtract the scores they see and read that one off). **Since 2026-11-23 it is never exact:** it is released at most once per 30-second tick of the server clock, rounded to 5 points (62.4 → 60, 62.5 → 65), and after any change in who shares or with whom, one whole tick passes before the new set's first band. A band that covered a score no longer shared (its owner left, chose `none` or withdrew the choice) is dropped at once; a band is also withheld while fewer than three share now, or when exactly one sharer is hidden from the viewer either among those sharing now or in the set the band was released over. A read releases a band that is due, so no event is needed. The same rules apply to `status` (each member's roster: a score only where shared, the viewer's own `share`), `session_ended` and the REST room read and `GET …/rooms/{room_id}/evs`. Scores never cross the Redis backplane: other workers receive a score-free signal and read the room themselves.

**Self-report (since 2026-11-23).** A participant may also say how they feel: `calm` and `alert`, whole numbers from 1 to 5, during the session (`feeling`, not after the end) and in a check-in (`POST /api/v1/sessions/group/rooms/{room_id}/checkin` with `calm`, `alert` and a `note` of at most 280 characters once trimmed; while the room runs, is paused or after it ended; a waiting room answers `{"checked_in": false}`). This is not scored from a body signal, so it needs no biometric choice and a withdrawal of that choice leaves it alone. It has its **own** scope, `self_report_share` (`none` by default, `aggregate`, `host`, `room`; socket action `self_report_share` or `POST …/rooms/{room_id}/self-report-share`): calm and alert reach whom it says, exactly like a score; the **note** reaches only its writer and — under `host` or `room` — the host, never other members and never an aggregate. Calm and alert averages follow the score's rules (three sharers, the one-hidden rule, a 30-second tick, one whole tick after a change) in **0.5-point** bands: `status` carries `group_calm` and `group_alert`; a report reaches whom it is shared with as `{"type": "feeling_update", "user_id": …, "calm": …, "alert": …, "group_calm": …, "group_alert": …}`, the others get `{"type": "group_feeling", "group_calm": …, "group_alert": …}` only when a sharer's report of that value meets a band the room was not told of yet. A check-in with only a note tells no socket that it was written. Rosters (`status`, the REST room read) carry `calm`, `alert` and `note` where visible (else `null`), and the viewer's own row its `self_report_share`. Leaving gives the self-report up with the seat. **Synchrony (since 2026-11-23).** How together the room is: while a participant shares their score (any scope but `none`), each tick's last score enters a ring of their last ten ticks (shown to nobody else — only the participant's own data export holds it; cleared at once when they choose `none`, withdraw the biometric choice or leave). The **synchrony index** is the mean Pearson correlation of every pair of sharers over the ticks both have (at least six, neither series flat); only sharers in such a pair take part, and only they count for the one-hidden rule. It is released like the average — from three sharers taking part, under the one-hidden rule, a whole tick after the set changes — in tenths from −1 to 1: `group_sync` in `status` and in the host's responses, and `{"type": "group_sync", "group_sync": …}` to the viewers who may have it when a sharer's score meets a band the room was not told of yet. It appears after about three to four minutes of shared scores. **History and deletion (since 2026-11-23).** `GET /api/v1/sessions/group/history` lists the ended rooms the caller hosted or sits in, newest first: protocol, start, end, member count, the caller's own seat (or `null` for a host without one) and the bands the caller may receive now, from the room's live state — never another member's values. Rooms stay until their **host deletes** them (owner decision 2026-11-23): `DELETE …/rooms/{room_id}` (host only; a waiting or ended room — end a running one first) removes the room whole with its join code and invitations, answers `{"deleted": true}` (else `false`) and tells connected members `{"type": "room_deleted", "room_id": …}`. A member removes their own part of an ended room with `POST …/rooms/{room_id}/leave`; it then leaves their history. The host reads the room's responses in one place with `GET …/rooms/{room_id}/responses` (host only; anyone else gets the not-found body): every participant as shared with the host — score, calm, alert and note where the host may see them, else `null` — the released `group_avg`, `group_sync`, `group_calm` and `group_alert` (a read releases a band that is due) and the room's status and timing; the latest values only.

### Actions

`create` accepts a text `protocol_id` or `null`. A chat message needs non-empty
`text` of type string. A bad value returns an error to the sender and leaves the
room unchanged. Older rooms with a non-text protocol show `null` until the host
sets a protocol. A `ping` with a `t0` outside the finite range of a double still
gets a `pong` with `t0` set to `null`.

| Action | Client sends | Server responds |
|---|---|---|
| `create` | <div id="cb1" class="sourceCode"><br>```sourceCode<br>{<br>  "action": "create",<br>  "user_id": "host1",<br>  "protocol_id": "alpha",<br>  "max_participants": 10,<br>  "display_name": "Host"<br>}<br></div> | `{"type": "room_created", "room_id": "abc123", "protocol_id": "alpha", "max_participants": 10}`. The host is automatically added as a participant. |
| `join` | <div id="cb2" class="sourceCode"><br>``` sourceCode<br>{<br>  "action": "join",<br>  "user_id": "u2",<br>  "room_id": "abc123",<br>  "display_name": "Alice"<br>}<br></div> | `{"type": "joined", "room_id": "abc123"}` to the joiner. Broadcasts `{"type": "participant_joined", "user_id": "u2", "display_name": "Alice"}` to all other room members. |
| `start` | `{"action": "start", "lead_seconds": 5}` | Host only, on a waiting room; `lead_seconds` 2–30 (default 5). Every member gets `{"type": "session_started", "room_id": …, "protocol_id": …, "server_ms": …, "starts_at_ms": …, "countdown_ms": …, "position_ms": 0, "paused_ms": 0, "paused_at_ms": null}`: playback begins at `starts_at_ms` on the server clock. The same timing fields come with `joined` (which also carries the room's `status`), `status` and the pause frames, so a late joiner starts at `position_ms` — or waits while `paused_at_ms` is set. A pause during the countdown holds it and moves `starts_at_ms` later by the pause; a pause after playback began adds to `paused_ms`. Also `POST …/rooms/{room_id}/start` with `{"lead_seconds": …}`. |
| `ping` | `{"action": "ping", "t0": 1795385396000}` | `{"type": "pong", "t0": …, "server_ms": …}`: with the client's send and receive times, an NTP-style estimate of the offset to the server clock. Works outside a room too. |
| `create` with visibility | `{"action": "create", "visibility": "friends"}` | `invite` (default) or `friends`. A `friends` room is listed to the host's friends — the friendship both accounts asked for in `/api/v1/gamification/friends` — under `GET /api/v1/sessions/group/rooms/friends` (room id, host, protocol, status, visibility, seats left; never the code or the roster). The host invites a friend with `POST …/rooms/{room_id}/invite {"friend_id": …}` (current friends only, a room that has not ended, at most `max_participants` invitations); the invited account lists it under `GET …/rooms/invitations`. A room id alone is not a key: `join` by id admits only members, invited current friends of the host, and — for a `friends` room — any current friend of the host; anyone else joins with the join code the host gives them. Ending the friendship takes back the invitations between the two at once (a later friendship does not bring them back) and the way in by id; whoever is already in the room stays. Taking the seat uses the invitation up at once; a friend already seated is not invited. A member already seated in a room that has not ended sends `join` with `room_id` again after a dropped socket and gets `joined` with the room's `status` and timing (`POST …/rooms/{room_id}/join` answers `{"joined": true}`). |
| `share` | `{"action": "share", "share": "aggregate"}` | `{"type": "share_set", "share": "aggregate"}` to the caller. `none`, `aggregate`, `host` or `room`; anything but `none` needs the `PUR-BIOMETRIC` choice. |
| `self_report_share` | `{"action": "self_report_share", "share": "host"}` | `{"type": "self_report_share_set", "share": "host"}` to the caller. `none`, `aggregate`, `host` or `room`; no biometric choice needed. |
| `feeling` | `{"action": "feeling", "calm": 4, "alert": 2}` | Either may be left out; whole numbers from 1 to 5 (else an error naming the rule). `feeling_update` to the sender and whom they share self-report with, `group_feeling` to the others when a band is announced (see *Self-report* above). After the end: `{"type": "error", "msg": "the room has ended"}`. |
| `adapt` | `{"action": "adapt", "protocol_id": "focus", "intensity": 0.9, "lead_seconds": 5}` | Host only, while the room runs or is paused; at least one of `protocol_id` (non-empty) and `intensity` (0.5–1.5; 1.0 is as made). A new protocol restarts playback from its beginning `lead_seconds` (2–30, default 5) from now with no paused time carried over — a paused room stays paused and counts down once resumed; an intensity alone keeps playback where it is. Every member gets `{"type": "session_adapted", "room_id": …, "status": …, "protocol_id": …, "intensity": …, …timing}`; `joined` and `status` carry `protocol_id` and `intensity` for late joiners. Others: `{"type": "error", "msg": "only the host can adapt a running room"}`. Also `POST …/rooms/{room_id}/adapt` (`{"adapted": true, …}`, `false` for anyone else or a room not running; 422 for a bad body). |
| `delete` | `{"action": "delete"}` | Host only, a waiting or ended room (end a running one first): deletes it whole — seats, scores, self-report, notes, its join code and invitations. Every connected member gets `{"type": "room_deleted", "room_id": …}` and no socket stays in the room. Others: `{"type": "error", "msg": "only the host can delete a waiting or ended room"}`. Also `DELETE …/rooms/{room_id}`. |
| `evs_update` | `{"action": "evs_update", "evs_score": 75}` | To the sender and whom they share with (the others get `group_update` when it meets a band the room was not told of yet and they may have it); `group_avg` is the viewer's released band:<br><div id="cb3" class="sourceCode"><br>```sourceCode<br>{<br>  "type": "evs_update",<br>  "user_id": "u2",<br>  "evs_score": 75,<br>  "group_avg": 70<br>}<br></div> |
| `chat` | `{"action": "chat", "text": "Great session!"}` | Broadcasts `{"type": "chat", "user_id": "u2", "text": "Great session!"}` to all room members. |
| `status` | `{"action": "status"}` | <div id="cb4" class="sourceCode"><br>``` sourceCode<br>{<br>  "type": "room_status",<br>  "room_id": "abc123",<br>  "status": "active",<br>  "participants": [<br>    {"user_id": "host1", "display_name": "Host", "evs_score": 68},<br>    {"user_id": "u2", "display_name": "Alice", "evs_score": 75}<br>  ],<br>  "group_avg": 70<br>}<br></div> |
| `end` | `{"action": "end"}` | Host only (others: `{"type": "error", "msg": "only the host can end the room; leave instead"}`). Every member gets `{"type": "session_ended", "room_id": "abc123", "group_avg": …}` with their own average. Also `POST /api/v1/sessions/group/rooms/{room_id}/end`. |
| `leave` | `{"action": "leave"}` | `{"type": "left", "room_id": "abc123"}` to the caller, whose seat, score and sharing choice go; the others get `{"type": "participant_left", "user_id": …, "left": true}`. When the host leaves a room that has not ended, the room ends: the others get `session_ended` with `"reason": "host_left"`. A dropped socket is not a leave. Also `POST …/rooms/{room_id}/leave`. |
| `join` by code | `{"action": "join", "code": "k7xq2m", "display_name": "Alice"}` | Joins the room behind the code (any letter case); `{"type": "joined", "room_id": …}`. Unknown, ended and full codes all answer `{"type": "error", "msg": "cannot join room"}`; after ten failed codes in ten minutes, `too many attempts; try later`. The host's `room_created` carries the `join_code`; nobody else sees it. Also `POST /api/v1/sessions/group/rooms/join` (429 when locked out). |
| `pause` / `resume` | `{"action": "pause"}` | Host only, on a running / paused room. Every member gets `{"type": "session_paused"` (or `"session_resumed"`)`, "room_id": …, "paused_ms": …, "position_ms": …}`; the paused time is not counted in `position_ms`, which `status` also reports. Also `POST …/rooms/{room_id}/pause` and `…/resume`. |

When a participant disconnects, `{"type": "participant_left", "user_id": "..."}` is broadcast to remaining room members. That frame reports presence only: the seat stays and the room does not end. An explicit `leave` sends the same type with `"left": true`; after it, the account's socket — on any worker — receives nothing more from the room, and its `status`, `chat` and other room actions answer `not in a room`.

**Two tabs on one worker.** If the same account opens a second connection
to the same room on a worker, that connection receives the room's broadcasts.
Closing the older tab leaves the new connection subscribed. It does not tell
the other members that the account has left.

**Per-room sharding, backpressure & reconnect.** Multi-worker fan-out publishes room events on per-room Redis channels (`fluctara:ws:room:<room_id>`) so workers subscribe only to rooms with local sockets; when Redis drops, the listener reconnects with bounded exponential backoff and automatically re-subscribes the base channel and every active room. Each connection writes through a bounded send queue (64 frames by default, drop-oldest under backpressure with an in-process drop counter and per-frame write timeout) with pre-encoded room broadcasts so a slow client cannot stall other room members, and synchronous room database work runs off the asyncio event loop on a dedicated dialect-sized worker pool (serialised on SQLite, bounded pool on PostgreSQL).

## /ws/cymatics

The six actions are `configure`, `chladni`, `faraday`, `lissajous`, `oscilloscope`
and `spectrum`. See [Cymatics studies](cymatics.md) for the complete shared
input/model contract, result fields, limits and recovery behaviour.

| Action | Valid example |
|---|---|
| `configure` | `{"action":"configure","resolution":128}` |
| `chladni` | `{"action":"chladni","m":3,"n":5,"frequency":440.0}` |
| `faraday` | `{"action":"faraday","frequency":80.0,"amplitude":0.8,"viscosity":0.1}` |
| `lissajous` | `{"action":"lissajous","freq_x":3.0,"freq_y":4.0,"phase":0.0,"n_points":1000}` |
| `oscilloscope` | `{"action":"oscilloscope","frequencies":[10.0],"sample_rate":256,"duration_ms":1000.0}` |
| `spectrum` | `{"action":"spectrum","frequencies":[10.0,20.0],"sample_rate":256}` |

Configuration is connection-local, default 128. Grid actions can override it for
one request. Results identify `fluctara.cymatics.v2` and their implementation;
trace/spectrum disclose supplied versus generated sources. Missing spectrum
input refuses; explicit silence has no peak. Fixed errors leave valid
configuration usable. Text JSON is bounded to 8 MiB and a longer message closes
with 1009. Expired access closes with 4401 when the next message arrives, and with
1008 when it ends during a study; a revoked session closes with 1008. No caller
input or exception text is reflected.

## Connection Example

Open an authenticated `websockets` connection to `/ws/scpn` with
Pro access. Pass it to `samples, audio = await run_scpn(ws)`.
The last value of `samples[-1]["step_count"]` should be 100.
The function stops on an error frame, including a request for
membership or a missing native engine.

``` python
import json


async def run_scpn(ws):
    """Collect ten native snapshots and the final audio mapping."""
    await ws.send(json.dumps({"action": "init", "dt": 0.01}))
    reply = json.loads(await ws.recv())
    if reply != {"type": "initialized"}:
        raise RuntimeError(reply.get("msg", reply["type"]))

    await ws.send(json.dumps({"action": "run", "n_steps": 100, "emit_every": 10}))
    samples = []
    while True:
        frame = json.loads(await ws.recv())
        if frame["type"] == "run_complete":
            return samples, frame["audio_mapping"]
        if frame["type"] != "upde_snapshot":
            raise RuntimeError(frame.get("msg", frame["type"]))
        samples.append(frame["data"])
```
