# Closed-Loop Coordinator

**Module:** `src/fluctara/api/v1/closedloop.py` **WebSocket:** `src/fluctara/ws/closedloop.py` **Prefix:** `/api/v1/closedloop`

Each account has its own closed-loop coordinator, created on first use and bounded like the other live signal state: the REST routes, the WebSocket and that account's session orchestrator all drive the same loop, and no other account's. Withdrawing `PUR-BIOMETRIC` stops and drops the account's coordinator with its ingested frames and adaptation history; the REST routes and the WebSocket look the coordinator up for every request and message, so a socket opened before the withdrawal continues from a new, stopped loop. The coordinator orchestrates real-time feedback between biometric signal processing and entrainment parameter adaptation. It wraps the Rust-backed `ClosedLoopController` and manages the control loop lifecycle: start, monitor, and stop. Adaptation events — parameter changes triggered by incoming biometrics — are recorded in an event history for post-session analysis.

## REST Endpoints

| Method | Path       | Request Model | Description                                                                                                                                                                               |
|--------|------------|---------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/start`   | —             | Start the closed-loop coordinator. Initializes the Rust `ClosedLoopController` via PyO3, configures it, and begins the feedback loop. Returns HTTP 503 if the Rust engine is unavailable. |
| POST   | `/stop`    | —             | Stop the closed-loop coordinator and freeze the control loop.                                                                                                                             |
| GET    | `/status`  | —             | Return the coordinator's current status: running state, attached engine flags, adaptation count, current target beat frequency, and frequency adjustment count.                           |
| GET    | `/history` | —             | Return recent adaptation events. Accepts optional `n` query parameter (1–200, default 20) to limit the number of events returned.                                                                |

## WebSocket

**Path:** `/ws/closedloop`

The WebSocket interface mirrors the REST endpoints but enables persistent, bidirectional communication for continuous closed-loop operation. The client sends JSON messages with an `action` field and receives JSON responses with a `type` field.

## EEG Band Powers

The coordinator keeps the latest 256 samples of every EEG channel across packets and computes band powers once a
channel has a full window, so devices that deliver EEG in small chunks (an LSL inlet polled every 0.1 s at 256 Hz
yields about 25 samples) still feed band powers to the adaptation rules. Starting a session clears the windows.

## Adaptation Rules and Their Inputs

The Rust `ClosedLoopController` evaluates four rules, each against one 0–1 estimate:

| Rule | Reads | Fires when | Adjustment |
|------|-------|------------|------------|
| `stress_high_reduce_freq` | stress | above 0.7 | −2 Hz |
| `coherence_low_schumann` | coherence | below 0.4 | −2.17 Hz |
| `focus_low_smr` | focus | below 0.4 | +4 Hz |
| `arousal_high_alpha` | arousal | above 0.8 | −4 Hz |

The coordinator builds the estimates from each packet, with the same definitions as the standalone-compatible loop
(`fluctara.closedloop.state_metrics`):

- **stress** — 1 − RMSSD / 50 ms, clamped to 0–1, from the HRV analyzer;
- **coherence** — the spectral HRV coherence (as the breath pacer measures it) of the RR intervals the packets
  carried in the last 64 s, available once they span 25 s;
- **focus** — alpha / (theta + 0.1), capped at 1, from the latest EEG window's band powers;
- **arousal** — 0.3 below 60 bpm, 0.5 below 80, 0.7 below 100, else 0.9, from the mean heart rate.

An estimate whose inputs are missing is unavailable: the rules receive NaN, which never fires a rule, and the
recorded event's `metrics` holds `null` for it. Each history event records `metrics` as an object with these four
keys. These are coarse heuristics for choosing an adjustment, not measurements of a person's state. Before
2026-11-19 the coordinator passed EVS score and raw band powers in the positions the rules read as stress,
coherence, focus and arousal, and missing inputs counted as 0, so rules fired on data that meant something else or
on no data at all.

## Frequency Adaptation

Rule-engine outcomes that target `param_index = 0` are applied through `FrequencyController` rather than an inline clamp in the coordinator. The shared controller clamps every requested delta to the supported 0.5–40 Hz beat band, records the accepted adjustment, and resets to the configured base frequency when a new closed-loop session starts. REST status exposes `target_frequency`, `frequency_adjustment_count`, `control_admission_off`, `trust_receipt_count`, `active_sensor_streams`, and `has_kuramoto`. Once `ControlTrustGate` latches `OFF` (persistent stream discontinuity or staleness), every command path — including legacy dictionary mappings and `evaluate_ingested` — is held and recorded as a `latched_off` trust receipt until `start` resets the session. Admitted canonical `fluctara.frame.v1` frames also feed `SensorBusRouter` (`Tier 1` `delta_phi <= pi/6` sub-cycle Kuramoto $H_{ik}$ phase lock, `Tier 2` `delta_phi > pi/6` macro adaptation, and `Tier 3` `PLV`/`wPLI` shrinkage).

**Client messages:**

| Action    | Payload     | Description                                                       |
|-----------|-------------|-------------------------------------------------------------------|
| `start`   | —           | Initialize the Rust engine and start the closed-loop coordinator. |
| `stop`    | —           | Stop the closed-loop coordinator.                                 |
| `status`  | —           | Request current coordinator status.                               |
| `history` | `{"n": 20}` | Request the last *n* adaptation events.                           |

**Server responses:**

| Type      | Description                                                                                 |
|-----------|---------------------------------------------------------------------------------------------|
| `started` | Confirms the coordinator has started.                                                       |
| `stopped` | Confirms the coordinator has stopped.                                                       |
| `status`  | Contains coordinator status fields (running state, iteration count, etc.).                  |
| `history` | Contains an `events` array of recent adaptation events.                                     |
| `error`   | Contains a `msg` field describing the error (e.g. unknown action, Rust engine unavailable). |

**Example exchange:**

``` json
{"action": "start"}
```

``` json
{"type": "started"}
```

``` json
{"action": "status"}
```

``` json
{"type": "status", "running": true, "iterations": 42, "last_adapt_ts": 1711300000.0}
```

``` json
{"action": "history", "n": 5}
```

``` json
{"type": "history", "events": ["..."]}
```
