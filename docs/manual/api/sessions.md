<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — sessions and orchestrator documentation
-->

# Sessions & Orchestrator

This page covers session persistence (`/api/v1/sessions`) and the autonomous session orchestrator (`/api/v1/orchestrator`), which manages the full lifecycle of an entrainment session: baseline capture, active entrainment, closed-loop adaptation, and cooldown.

## Lazarus simulator

The app at `/coherence` can advance a simulation by HTTP or over
`/ws/lazarus/{session_id}`. Both return step `provenance` of `simulated`
when the scalar is absent and `manual` when supplied. Both require
`PUR-BIOMETRIC` for a supplied value, including zero. A client label
cannot establish a measured source. Stop the session to end the stored run.
Disconnecting the socket alone preserves the run for later use.

Open `/static/lazarus.html` while signed in to explore the 16-layer
simulator. The preset names label model settings. The values describe
a simulation and cannot predict health outcomes.

Under `/api/v1/lazarus`, use `GET /targets` to discover presets and
`POST /sessions/start` with `{"target": "emotional_balance"}` to start one.
An empty object selects `stress_reduction`. An unknown target returns 400.
An unknown start field such as `track_id` returns 422. Both errors leave
the current run intact.

Use `GET /session` to read the active run. The page requires stopping it
before starting another. Direct API starts replace the current run.
The Step button sends `POST /sessions/update` with `{"dt": 0.01}` and
no sensor readings. Sending `biometric_coherence`, even zero, requires
the explicit `PUR-BIOMETRIC` choice. Use `POST /sessions/stop` to read
the final values and remove the active run. If the connection drops,
refresh the session before deciding whether to repeat a step.

## `/api/v1/sessions` — Session Persistence

**Module:** `src/fluctara/api/v1/sessions.py` **Prefix:** `/api/v1/sessions`

CRUD endpoints for session records. Each session stores its protocol binding, duration, EVS (Entrainment Verification Score) results, and arbitrary state.

### REST Endpoints

| Method | Path                             | Request Model           | Description                                                                                                                                                       |
|--------|----------------------------------|-------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/`                              | `CreateSessionRequest`  | Create a new session record. Optionally bind to a `protocol_id` and attach initial `state` (arbitrary JSON). Returns the full session object with generated UUID. |
| GET    | `/`                              | Query params            | List recent sessions. Accepts `limit` (1–200, default 20). Shows the [window of the plan](session-history.md#shown-history). Returns sessions ordered by creation time, newest first.                                               |
| GET    | `/{session_id}`                  | ---                     | Retrieve a single session by ID. 404 if not found.                                                                                                                |
| PATCH  | `/{session_id}`                  | `UpdateSessionRequest`  | Update session fields: `duration_s`, `evs_grade`, `evs_avg`, `evs_peak`, and/or `state`. Only provided fields are updated. 404 if not found.                      |
| DELETE | `/{session_id}`                  | ---                     | Delete a session. Returns `{"status": "deleted"}`. 404 if not found.                                                                                              |
| POST   | `/{session_id}/recording`        | `RecordingBatchRequest` | Append a non-empty batch of timestamped telemetry samples to the caller's session recording. Samples with readings require `PUR-BIOMETRIC`. 404 if not found.     |
| GET    | `/{session_id}/recording`        | ---                     | Retrieve the caller's full recording timeline ordered by `t_s`, with `sample_count` and `duration_s`. 404 if not found.                                           |
| GET    | `/{session_id}/recording/summary`| ---                     | Retrieve recording metadata (`sample_count`, `duration_s`, `has_recording`) without sample payloads. 404 if not found.                                            |
| DELETE | `/{session_id}/recording`        | ---                     | Delete all recording samples for the caller's session and return `samples_deleted`. 404 if not found.                                                             |

Saving an EVS grade, average or peak requires an explicit PUR-BIOMETRIC grant, including for a zero score. A refused update returns 403 before saving any fields. You can update duration or progress separately. A score needs an attributed session. Withdrawal or denial clears the owner's session scores, associated ARSIS observations and linked optimiser rewards. The protocol, duration and separate personal ratings remain. The optimiser rebuilds a profile that used session scores from the remaining direct rewards on the next request. Profiles without session scores stay in memory until ordinary account cleanup.

Older optimiser rewards have no origin label. Withdrawal also removes an unlabelled reward from your account if it matches the historical EVS format exactly. This includes a manual reward stored in that same format. New direct rewards are labelled and retained.

Any non-empty `extra` object requires `PUR-BIOMETRIC` and an account-linked
session for the whole batch. This includes nested data and unknown keys.
Use the dedicated phase, frequency and intensity fields for protocol data.
Omitting `extra`, sending `null` or sending `{}` adds no consent requirement.

`POST /{session_id}/recording` appends a batch of timeline samples (protocol phase, target and carrier, and optionally EVS, HRV, heart rate and EEG band values); `GET /{session_id}/recording`, `/recording/summary`, and `DELETE /{session_id}/recording` read or clear the caller's timeline. A batch whose samples carry readings needs the explicit `PUR-BIOMETRIC` choice (403 `privacy_choice_required` without it, since 2026-11-19); protocol-only samples need none. Withdrawing `PUR-BIOMETRIC` deletes the recording samples of the caller's sessions and keeps the sessions.

The server saves the whole batch or none of it. Readings require a session linked to the caller's account. A session without an owner returns 404 for readings even with consent. Withdrawal clears any batch of readings admitted before it and blocks later readings until the caller grants consent again.

**Request validation.** All four session request models enforce strict JSON types (`ConfigDict(strict=True)`, rejecting booleans and numeric strings for numbers or booleans, and rejecting `NaN` or `Infinity` with HTTP 422). `protocol_id` and `phase_name` must be non-blank strings when supplied; `evs_grade` must be one of `A`, `B`, `C`, `D`, `F`. `evs_avg`, `evs_peak`, and `evs_score` lie in `0–100`; `intensity` lies in `0–1`; `duration_s`, `t_s`, frequencies, HRV, heart rate, and EEG band powers are non-negative finite numbers; `RecordingBatchRequest.samples` requires at least one item.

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
  "evs_avg": 87.0,
  "evs_peak": 96.0,
  "state": {"phase": "cooldown"}
}
```

