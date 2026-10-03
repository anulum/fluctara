# Entrainment Sessions

**Module:** `src/fluctara/api/v1/entrainment.py` **Prefix:** `/api/v1/entrainment`

The entrainment API drives the Rust-backed `ProtocolRunner` which manages multi-phase brainwave entrainment sessions. Each session follows a protocol — a sequence of frequency targets with phase transitions, ramp curves, and timing. The engine tracks session state (idle, running, paused, completed) and provides per-tick snapshots of the current entrainment parameters.

See [Native entrainment contracts](../architecture/entrainment-contracts.md) for caller preconditions, band intervals, transition curves and completed snapshot residuals. Session operations use the authenticated account namespace; catalogue operations are stateless.

## Endpoints

| Method | Path                     | Request Model        | Description                                                                                                                                                                                |
|--------|--------------------------|----------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/protocols`             | —                    | List all available entrainment protocols with their IDs, names, categories, phase counts, and total durations.                                                                             |
| GET    | `/bands`                 | —                    | Return the brainwave band definitions (delta, theta, alpha, SMR, beta, gamma) with their frequency ranges.                                                                                      |
| POST   | `/classify`              | `ClassifyRequest`    | Classify a frequency (in Hz) into its brainwave band. Returns `{"hz": <float>, "band": "<name>"}`.                                                                                         |
| POST   | `/start`                 | `StartRequest`       | Create or reuse a session. The same protocol reuses its runner; start acts only in Idle. A changed protocol creates a new runner. Returns protocol metadata and current state. |
| POST   | `/tick`                  | `SessionTickRequest` | Advance the session clock by `dt_s` seconds. The engine updates its internal phase, computes the current frequency target, and returns the new state and progress fraction.                |
| GET    | `/snapshot/{session_id}` | —                    | Return a full snapshot of the session's current entrainment parameters: phase index, beat/carrier frequencies, volume, phase elapsed/remaining and session elapsed seconds.                                                |
| GET    | `/target/{session_id}`   | —                    | Return only the current frequency target for the session.                                                                                                                                  |
| POST   | `/pause/{session_id}`    | —                    | Pause a running session. The runner retains its timers and parameters and ignores ticks.                                                                                          |
| POST   | `/resume/{session_id}`   | —                    | Resume a paused session from where it left off.                                                                                                                                            |
| POST   | `/stop/{session_id}`     | —                    | Stop and discard a session. The session is removed from the in-memory session store.                                                                                                       |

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

`hz` must be between 0.0 and 200.0.
