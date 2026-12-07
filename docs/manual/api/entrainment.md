# Entrainment Sessions

**Module:** `src/fluctara/api/v1/entrainment.py` **Prefix:** `/api/v1/entrainment`

The entrainment API drives the Rust-backed `ProtocolRunner` which manages multi-phase brainwave entrainment sessions. Each session follows a protocol — a sequence of frequency targets with phase transitions, ramp curves, and timing. The engine tracks session state (idle, running, paused, completed) and provides per-tick snapshots of the current entrainment parameters.

See [Native entrainment contracts](../architecture/entrainment-contracts.md) for caller preconditions, band intervals, transition curves and completed snapshot residuals.

The Python facade in `fluctara.entrainment` (`ProtocolRunner`, `UnknownProtocolError`, `list_protocols`, `brainwave_bands`, `classify_frequency`) wraps the compiled Rust engine directly. Over HTTP, the catalogue routes (`/protocols`, `/bands`, `/classify`) are stateless and unauthenticated (`503` when the compiled engine is unavailable). The session routes (`/start`, `/tick`, `/snapshot/{session_id}`, `/target/{session_id}`, `/pause/{session_id}`, `/resume/{session_id}`, `/stop/{session_id}`) require an authenticated account (`401` when unauthenticated, `404` when `session_id` is absent in the caller's namespace; `/start` answers `400` for an unknown `protocol_id` and `503` when the compiled engine is unavailable).

## Endpoints

| Method | Path                     | Request Model        | Description                                                                                                                                                                                |
|--------|--------------------------|----------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/protocols`             | —                    | List all available entrainment protocols with their IDs, names, categories, phase counts, and total durations.                                                                             |
| GET    | `/bands`                 | —                    | Return the brainwave band definitions (delta, theta, alpha, SMR, beta, gamma) with their frequency ranges.                                                                                      |
| POST   | `/classify`              | `ClassifyRequest`    | Classify a frequency (in Hz) into its disjoint brainwave band on `[0.5, 100.0]` Hz (`delta`, `theta`, `alpha`, `smr`, `beta`, `gamma`). Returns `{"hz": <float>, "band": "<name>"}` within `[0.5, 100.0]` Hz or `{"hz": <float>, "band": null}` outside that interval. |
| POST   | `/start`                 | `StartRequest`       | Create or reuse a session. The same protocol reuses its runner; start acts only in Idle. A changed protocol creates a new runner. Returns protocol metadata and current state. |
| POST   | `/tick`                  | `SessionTickRequest` | Advance the session clock by `dt_s` seconds. The engine updates its internal phase, computes the current frequency target, and returns the new state and progress fraction.                |
| GET    | `/snapshot/{session_id}` | —                    | Return `{"session_id": "<id>", "state": "<state>", "snapshot": <object|null>}` with phase index, beat/carrier frequencies, volume, phase elapsed/remaining and session elapsed seconds. `"snapshot"` is `null` while `"idle"` and retains residual phase timing when `"completed"`. |
| GET    | `/target/{session_id}`   | —                    | Return `{"session_id": "<id>", "state": "<state>", "target": <object|null>}` with the un-interpolated catalogue target (`band`, `exact_hz`, `carrier_hz`, `band_lo_hz`, `band_hi_hz`). `"target"` is `null` while `"idle"` and selects the final phase when `"completed"`. |
| POST   | `/pause/{session_id}`    | —                    | Pause a running session. The runner retains its timers and parameters and ignores ticks.                                                                                          |
| POST   | `/resume/{session_id}`   | —                    | Resume a paused session from where it left off.                                                                                                                                            |
| POST   | `/stop/{session_id}`     | —                    | Reset and discard a session from the caller's in-memory session namespace, returning `{"session_id": "<id>", "state": "stopped"}`. |

## Request Models

**StartRequest:**

``` json
{
  "protocol_id": "instant_calm",
  "session_id": "default"
}
```

`protocol_id` selects the entrainment protocol (use `GET /protocols` to discover available IDs). `session_id` is an arbitrary client-chosen identifier for multiplexing concurrent sessions.

**SessionTickRequest:**

``` json
{
  "session_id": "default",
  "dt_s": 0.5
}
```

`dt_s` is the time delta in seconds to advance (must be \> 0 and \<= 3600).

**ClassifyRequest:**

``` json
{
  "hz": 10.0
}
```

`hz` must be between 0.0 and 200.0. Values in `[0.0, 0.5)` or `(100.0, 200.0]` pass request validation and classify as `null`.
