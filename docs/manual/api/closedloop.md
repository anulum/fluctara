# Closed-Loop Coordinator

**Module:** `src/fluctara/api/v1/closedloop.py` **WebSocket:** `src/fluctara/ws/closedloop.py` **Prefix:** `/api/v1/closedloop`

Each account has its own closed-loop coordinator, created on first use and bounded like the other live signal state: the REST routes, the WebSocket and that account's session orchestrator all drive the same loop, and no other account's. Withdrawing `PUR-BIOMETRIC` stops and drops the account's coordinator with its ingested frames and adaptation history; the REST routes and the WebSocket look the coordinator up for every request and message, so a socket opened before the withdrawal continues from a new, stopped loop. The coordinator orchestrates real-time feedback between biometric signal processing and entrainment parameter adaptation. It wraps the Rust-backed `ClosedLoopController` and manages the control loop lifecycle: start, monitor, and stop. Adaptation events — parameter changes triggered by incoming biometrics — are recorded in an event history for post-session analysis.

Stopping a loop preserves its adaptation history. Withdrawing biometric consent also clears the account’s history, buffered samples and last command acknowledgement. A retained coordinator returns to its configured base frequency. Other accounts and the demo loop keep their own state.

Other workers discard stale adjustments when they next read the shared state. If a worker missed multiple session transitions, it discards its local adjustments because a withdrawal may have occurred between sessions. A restart loads history from the shared store. Direct callers must configure fresh processing engines after withdrawal.

If a database restore removes an active account’s loop, a late stop leaves the record absent. The original coordinator discards local adjustments and starts its next session above the last command generation it observed. This protection depends on the live coordinator. After a restore, close old connections before routing commands to a replacement worker.

A proposed change can appear in shared history before the worker applies it. If a restore rolls the running session back to an earlier revision during that interval, the worker cancels the change and stops the session. Start a new session to resume. Replies for the stopped generation are rejected.

The coordinator retains the 200 most recent adaptations in chronological order. A stop preserves them. When binding a used coordinator to a new account or store, attach fresh processing engines after binding. Only the destination account’s stored history is available. Python callers can edit returned events, EEG profiles, membership log entries and admission receipts without changing retained records.

`history(n)` returns the latest commands. `trust_receipts(n)` returns the latest admission decisions, including holds. Each method returns an empty list for a zero or negative count.

## REST Endpoints

