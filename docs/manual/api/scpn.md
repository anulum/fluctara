# SCPN — Live Physics Bridge

**Module:** `src/fluctara/api/v1/scpn.py` **Prefix:** `/api/v1/scpn`

The SCPN API exposes real-time access to the 16-layer Self-Consistent Phenomenological Network and data-compiled conduction-delayed Kuramoto-Sakaguchi-PRC programs. Every REST solver instance is isolated per authenticated account (`MAX_ACCOUNT_BRIDGES = 256`, 1-hour idle expiry, wiped immediately on account erasure), so one account's compiled calibration anchors and phase state are never visible to or mutable by another account. A compiled program can carry the calibration passport's measured anchors and connectivity weights from recordings, so withdrawing `PUR-BIOMETRIC` drops the account's compiled program at once (since 2026-11-21); a UPDE simulation bridge carries no reading and stays.

For the underlying physics, coupling matrix construction, and layer definitions, see [SCPN — Self-Consistent Phenomenological Network](../theory/scpn.md).

## REST Endpoints

| Method | Path     | Request Model | Description                                                                                                                                                                                                                                                                       |
|--------|----------|---------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/init`  | Query params  | Initialise (or re-initialise) the caller's classic UPDE bridge. Accepts optional `dt` (timestep, default 0.01 s), `field_pressure` (external field $F$, default 0.1), and `noise_amplitude` (stochastic perturbation $\eta$, default 0.05). Returns `{"status": "initialized", "has_rust": bool, "backend": str}`. |
| POST   | `/compile` | `CompileKuramotoRequest` | Compile and activate an account-scoped SHA-256-attested `fluctara.compiled-kuramoto-program.v1` program. Accepts optional `seed_decimal` (lossless uint64 string), `objective`, `dt_s`, `structural_gain`, `noise_sigma`, and user-entered `iaf_hz` / `respiratory_resonance_hz` anchors. `calibrated` is derived exclusively on the server from account-owned `CalibrationPassport` records (`passport_sha256`, `iaf_source_record_id`, `breath_resonance_source_record_id`). |
| POST   | `/step`  | Query params  | Advance the caller's active UPDE or compiled Kuramoto integrator by `n_steps` (`1..100000`, default 1) on the worker threadpool. Returns `snapshot` and derived `audio_mapping`.                                                        |
| GET    | `/state` | ---           | Read the caller's current phase state without advancing the solver. Returns `theta`, `r_global`, `step_count`, and compiled subnetwork observables when compiled mode is active.                                                                                                          |
| GET    | `/audio` | ---           | Return the caller's current audio-parameter mapping derived from phases (`beat_hz`, `brainwave_band`, `entrainment_intensity`, `spatial_angle_deg`, `theurgic_mode`).                                                                                                                    |
| GET    | `/sec`   | Query params  | Evaluate the SEC (Sustainable Ethical Coherence) Lyapunov functional on the caller's 16-node state (`dt`, default 0.01).                                       |
| POST   | `/reset` | ---           | Reset only the caller's active bridge to `t = 0`. Returns `{"status": "reset"}`.                                                                                                                                                                              |
| GET    | `/layers/frequency-band` | Query params | Return the 16-node frequency and EEG band catalogue (`mode=upde` canonical catalogue, or `mode=compiled` for the caller's own active compiled program). |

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
| `compile` | `objective`, `dt_s`, `seed_decimal` / `seed`, optional user-entered frequency anchors | `{"type": "compiled", "program_sha256": "...", "seed_decimal": "...", "calibrated": bool, "passport_sha256": ..., "data": {...}}` (client-supplied `calibrated_from_measurement` is refused). |
| `observe` | `observations`: list of `{obs_idx, phase_rad, omega_rad_s, quality, latency_s}` | `{"type": "observations_updated", "active_observations": K}`                                                                         |
| `step`  | `n_steps` (default 1)                                    | Two frames: `{"type": "upde_snapshot" \| "compiled_snapshot", "data": {...}}` followed by `{"type": "audio_mapping", "data": {...}}`. |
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
