<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Entrainment Verification Score API
-->

# Entrainment Verification Score (EVS)

**Module:** `src/fluctara/api/v1/evs.py` **WebSocket:** `src/fluctara/ws/evs.py` **Prefix:** `/api/v1/evs`

The EVS API quantifies how effectively a user's brainwave activity locks to the target entrainment frequency. The pipeline has three phases: target configuration, baseline capture, and live scoring. During a session, raw EEG voltage samples are streamed in; the Rust-backed `EVSScorer` computes spectral coherence at the target frequency and emits snapshot scores on a configurable interval.

For the mathematical formulation of the EVS metric (spectral SNR, grade thresholds, and the rolling window algorithm), see [EVS — Entrainment Verification Score](../theory/evs.md).

## Account state

Every signed-in account has its own scorer and session clock, created on the account's first request and held in server memory. Samples, targets and baselines sent by one account never change another account's snapshots or summary. Up to 1024 accounts are held; beyond that the account used longest ago is dropped, and an account idle for 30 minutes starts again from an empty scorer. The state is lost when the server restarts. Withdrawing `PUR-BIOMETRIC` (`POST /api/v1/privacy/consent/withdraw/PUR-BIOMETRIC`) drops the account's scorer with its baseline, scored windows and session clock.

**Biometric choice.** `POST /baseline/sample`, `POST /sample` and `POST /samples` receive EEG voltages, so they need the explicit `PUR-BIOMETRIC` choice: without it they answer 403 `privacy_choice_required` (since 2026-11-22). The `/demo/*` routes make their own synthetic signal and need no choice.

## REST Endpoints

