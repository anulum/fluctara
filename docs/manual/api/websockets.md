# WebSocket Endpoints

Fluctara exposes 10 WebSocket endpoints for real-time streaming. All endpoints follow the same connection pattern:

1.  Client opens a WebSocket connection to the endpoint path.
2.  Server calls `accept()` on the connection.
3.  Client and server exchange JSON messages. The client sends a JSON object with an `"action"` field; the server responds with a JSON object containing a `"type"` field.
4.  Connection remains open until the client disconnects or an error occurs.

All endpoints return `{"type": "error", "msg": "..."}` for unknown actions.

**Module directory:** `src/fluctara/ws/`

**WebSocket Endpoints**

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
| `/ws/group`         | `group_session.py` | Group session synchronization       |
| `/ws/cymatics`      | `cymatics.py`      | Cymatics pattern streaming          |

## /ws/closedloop

Streams closed-loop adaptation events from the `ClosedLoopCoordinator`. The coordinator manages a `ClosedLoopController` (Rust-backed) that adjusts entrainment parameters in real time based on biometric feedback.

### Actions

| Action    | Client sends                     | Server responds                                                                                                                                 |
|-----------|----------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------|
| `start`   | `{"action": "start"}`            | `{"type": "started"}` on success, or `{"type": "error", "msg": "Rust engine not available"}` if the native closed-loop engine cannot be loaded. |
| `stop`    | `{"action": "stop"}`             | `{"type": "stopped"}`                                                                                                                           |
| `status`  | `{"action": "status"}`           | `{"type": "status", ...}` with coordinator state fields (running, iteration count, current parameters).                                         |
| `history` | `{"action": "history", "n": 20}` | `{"type": "history", "events": [...]}` with the last *n* adaptation events (default 20).                                                        |

## /ws/devices

Controls device connections (EEG headbands, HR monitors) and streams real-time data via the `DeviceOrchestrator`. Once a device is connected, the server pushes `eeg_data` frames continuously as they arrive from the device adapter.

### Actions

| Action | Client sends | Server responds |
|---|---|---|
| `connect` | ``` text<br>{<br>  "action": "connect",<br>  "device_type": "synthetic_eeg",<br>  "serial_port": null,<br>  "mac_address": null,<br>  "eeg_frequency_hz": 10.0,<br>  "hr_bpm": 72<br>} | `{"type": "connected", ...}` with device ID and adapter info. After connection, the server begins pushing `{"type": "eeg_data", ...}` frames automatically. Returns `{"type": "error", "msg": "..."}` if the device type is unknown or connection fails. |
| `disconnect` | `{"action": "disconnect", "device_id": "dev_abc"}` | `{"type": "disconnected", "device_id": "dev_abc"}`. Returns `{"type": "error", "msg": "Not found: dev_abc"}` if the device is not connected. |
| `status` | `{"action": "status"}` | `{"type": "status", ...}` with connected device list, adapter states, and queue depth. |

The `device_type` value must be a valid `DeviceType` enum member (e.g., `synthetic_eeg`, `muse_2`, `neurosity_crown`, `polar_h10`). The `eeg_frequency_hz` and `hr_bpm` fields are only used with synthetic device types for test/demo purposes.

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

### Actions

| Action | Client sends | Server responds |
|---|---|---|
| `configure` | <div id="cb1" class="sourceCode"><br>``` sourceCode<br>{<br>  "action": "configure",<br>  "sample_rate": 256.0,<br>  "window_seconds": 5.0,<br>  "update_interval_ms": 500,<br>  "target_hz": 10.0<br>}<br></div> | `{"type": "configured", "target_hz": 10.0}` |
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
| `telemetry` | `{"action": "telemetry", "n": 50}` | `{"type": "telemetry", "events": [...]}` with the last *n* orchestrator events (phase transitions, adaptation events, biometric summaries). |
| `tick` | `{"action": "tick", "data": {...}}` | `{"type": "tick_result", ...}` with the event produced by advancing the orchestrator one step. The `data` field carries biometric readings for closed-loop processing. If no event is produced, returns `{"type": "tick_result", "state": "<current_state>"}`. |

