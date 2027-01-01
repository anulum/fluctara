<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — SCPN knowledge base documentation
-->

# SCPN — Live Physics Bridge

**Module:** `src/fluctara/api/v1/scpn.py` **Prefix:** `/api/v1/scpn`

The SCPN API exposes real-time access to the 16-layer Self-Consistent Phenomenological Network and data-compiled conduction-delayed Kuramoto-Sakaguchi-PRC programs. Every REST solver instance is isolated per authenticated account (`MAX_ACCOUNT_BRIDGES = 256`, 1-hour idle expiry, wiped immediately on account erasure), so one account's compiled calibration anchors and phase state are never visible to or mutable by another account. A compiled program can carry the calibration passport's measured anchors and connectivity weights from recordings, so withdrawing `PUR-BIOMETRIC` drops the account's compiled program at once (since 2026-11-21); a UPDE simulation bridge carries no reading and stays.

## Calibration and consent

Leave optional calibration fields absent or null to compile with defaults or an
authorised passport. Supplying any of the following values requires the
account's explicit `PUR-BIOMETRIC` choice on both HTTP and WebSocket requests.

- `iaf_hz`, `smr_hz`, `gamma_hz`, `cluster_focus_hz`
- `respiratory_resonance_hz`, `resting_heart_rate_hz`
- `left_ear_sl_gain`, `right_ear_sl_gain`

The same choice is required for HTTP `empirical_weights` and for non-empty
WebSocket `observe` lists. A refusal returns HTTP 403 or a socket error frame
with `code=privacy_choice_required`, `purpose=PUR-BIOMETRIC` and a reason.
The socket stays open. Typed values alone cannot attest a measurement.

Reading the account's calibration passport requires `PUR-PERSONALISE`. Using
any stored IAF or a measured breathing rate also requires `PUR-BIOMETRIC`.
With personalisation alone, the compiler keeps bilateral hearing gains and
a manually entered breathing rate. It falls back to defaults for the excluded
anchors and returns no passport digest or measurement identifiers.

The server checks those decisions again before installing the program.
Withdrawal and a subsequent grant during compilation invalidate the earlier
request. Retry with a fresh request after HTTP 409 or a socket error with
`reason=choice_changed` naming the affected purpose.

Workers sharing a consent journal recheck the programme's permissions
before using a compiled solver and before returning its results. Withdrawal
on another worker discards the stale solver on the next check. A subsequent
grant cannot restore it. A solver operation interrupted by a decision
change returns HTTP 409. The compiled layer catalogue falls back to the
standard layers when the programme is gone. UPDE simulations remain available.

An open socket stops a running stream at the next check and sends
`privacy_choice_required` with the affected purpose and reason. The
connection stays open. Compile again to start a fresh programme. Adding
sensor observations after compilation binds the programme to the biometric
grant too. Setting a slot's quality to zero stops that input but does not
undo earlier steps. An empty observation list leaves existing slots alone.

For the underlying physics, coupling matrix construction, and layer definitions, see [SCPN — Self-Consistent Phenomenological Network](../theory/scpn.md).

## REST Endpoints