| Method | Path       | Request Model | Description                                                                                                                                                                               |
|--------|------------|---------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/start`   | —             | Start the closed-loop coordinator. Initialises the Rust `ClosedLoopController` via PyO3, configures it, and begins the feedback loop. Returns HTTP 503 if the Rust engine is unavailable. |
| POST   | `/stop`    | —             | Stop the closed-loop coordinator and freeze the control loop.                                                                                                                             |
| GET    | `/status`  | —             | Return the coordinator's current status: running state, attached engine flags, adaptation count, current target beat frequency, and frequency adjustment count.                           |
| GET    | `/history` | —             | Return recent adaptation events. Accepts optional `n` query parameter (1–200, default 20) to limit the number of events returned.                                                                |
| POST   | `/safety-flight` | flight bundle | Verify the worklet ring and keep that sealed export for the caller. The export is biometric data, so it needs the `PUR-BIOMETRIC` choice: without it, or after it is withdrawn, the answer is 403 `privacy_choice_required` and nothing is stored. A window may open on a non-zero predecessor. A null field returns 400. A chain that does not verify returns 422. |
| GET    | `/safety-flight` | —             | Return how many sealed flight exports the caller has. The live ring stays on the worklet. |

## Physiological safety dose

The browser worklet supervisor governs optical, audio, and haptic scales. A `server_macro` run has no worklet supervisor, so its safety dose is inactive and the optical scale stays 1. `/session` with no closed-loop supervisor is inactive in the same way. A running supervisor that has not yet produced a finite decision holds optical scale 0 and shows "waiting for sensor signal". A trip sets optical scale to 0 on that frame. After a confirmed resume, optical output rises on the same 3-second half-cosine as the first positive decision, `0.5 * (1 - cos(pi * elapsed / 3000))`, and is 0 at the start of that rise. Audio and haptic return to 1 when confirmation is accepted.

## WebSocket

**Path:** `/ws/closedloop`

The WebSocket interface mirrors the REST endpoints but enables persistent, bidirectional communication for continuous closed-loop operation. The client sends JSON messages with an `action` field and receives JSON responses with a `type` field.

## EEG Band Powers

The coordinator keeps the latest 256 samples of every EEG channel across packets and computes band powers once a
channel has a full window, so devices that deliver EEG in small chunks (an LSL inlet polled every 0.1 s at 256 Hz
yields about 25 samples) still feed band powers to the adaptation rules. Starting a session clears the windows.

- **Each window is read at the rate it was sampled at** (since 2026-12-05). The packet's `sample_rate`, which every canonical frame carries, selects the analyser's band-power processor for that rate. Before this, every window was read as 256 Hz: a 200 Hz Ganglion's frequencies came out 1.28 times too high, so a 7 Hz theta wave read as alpha.
- **Each window is about one second long:** the next power of two at or above the rate. That is 256 samples from 129 to 256 Hz, 512 at 500 Hz, 1,024 at 1,000 Hz and 4,096 at 4,096 Hz. The bin width (rate ÷ window) therefore never exceeds 1 Hz, and every band down to the 3 Hz SMR band keeps a bin at any accepted rate. A fixed 256-sample window would leave bands empty from 1,024 Hz up.
- **A change of rate starts new windows for that stream,** so samples at two rates never share one. **A packet with an unusable rate** also clears that stream's windows, so no window spans it, without disturbing other active streams.
- **Per-stream sliding windows** (since 2026-12-06). Each EEG stream (keyed by canonical `frame.stream_id`, top-level `stream_id`, or `device_id`; unlabelled legacy packets share one fallback bucket) keeps its own sliding windows in a bounded least-recently-used table (at most 16 concurrent streams). Concurrent EEG streams at the same or different rates therefore fill their own windows without clearing or interleaving into one another, and unplugging a stream drops its windows.
- **Per-stream EVS scoring** (since 2026-12-06). EVS windows are kept per stream as well. The first EEG stream of a session is scored by the EVS scorer the coordinator was given, exactly as one headset always was; while that scorer is still empty it is rebuilt at the stream's declared rate. Every other stream, and the first stream after it changes rate or is unplugged, is scored by its own scorer with the same window, interval, artefact threshold and target, at its own rate and without the first stream's baseline, kept in a least-recently-used table of at most 16 streams. Each scorer follows the played frequency. A packet with an unusable rate is not scored, and an attached scorer that cannot build siblings scores only the first stream, so two headsets never share one EVS window. `start()` and an erasure clear every per-stream scorer; `evs_streams()` and the status fields `evs_streams` and `evs_primary_retired` report them.
- **A reading without a rate** (a legacy `eeg_channels` packet) keeps the analyser's configured 256 Hz.
- **A declared rate the analyser cannot use** yields no band powers for that packet, rather than powers at a guessed rate. That means anything that is not a finite number (an integer of any kind, or a float) from 64 to 4,096 Hz. Frames above 4,000 Hz are refused earlier, by the sensor projector.
- **Bounded cache.** The analyser keeps at most 8 processors for rates other than its configured one and drops the least recently used, so client-declared rates cannot grow its memory.

## Online Artefact Conditioning (ASR, IMU-RLS & Adaptive Mains Notch)

Callers may opt in to attaching a real-time multi-channel artefact conditioning pipeline (`fluctara_signal::ArtifactPipeline`,
`fluctara_closedloop::ClosedLoopArtifactGate`, PyO3 `fluctara_engine.RustArtifactPipeline`, a `(sample_rate_hz) -> pipeline`
factory callable, or WebAssembly `WasmArtifactPipeline`) via `ClosedLoopCoordinator.attach_artifact_pipeline`. Once attached,
both direct `ClosedLoopCoordinator.on_data` calls and `SessionOrchestrator` ticks (`_tick_adapting` / `_tick_entraining`) invoke
`clean_eeg_packet` before feeding EVS or adaptation rules; live device adapters do not attach a pipeline or emit
`imu_channels` automatically yet (opt-in library integration). Each EEG stream follows its own declared `sample_rate`: a
matching primary stream uses the attached pipeline directly, whereas a non-matching rate, mid-session rate change, or
concurrent stream spawns an isolated per-stream pipeline via `RustArtifactPipeline.sibling(sample_rate_hz)` (or the attached
factory), kept in a bounded LRU cache (`MAX_EEG_RING_STREAMS`, cleared on `start()`, unplug, and biometric erasure). An
unusable `sample_rate`, a rate outside the pipeline's `100–4,000 Hz` domain, a fixed-rate pipeline without `sibling()`, or a
rate/stream mismatch against an ASR-calibrated `>= 8`-channel pipeline fails closed as `error_veto` (`block_vetoed = true`),
holding EEG/EVS/rule adaptation while preserving cardiac RR intervals. Incoming aligned EEG and optional synchronised 3- or
6-axis IMU blocks pass in causal order through:

1. **Adaptive 50/60 Hz (+ sub-Nyquist harmonics) notch bank** (`Q = 35` high-selectivity DF2T biquads with `< 0.05 rad`
   worst-case clean-band phase skew across `1–35 Hz` — analytic at `fs = 256 Hz`, `35 Hz`: `0.037 rad` for `50 Hz` +
   `100 Hz` and `0.019 rad` for `60 Hz` — and an accumulating `>= 0.5 s` ring buffer using symmetric Goertzel reference
   bins `45/55 Hz` and `55/65 Hz` so `+6 dB` auto-lock works identically across `25`-sample LSL packets and larger
   blocks);
2. **DC-blocked IMU-referenced constant-trace RLS / NLMS motion canceller** (`0.05 Hz` matched first-order causal DC
   blockers initialised on sample `0` for zero startup impulse on static gravity and electrode DC offsets, raw
   acceleration norm scaling so `g` and `m/s²` share identical dimensionless regressor units, dimensionless
   AC-RMS-normalised prediction and constant-trace RLS (`y_hat = w · u_s`, `trace(P) <= d / DEFAULT_RLS_DELTA`)
   converging `>= 10 dB` on `0.02 g` and `>= 19 dB` on `0.05–0.50 g` head motions across `0.3–1.5 Hz` (in both `g` and
   `m/s²` across `1–6` IMU axes) without rising-ramp gain overshoot during head re-orientations, and a dimensionless
   AC-variance stillness dead-zone `ac_var_ema <= 6.4e-5` freezing weights and gating `y_hat = 0` at the motionless IMU
   noise floor so frozen weights never leak accelerometer noise after motion stops; note
   that enabling IMU axes applies the `0.05 Hz` high-pass filter to the EEG channels, introducing a deterministic
   phase lead of `+0.100 rad` at `0.5 Hz`, `+0.067 rad` at `0.75 Hz`, and `+0.050 rad` at `1.0 Hz` with gain `0.9956`
   at `0.5 Hz`, which slow-oscillation phase targeting such as `SwsPlas` should account for);
3. **Bounded-memory Online Artifact Subspace Reconstruction (ASR)** (Mullen et al. 2015 / Chang et al. 2020, default
   `k = 20.0` SD within the `20–30` SD brain-preserving range, cyclic symmetric Jacobi eigendecomposition verified
   within `1e-12` against LAPACK `DSYEVD`, zero steady-state heap allocation via `process_block_into` +
   `ArtifactBlockScratch`), enabled **strictly** when `n_channels >= 8` and calibrated on a clean resting baseline
   (`>= 2 s`, `>= 50%` artefact-free windows, preprocessed through the configured mains notch bank before estimating
   `C_0`). Calibration should span the natural resting brain states expected in-session (`asr_calibration_mad_floor_hit`
   reports when the 5% median MAD floor was triggered on a stationary baseline). Unlike EEGLAB `asr_process` (`maxdims`),
   up to `n - 1` components may be reconstructed and full-rank rejection zeroes and vetoes the block. Montages with `< 8`
   channels (e.g., 4-channel consumer headbands) deterministically refuse ASR calibration and run in
   `channel_micro_veto_fallback` mode (single-channel amplitude/kurtosis/EMG micro-veto + IMU-RLS);
4. **Per-channel EOG/EMG micro-veto** (peak-to-peak amplitude, excess kurtosis, and `32–44 Hz / 2–24 Hz` EMG Goertzel
   power ratio). Vetoed blocks (and pipeline input refusals such as `NonFiniteInput`) emit
   `RealtimeQualityFlag::Invalid` into `ClosedLoopAudioEngine`, preserve cardiac RR intervals in biometrics, hold EEG /
   EVS / rule adaptation in `ClosedLoopCoordinator` and `SessionOrchestrator`, and record the veto in
   `last_artifact_report`. Outputs are signal-conditioning estimates and artefact flags, not clinical EEG
   interpretations.

## Adaptation Rules and Their Inputs

The Rust `ClosedLoopController` evaluates four rules, each against one 0–1 estimate:

### Concurrent headsets: one combined estimate per adaptation tick (since 2026-12-06)

**Behaviour change, also for one headset.** The rules now run once per tick, and focus is computed from relative
band powers pooled over every usable channel of every contributing headset:

- **Before:** the rules ran on every packet, and focus was alpha / (theta + 0.1) on the *absolute* powers of the
  first channel with a full window.
- **Why the old focus was wrong.** It depended on gain and amplitude. At 0.5 µV, a window with an alpha/theta ratio
  of 0.93 read 0.19, below the `focus_low_smr` threshold.
- **The same window now reads 0.91.** At 2 µV it is 0.74 (0.61 before), and at 0.5 µV 0.91 (0.19 before). Theta- and
  alpha-dominant windows are unchanged (0.23 and 1.0).
- **The 0.4 threshold was re-validated on real EEG.** PhysioNet EEGMMIDB S001, eyes-open and eyes-closed baselines,
  frontal and parieto-occipital channels pooled: eyes open, 12% of windows below 0.4 (11% on the posterior channel
  before); eyes closed, 0%. A frontal first channel, as before, fired on 35% of eyes-open windows.

- **The adaptation tick.** A tick falls every 1.0 s of *session time*. Each stream's clock is its sample count
  divided by its rate, anchored so that its first packet ends at the session clock; the session clock is the latest
  of them. The number of evaluations therefore never grows with the number of headsets (two headsets at 10 packets
  a second for 10 s: 10 evaluations). Without EEG, every packet is evaluated, as cardiac input always was.
- **Live sessions** (any non-simulated EEG stream, or a legacy dictionary) also need 0.9 s of wall time since the
  last evaluated tick. A burst of buffered data, for example after a reconnect, is evaluated once on its latest
  windows, and the skipped ticks are logged as `eeg_ticks_coalesced`. A replay keeps the pure data-time tick, so an
  offline shadow qualification sees every tick.
- **The combination** (`pooled_channel_relative_v1`, `fluctara.closedloop.combination`). Each full channel's band
  powers become relative powers over 0.5–30 Hz (delta, theta, alpha, beta). Every accepted rate (64 Hz and up)
  observes that range in full, so headsets at different rates and gains are comparable. The usable channels of all
  contributing headsets are pooled with equal weight, so a headset's weight is its share of usable channels. Gamma
  joins only when every contributor samples at 200 Hz or more. Alpha and theta follow Klimesch (1999),
  doi:10.1016/S0165-0173(98)00056-3; reporting the channels and how they were pooled follows Keil et al. (2014),
  doi:10.1111/psyp.12147.
- **Usable channels.** A channel is usable when its window is full, finite (no dropout) and not flat. A channel that
  has not filled is passed over. Amplitude artefacts are not judged here: real EEG routinely exceeds the analyser's
  150 µV peak-to-peak heuristic (eyes-closed alpha does). An attached artefact pipeline rejects blinks and movement,
  and its vetoed blocks never reach the windows.
- **Who contributes.** With two or more headsets, a headset contributes when its window:
  - ended within 1.5 s of the tick (otherwise `stale`);
  - overlaps the newest window by half the shorter one (otherwise `unaligned`);
  - was anchored to within a quarter of its window (otherwise `clock_uncertain`).

  A lone headset defines the clock. A headset with no usable channel is excluded as `quality_no_usable_channels`.
  An excluded headset contributes again after two good ticks.
- **Restarts.** A headset that still delivers but lags by more than 1.5 s (drift, lost samples, or a resume after a
  drop) is `realigned`: its windows restart. A rate change (`rate_changed`), an unusable rate (`rate_unusable`), an
  unplug (`unplugged`) and eviction (`evicted`) are logged as exclusions too.
- **No usable headset.** Focus is unavailable (NaN to the rules), so the focus rule cannot fire, and
  `eeg_combination_unavailable` is logged. The cardiac rules keep running.
- **Regional telemetry** (since 2026-12-06). The tick's `eeg_combination` also carries `regions`. Each contributing
  channel whose electrode site is known joins its scalp region, using the 10-10 labels of Oostenveld & Praamstra
  (2001), doi:10.1016/S1388-2457(00)00527-7:
  - frontal: Fp, AF and F;
  - central: FC and C;
  - temporal: FT, T and TP;
  - parietal: CP and P;
  - occipital: PO, O and I.

  Each region reports its channel count, its streams and its pooled relative profile, and only when it has at least
  one usable channel. Channels without a known site stay in the global estimate and are counted under `unknown`.
  **No rule reads the regions**: they are telemetry.
  - **Where sites come from.** A frame's `body_site`, which BrainFlow frames carry for the fixed-montage boards (see
    the devices page), or a 10-10 label in the channel name, as EDF and LSL labels are.
  - **What real EEG shows** (PhysioNet EEGMMIDB S001): the occipital alpha share is 0.11 with eyes open and 0.60
    with eyes closed.
- **Provenance.** On an EEG tick, the event's `eeg_combination` and the independent copy from `eeg_combination()` describe the same estimate. They include
  - the rule and the denominator band;
  - each contributor's stream, source kind, rate, channels, weight, window end, timing uncertainty and relative
    profile;
  - the combined profile and focus;
  - each excluded stream with its reason. A replayed session seen beside live headsets is listed as
    `replay_not_commandable` and never combined.

  `evs_score` weights each available score by the stream’s share of usable channels. While a headset
  warms up, the available scores share its weight proportionally. An unplugged stream leaves the pool.
  Restarting clears the previously used primary scorer’s samples and baseline. A replacement scorer keeps
  its fresh calibration. Reattach a fresh scorer if the old one lacks `reset()`.
  The status reports `eeg_session_s`,
  `eeg_streams` (each stream's membership) and `eeg_membership_log` (the last 50 joins, exclusions, rejoins,
  coalesced ticks and unavailable ticks). `start()` and an erasure clear them.

| Rule | Reads | Fires when | Adjustment |
|------|-------|------------|------------|
| `stress_high_reduce_freq` | stress | above 0.7 | −2 Hz |
| `coherence_low_schumann` | coherence | below 0.4 | −2.17 Hz |
| `focus_low_smr` | focus | below 0.4 | +4 Hz |
| `arousal_high_alpha` | arousal | above 0.8 | −4 Hz |

The coordinator builds the estimates once per adaptation tick (below), with the definitions of the
standalone-compatible loop (`fluctara.closedloop.state_metrics`) for stress, coherence and arousal:

- **stress** — 1 − RMSSD / 50 ms, clamped to 0–1, from the HRV analyser;
- **coherence** — the spectral HRV coherence (as the breath pacer measures it) of the RR intervals the packets
  carried in the last 64 s, available once they span 25 s;
- **focus** — alpha / (theta + 0.01), capped at 1, from the tick's combined *relative* band powers (below);
- **arousal** — 0.3 below 60 bpm, 0.5 below 80, 0.7 below 100, else 0.9, from the mean heart rate.

An estimate whose inputs are missing is unavailable: the rules receive NaN, which never fires a rule, and the
recorded event's `metrics` holds `null` for it. Each history event records `metrics` as an object with these four
keys. These are coarse heuristics for choosing an adjustment, not measurements of a person's state. Before
2026-11-19 the coordinator passed EVS score and raw band powers in the positions the rules read as stress,
coherence, focus and arousal, and missing inputs counted as 0, so rules fired on data that meant something else or
on no data at all.

## Frequency Adaptation

The Python coordinator uses `rule_metrics` to combine HRV, coherence and focus once per tick. For each usable EEG channel, `relative_band_powers` divides the measured spectrum by the total power from delta through beta. A missing required band or a nonpositive total excludes the channel. Missing gamma omits gamma from the pooled estimate.

`FrequencyController.plan_outcomes` returns a `FrequencyPlan` with the action, requested delta, projected beat and retained adjustment count. The preview leaves the beat and its history unchanged. The highest confidence wins among adjustments to `param_index = 0`. The first wins a tie. A named legacy action (`switch_protocol` or `adjust_frequency`) takes priority and is recorded without applying a delta. The coordinator checks that the session still admits the command before calling `apply_plan`. A clamped adjustment counts once. The scorer keeps its window if the beat stays the same.

The shared controller clamps every requested delta to the supported 0.5–40 Hz beat band, records the accepted adjustment, and resets to the configured base frequency when a new closed-loop session starts. REST status exposes `target_frequency`, `frequency_adjustment_count`, `control_admission_off`, `trust_receipt_count`, `active_sensor_streams`, and `has_kuramoto`. Once `ControlTrustGate` latches `OFF` (persistent stream discontinuity, lock-free ring overflow reported via `report_ring_overflow`, or staleness), every command path — including legacy dictionary mappings and `evaluate_ingested` — is held and recorded as a `latched_off` trust receipt until `start` resets the session. Admitted canonical `fluctara.frame.v1` frames also feed `SensorBusRouter` (`Tier 1` `delta_phi <= pi/6` sub-cycle Kuramoto $H_{ik}$ phase lock, `Tier 2` `delta_phi > pi/6` macro adaptation, and `Tier 3` `PLV`/`wPLI` shrinkage). In the browser `AudioWorklet` closed-loop engine (`fluctara-closedloop` / `fluctara-wasm`), Tier-1 cortical phase-locking modes (`SWS PLAS`, `Theta-Gamma PAC`) fail closed with `RouteRefusalCode::RouteLatencyUnmeasured` (`route_latency_unmeasured`, code `4`) whenever audio output latency is not positively measured by the host and no calibrated `< 40 ms` acoustic loopback receipt is supplied (since 2026-11-25), while `0.1 Hz` RSA baroreflex pacing remains admissible. Any positive overflow delta in the SPSC `SharedArrayBuffer` ring counter (`header[2]`) latches `ClosedLoopTrustGate` to `Off` and emits a `trust_fault` (`ring_overflow`) notice until an explicit operator trust reset; a zero-delta report carries no frame and delegates to silence staleness enforcement (never admitting on its own). Both the Rust and Python trust-gate twins are verified against the shared vector table `tests/fixtures/closedloop_trust_vectors.json`. Closed-loop rhythm coupling resolves its Kuramoto oscillator indices from the loaded program's declared `node_roles` metadata (`OscillatorRole`: `slow_oscillation`, `theta`, `gamma`, `respiratory`, emitted on compiled 16-node connectomes by `KuramotoProtocolCompiler` and validated for uniqueness in both Rust and `ReferenceCompiledKuramotoV1`) instead of fixed array positions: `Theta-Gamma PAC` binds to the `theta` node and `0.1 Hz` RSA binds to the `respiratory` node. Requesting a mode whose role is absent in the loaded network is refused with a caller-safe error (`ClosedLoopEngineError::MissingOscillatorRole` / `mode_refused`) and held silent at render time (`RouteRefusalCode::MissingOscillatorRole`, code `5`). Cardiac IBI coupling in RSA mode measures deviations against a per-slot artefact-gated RR interval baseline (5-beat median warm-up, ±25% successive beat-to-beat missed-peak/ectopic gating against the preceding normal RR interval per Malik et al. 1996 / Clifford 2002 / Lipponen & Tarvainen 2019 with 5-beat sustained-shift re-seeding, keeping the 60-beat moving mean strictly as the deviation reference so large-amplitude ±35% RSA passes unclipped) rather than a fixed 1000 ms constant. Narrowband cortical slots (`SWS PLAS`, `Theta-Gamma PAC`) also support causal State-Space Phase Estimator (`SSPE`) harmonic-oscillator Kalman forecasting (`fluctara_signal::SspePhaseForecaster`, Matsuda & Komaki 2017 / Wodeyar et al. 2021 *eLife* 10:e68803, Joseph-form covariance updates with projected-normal circular phase variance $\sigma_\phi^2$ — exact for isotropic Gaussian covariance $P = \sigma^2 I_2$ and a tangential-projection approximation $\sigma_\perp^2 = \mathbf{u}_\theta^\top P \mathbf{u}_\theta$ for anisotropic Kalman posteriors — and companion causal Burg AR(p) predictor `fluctara_signal::BurgArPredictor` with $|k_m| < 1$). By default (`SspeScaleMode::AdaptiveRms`), incoming samples are causally normalised by a 2-second running RMS estimate so `process_noise_var` (`1e-3`) and `observation_noise_var` (`2.0`) act as dimensionless variance ratios and the `Hold` gate is strictly unit-independent across volt (`1e-5 V`) and microvolt (`50 µV`) streams; callers supplying EM-fitted physical variances may opt into `SspeScaleMode::FixedUnits` (whose calibration is sensitive to misspecified `observation_noise_var`). Whenever predicted $\sigma_\phi^2(t+\tau)$ breaches the configured radian-squared ceiling, both Rust `ClosedLoopTrustGate` and Python `ControlTrustGate` transition to `Hold` rather than firing an inaccurate pulse, and the latest slot variance is readable via `sspe_last_variance_rad2`.

### Reproducible WebAssembly build

Fluctara ships two WebAssembly binaries compiled from `fluctara-rs/`:

- `fluctara_worklet_wasm_bg.wasm` (`crates/fluctara-worklet-wasm`, strictly `< 120 KB`, zero JavaScript imports): real-time `AudioWorklet` closed-loop engine (`closedloop_worklet_*` numeric ABI) and tactile vibration-dose limiter (`tactile_dose_*`), compiled with `opt-level = "z"`, `panic = "abort"`, and `wasm-opt -Oz`.
- `fluctara_wasm_bg.wasm` (`crates/fluctara-wasm`, plus `fluctara_wasm.js`, `fluctara_wasm.d.ts`, and `fluctara_wasm_bg.wasm.d.ts`): main-thread browser engine for calibration loopback qualification, synthesis, Kuramoto twins, artefact conditioning, and partitioned-FFT convolution.

Rebuild both binaries reproducibly (stripping local `rust-src` sysroot paths) from `fluctara-rs/`, on the toolchain the manifest records (the bytes depend on the rustc version; the engine now shipped was built with 1.101.0):

```bash
export RUSTUP_TOOLCHAIN=1.101.0  # before the remap below reads the sysroot
export CARGO_PROFILE_RELEASE_OPT_LEVEL=z
export CARGO_PROFILE_RELEASE_PANIC=abort
RUSTFLAGS="-Ctarget-feature=-reference-types --remap-path-prefix=$(rustc --print sysroot)/lib/rustlib/src/rust=/rustc/$(rustc -vV | awk '/commit-hash/{print $2}') --remap-path-prefix=${CARGO_HOME:-$HOME/.cargo}/registry/src=/cargo/registry/src" \
  wasm-pack build crates/fluctara-wasm --target web --release