Supported `goal` values: `relax`, `focus`, `sleep`, `meditate`, `create`, `flow`.

## /ws/scpn

Real-time UPDE (Universal Phase Dynamics Equation) evolution streaming. The client initializes an SCPN bridge, then steps the simulation forward and receives phase snapshots and audio parameter mappings.

For the theory behind SCPN, see [SCPN — Self-Consistent Phenomenological Network](../theory/scpn.md).

### Actions

| Action | Client sends | Server responds |
|---|---|---|
| `init` | <div id="cb1" class="sourceCode"><br>``` sourceCode<br>{<br>  "action": "init",<br>  "dt": 0.01,<br>  "field_pressure": 0.1,<br>  "noise_amplitude": 0.05<br>}<br></div> | `{"type": "initialized"}` |
| `step` | `{"action": "step", "n_steps": 10}` | `{"type": "upde_snapshot", "data": {...}}` with the 16-layer phase vector and coupling matrix, followed by `{"type": "audio_mapping", "data": {...}}` with the derived audio parameters (carrier frequencies, beat frequencies, amplitude envelope). |
| `run` | `{"action": "run", "n_steps": 100, "emit_every": 10}` | Multiple `{"type": "upde_snapshot", "data": {...}}` messages emitted every `emit_every` steps, followed by a final `{"type": "run_complete", "total_steps": 100, "audio_mapping": {...}}`. |
| `sec` | `{"action": "sec", "dt": 0.01}` | `{"type": "sec_snapshot", "data": {...}}` with the Spectral Entropy of Coherence evaluation. |
| `audio` | `{"action": "audio"}` | `{"type": "audio_mapping", "data": {...}}` with the current SCPN-to-audio parameter mapping. |
| `reset` | `{"action": "reset"}` | `{"type": "reset"}` |

All actions except `init` and `reset` return `{"type": "error", "msg": "not initialized"}` if `init` has not been called.

### UPDE snapshot data

``` text
{
  "type": "upde_snapshot",
  "data": {
    "t": 1.0,
    "phases": [0.12, 1.57, 3.14, ...],
    "frequencies": [4.0, 8.0, 10.0, ...],
    "order_parameter": 0.73,
    "mean_field": 0.45
  }
}
```

## /ws/ssgf

Real-time SSGF (Symmetry-Selected Geometry Flow) evolution streaming. The client initializes an SSGF bridge with geometry parameters, then steps the simulation and receives step logs with Ricci curvature, geodesic data, and PGBO (Physics-Guided Bayesian Optimisation) updates.

For the theory behind SSGF, see [SSGF — Spectral Sampling Gradient Field](../theory/ssgf.md).

### Actions

| Action | Client sends | Server responds |
|---|---|---|
| `init` | ``` text<br>{<br>  "action": "init",<br>  "n": 16,<br>  "lr_z": 0.01,<br>  "n_micro": 10,<br>  "noise_amp": 0.02,<br>  "pgbo_enabled": true,<br>  "seed": 42<br>} | <div id="cb2" class="sourceCode"><br>``` sourceCode<br>{<br>  "type": "initialized",<br>  "r_global": 0.0,<br>  "step_count": 0<br>}<br></div> |
| `step` | `{"action": "step", "n_outer": 5}` | One `{"type": "ssgf_step_log", "data": {...}}` per outer step, followed by `{"type": "step_complete", "steps": 5, "audio_mapping": {...}}`. |
| `audio` | `{"action": "audio"}` | `{"type": "audio_mapping", "data": {...}}` with the current SSGF-to-audio parameter mapping. |
| `reset` | `{"action": "reset"}` | `{"type": "reset"}`. Destroys the bridge; `init` must be called again before further steps. |

All actions except `init` and `reset` return `{"type": "error", "msg": "not initialized"}` if `init` has not been called.

### SSGF step log data

``` text
{
  "type": "ssgf_step_log",
  "data": {
    "step": 5,
    "r_global": 0.127,
    "r_layers": [0.11, 0.13, ...],
    "z_norm": 0.042,
    "pgbo_suggested": true,
    "pgbo_params": {"lr_z": 0.009}
  }
}
```

## /ws/notifications

Real-time notification delivery. Clients subscribe to a user's notification stream and receive push notifications as they are sent. The endpoint also provides read/dismiss/stats operations.

The `NotificationCenter` manages templates, alert rules, escalation policies, and user preferences (quiet hours, digest frequency, muted categories). Notifications sent via this endpoint are broadcast to all active WebSocket connections for the target user.

### Actions

| Action | Client sends | Server responds |
|---|---|---|
| `subscribe` | `{"action": "subscribe", "user_id": "u1"}` | `{"type": "subscribed", "user_id": "u1", "unread_count": 3}`. Registers this connection to receive push notifications for the given user. Required before any other action. |
| `list` | `{"action": "list", "limit": 50, "status": "delivered"}` | `{"type": "notifications", "items": [...]}`. Returns up to `limit` notifications, optionally filtered by status (`delivered`, `read`, `dismissed`). |
| `send` | ``` text<br>{<br>  "action": "send",<br>  "template_id": "system_alert",<br>  "target_user_id": "u2",<br>  "context": {"alert_title": "Test", "alert_body": "Hello"}<br>} | Broadcasts `{"type": "notification", "data": {...}}` to all connections for the target user, then returns `{"type": "sent", "notification_id": "abc123"}` to the sender. If `target_user_id` is omitted, sends to the subscribed user. |
| `mark_read` | `{"action": "mark_read", "notification_id": "abc123"}` | `{"type": "marked_read", "ok": true}` |
| `mark_all_read` | `{"action": "mark_all_read"}` | `{"type": "all_read", "count": 5}` with the number of notifications transitioned from `delivered` to `read`. |
| `dismiss` | `{"action": "dismiss", "notification_id": "abc123"}` | `{"type": "dismissed", "ok": true}` |
| `stats` | `{"action": "stats"}` | `{"type": "stats", "total": 12, "unread": 3, "read": 7, "dismissed": 2}` |
| `evaluate_rules` | `{"action": "evaluate_rules", "metrics": {"evs": 0.85}}` | Evaluates alert rules against the provided metrics. Fires matching rules (respecting cooldowns) and broadcasts resulting notifications. Returns `{"type": "rules_evaluated", "fired_count": 1}`. |

