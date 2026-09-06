# SCPN — Live Physics Bridge

**Module:** `src/fluctara/api/v1/scpn.py` **Prefix:** `/api/v1/scpn`

The SCPN API exposes real-time access to the 16-layer Self-Consistent Phenomenological Network. Clients can initialise a bridge instance, advance the UPDE integrator, read phase state and audio-mapping parameters, and evaluate the SEC Lyapunov functional.

For the underlying physics, coupling matrix construction, and layer definitions, see [SCPN — Self-Consistent Phenomenological Network](../theory/scpn.md).

## REST Endpoints

| Method | Path     | Request Model | Description                                                                                                                                                                                                                                                                       |
|--------|----------|---------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/init`  | Query params  | Initialise (or re-initialise) the SCPN bridge. Accepts optional `dt` (timestep, default 0.01 s), `field_pressure` (external field $F$, default 0.1), and `noise_amplitude` (stochastic perturbation $\eta$, default 0.05). Returns `{"status": "initialized", "has_rust": bool}`. |
| POST   | `/step`  | Query params  | Advance the UPDE integrator by `n_steps` (default 1). Returns the current `snapshot` (phases, order parameter, step count) and the derived `audio_mapping` (beat frequency, brainwave band, spatial angle, theurgic flag).                                                        |
| GET    | `/state` | ---           | Read current SCPN state without advancing the solver. Returns `theta` (16-element phase vector in radians), `r_global` (Kuramoto order parameter $R$), and `step_count`.                                                                                                          |
| GET    | `/audio` | ---           | Return the current audio-parameter mapping derived from SCPN phases. Fields include `beat_hz`, `band`, `spatial_angle`, and `theurgic` (true when $R > 0.95$).                                                                                                                    |
| GET    | `/sec`   | Query params  | Evaluate the SEC (Sustainable Ethical Coherence) Lyapunov functional at the current state. Accepts optional `dt` (default 0.01). Returns coupling potential, frequency deviation, phase entropy, normalised potential, and coherence score.                                       |
| POST   | `/reset` | ---           | Reset the bridge to initial conditions (random phases, step count 0). Returns `{"status": "reset"}`.                                                                                                                                                                              |

### Request Examples

**Initialise with custom parameters:**

``` text
POST /api/v1/scpn/init?dt=0.005&field_pressure=0.2&noise_amplitude=0.03
```

**Advance 100 steps:**

``` text
POST /api/v1/scpn/step?n_steps=100
```

## WebSocket `/ws/scpn`

**Module:** `src/fluctara/ws/scpn.py`

The WebSocket endpoint provides full-duplex, real-time SCPN streaming. The client sends JSON commands; the server replies with typed JSON frames.

### Connection

``` text
ws://host:port/ws/scpn
```

### Actions

| Action  | Parameters                                               | Server Response                                                                                                                      |
|---------|----------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------|
| `init`  | `dt`, `field_pressure`, `noise_amplitude` (all optional) | `{"type": "initialized"}`                                                                                                            |
| `step`  | `n_steps` (default 1)                                    | Two frames: `{"type": "upde_snapshot", "data": {...}}` followed by `{"type": "audio_mapping", "data": {...}}`.                       |
| `run`   | `n_steps` (default 100), `emit_every` (default 10)       | One `upde_snapshot` frame per `emit_every` steps, then a `{"type": "run_complete", "total_steps": N, "audio_mapping": {...}}` frame. |
| `sec`   | `dt` (default 0.01)                                      | `{"type": "sec_snapshot", "data": {...}}`                                                                                            |
| `audio` | ---                                                      | `{"type": "audio_mapping", "data": {...}}`                                                                                           |
| `reset` | ---                                                      | `{"type": "reset"}`                                                                                                                  |

Error frames have the shape `{"type": "error", "msg": "..."}` and are sent when the bridge has not been initialised or the action is unknown.

### Example Session

``` text
>>> {"action": "init", "dt": 0.01}
<<< {"type": "initialized"}
>>> {"action": "run", "n_steps": 200, "emit_every": 50}
<<< {"type": "upde_snapshot", "data": {"theta": [...], "r": 0.42, ...}}
<<< {"type": "upde_snapshot", "data": {"theta": [...], "r": 0.61, ...}}
<<< {"type": "upde_snapshot", "data": {"theta": [...], "r": 0.78, ...}}
<<< {"type": "upde_snapshot", "data": {"theta": [...], "r": 0.89, ...}}
<<< {"type": "run_complete", "total_steps": 200, "audio_mapping": {...}}
```

## Source Files

| Component              | Location                                                    |
|------------------------|-------------------------------------------------------------|
| REST routes            | `src/fluctara/api/v1/scpn.py`                               |
| WebSocket handler      | `src/fluctara/ws/scpn.py`                                   |
| SCPN bridge (Python)   | `src/fluctara/scpn/bridge.py`                               |
| UPDE integrator (Rust) | `fluctara-rs/crates/fluctara-physics/src/upde.rs`           |
| SEC functional (Rust)  | `fluctara-rs/crates/fluctara-physics/src/sec_functional.rs` |