| Method | Path     | Request Model | Description                                                                                                                                                                                                                                                                       |
|--------|----------|---------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/init`  | Query params  | Initialise (or re-initialise) the caller's classic UPDE bridge. Accepts optional `dt` (timestep, default 0.01 s), `field_pressure` (external field $F$, default 0.1), and `noise_amplitude` (stochastic perturbation $\eta$, default 0.05). Returns `{"status": "initialized", "has_rust": bool, "backend": str}`. |
| POST   | `/compile` | `CompileKuramotoRequest` | Compile and activate an account-scoped SHA-256-attested `fluctara.compiled-kuramoto-program.v1` program. Accepts optional `seed_decimal` (lossless uint64 string), `objective`, `dt_s`, `structural_gain`, `noise_sigma`, and user-entered `iaf_hz` / `respiratory_resonance_hz` anchors. `calibrated` is derived exclusively on the server from account-owned `CalibrationPassport` records (`passport_sha256`, `iaf_source_record_id`, `breath_resonance_source_record_id`). |
| POST   | `/step`  | Query params  | Advance the caller's active UPDE or compiled Kuramoto integrator by `n_steps` (`1..100000`, default 1; at most 10000 without the compiled engine) on the worker threadpool. Returns `snapshot` and derived `audio_mapping`.                                                        |
| GET    | `/state` | ---           | Read the caller's current phase state without advancing the solver. Returns `theta`, `r_global`, `step_count`, and compiled subnetwork observables when compiled mode is active.                                                                                                          |
| GET    | `/audio` | ---           | Return the caller's current audio-parameter mapping derived from phases (`beat_hz`, `brainwave_band`, `entrainment_intensity`, `spatial_angle_deg`, `theurgic_mode`).                                                                                                                    |
| GET    | `/sec`   | Query params  | Evaluate the SEC (Sustainable Ethical Coherence) functional on the caller's 16-node state (`dt`, default 0.01).                                                |
| GET    | `/topology` | Query params | Compute a time-budgeted (`<= 5.0 ms` default, `budget_ms` in `[0.1, 50.0]`, `subsample_max` in `[2, 100]` uniform strided subsampling, default `24`) Vietoris-Rips $H_0/H_1$ persistence barcode and scale-invariant `phi_e` topological summary on the caller's rolling unit-circle `(cos θ, sin θ)` delay-embedded phase trajectory (one vector pushed per `step` call; `instantaneous_phases` until warmed). When `truncated_by_budget` is true, H1-derived metrics are withheld as `null`. Explicitly tagged `evidence_tier: "mathematics"` and `research_status: "contested_research"` (mathematical topological summary, not consciousness detection). |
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

Use an authenticated connection with Pro access. Send one JSON command
at a time. Each reply identifies its frame type. The connection has
its own solver, separate from the account's HTTP simulation.

The classic `init` command requires `fluctara_engine` on the server.
On success the server sends `initialized`. Without the extension
it sends `type` equal to `error`, `code` equal to
`scpn_engine_unavailable` and an explanation in `msg`. Display the
message and stop the simulation controls. The server keeps the socket
open and leaves any active compiled programme in place.

### Connection

``` text
ws://host:port/ws/scpn
```

### Actions

| Action  | Parameters                                               | Server Response                                                                                                                      |
|---------|----------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------|
| `init`  | `dt`, `field_pressure`, `noise_amplitude`, `initial_theta` (all optional) | `{"type": "initialized"}`                                                                                                            |
| `compile` | `objective`, `dt_s`, `seed_decimal` / `seed`, optional user-entered frequency anchors | `{"type": "compiled", "program_sha256": "...", "seed_decimal": "...", "calibrated": bool, "passport_sha256": ..., "data": {...}}` (client-supplied `calibrated_from_measurement` is refused). |
| `observe` | `observations`: list of `{obs_idx, phase_rad, omega_rad_s, quality, latency_s}` | `{"type": "observations_updated", "active_observations": K}`                                                                         |
| `step`  | `n_steps` (`1..100000`, default 1), optional `include_topology` (bool, default false) | Two frames: `{"type": "upde_snapshot" \| "compiled_snapshot", "data": {...}}` followed by `{"type": "audio_mapping", "data": {...}}` (plus an optional `{"type": "topology_snapshot", "data": {...}}` frame when `include_topology: true`). |
| `run`   | `n_steps` (default 100), `emit_every` (default 10)       | One `upde_snapshot` frame per `emit_every` steps, then a `{"type": "run_complete", "total_steps": N, "audio_mapping": {...}}` frame. |
| `sec`   | `dt` (default 0.01)                                      | `{"type": "sec_snapshot", "data": {...}}`                                                                                            |
| `topology` | `subsample_max` (default 24, `2..100`), `budget_ms` (default 5.0, `0.1..50.0`) | `{"type": "topology_snapshot", "data": {...}}` with time-budgeted Vietoris-Rips $H_0/H_1$ bars, persistent entropy, scale-invariant `phi_e`, and timing telemetry. |
| `audio` | ---                                                      | `{"type": "audio_mapping", "data": {...}}`                                                                                           |
| `reset` | ---                                                      | `{"type": "reset"}`                                                                                                                  |

For repeatable native starts, pass a list of 16 finite angles in radians
as `initial_theta` and set `noise_amplitude` to zero. Without initial
angles, `init` chooses a random phase for each layer. A `run` takes
1 to 100,000 steps. A final partial batch still produces a snapshot.

For classic `step` requests, read `upde_snapshot` followed by
`audio_mapping`. Read the extra topology reply only when requested.
For `run`, read snapshots until `run_complete`. The final frame
contains `audio_mapping`. A compiled programme sends
`compiled_snapshot` in place of `upde_snapshot`. If any operation
returns `error`, handle `msg` before waiting for more frames.

Classic snapshots carry the angle vector in `data.theta`, the order
parameter in `data.r_global`, the elapsed seconds in `data.t` and
the cumulative step count in `data.step_count`. A command that needs
a solver before it exists returns `error` with `msg` equal to
`not initialized`. Unknown commands also return `error`.

### Example Session

``` text
>>> {"action": "init", "dt": 0.01}
<<< {"type": "initialized"}
>>> {"action": "run", "n_steps": 200, "emit_every": 50}
<<< {"type": "upde_snapshot", "data": {"theta": [...], "r_global": 0.42, "step_count": 50, "t": 0.5}}
<<< {"type": "upde_snapshot", "data": {"theta": [...], "r_global": 0.61, "step_count": 100, "t": 1.0}}
<<< {"type": "upde_snapshot", "data": {"theta": [...], "r_global": 0.78, "step_count": 150, "t": 1.5}}
<<< {"type": "upde_snapshot", "data": {"theta": [...], "r_global": 0.89, "step_count": 200, "t": 2.0}}
<<< {"type": "run_complete", "total_steps": 200, "audio_mapping": {...}}
```

## Source Files

| Component              | Location                                                    |
|------------------------|-------------------------------------------------------------|
| REST routes            | `src/fluctara/api/v1/scpn.py`                               |
| WebSocket handler      | `src/fluctara/ws/scpn.py`                                   |
| SCPN bridge (Python)   | `src/fluctara/scpn/bridge.py`                               |
| Ground-truth knowledge store (Python) | `src/fluctara/scpn/knowledge.py`             |
| Stuart-Landau v2 compiler (Python) | `src/fluctara/scpn/kuramoto_v2_compiler.py`     |
| Stuart-Landau v2 engine (Rust) | `fluctara-rs/crates/fluctara-physics/src/kuramoto_v2.rs` |
| UPDE integrator (Rust) | `fluctara-rs/crates/fluctara-physics/src/upde.rs`           |
| Stochastic SCPN (Rust) | `fluctara-rs/crates/fluctara-sc/src/{bipolar.rs,kuramoto.rs}` (bipolar streams represent the closed interval `[-1.0, 1.0]`; zero xorshift64 seeds and non-finite `phases`/`omegas`/`dt`/couplings are refused before mutating state; `|K_ij| > 1.0` couplings are explicitly rescaled by `max |K_ij|` with `last_coupling_scale` reported, and decoded coupling noise scales proportionally with `coupling_scale`) |
| SEC functional (Rust)  | `fluctara-rs/crates/fluctara-physics/src/sec_functional.rs` |

## Stuart-Landau Multi-Organ Engine (`CompiledKuramotoV2`)

Alongside the phase-only `CompiledKuramotoV1` kernel (preserved bit-exact), Fluctara provides `CompiledKuramotoV2` (`fluctara.compiled-kuramoto-stuart-landau` v2.0.0, schema `fluctara.compiled-kuramoto-program.v2`), bound identically across Rust (`fluctara_physics::CompiledKuramotoV2`), PyO3 (`fluctara_engine.RustCompiledKuramotoV2`), and WebAssembly (`WasmCompiledKuramotoV2`):

- **Complex Stuart-Landau Hopf dynamics:** Each oscillator $z_i = x_i + i y_i$ carries an intrinsic Hopf parameter $\mu_i \in [0.01, 4.0]$ with stable limit-cycle radius $|z_i| = \sqrt{\mu_i}$ (Landau 1944; Stuart 1960; Kuramoto 1984), integrated with Lawson integrating-factor stochastic Heun (Lawson 1967).
- **Three directed coupling modes:** $n:m$ frustrated harmonic phase coupling (`phase_harmonic`, $1 \le n, m \le 8$, Sakaguchi & Kuramoto 1986; Tass et al. 1998), respiratory sinus arrhythmia phase-to-frequency modulation (`rsa_phase_to_frequency`, Lehrer & Gevirtz 2014), and cross-frequency phase-to-amplitude modulation (`pac_phase_to_amplitude`).
- **Dual-timescale delay rings & observable guards:** Fast cortical delay ring (`<= 1.0 s`) paired with a decimated slow autonomic/visceral delay ring (e.g. `50 ms` stride, up to `20.0 s`) with zero per-step heap allocation. Slow-ring sources are validated to advance by at most $2\pi \times 0.05\;\text{rad}$ per slow step ($\ge 20$ slow samples/cycle, worst-case unit-radius chord error $\le 1.23\%$), aggregate limit-cycle harmonic forcing is capped (`<= 200`), and every snapshot emits per-node `radius_clamp_counts` and `nonfinite_reset_counts`.
- **20-node four-organ connectome (`KuramotoV2Compiler`):** Extends the SHA-256-pinned 16-node cortico-thalamo-autonomic prior with `gastric_icc_pacemaker` (`0.05 Hz`, Rebollo et al. 2018), `pupil_lc_ne_arousal` (illustrative infraslow default `0.15 Hz`), `baroreceptor_carotid_afferent` (`0.10 Hz`), and `cortical_slow_oscillation` (`0.85 Hz`, Steriade et al. 1993) with illustrative slow autonomic delay defaults (`4.5 s`, `10.0 s`, `1.5 s`). Pure-Rust `libm`, `Pcg64Mcg` (O'Neill 2014), and Marsaglia polar sampling (Marsaglia & Bray 1964) yield bit-identical IEEE-754 state trajectories across `x86_64`, PyO3, and `wasm32`. All outputs are mathematical oscillator hypotheses, not biological measurements or clinical claims.

## Built-in parameter catalogue

Use `/api/v3/parameters` for the compatibility catalogue. It serves
a fixed snapshot. Reload returns counts from that snapshot without
reading a file or changing a live solver.

| Method | Path | Result |
| --- | --- | --- |
| GET | `/stats` | Counts of frequency, timing and coupling parameters |
| POST | `/reload` | Acknowledgement with total and CCW counts |
| GET | `/frequencies` | Named records with values in Hz, band labels and sources |
| GET | `/frequencies/band/{band}` | Sorted values, count and observed bounds in Hz |
| GET | `/frequencies/entrainment` | Sorted lists by band and their combined count |
| GET | `/frequencies/carriers` | Carrier choices in Hz and a default of 400 Hz |
| GET | `/timing` | Ramp, session and rest settings with units in the keys |
| GET | `/timing/sessions` | Named session durations in minutes |
| GET | `/coupling` | Global and band-pair coefficients |
| GET | `/coupling/knm` | Coefficients for adjacent layer pairs |
| GET | `/export` | Frequency records, timing, band coupling and five standard band ranges |
| GET | `/updates` | Fixed defaults for alpha, gamma, carrier and session duration |
| GET | `/quick/alpha` | Sorted alpha values in Hz |
| GET | `/quick/theta` | Sorted theta values in Hz |
| GET | `/quick/gamma` | Sorted gamma values in Hz, excluding high gamma |
| GET | `/quick/beta` | Sorted beta values in Hz |
| GET | `/quick/delta` | Sorted delta values in Hz |

Band lookup accepts the five shortcut labels and `high_gamma` in any
letter case. An unknown label returns HTTP 400. For example,
`GET /api/v3/parameters/frequencies/band/ALPHA` returns the following
catalogue entries. Their observed bounds differ from the exported
alpha range of 8 to 13 Hz.

```json
{
  "band": "alpha",
  "frequencies": [8.5, 10.0, 10.5],
  "count": 3,
  "min_hz": 8.5,
  "max_hz": 10.5
}
```

The export includes the high gamma frequency record even though
`brainwave_bands` lists only the five standard ranges. For the complete
timing and coupling counts, include the session presets and adjacent
layer coefficients from their separate endpoints. Carrier choices are
outside the total. The `ccw_relevant` count includes frequency records
and the coefficients from `/coupling`.

## Ground-Truth Knowledge Store

`GET /api/v1/scpn/knowledge/search?query=<text>` queries the in-memory
`KnowledgeStore` (`src/fluctara/scpn/knowledge.py`, mirroring Rust
`InMemoryKnowledge`) using case-insensitive whitespace-token matching across
stored fact keys while preserving stored display casing (`<key> is <value>`
joined by `"; "`, or `null` when the query is blank or unmatched).
`POST /api/v1/scpn/knowledge/sync` loads UTF-8 parameter records from
`parameter_catalogue.json` and returns the loaded parameter count. Fact keys
and values must be non-blank strings free of ASCII control characters; blank
catalogue names fall back to their parameter IDs, and values without a
description omit empty parentheses.