| Method | Path                 | Request Model    | Description                                                                                                                  |
|--------|----------------------|------------------|------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/target`            | `TargetRequest`  | Set the target entrainment frequency (Hz) for subsequent scoring. Must be called before starting a session.                  |
| POST   | `/baseline/start`    | —                | Begin baseline collection. The engine accumulates voltage samples to establish resting-state spectral power.                 |
| POST   | `/baseline/sample`   | `SamplesRequest` | Feed voltage samples into the baseline accumulator at an optional `sample_rate` (64–4 096 Hz; defaults to 256 Hz). The first sample request locks the account's scorer rate until `/reset`; mismatched rates return HTTP 409. |
| POST   | `/baseline/finalize` | —                | Finalise the baseline with window-level artefact rejection (non-finite samples, peak-to-peak amplitude > `artifact_threshold_uv`, absolute single-channel excess kurtosis > `5.0`, calibrated for 8 s windows: 0 false rejections on synthetic 1/f + alpha resting EEG and 80–100% detection of 80–120 µV 250 ms blinks; small blinks <= 60 µV mostly pass). Averages clean windows only, refuses baselines with `< 50%` clean windows (leaving any prior baseline intact), and returns `baseline` plus `baseline_report` (`evaluated_windows`, `accepted_windows`, `rejected_windows`, `accepted`, `refusal_reason`). |
| POST   | `/baseline/stop`     | —                | Alias of `/baseline/finalize` returning `{"status": "ok", "baseline_powers": …, "baseline_report": …}`, or `{"status": "error", "error": …, "baseline_report": …}` with a caller-safe refusal reason when too short or too artefactual. |
| POST   | `/session/start`     | `TargetRequest`  | Start a scored EVS session at the given target frequency. Begins the session timer.                                          |
| POST   | `/session/stop`      | —                | Stop the current session. Returns a summary including duration, average EVS, peak EVS, grade and snapshot count.              |
| GET    | `/session/summary`   | —                | Return the current session summary without stopping the session.                                                            |
| POST   | `/sample`            | `SampleRequest`  | Feed a single voltage sample into the live scoring pipeline at an optional `sample_rate` (64–4 096 Hz; defaults to 256 Hz). Returns the latest snapshot if an update interval has elapsed; mismatched rates return HTTP 409. |
| POST   | `/samples`           | `SamplesRequest` | Feed a batch of voltage samples at an optional `sample_rate` (64–4 096 Hz; defaults to 256 Hz). Returns the last snapshot produced and the total number of samples processed; mismatched rates return HTTP 409. |
| GET    | `/snapshot`          | —                | Retrieve the most recent EVS snapshot without submitting new data.                                                           |
| GET    | `/samples`           | —                | The same snapshots as `/history`, under the key `samples`. Accepts `n` (1–10 000, default 50).                                |
| GET    | `/history`           | —                | Retrieve historical EVS snapshots. Accepts optional `n` query parameter (1–10 000, default 50). Also returns the total snapshot count. |
| POST   | `/demo/start`        | `DemoStartRequest` | Start a demonstration session: the server resets the caller's demonstration scorer, aims it at `target_hz`, gives it two seconds of synthetic resting EEG as its baseline and starts its clock. Returns `source: "synthetic"`, the baseline and `status: running`. |
| POST   | `/demo/step`         | `DemoStepRequest`  | Score one synthetic second at `actual_hz` (step `n` continues the waveform at sample `(n − 1) × 256`); returns `source: "synthetic"` and the window's snapshot. |
| POST   | `/demo/stop`         | —                | Return the demonstration session's summary and stop its clock. The demonstration routes take generator settings only (any other field is a 422), need no choice, and never touch the caller's own scorer or history (since 2026-11-22). |
| POST   | `/reset`             | —                | Reset the EVS engine: clear all buffers, baseline data, and session state.                                                   |

## Request Models

**TargetRequest:**

``` json
{
  "hz": 10.0
}
```

`hz` must be \> 0.0 and \<= 200.0.

**SampleRequest:**

``` json
{
  "voltage": 0.42,
  "sample_rate": 250.0
}
```

`sample_rate` is an optional finite stream rate in hertz (64–4 096 Hz; defaults to 256 Hz when omitted or `null`). The first sample request locks the account's scorer to that rate (retuning the empty scorer while keeping its target and baseline collection state); subsequent requests at any other rate—including omitting `sample_rate` after locking a non-256 Hz rate—return HTTP 409 until `POST /api/v1/evs/reset` clears the scorer.

**SamplesRequest:**

``` json
{
  "voltages": [0.12, -0.05, 0.33, 0.21, -0.11],
  "sample_rate": 250.0
}
```

`voltages` holds at most 65 536 finite values per request, and optional `sample_rate` follows the same 64–4 096 Hz lock-until-reset rule as `SampleRequest`.

## WebSocket

**Path:** `/ws/evs`

The WebSocket interface is designed for high-throughput, low-latency EVS scoring. It supports the full EVS lifecycle (configure, baseline, score, stop) over a persistent connection, streaming `evs_snapshot` events back to the client as they are produced.

**Client messages:**

| Action              | Payload                                                                                       | Description                                                                                                                                       |
|---------------------|-----------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------|
| `configure`         | `{"sample_rate": 256.0, "window_seconds": 5.0, "update_interval_ms": 500, "artifact_threshold_uv": 150.0, "target_hz": 10.0}` | Create and configure the EVS engine. `sample_rate` is **required** (finite 64–4 096 Hz); omitting it or calling `baseline_start`/`start` before `configure` returns `{"type": "error", "code": "sample_rate_required", ...}`, and an out-of-range or non-numeric value returns `{"type": "error", "code": "invalid_sample_rate", ...}`. Other fields are optional and have the ranges below. |
| `baseline_start`    | —                                                                                             | Begin baseline collection.                                                                                                                        |
| `baseline_data`     | `{"voltages": [...]}`                                                                         | Feed voltage samples into the baseline accumulator.                                                                                               |
| `baseline_finalize` | —                                                                                             | Finalise baseline with window-level artefact rejection, returning `baseline` (or `null` if refused) and `baseline_report`.                       |
| `start`             | `{"target_hz": 10.0}`                                                                         | Start a scored session. Optionally sets/overrides the target frequency.                                                                           |
| `samples`           | `{"voltages": [...]}`                                                                         | Stream voltage samples. The server responds with individual `evs_snapshot` messages as they are produced, followed by a `batch_complete` summary. |
| `stop`              | —                                                                                             | Stop the session and receive a full session summary.                                                                                              |
| `reset`             | —                                                                                             | Reset the engine to its initial state.                                                                                                            |

**Ranges.** A value outside its range is answered with `{"type": "error", "code": "invalid_<name>", "msg": "..."}`, where `<name>` is the field. The socket and the scorer that was configured before stay as they are.

| Field                   | Range           | Default  |
|-------------------------|-----------------|----------|
| `sample_rate`           | 64–4 096 Hz     | required |
| `window_seconds`        | 0.5–30 s        | 5 s      |
| `update_interval_ms`    | 100–60 000 ms   | 500 ms   |
| `artifact_threshold_uv` | 1–10 000 µV     | 150 µV   |
| `target_hz`             | 0.1–200 Hz      | unset    |

`voltages` is a list of at most 65 536 finite numbers; anything else is answered with the code `invalid_voltages`. A baseline holds at most 600 s of signal: a batch that would make it longer is refused whole with the code `baseline_full`. The sockets count towards the [number of sensor sockets](websockets.md#number-of-sensor-sockets) of the account.

**Server responses:**

| Type                     | Description                                                                                                                  |
|--------------------------|------------------------------------------------------------------------------------------------------------------------------|
| `configured`             | Confirms engine configuration. Includes `target_hz` and `sample_rate`.                                                       |
| `baseline_started`       | Confirms baseline collection has begun.                                                                                      |
| `baseline_data_received` | Confirms receipt of baseline samples. Includes `count`.                                                                      |
| `baseline_finalized`     | Reports `baseline` (null on refusal) and `baseline_report`.                                                                |
| `session_started`        | Confirms the scoring session has started.                                                                                    |
| `evs_snapshot`           | One update with `evs_score`, `is_verified` and `band_powers` in `data`. |
| `batch_complete`         | Sent after all snapshots from a `samples` batch. Includes `snapshots` count and `samples` count.                             |
| `session_summary`        | Sent on `stop`. Contains `data` with duration, average EVS, peak EVS, grade and snapshot count.                         |
| `reset`                  | Confirms the engine has been reset.                                                                                          |
| `error`                  | Contains a `msg` field describing the error.                                                                                 |

### Example exchange

Open an authenticated socket for an account that has granted
`PUR-BIOMETRIC`. The following pairs show a client message followed by
the server reply. Use one text frame for each JSON object.

``` json
{"action": "configure", "sample_rate": 256.0, "target_hz": 10.0}
```

``` json
{"type": "configured", "target_hz": 10.0, "sample_rate": 256.0}
```

``` json
{"action": "start", "target_hz": 10.0}
```

``` json
{"type": "session_started"}
```

``` json
{"action": "samples", "voltages": [0.12, -0.05, 0.33, 0.21]}
```

``` json
{"type": "batch_complete", "snapshots": 0, "samples": 4}
```

Four samples cannot fill the initial window. As you send more batches,
read every `evs_snapshot` before `batch_complete`. For example,
`data.evs_score` is the score at that update.

``` json
{"action": "stop"}
```

The reply has type `session_summary`. Its `data.total_duration_s` depends
on elapsed time. If you stop after just those four samples,
`data.total_snapshots` is zero and `data.verification_grade` defaults to F.