**RecordingBatchRequest:**

``` json
{
  "samples": [
    {
      "t_s": 1.0,
      "phase_name": "entraining",
      "target_hz": 10.0,
      "carrier_hz": 220.0,
      "intensity": 0.75,
      "evs_score": 84.0,
      "evs_verified": true,
      "hrv_rmssd": 48.5,
      "heart_rate": 64.0
    }
  ]
}
```

## `/api/v1/orchestrator` — Autonomous Session Orchestrator

**Module:** `src/fluctara/api/v1/orchestrator.py` **Prefix:** `/api/v1/orchestrator`

The orchestrator is a state machine for one entrainment session: `idle` → `baseline` → `adapting` → `entraining` → `cooldown` → `complete`, advanced by data ticks. **Each account has its own orchestrator** (`fluctara.sessions.registry`), created on first use and bounded like the other live signal state; the REST router and the WebSocket resolve the same instance for one account, so a session started on either surface is the session the other describes, and no account can see or abort another's. Both surfaces accept ticks. Withdrawing `PUR-BIOMETRIC` ends a running session without summarising or recording it and drops the orchestrator with its samples, telemetry and EVS scores; both surfaces look the orchestrator up for every request and message, so a socket opened before the withdrawal sees an idle orchestrator.

The session starts the account's closed loop when the baseline ends, and stops it at cooldown, on an abort and when
the session is dropped. It stops only the run that it started: a loop that somebody starts over `/ws/closedloop` or
`/api/v1/closedloop/start` during the session goes on.