Built-in notification templates: `session_complete`, `evs_milestone`, `device_disconnect`, `system_alert`.

## /ws/group

Real-time group session synchronization. Multiple clients join a shared room, start synchronized entrainment sessions, exchange EVS scores, and chat. The host creates the room and controls session start/end.

The `GroupRoomManager` manages room lifecycle: WAITING → ACTIVE → ENDED. Participants join while the room is waiting or active. EVS updates are broadcast to all room members with a running group average.

### Actions

| Action | Client sends | Server responds |
|---|---|---|
| `create` | <div id="cb1" class="sourceCode"><br>``` sourceCode<br>{<br>  "action": "create",<br>  "user_id": "host1",<br>  "protocol_id": "alpha",<br>  "max_participants": 10,<br>  "display_name": "Host"<br>}<br></div> | `{"type": "room_created", "room_id": "abc123", "protocol_id": "alpha", "max_participants": 10}`. The host is automatically added as a participant. |
| `join` | <div id="cb2" class="sourceCode"><br>``` sourceCode<br>{<br>  "action": "join",<br>  "user_id": "u2",<br>  "room_id": "abc123",<br>  "display_name": "Alice"<br>}<br></div> | `{"type": "joined", "room_id": "abc123"}` to the joiner. Broadcasts `{"type": "participant_joined", "user_id": "u2", "display_name": "Alice"}` to all other room members. |
| `start` | `{"action": "start"}` | Broadcasts `{"type": "session_started", "room_id": "abc123"}` to all room members. Only the host can start. The room must be in WAITING status. |
| `evs_update` | `{"action": "evs_update", "evs_score": 0.75}` | Broadcasts to all room members:<br><div id="cb3" class="sourceCode"><br>``` sourceCode<br>{<br>  "type": "evs_update",<br>  "user_id": "u2",<br>  "evs_score": 0.75,<br>  "group_avg": 0.72<br>}<br></div> |
| `chat` | `{"action": "chat", "text": "Great session!"}` | Broadcasts `{"type": "chat", "user_id": "u2", "text": "Great session!"}` to all room members. |
| `status` | `{"action": "status"}` | <div id="cb4" class="sourceCode"><br>``` sourceCode<br>{<br>  "type": "room_status",<br>  "room_id": "abc123",<br>  "status": "active",<br>  "participants": [<br>    {"user_id": "host1", "display_name": "Host", "evs_score": 0.68},<br>    {"user_id": "u2", "display_name": "Alice", "evs_score": 0.75}<br>  ],<br>  "group_avg": 0.72<br>}<br></div> |
| `end` | `{"action": "end"}` | Broadcasts `{"type": "session_ended", "room_id": "abc123", "group_avg": 0.72}` to all room members. |

