# Sessions & Orchestrator

This page covers session persistence (`/api/v1/sessions`) and the autonomous session orchestrator (`/api/v1/orchestrator`), which manages the full lifecycle of an entrainment session: baseline capture, active entrainment, closed-loop adaptation, and cooldown.

## `/api/v1/sessions` — Session Persistence

**Module:** `src/fluctara/api/v1/sessions.py` **Prefix:** `/api/v1/sessions`

CRUD endpoints for session records. Each session stores its protocol binding, duration, EVS (Entrainment Verification Score) results, and arbitrary state.

### REST Endpoints

| Method | Path            | Request Model          | Description                                                                                                                                                       |
|--------|-----------------|------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/`             | `CreateSessionRequest` | Create a new session record. Optionally bind to a `protocol_id` and attach initial `state` (arbitrary JSON). Returns the full session object with generated UUID. |
| GET    | `/`             | Query params           | List recent sessions. Accepts `limit` (default 20). Returns sessions ordered by creation time, newest first.                                                      |
| GET    | `/{session_id}` | ---                    | Retrieve a single session by ID. 404 if not found.                                                                                                                |
| PATCH  | `/{session_id}` | `UpdateSessionRequest` | Update session fields: `duration_s`, `evs_grade`, `evs_avg`, `evs_peak`, and/or `state`. Only provided fields are updated. 404 if not found.                      |
| DELETE | `/{session_id}` | ---                    | Delete a session. Returns `{"status": "deleted"}`. 404 if not found.                                                                                              |

### Request Models

**CreateSessionRequest:**

``` json
{
  "protocol_id": "gamma_focus_30m",
  "state": {"source": "mobile_app"}
}
```

**UpdateSessionRequest:**

``` json
{
  "duration_s": 1820.5,
  "evs_grade": "A",
  "evs_avg": 0.87,
  "evs_peak": 0.96,
  "state": {"phase": "cooldown"}
}
```

## `/api/v1/orchestrator` — Autonomous Session Orchestrator

**Module:** `src/fluctara/api/v1/orchestrator.py` **Prefix:** `/api/v1/orchestrator`

The orchestrator manages the end-to-end lifecycle of a live entrainment session. It coordinates device connections, protocol selection, baseline measurement, active entrainment with closed-loop feedback, and cooldown.

### REST Endpoints

| Method | Path | Request Model | Description |
|---|---|---|---|
| POST | `/start` | `StartRequest` | Start a new orchestrated session. Parameters:<br>- `goal` — session objective (`"relax"`, `"focus"`, `"sleep"`, `"meditate"`, `"flow"`).<br>- `protocol_id` — explicit protocol override (optional).<br>- `device_type` — input device (default `"synthetic_eeg"`).<br>- `baseline_duration_s` — baseline capture length (10--120 s, default 30).<br>- `target_duration_s` — main entrainment duration (60--7200 s, default 600).<br>- `cooldown_s` — cooldown phase length (5--120 s, default 30).<br>Returns session metadata. 400 for unknown goals; 409 if a session is already running. |
| POST | `/abort` | --- | Abort the currently running session immediately. Returns the partial session summary. |
| GET | `/status` | --- | Return current orchestrator state: session phase (`idle`, `baseline`, `active`, `cooldown`), elapsed time, protocol in use, and device connection status. |
| GET | `/telemetry` | Query params | Fetch the most recent `n` telemetry events (default 50). Each event includes a timestamp, event type, and associated data (biometric readings, phase transitions, adaptation actions). |

### Request Models

**StartRequest:**

``` json
{
  "goal": "focus",
  "device_type": "muse_2",
  "baseline_duration_s": 45.0,
  "target_duration_s": 1200.0,
  "cooldown_s": 60.0
}
```

## WebSocket `/ws/orchestrator`

**Module:** `src/fluctara/ws/orchestrator.py`

Full-duplex WebSocket for real-time orchestrator control and telemetry streaming. Supports all REST actions plus a `tick` command for advancing the session loop.

### Connection

``` text
ws://host:port/ws/orchestrator
```

### Actions

| Action      | Parameters                                                                                                                  | Server Response                                                                                                                                                                              |
|-------------|-----------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `start`     | `goal`, `protocol_id`, `device_type`, `baseline_duration_s`, `target_duration_s`, `cooldown_s` (all optional except `goal`) | `{"type": "session_started", ...}` with session metadata. Error frame on unknown goal or if a session is already running.                                                                    |
| `abort`     | ---                                                                                                                         | `{"type": "session_aborted", ...}` with partial summary.                                                                                                                                     |
| `status`    | ---                                                                                                                         | `{"type": "status", ...}` with current orchestrator state.                                                                                                                                   |
| `telemetry` | `n` (default 50)                                                                                                            | `{"type": "telemetry", "events": [...]}`                                                                                                                                                     |
| `tick`      | `data` (biometric sample dict)                                                                                              | `{"type": "tick_result", ...}` with the adaptation action or current state. This drives the closed-loop: the client sends a biometric data frame, the orchestrator computes the next action. |

### Example Session

``` text
>>> {"action": "start", "goal": "relax", "device_type": "synthetic_eeg"}
<<< {"type": "session_started", "session_id": "...", "phase": "baseline"}
>>> {"action": "tick", "data": {"eeg_alpha_power": 0.3, "hr_bpm": 72}}
<<< {"type": "tick_result", "state": "baseline", "progress": 0.45}
>>> {"action": "status"}
<<< {"type": "status", "phase": "active", "elapsed_s": 42.0, ...}
>>> {"action": "abort"}
<<< {"type": "session_aborted", "duration_s": 42.0, ...}
```

## Source Files

| Component                | Location                                |
|--------------------------|-----------------------------------------|
| Session REST routes      | `src/fluctara/api/v1/sessions.py`       |
| Orchestrator REST routes | `src/fluctara/api/v1/orchestrator.py`   |
| Orchestrator WebSocket   | `src/fluctara/ws/orchestrator.py`       |
| Session store            | `src/fluctara/db/sessions.py`           |
| Orchestrator engine      | `src/fluctara/sessions/orchestrator.py` |
| Session models           | `src/fluctara/sessions/models.py`       |