Without a requested `protocol_id`, the orchestrator first consults its own account-scoped voice engine if a
twin is available. The default session registry creates a separate in-memory engine. It does not load the
[voice panel's stored twin or v3 profiles](remaining-endpoints.md). The next choices are the recommender
and then the session goal. The goal mapping is `relax` and `custom` → `instant_calm`, `focus` → `deep_focus`, `sleep` → `deep_sleep`, `meditate` →
`zen_meditation`. The session starts at the protocol's first-phase frequency; the EVS scorer is pointed at the
frequency being played and follows each closed-loop adjustment, so the session leaves `adapting` once a full EVS
window is scored. Each sample is counted once.

On completion or abort, `evs_grade`, `evs_avg` and `evs_peak` come from the scorer's
`verification_grade`, `avg_evs_score` and `peak_evs_score`. The summary rounds scores to one
decimal place. A configured outcome tracker retains the full precision. The scorer starts a
new scoring history when the target changes. The live status instead reports the mean and
peak of the last scores seen on individual ticks throughout the session.
Visual synchronisation uses the target frequency of the scored snapshot.

Every session names where its signal comes from in `signal_source`, and it is always `client_supplied`: each sample the orchestrator scores arrives in a tick from the caller. Connecting a device registers it and refuses one this server cannot reach, but nothing here reads samples from it; the catalogue integration status of the connected device is reported separately as `device_integration` (`simulated_unqualified` for `synthetic_eeg`, `adapter_implemented_unqualified` for a device with an unqualified local adapter, `null` when no device manager is configured). No device type falls back to a synthetic signal.

**EVS sample rate** (since 2026-12-05). The session's EVS scorer is locked to the sample rate of the first EEG reading it receives. A reading declares its rate in `sample_rate`; a reading without one counts as 256 Hz.

- **Before the first reading,** the scorer is rebuilt at that rate while still empty, keeping its target and baseline collection. So a 200 Hz Ganglion's baseline is measured at 200 Hz, not at the 256 Hz the scorer was built with.
- **A later reading at another rate,** or at a rate outside 64–4,096 Hz, is not scored. It is counted in `evs_rate_mismatch`, in the status and in every telemetry event.
- **One stream** (since 2026-12-06). The scorer is also locked to the first reading's EEG stream (its frame `stream_id`, else `stream_id`, else `device_id`). A reading from another stream is not scored, so two headsets never share one EVS window; it is counted in `evs_stream_mismatch`, in the status and in every telemetry event. Readings that name no stream are one stream, as before.
- **No silent reset.** A session never mixes rates and never silently resets its baseline. A new session unlocks the rate.

### Session history in Python

`SessionOrchestrator.telemetry(n)` returns the most recent events in
chronological order. The default is 50 and each session retains up to
2,000 events. Editing a tick result or a history entry leaves the stored
events intact, including nested band powers, glucose summaries and
conditions at the start. A new session starts with an empty history.
`end_without_record()` clears the events and scores. A packet that finishes
after its session has ended cannot add an event or a score to the next
session.

To replay measured conditions in Python, give a `SpaceWeatherObservation`
to `SpaceWeatherProvider(recording=observation)` and pass the provider to
`configure(spaceweather=provider)`. The session reads the provider once
at the start. Changing providers takes effect on the next start.
When Kp is available, the event and summary include its value, activity
class and source. Replayed measurements carry the source `recording`.
They do not choose a protocol or change its frequency.

### REST Endpoints

| Method | Path | Request Model | Description |
|---|---|---|---|
| POST | `/start` | `StartRequest` | Start a session. Fields: `goal` (`relax` default, `focus`, `sleep`, `meditate`, `custom`); `protocol_id` (optional override); `device_type` — a catalogue device type (default `synthetic_eeg`); `baseline_duration_s` 10–120 (30); `target_duration_s` 60–7200 (600); `cooldown_s` 5–120 (30). Returns `session_id`, `state` (`baseline`), `signal_source` and `device_integration`. 422 for a device type the catalogue does not list; 400 for an unknown goal; 409 while a session runs or when this server cannot connect the device (the message names the device's integration status), leaving no session behind. 503 when EVS, biometrics, or the closed-loop coordinator could not be initialised; the orchestrator stays idle. |
| POST | `/tick` | `TickRequest` | Advance the caller's session with one sample. `data` carries the same fields as the WebSocket `tick` action. Returns the telemetry event the tick produced, the summary when cooldown ends, or `{"state": "idle"}` without a running session. A sample carries the caller's readings, so a tick with data needs the explicit `PUR-BIOMETRIC` choice (403 `privacy_choice_required` without it, since 2026-11-21); an empty `data` only advances the session clock. |
| POST | `/abort` | --- | Abort the running session and return its summary (`session_id`, `state` `complete`, `signal_source`, `protocol_id`, `goal`, `duration_s`, `baseline_powers`, `evs_grade`, `evs_avg`, `evs_peak`, `adaptation_count`, `telemetry_count`, `recommendations`, `insights`, `aborted`), or `{"state": "idle"}` without a session. |
| GET | `/status` | --- | `session_id`, `state`, `signal_source`, `device_integration`, `protocol_id`, `elapsed_s`, `adaptation_count`, `telemetry_count`, `evs_avg`, `evs_peak`, `unavailable_subsystems` (optional components that did not initialise; the session still runs), `evs_sample_rate` (the rate the session's EVS is locked to; `null` before the first EEG reading) and `evs_rate_mismatch`, `evs_stream_mismatch` (readings not scored because they declared another or an unusable rate). |
| GET | `/telemetry` | `n` (1–200, default 50) | The last `n` telemetry events: `timestamp`, `state`, `session_id`, `signal_source`, `evs_rate_mismatch`, `evs_stream_mismatch`, and when present `evs_score`, `evs_snapshot`, `adaptation`, `lazarus`, `vibrana`, `spaceweather`, `cgm`. At most 2 000 events are kept. |

### Request Models

**StartRequest:**

``` json
{
  "goal": "focus",
  "device_type": "synthetic_eeg",
  "baseline_duration_s": 45.0,
  "target_duration_s": 1200.0,
  "cooldown_s": 60.0
}
```

## WebSocket `/ws/orchestrator`

**Module:** `src/fluctara/ws/orchestrator.py`

Authenticated socket (bearer token in the query) with the same actions as the REST router. It resolves the account's own orchestrator, so the session it starts is the one REST `/status` describes for that account.

### Connection

``` text
wss://host/ws/orchestrator?token=<access token>
```

### Actions

| Action | Parameters | Server Response |
|---|---|---|
| `start` | `goal`, `protocol_id`, `device_type`, `baseline_duration_s`, `target_duration_s`, `cooldown_s` (all optional; durations must be above 0) | `{"type": "session_started", "session_id", "state", "signal_source"}`. An error frame `{"type": "error", "msg"}` for an unknown goal, an invalid field (`"device_type: Value error, Unknown device type: muse"`) or a running session; the socket stays open. |
| `abort` | --- | `{"type": "session_aborted", ...}` with the summary described for REST `/abort`. |
| `status` | --- | `{"type": "status", ...}` with the REST `/status` fields. |
| `telemetry` | `n` (integer 1–200, default 50; anything else answers an error frame) | `{"type": "telemetry", "events": [...]}` |
| `tick` | `data`: `eeg_channels` (list of channels, each a list of voltages; the first channel is scored), `hr_rr_ms` (one R-R interval), `cgm_readings` (list of `{value_mg_dl, timestamp, device}`); a `data` that is not an object answers an error frame, and so do more than 256 channels, more than 65 536 samples of a channel and a reading that is no finite number | `{"type": "tick_result", ...}` with the telemetry event for the tick, the summary when cooldown ends, or `{"type": "tick_result", "state": "idle"}` without a session. A tick with data needs the `PUR-BIOMETRIC` choice; without it the socket answers `{"type": "error", "code": "privacy_choice_required", "purpose": "PUR-BIOMETRIC", "reason": "<reason>"}` (carrying the `ProcessingGate` denial code such as `missing_grant`, `withdrawn`, `expired`, `restricted`, or `objected`) and stays open. |

### Example Session

``` text
>>> {"action": "start", "goal": "relax", "baseline_duration_s": 10}
<<< {"type": "session_started", "session_id": "…", "state": "baseline", "signal_source": "client_supplied"}
>>> {"action": "tick", "data": {"eeg_channels": [[0.5, 0.6, 0.7]]}}
<<< {"type": "tick_result", "timestamp": 1789496000.1, "state": "baseline", "session_id": "…", "signal_source": "client_supplied"}
>>> {"action": "abort"}
<<< {"type": "session_aborted", "state": "complete", "signal_source": "client_supplied", "aborted": true, …}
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
