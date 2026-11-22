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
| POST   | `/baseline/sample`   | `SamplesRequest` | Feed voltage samples into the baseline accumulator.                                                                          |
| POST   | `/baseline/finalize` | —                | Finalize the baseline. Computes resting-state band powers and locks them for subsequent EVS computation.                     |
| POST   | `/baseline/stop`     | —                | Alias of `/baseline/finalize` returning `{"status": "ok", "baseline_powers": …}`, or `status: error` without baseline samples. |
| POST   | `/session/start`     | `TargetRequest`  | Start a scored EVS session at the given target frequency. Begins the session timer.                                          |
| POST   | `/session/stop`      | —                | Stop the current session. Returns a summary including duration, average EVS, peak EVS, grade, and sample count.              |
| GET    | `/session/summary`   | —                | Return the current session summary without stopping the session.                                                            |
| POST   | `/sample`            | `SampleRequest`  | Feed a single voltage sample into the live scoring pipeline. Returns the latest snapshot if an update interval has elapsed.  |
| POST   | `/samples`           | `SamplesRequest` | Feed a batch of voltage samples. Returns the last snapshot produced and the total number of samples processed.               |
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
  "voltage": 0.42
}
```

**SamplesRequest:**

``` json
{
  "voltages": [0.12, -0.05, 0.33, 0.21, -0.11]
}
```

`voltages` holds at most 65 536 finite values per request.

## WebSocket

**Path:** `/ws/evs`

The WebSocket interface is designed for high-throughput, low-latency EVS scoring. It supports the full EVS lifecycle (configure, baseline, score, stop) over a persistent connection, streaming `evs_snapshot` events back to the client as they are produced.

**Client messages:**

| Action              | Payload                                                                                       | Description                                                                                                                                       |
|---------------------|-----------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------|
| `configure`         | `{"sample_rate": 256.0, "window_seconds": 5.0, "update_interval_ms": 500, "target_hz": 10.0}` | Create and configure the EVS engine with custom parameters. All fields are optional and have sensible defaults.                                   |
| `baseline_start`    | —                                                                                             | Begin baseline collection.                                                                                                                        |
| `baseline_data`     | `{"voltages": [...]}`                                                                         | Feed voltage samples into the baseline accumulator.                                                                                               |
| `baseline_finalize` | —                                                                                             | Finalize baseline and lock resting-state band powers.                                                                                             |
| `start`             | `{"target_hz": 10.0}`                                                                         | Start a scored session. Optionally sets/overrides the target frequency.                                                                           |
| `samples`           | `{"voltages": [...]}`                                                                         | Stream voltage samples. The server responds with individual `evs_snapshot` messages as they are produced, followed by a `batch_complete` summary. |
| `stop`              | —                                                                                             | Stop the session and receive a full session summary.                                                                                              |
| `reset`             | —                                                                                             | Reset the engine to its initial state.                                                                                                            |

**Server responses:**

| Type                     | Description                                                                                                                  |
|--------------------------|------------------------------------------------------------------------------------------------------------------------------|
| `configured`             | Confirms engine configuration. Includes `target_hz`.                                                                         |
| `baseline_started`       | Confirms baseline collection has begun.                                                                                      |
| `baseline_data_received` | Confirms receipt of baseline samples. Includes `count`.                                                                      |
| `baseline_finalized`     | Confirms baseline is locked. Includes `baseline` band powers.                                                                |
| `session_started`        | Confirms the scoring session has started.                                                                                    |
| `evs_snapshot`           | A single EVS score snapshot produced during live scoring. Contains `data` with EVS value, grade, band powers, and timestamp. |
| `batch_complete`         | Sent after all snapshots from a `samples` batch. Includes `snapshots` count and `samples` count.                             |
| `session_summary`        | Sent on `stop`. Contains `data` with duration, average EVS, peak EVS, grade, and total sample count.                         |
| `reset`                  | Confirms the engine has been reset.                                                                                          |
| `error`                  | Contains a `msg` field describing the error.                                                                                 |

**Example exchange:**

``` json
{"action": "configure", "sample_rate": 256.0, "target_hz": 10.0}
```

``` json
{"type": "configured", "target_hz": 10.0}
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
{"type": "evs_snapshot", "data": {"evs": 0.72, "grade": "B", "target_hz": 10.0}}
```

``` json
{"type": "batch_complete", "snapshots": 1, "samples": 4}
```

``` json
{"action": "stop"}
```

``` json
{"type": "session_summary", "data": {"duration_s": 120.0, "evs_avg": 0.68, "evs_peak": 0.91, "grade": "B", "samples": 30720}}
```