RUSTFLAGS="-Ctarget-feature=-reference-types --remap-path-prefix=$(rustc --print sysroot)/lib/rustlib/src/rust=/rustc/$(rustc -vV | awk '/commit-hash/{print $2}') --remap-path-prefix=${CARGO_HOME:-$HOME/.cargo}/registry/src=/cargo/registry/src" \
  wasm-pack build crates/fluctara-worklet-wasm --target web --release
```

Copy the resulting `fluctara_wasm_bg.wasm`, `fluctara_wasm.js`, `fluctara_wasm.d.ts`, `fluctara_wasm_bg.wasm.d.ts`, and `fluctara_worklet_wasm_bg.wasm` into `src/fluctara/static/wasm/` and the byte-identical `fluctara_wasm_bg.wasm` and `fluctara_worklet_wasm_bg.wasm` into `fluctara-app/public/`.

The shipped binaries are tied to the Rust sources they compile by `src/fluctara/static/wasm/PROVENANCE.json`: the digest of each artefact, the toolchain that built them, and a fingerprint of every input of `fluctara-wasm` and `fluctara-worklet-wasm` — both crates and their non-dev path dependencies (followed through the workspace), the workspace manifest, and the `Cargo.lock` entries they can reach. Tests, benches, examples and build output are not inputs. After a rebuild, record it from the repository root, writing the app's copy too:

```bash
python tools/wasm_provenance.py record --rustc 1.101.0 --wasm-pack 0.15.2 --app ../fluctara-app
```

`python tools/wasm_provenance.py check` fails when an artefact differs from its record, when `fluctara_worklet_wasm_bg.wasm` exceeds its `120,000`-byte budget, or when any input changed since the binaries were built; `tests/unit/test_wasm_provenance.py` runs it on every test run, and the app's `src/lib/wasm-provenance.test.ts` checks both `public/fluctara_wasm_bg.wasm` and `public/fluctara_worklet_wasm_bg.wasm` against `config/wasm-provenance.json`. `python tools/wasm_provenance.py rebuild` runs the recipe above with the recorded toolchain, in a copy of `fluctara-rs/` with a new target directory so no earlier build is reused, and fails unless every artefact it produces is byte-identical to the shipped one (`--workdir` keeps that copy and target off `TMPDIR`). A manifest that leaves out any artefact, its inputs or its toolchain is refused rather than compared partially.

**Client messages:**

| Action    | Payload     | Description                                                       |
|-----------|-------------|-------------------------------------------------------------------|
| `start`   | —           | Initialise the Rust engine and start the closed-loop coordinator. |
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

## Unified Causal Sleep Authenticity & Micro-Arousal Veto Gate

`fluctara_closedloop::SleepCueGate` (exposed through `ClosedLoopAudioEngine::configure_sleep_gate`, PyO3 `RustSleepCueGate`, WebAssembly `WasmSleepCueGate` / `closedloop_worklet_configure_sleep_gate_from_staging`, and `fluctara.sleep.sleep_gate.UnifiedSleepCueGate`) provides Fluctara's shared causal N2/N3 sleep-authenticity and micro-arousal veto contract for `SwsPlas` and downstream overnight cue actuators: Feeding a `RealtimeQualityFlag::Invalid` packet on slot 0 injects a non-finite veto into `SleepCueGate`, which arms the full `30 s` cooldown and resets the `60 s` N2/N3 entry hysteresis (requiring `>= 90 s` of continuous clean N2/N3 before cues re-admit).

- **Default gate:** a host that configures no gate gets these default thresholds at the rate of its slot 0 packets (`64` to `2048 Hz`), attached with the first packet in `SwsPlas` mode. Without a gate, for example before the first packet, `SwsPlas` is refused. `disable_sleep_gate` returns from a configured gate to the default one.
- **Interrupted recordings:** a pause of more than `2 s` between slot 0 packets, unplugging slot 0, or clearing a latched trust gate begins the `60 s` entry again and arms the full cooldown.
- **Sustained N2/N3 entry hysteresis:** requires `0.5–4.0 Hz` delta/total power ratio `>= 0.45` and slow-wave RMS envelope `>= 18.0 µV` continuously for at least `60.0 s` before admitting cues.
- **Immediate `30.0 s` micro-arousal veto:** immediately refuses cues (and publishes `RouteRefusalCode::SleepGateVetoed = 6` on `SwsPlas`, smoothly slewing output to silence) on `8–13 Hz` alpha bursts, `18–30 Hz` high-beta arousals, IMU motion `>= 0.15 g`, or any non-finite input sample while tolerating `15 Hz` N2 sigma spindles.
- **Fail-closed ONNX weight integrity (`fluctara-onnx`):** `verify_model_sha256`, `load_verified_session`, and `resolve_biosignal_backend` (PyO3 `py_verify_onnx_model_sha256` / `py_resolve_biosignal_backend`) verify bounded regular files against pinned 64-hex SHA-256 digests in memory (eliminating TOCTOU races), refuse any single-byte tamper or unpinned model path fail-closed, and resolve cleanly to deterministic rule-based DSP fallback when no ONNX model is configured. On x86-64 hosts without AVX2, digest verification remains available. Loading a configured model raises a runtime availability error even for valid weights. Only an unconfigured model selects the rule-based backend.
- **Scope boundary:** all sleep-gate outputs are deterministic DSP gating signals for cue safety and do not constitute clinical polysomnography, medical sleep staging, or therapeutic efficacy.

## Native Host Core (`fluctara-host-core`)

`fluctara-rs/crates/fluctara-host-core` packages Fluctara's shared DSP (`fluctara-dsp-core`, `fluctara-audio` without optional ONNX/parallel features), real-time closed-loop (`fluctara-closedloop`), and signal-conditioning (`fluctara-signal`) engines behind two complementary native contracts for future desktop and mobile hosts without introducing separate host repositories:

- **Versioned C99 ABI (`include/fluctara_host.h`):** exports `FLUCTARA_HOST_ABI_VERSION = 1`, opaque handles (`FluctaraHostSynthesizer`, `FluctaraHostLimiter`, `FluctaraHostDcBlocker`, `FluctaraHostClosedLoop`, `FluctaraHostSspe`, `FluctaraHostArtifactPipeline`), runtime `sizeof(...)` layout verification via `fluctara_host_abi_info`, caller-safe `FluctaraHostStatus` error codes, and a `catch_unwind` panic firewall across all 34 exported `fluctara_host_*` symbols.
- **UniFFI multi-language bindings (`src/uniffi_api.rs`, `--features bindgen-cli` `fluctara-uniffi-bindgen`):** generates deterministic Swift (`.swift`, `.h`, `.modulemap`), Kotlin (`.kt`), and Python bindings directly from the compiled `fluctara-host-core` library.
- **Bit-exact WebAssembly parity:** `tests/unit/test_host_core_wasm_parity.py` compiles a real C99 binary (`tests/c_abi_smoke.c`), executes live UniFFI Python bindings, and verifies `0`-ULP IEEE-754 bit-exact equality against the shipped `src/fluctara/static/wasm/fluctara_wasm_bg.wasm` binary across binaural/isochronic synthesis, symmetric DC blocking, lookahead true-peak limiting, closed-loop RSA quantum rendering + 16-slot telemetry, SSPE Kalman forecasting, and online artefact cleaning.

## Ocular Pupillometry & Periocular EOG: `/api/v1/closedloop/ocular`

**Module:** `src/fluctara/api/v1/closedloop_ocular.py` (library package `fluctara.devices.ocular`)

| Method | Path | Request Model | Description |
|--------|------|---------------|-------------|
| GET | `/api/v1/closedloop/ocular/profiles` | — | Return ocular hardware reference profiles (`Pupil Labs Core`, `Gazepoint GP3 HD`, and generic labelled LSL pupillometry marked `ADAPTER_IMPLEMENTED_UNQUALIFIED`; `Tobii Pro Fusion` and `SR Research EyeLink` marked `NOT_INTEGRATED` until vendor readers exist; zero video persistence `NONE_EPHEMERAL_NUMERICAL_ONLY`). Pupil Labs Neon is excluded because `pupil-labs/lsl-relay` exports `[x, y]` gaze pixels without pupil diameter. |
| POST | `/api/v1/closedloop/ocular/pupillometry` | `PupillometryRequest` | Condition numerical gaze and pupil-diameter samples (`0.8–10.0 mm`) against blink occlusions (linearly interpolating internal gaps `<= 250 ms` and excluding longer or boundary drops without extrapolation) and compute `tonic_pupil_dilation_index = 1 / (1 + exp(−1.5 * (mean_pupil_mm − baseline_pupil_mm)))` in `(0, 1)`. Strongly confounded by ambient luminance (pupillary light reflex); does not directly measure LC-NE neural activity. Requires `PUR-BIOMETRIC`. |
| POST | `/api/v1/closedloop/ocular/eog` | `EogRequest` | Extract vertical EOG blink rate, blink-masked (`±200 ms` default, configurable) saccadic burst rate, and 1-second `saccade_active_bin_fraction` from periocular VEOG and optional HEOG waveforms (un-staged EOG activity, not polysomnographic REM density). Requires `PUR-BIOMETRIC`. |

Local LSL gaze intake (`fluctara.devices.ocular.pupil_lsl.capture_pupil_lsl_chunk`) maps channels strictly from `<desc><channels>` labels and case-sensitive SI/UCUM length/angle units (supporting Pupil Core `App-PupilLabs` 22-channel streams with `diameter0_3d`/`diameter1_3d` in mm and refusing unlabelled or pixel-only relays such as Neon `[x, y]` with `OcularLslSchemaError`). Gazepoint Open Gaze API v2.0 local TCP reading (`fluctara.devices.ocular.gazepoint_tcp.read_local_gazepoint_tcp_samples`) enables `TIME`, `POG_FIX`, `PUPIL_LEFT/RIGHT`, `EYE_LEFT/RIGHT`, and `DATA`, gates SI-metre `LPUPILD`/`RPUPILD` on `LPUPILV`/`RPUPILV`, supports exact `atan2` visual angle when physical display dimensions and viewing distance are provided (falling back to an approximate linear screen-fraction FOV projection otherwise), enforces `local_hardware_transports_enabled()`, restricts hosts to loopback or RFC 1918 private LAN addresses under a 256 KiB read cap, and never requests or persists eye/scene video frames.