When a participant disconnects, `{"type": "participant_left", "user_id": "..."}` is broadcast to remaining room members.

## /ws/cymatics

Streams cymatics visualisation data — Chladni plate patterns, Faraday waves, Lissajous curves, oscilloscope waveforms, and frequency spectra. The `CymaticsGenerator` generates high-resolution pattern data using NumPy, with optional Rust acceleration for Chladni/Faraday calculations.

### Actions

| Action | Client sends | Server responds |
|---|---|---|
| `configure` | `{"action": "configure", "resolution": 128}` | `{"type": "configured", "resolution": 128}`. Sets the grid resolution for pattern generation. Default 128. |
| `chladni` | `{"action": "chladni", "m": 3, "n": 5, "frequency": 440.0}` | ``` text<br>{<br>  "type": "chladni",<br>  "m": 3,<br>  "n": 5,<br>  "frequency": 440.0,<br>  "resolution": 128,<br>  "data": [[...], ...],<br>  "nodal_fraction": 0.12<br>}<br>The `data` field is a 2D array of normalized amplitudes (−1 to 1). `nodal_fraction` is the proportion of near-zero points (nodal lines). |
| `faraday` | <div id="cb2" class="sourceCode"><br>``` sourceCode<br>{<br>  "action": "faraday",<br>  "frequency": 80.0,<br>  "amplitude": 0.8,<br>  "viscosity": 0.1<br>}<br></div> | `{"type": "faraday", ...}` with a polar-coordinate Faraday wave pattern on a circular domain. Uses Bessel function J₀. |
| `lissajous` | `{"action": "lissajous", "freq_x": 3.0, "freq_y": 4.0, "phase_offset": 0.0}` | `{"type": "lissajous", ...}` with parametric Lissajous curve data (x/y arrays). |
| `oscilloscope` | `{"action": "oscilloscope", "frequency": 10.0, "sample_rate": 256.0, "duration_s": 1.0}` | `{"type": "oscilloscope", ...}` with a time-domain waveform. |
| `spectrum` | `{"action": "spectrum", "frequencies": [10.0, 20.0], "amplitudes": [1.0, 0.5], "sample_rate": 256.0}` | `{"type": "spectrum", ...}` with frequency-domain analysis of the composite signal. |

A `configure` call is optional — if omitted, the engine defaults to resolution 128. Each pattern action creates a new engine if one has not been configured.

## Connection Example

A minimal Python client using the `websockets` library:

``` python
import asyncio
import json
import websockets

async def main():
    async with websockets.connect("ws://localhost:8000/ws/scpn") as ws:
        # Initialize
        await ws.send(json.dumps({"action": "init", "dt": 0.01}))
        print(await ws.recv())

        # Run 100 steps, emit every 10
        await ws.send(json.dumps({
            "action": "run",
            "n_steps": 100,
            "emit_every": 10,
        }))
        while True:
            msg = json.loads(await ws.recv())
            print(msg["type"], end=" ")
            if msg["type"] == "run_complete":
                break

asyncio.run(main())
```
