/* tslint:disable */
/* eslint-disable */

/**
 * Browser-facing WebAssembly wrapper for [`ArtifactPipeline`] (Online ASR `>= 8 ch` + 4-ch
 * micro-veto fallback, IMU-referenced RLS/NLMS motion canceller, and adaptive 50/60 Hz notch).
 *
 * Uses a lean numeric/typed-array ABI (zero JSON/serde runtime overhead) backed by preallocated
 * [`ArtifactBlockScratch`] telemetry and the exact pure-`libm` mathematics of native
 * `fluctara-signal` and PyO3 `RustArtifactPipeline`. Outputs are signal-conditioning estimates
 * and artefact flags, not clinical EEG interpretation or diagnostic determinations.
 */
export class WasmArtifactPipeline {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Return the locked mains notch frequency (`50.0`, `60.0`, or `NaN` when unlocked/off).
     */
    active_mains_hz(): number;
    /**
     * Return the currently active spatial cleaning mode (`"online_asr"` or `"channel_micro_veto_fallback"`).
     */
    active_mode(): string;
    /**
     * Calibrate Online ASR from a channel-major flat baseline buffer (`n_channels * n_samples`).
     */
    calibrate_asr_flat(baseline_flat: Float64Array | number[], n_samples: number): void;
    /**
     * Construct a validated default [`WasmArtifactPipeline`] (`rls` + `auto` 50/60 Hz notch).
     */
    static default_for(sample_rate_hz: number, n_channels: number, imu_axes: number): WasmArtifactPipeline;
    /**
     * Return whether Online ASR calibration is loaded (`n_channels >= 8`).
     */
    is_asr_calibrated(): boolean;
    /**
     * Return the locked mains frequency from the latest block (`50.0`, `60.0`, or `NaN`).
     */
    last_active_mains_hz(): number;
    /**
     * Return the number of ASR components reconstructed in the latest block.
     */
    last_asr_rejected_components(): number;
    /**
     * Return whether the latest block triggered micro-veto or full-rank ASR rejection.
     */
    last_block_vetoed(): boolean;
    /**
     * Return the mean IMU-cancelled RMS ($\mu\text{V}$) from the latest block.
     */
    last_imu_cancelled_rms(): number;
    /**
     * Return a bitmask (`bit ch == 1` iff channel `ch` triggered micro-veto) for up to 32 channels.
     */
    last_micro_veto_mask(): number;
    /**
     * Return the spatial cleaning mode of the latest processed block (`"online_asr"` or `"channel_micro_veto_fallback"`).
     */
    last_mode(): string;
    /**
     * Construct a validated default [`WasmArtifactPipeline`] for `n_channels` EEG and
     * `imu_axes` synchronised IMU channels at `sample_rate_hz` Hz (`imu_mode`: `0=rls`, `1=nlms`;
     * `mains_mode`: `0=auto`, `1=off`, `2=50hz`, `3=60hz`).
     */
    constructor(sample_rate_hz: number, n_channels: number, imu_axes: number, imu_mode: number, mains_mode: number);
    /**
     * Clean a channel-major EEG block (`n_channels * n_samples`) with optional channel-major
     * IMU reference (`imu_axes * n_samples`), returning the cleaned channel-major `Float64Array`
     * and updating the zero-allocation telemetry accessors (`last_*`).
     *
     * On error (shape mismatch or non-finite samples), resets telemetry fail-closed with
     * `last_block_vetoed() == true` so callers that catch the error never inspect stale data
     * from an earlier clean block.
     */
    process_block_flat(eeg_flat: Float64Array | number[], n_samples: number, imu_flat?: Float64Array | number[] | null): Float64Array;
    /**
     * Reset notch, IMU adaptive weights, and ASR crossfade state while retaining calibration.
     */
    reset(): void;
}

/**
 * Deterministic audio generators bound to one sample rate, exposed to JavaScript.
 *
 * The instance owns a binaural and an isochronic generator built for the rate
 * given at construction, retaining oscillator and pulse phases across consecutive
 * block calls so streamed chunks join without boundary clicks until [`Self::reset`].
 * A host whose audio context runs at another rate must construct a new synthesizer
 * rather than expect this one to follow.
 */
export class WasmAudioSynthesizer {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Generate a phase-continuous block of binaural audio as interleaved stereo `Float32Array`.
     *
     * Changes to `carrier_hz`, `beat_hz`, or `amplitude` between consecutive blocks glide
     * linearly per sample over 12 ms so live parameter updates produce no click or zipper noise.
     * Generating zero samples is a state-preserving no-op matching `fluctara-host-core`.
     */
    generate_binaural(carrier_hz: number, beat_hz: number, amplitude: number, num_samples: number): Float32Array;
    /**
     * Generate a phase-continuous block of isochronic audio as mono `Float32Array`.
     *
     * Changes to `carrier_hz`, `pulse_hz`, or `amplitude` between consecutive blocks glide
     * linearly per sample over 12 ms so live parameter updates produce no click or zipper noise.
     * Generating zero samples is a state-preserving no-op matching `fluctara-host-core`.
     */
    generate_isochronic(carrier_hz: number, pulse_hz: number, amplitude: number, duty_cycle: number, num_samples: number): Float32Array;
    /**
     * Construct a synthesizer generating at `sample_rate` hertz.
     *
     * Installs the hook that forwards a Rust panic to the browser console;
     * without it a panic in WebAssembly surfaces only as an `unreachable` trap
     * with nothing naming its cause. Installing it more than once is harmless.
     *
     * The rate is taken as given. It is not checked against the rate the host's
     * audio context actually runs at, so a mismatch is the host's to notice.
     */
    constructor(sample_rate: number);
    /**
     * Reset binaural and isochronic oscillator phases and parameter smoothers to time zero.
     */
    reset(): void;
    /**
     * Return the sample rate this synthesizer generates for, in hertz.
     */
    sample_rate(): number;
}

/**
 * Typed `wasm-bindgen` wrapper around [`BurgArPredictor`] (`1 <= order <= 24`).
 */
export class WasmBurgArPredictor {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Return the fitted AR coefficients as a `Float64Array`.
     */
    coefficients(): Float64Array;
    /**
     * Fit Burg AR(p) parameters and return the one-step prediction error variance.
     */
    fit(): number;
    /**
     * Forecast `steps` future samples as a `Float64Array`.
     */
    forecast(steps: number): Float64Array;
    /**
     * Cross-validate phase at `horizon_s` seconds via causal Burg extrapolation.
     */
    forecast_phase_rad(sample_rate_hz: number, center_hz: number, horizon_s: number): number;
    /**
     * Construct a causal Burg AR(p) predictor.
     */
    constructor(order: number, window: number);
    /**
     * Push a contiguous batch of causal samples into the sliding ring buffer.
     */
    push_batch(samples: Float64Array | number[]): void;
    /**
     * Push one causal sample into the sliding ring buffer.
     */
    push_sample(sample: number): void;
    /**
     * Return the fitted reflection coefficients ($|k_m| < 1$) as a `Float64Array`.
     */
    reflection_coefficients(): Float64Array;
    /**
     * Reset all buffered history and fitted parameters.
     */
    reset(): void;
}

/**
 * Typed `wasm-bindgen` wrapper around [`ClosedLoopAudioEngine`] for main-thread and Node parity callers.
 */
export class WasmClosedLoopEngine {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Attach a causal State-Space Phase Estimator (SSPE) Kalman forecaster to `slot_idx`.
     *
     * `params` holds 6 or 7 `f64` values: `[sample_rate_hz, center_hz, damping_a,
     * process_noise_var, observation_noise_var, initial_cov, adaptive_rms_flag?]`.
     */
    configure_sspe_slot(slot_idx: number, params: Float64Array | number[]): void;
    /**
     * Detach any SSPE forecaster attached to `slot_idx`.
     */
    disable_sspe_slot(slot_idx: number): void;
    /**
     * Ingest contiguous sensor samples into preallocated slot `slot_idx` (`0..8`).
     */
    ingest_samples(slot_idx: number, samples: Float64Array | number[], sample_rate_hz: number, clock_uncertainty_ns: number, quality_flag_code: number, host_enqueue_ms: number): void;
    /**
     * Load a validated `CompiledKuramotoProgramV1` JSON string into the internal oscillator twin.
     */
    load_compiled_program(program_json: string): void;
    /**
     * Return the configured posterior circular phase-variance ceiling ($\text{rad}^2$).
     */
    max_phase_variance_rad2(): number;
    /**
     * Construct a typed WebAssembly closed-loop engine (`mode_code`: `0 = SwsPlas`, `1 = ThetaGammaPac`, `2 = RsaBaroreflex`).
     */
    constructor(sample_rate: number, mode_code: number);
    /**
     * Render `frames` stereo samples at `host_now_ms` and return interleaved stereo `Float32Array`.
     */
    render_interleaved(frames: number, host_now_ms: number): Float32Array;
    /**
     * Report `dropped_slots` lost in the lock-free sensor ring at `host_now_ms` and return the trust admission code (`0 = Admit`, `1 = Hold`, `2 = Off`).
     */
    report_ring_overflow(dropped_slots: number, host_now_ms: number): number;
    /**
     * Reset all internal engine states to `t = 0`.
     */
    reset(): void;
    /**
     * Clear a latched `Off` trust state.
     */
    reset_trust(): void;
    /**
     * Return the cumulative count of dropped sensor ring slots observed since the last reset.
     */
    ring_overflow_slots(): number;
    /**
     * Configure the posterior circular phase-variance ceiling ($\text{rad}^2$) on the trust gate.
     */
    set_max_phase_variance_rad2(limit_rad2: number): void;
    /**
     * Update the active closed-loop mode (`0..=2`).
     *
     * Refuses with a caller-safe message when the loaded oscillator network does not declare
     * the rhythm role required by the requested mode.
     */
    set_mode(mode_code: number): void;
    /**
     * Update observed output route latency (ms), Bluetooth `A2DP` flag, and latency-measured flag.
     */
    set_route_profile(output_latency_ms: number, is_bluetooth_a2dp: boolean, latency_measured: boolean): void;
    /**
     * Return the most recently evaluated SSPE posterior circular phase variance ($\text{rad}^2$)
     * for `slot_idx`, or `NaN` when no SSPE forecaster is attached.
     */
    sspe_last_variance_rad2(slot_idx: number): number;
    /**
     * Return a copy of the 16-element telemetry vector as a `Float64Array`.
     */
    telemetry(): Float64Array;
}

/**
 * Browser-facing WebAssembly wrapper for [`CompiledKuramotoV1`].
 *
 * Executes the identical pure-Rust `libm` + `Pcg64Mcg` conduction-delayed
 * Kuramoto-Sakaguchi-PRC kernel as native `fluctara-physics` and PyO3
 * `RustCompiledKuramoto`, preserving IEEE-754 phase bit equality across targets.
 * Simulation outputs are mathematical model readouts, not physiological measurements.
 */
export class WasmCompiledKuramoto {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Clear all runtime sensor observations (`quality = 0.0`).
     */
    clear_observations(): void;
    /**
     * Validate and compile a `fluctara.compiled-kuramoto-program.v1` JSON string.
     */
    constructor(program_json: string);
    /**
     * Return raw IEEE-754 `u64` bit patterns of the oscillator phases as a `BigUint64Array`.
     */
    phase_bits(): BigUint64Array;
    /**
     * Return a copy of the current oscillator phases in radians as a `Float64Array`.
     */
    phases(): Float64Array;
    /**
     * Reset solver state, delay history, metastability ring, and RNG to `t = 0`.
     */
    reset(): void;
    /**
     * Attach or update one hot-plugged runtime sensor observation channel.
     */
    set_observation(obs_idx: number, phase_rad: number, omega_rad_s: number, quality: number, latency_s: number): void;
    /**
     * Replace all oscillator phases atomically and re-seed the conduction-delay history ring.
     */
    set_phases(phases: Float64Array | number[]): void;
    /**
     * Update normalised actuation drive envelopes `u_m` in `[0, 1]`.
     */
    set_stimulus_drives(drives: Float64Array | number[]): void;
    /**
     * Return the current `CompiledKuramotoSnapshot` object without advancing time.
     */
    snapshot(): any;
    /**
     * Advance the network by `n_steps` and return a serialised `CompiledKuramotoSnapshot` object.
     */
    step(n_steps: number): any;
}

/**
 * Browser-facing WebAssembly wrapper for [`CompiledKuramotoV2`].
 *
 * Runs the identical pure-Rust `libm` + `Pcg64Mcg` complex Stuart-Landau
 * multi-organ oscillator integrator (with dual fast/slow delay rings, $n:m$
 * harmonic phase, RSA phase-to-frequency, and PAC phase-to-amplitude coupling)
 * as native `fluctara-physics` and PyO3 `RustCompiledKuramotoV2`, yielding
 * bit-identical IEEE-754 state trajectories across `x86_64` and `wasm32`.
 *
 * Outputs are computational oscillator hypotheses, not biological or clinical
 * measurements.
 */
export class WasmCompiledKuramotoV2 {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Query linearly interpolated delayed state `[re, im]` from `"fast"` or `"slow"` ring.
     */
    delayed_state(node: number, delay_s: number, ring: string): Float64Array;
    /**
     * Return fast delay ring sample capacity per node.
     */
    fast_ring_capacity(): number;
    /**
     * Return current imaginary coordinates $y_i$ as exact 16-digit lowercase IEEE-754 hex strings.
     */
    im_hex(): string[];
    /**
     * Construct and validate a v2 Stuart-Landau solver from a JSON program string.
     */
    constructor(program_json: string);
    /**
     * Return oscillator count $N$.
     */
    node_count(): number;
    /**
     * Return current real coordinates $x_i$ as exact 16-digit lowercase IEEE-754 hex strings.
     */
    re_hex(): string[];
    /**
     * Reset solver state, dual delay rings, and PRNG to `step_index = 0`.
     */
    reset(): void;
    /**
     * Return slow decimated delay ring sample capacity per node.
     */
    slow_ring_capacity(): number;
    /**
     * Return the current snapshot object without advancing simulation time.
     */
    snapshot(): any;
    /**
     * Advance the solver by `n_steps` and return a snapshot object.
     */
    step(n_steps: number): any;
}

/**
 * Lean numeric-ABI WebAssembly binding for the lookahead true-peak brickwall limiter.
 */
export class WasmLookaheadTruePeakLimiter {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Return the exact causal lookahead latency in sample frames.
     */
    latency_frames(): number;
    /**
     * Construct a lookahead true-peak limiter at `sample_rate_hz`.
     */
    constructor(sample_rate_hz: number, ceiling_dbtp: number, lookahead_ms: number, release_ms: number);
    /**
     * Process interleaved stereo (`L, R, …`) samples through the brickwall limiter.
     */
    process_interleaved(interleaved: Float32Array | number[]): Float32Array;
    /**
     * Reset delay lines, FIR histories, and gain state to unity.
     */
    reset(): void;
}

/**
 * Browser-facing WebAssembly wrapper for guided 3-second acoustic round-trip loopback qualification.
 *
 * Generates a `<= -20 dBFS` complementary Golay (`L = 2048`) or 11-stage MLS (`L = 2047`)
 * stimulus and correlates the recorded microphone capture to estimate the conservative
 * round-trip (output + input) upper bound on audio output latency. Outputs are user-attested
 * client timing estimates, never hardware cryptographic attestation or clinical instrumentation.
 */
export class WasmLoopbackQualifier {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Correlate a recorded mono `Float32Array` capture and return a JSON bundle containing
     * both `result` and the canonical SHA-256-bound `timing_report` (`fluctara.timing-qualification.v1`).
     */
    analyze_and_build_bundle_json(recorded: Float32Array | number[], output_device_label: string, observed_at_utc: string, expires_at_utc: string, environment_tag: string): string;
    /**
     * Correlate a recorded mono `Float32Array` capture and return the qualification result object.
     */
    analyze_capture(recorded: Float32Array | number[]): any;
    /**
     * Return the total guided capture duration in seconds.
     */
    duration_s(): number;
    /**
     * Construct a loopback qualifier for `sample_rate_hz`, `probe_kind` (`"golay_pair_2048"` or
     * `"mls_2047"`), peak `amplitude` (`<= 0.1` / `-20 dBFS`), and `repeats` (`1..=5`).
     */
    constructor(sample_rate_hz: number, probe_kind: string, amplitude: number, repeats: number);
    /**
     * Return the bounded `<= -20 dBFS` mono playback stimulus as a `Float32Array`.
     */
    probe_samples(): Float32Array;
    /**
     * Return the configured sample rate in hertz.
     */
    sample_rate_hz(): number;
    /**
     * Return the required total microphone capture length in samples.
     */
    total_capture_samples(): number;
}

/**
 * Lean numeric-ABI WebAssembly binding for native monaural-beat synthesis.
 */
export class WasmMonauralBeatGenerator {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Render `num_frames` of interleaved stereo (`L, R, …`) monaural-beat samples.
     */
    generate_interleaved(num_frames: number): Float32Array;
    /**
     * Construct a monaural-beat generator at `sample_rate_hz`.
     */
    constructor(sample_rate_hz: number, carrier_hz: number, beat_hz: number, amplitude: number);
    /**
     * Reset oscillator phases to zero and snap active parameter ramps.
     */
    reset(): void;
    /**
     * Smoothly retune `carrier_hz`, `beat_hz`, and `amplitude` over 12 ms.
     */
    set_params(carrier_hz: number, beat_hz: number, amplitude: number): void;
}

/**
 * Lean numeric-ABI WebAssembly binding for the `128`-frame non-uniform Gardner partitioned FFT convolver.
 */
export class WasmPartitionedConvolver {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Return the estimated heap memory footprint of this convolver in bytes.
     */
    estimated_memory_bytes(): number;
    /**
     * Construct a partitioned overlap-save convolver from `ir` at `sample_rate_hz`.
     */
    constructor(ir: Float32Array | number[], sample_rate_hz: number);
    /**
     * Return the number of `128`-sample uniform-equivalent FFT partitions.
     */
    num_partitions(): number;
    /**
     * Convolve an input slice and return the linear convolution as a `Float32Array`.
     */
    process(input: Float32Array | number[]): Float32Array;
    /**
     * Reset input overlap memory and frequency-domain delay lines to zero.
     */
    reset(): void;
}

/**
 * Browser-facing WebAssembly wrapper for [`SensorProjector`].
 *
 * Executes the identical `libm` causal complex baseband quadrature demodulator,
 * 2nd-order Costas PLL, and cardiac inter-beat-interval phase interpolator over
 * `fluctara.frame.v1` JSON frames as native `fluctara-signal` and PyO3
 * `RustSensorProjector`. Projected observables are mathematical DSP states, not
 * clinical measurements.
 */
export class WasmSensorProjector {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Return the count of currently active sensor streams.
     */
    active_stream_count(): number;
    /**
     * Configure causal phase-extraction parameters from a JSON `ChannelProjectionConfig` object.
     */
    configure_channel(stream_id: string, channel_index: number, config_json: string): void;
    /**
     * Return Tier-3 empirical `PLV` and `wPLI` shrinkage pairs across active channels.
     */
    empirical_shrinkage_pairs(): any;
    /**
     * Validate and project one `fluctara.frame.v1` `SignalFrame` JSON string.
     */
    ingest_frame_json(frame_json: string): any;
    /**
     * Construct an empty [`WasmSensorProjector`] with no active streams.
     */
    constructor();
    /**
     * Clear all active stream states and empirical shrinkage accumulators.
     */
    reset(): void;
    /**
     * Hot-unplug `stream_id` and return zero-quality Kuramoto slot updates.
     */
    unplug_stream(stream_id: string): any;
}

/**
 * Browser-facing WebAssembly wrapper for [`ShokzBoneConductionRouter`].
 */
export class WasmShokzBoneConductionRouter {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Construct a validated air+bone phase router at `sample_rate_hz`.
     */
    constructor(sample_rate_hz: number, bone_delay_ms: number, bone_trim_db: number, invert_bone_polarity: boolean);
    /**
     * Route stereo air and stereo bone buffers into 4-channel interleaved `Float32Array` (`[aL, aR, bL, bR, ...]`).
     */
    process_four_channel_interleaved(air_l: Float32Array | number[], air_r: Float32Array | number[], bone_l: Float32Array | number[], bone_r: Float32Array | number[]): Float32Array;
    /**
     * Reset fractional delay-line histories to zero.
     */
    reset(): void;
    /**
     * Set the single physiological-safety scale factor in `[0.0, 1.0]` for the bone stem.
     */
    set_safety_scale(scale: number): void;
}

/**
 * Lean numeric-ABI `wasm-bindgen` wrapper around [`SleepCueGate`].
 *
 * Telemetry snapshots are returned as a 10-element `Float64Array`:
 * `[stage_code, veto_reason_code, cues_admitted, cooldown_remaining_s, sustained_n2_n3_s,
 * delta_total_ratio, slow_wave_rms_uv, alpha_fast_ratio, high_beta_fast_ratio, arousal_veto_count]`.
 */
export class WasmSleepCueGate {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Return whether cues are currently admitted.
     */
    cues_admitted(): boolean;
    /**
     * Construct a [`SleepCueGate`] from `1..=9` numeric configuration parameters.
     */
    constructor(params: Float64Array | number[]);
    /**
     * Observe asynchronous dynamic IMU acceleration (`g`) without stepping EEG filters.
     */
    observe_imu_motion(imu_delta_g: number): Float64Array;
    /**
     * Reset all filter state, hysteresis, and arousal cooldown counters.
     */
    reset(): void;
    /**
     * Return the current 10-element telemetry snapshot without advancing state.
     */
    snapshot(): Float64Array;
    /**
     * Ingest a contiguous block of EEG samples (`µV`), returning the final 10-element snapshot.
     */
    update_block(eeg_uv: Float64Array | number[]): Float64Array;
    /**
     * Ingest one causal EEG sample (`µV`) and dynamic IMU magnitude (`g`), returning the 10-element snapshot.
     */
    update_sample(eeg_uv: number, imu_delta_g: number): Float64Array;
}

/**
 * Lean numeric-ABI WebAssembly binding for phase-locked `Spatial-AM` modulation.
 */
export class WasmSpatialAmProcessor {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Construct a `Spatial-AM` envelope processor at `sample_rate_hz`.
     */
    constructor(sample_rate_hz: number, mod_hz: number, depth: number, interaural_phase_offset_rad: number);
    /**
     * Process interleaved stereo (`L, R, …`) samples and return modulated interleaved PCM.
     */
    process_interleaved(interleaved: Float32Array | number[]): Float32Array;
    /**
     * Reset envelope phase to zero and snap parameter ramps.
     */
    reset(): void;
    /**
     * Smoothly retune modulation rate, depth, and interaural phase offset over 12 ms.
     */
    set_params(mod_hz: number, depth: number, interaural_phase_offset_rad: number): void;
}

/**
 * Typed `wasm-bindgen` wrapper around [`SspePhaseForecaster`] for exact `wasm32 == x86_64 == PyO3` parity.
 */
export class WasmSspeForecaster {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Construct a validated State-Space Phase Estimator (SSPE) forecaster.
     *
     * When `adaptive_rms` is `true`, incoming samples are causally normalised by a 2-second
     * running RMS estimate so `process_noise_var` and `observation_noise_var` act as
     * dimensionless ratios to input variance.
     */
    constructor(sample_rate_hz: number, center_hz: number, damping_a: number, process_noise_var: number, observation_noise_var: number, initial_cov: number, adaptive_rms: boolean);
    /**
     * Predict forward by `horizon_s` seconds and return the 13-element forecast vector.
     */
    predict_horizon(horizon_s: number): Float64Array;
    /**
     * Reset Kalman state mean and covariance to initial values.
     */
    reset(): void;
    /**
     * Ingest a contiguous slice of causal samples and return the final 13-element forecast vector.
     */
    update_batch(samples: Float64Array | number[]): Float64Array;
    /**
     * Ingest one causal sample and return the 13-element forecast vector as `Float64Array`.
     */
    update(sample: number): Float64Array;
}

/**
 * Lean numeric-ABI WebAssembly binding for stereo loudness-normalised partitioned convolution.
 */
export class WasmStereoPartitionedConvolver {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Return the estimated total heap memory footprint of this stereo convolver in bytes.
     */
    estimated_memory_bytes(): number;
    /**
     * Construct a stereo partitioned convolver from `(ir_left, ir_right)` at `sample_rate_hz`.
     */
    constructor(ir_left: Float32Array | number[], ir_right: Float32Array | number[], sample_rate_hz: number, wet_mix: number);
    /**
     * Process one exact `128`-frame interleaved stereo block (`256` floats) and return output.
     */
    process_interleaved_128(interleaved: Float32Array | number[]): Float32Array;
    /**
     * Reset left and right convolver histories.
     */
    reset(): void;
    /**
     * Update wet mix in `[0.0, 1.0]`.
     */
    set_wet_mix(wet_mix: number): void;
}

/**
 * Lean numeric-ABI WebAssembly binding for the symmetric stereo DC blocker.
 */
export class WasmSymmetricDcBlocker {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Construct a symmetric stereo 2nd-order high-pass DC blocker.
     */
    constructor(sample_rate_hz: number, cutoff_hz: number);
    /**
     * Process interleaved stereo (`L, R, …`) samples symmetrically.
     */
    process_interleaved(interleaved: Float32Array | number[]): Float32Array;
    /**
     * Reset left and right filter memory symmetrically to zero.
     */
    reset(): void;
}

/**
 * Browser-facing WebAssembly wrapper for [`TactileProfileShaper`].
 *
 * Runs the identical pure-Rust `libm` `[25, 80] Hz` crossover, optional passive
 * in-band resonance damping notch, single physiological-safety scale point,
 * ISO 2631-1 / ISO 5349-1 vibration-dose tracker, and hard `-12 dBFS` ceiling
 * as native `fluctara-audio`, preserving bit-exact IEEE-754 parity across targets.
 */
export class WasmTactileProfileShaper {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Configure optional accelerometer sensitivity and uncalibrated digital proxy taper bounds.
     */
    configure_dose(calibration_m_s2_per_fs?: number | null, proxy_eav_a8_fs?: number | null, proxy_elv_a8_fs?: number | null): void;
    /**
     * Return the current cumulative ISO vibration-dose snapshot as a canonical JSON string.
     */
    dose_snapshot_json(): string;
    /**
     * Return the current effective pre-ceiling linear scale (`<= TACTILE_CEILING_GAIN`).
     */
    effective_gain_linear(): number;
    /**
     * Construct a somatic-screen-gated tactile shaper for `profile_id` at `sample_rate_hz`.
     *
     * Fails closed if any of the four somatic screening checks is `false` or `profile_id`
     * is unknown.
     */
    constructor(profile_id: string, sample_rate_hz: number, no_pacemaker_or_implant: boolean, no_acute_thrombosis: boolean, not_pregnant: boolean, intact_contact_skin: boolean);
    /**
     * Process a mono input block and return the bounded tactile samples as a `Float32Array`.
     */
    process_block(input: Float32Array | number[]): Float32Array;
    /**
     * Reset crossover filters, resonance notch, and vibration-dose accumulators.
     */
    reset(): void;
    /**
     * Set the single physiological-safety supervisor scale factor in `[0.0, 1.0]`.
     */
    set_safety_scale(scale: number): void;
    /**
     * Set the listener's relative tactile level in `[0.0, 1.0]`.
     */
    set_user_level(level: number): void;
}

/**
 * Lean numeric-ABI WebAssembly binding for [`TonnetzHarmonyEngine`]: deterministic
 * Neo-Riemannian (`P, L, R, N, S`) 5-limit Just-Intonation procedural harmony engine with a
 * bounded tonic lattice preventing `81/80` syntonic-comma pitch drift.
 */
export class WasmTonnetzHarmonyEngine {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Apply one Neo-Riemannian transform (`0=P, 1=L, 2=R, 3=N, 4=S`) and return the packed
     * snapshot `[root_pc, mode (0=Major,1=Minor), transition_count, anchor_hz, f0, f1, f2, tonic_drift_cents]`.
     */
    apply_transform_code(transform_code: number): Float64Array;
    /**
     * Reconfigure timing, warmth, amplitude modulation depth, and nominal gain smoothly
     * over 12 ms without resetting oscillator phases or progression state.
     */
    configure_dynamics(chord_duration_s: number, transition_s: number, harmonic_warmth: number, am_depth: number, gain: number): void;
    /**
     * Construct a validated [`WasmTonnetzHarmonyEngine`].
     *
     * - `tuning_profile_code`: `0 = Standard440`, `1 = Verdi432`, `2 = CosmicOctave13610`,
     *   `3 = SchumannHarmonic783`, `4 = GoldenLatticePhi`.
     * - `anchor_hz`: pass `<= 0.0` to use the tuning profile's default root frequency.
     * - `entrainment_mode_code`: `0 = BinauralDichotic`, `1 = AmplitudeModulated`, `2 = Hybrid`.
     */
    constructor(sample_rate: number, beat_hz: number, seed: bigint, tuning_profile_code: number, anchor_hz: number, entrainment_mode_code: number);
    /**
     * Render `frames` interleaved stereo samples (`L, R, L, R, ...`) matching `x86_64`/PyO3 bit-for-bit.
     */
    render_stereo_interleaved(frames: number): Float32Array;
    /**
     * Reset progression state, voice phases, and PRNG back to initial tonic state.
     */
    reset(): void;
    /**
     * Return the current packed snapshot `[root_pc, mode, transition_count, anchor_hz, f0, f1, f2, tonic_drift_cents]`.
     */
    snapshot_vec(): Float64Array;
    /**
     * Advance one seeded procedural Neo-Riemannian step and return the packed snapshot vector.
     */
    step_procedural(): Float64Array;
}

/**
 * Lean numeric-ABI WebAssembly binding for psychoacoustic virtual bass synthesis.
 */
export class WasmVirtualBassProcessor {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Construct a virtual-bass processor at `sample_rate_hz`.
     */
    constructor(sample_rate_hz: number, enabled: boolean, crossover_hz: number, upper_band_hz: number, mix: number, high_pass_sub: boolean);
    /**
     * Process interleaved stereo (`L, R, …`) samples and return processed interleaved PCM.
     */
    process_interleaved(interleaved: Float32Array | number[]): Float32Array;
    /**
     * Reset crossover, harmonic bandpass, and envelope filter states.
     */
    reset(): void;
    /**
     * Enable or disable virtual bass synthesis (bypassed bit-for-bit when false).
     */
    set_enabled(enabled: boolean): void;
}

/**
 * Stateful streaming vocal toning and Bhramari humming biofeedback tracker for JS/TS.
 */
export class WasmVocalToningTracker {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Construct a validated vocal toning tracker for `sample_rate_hz`, `target_hz`,
     * and `lock_tolerance_cents`.
     */
    constructor(sample_rate_hz: number, target_hz: number, lock_tolerance_cents: number);
    /**
     * Push a chunk of mono samples; returns `true` when at least one `20 ms` hop updated telemetry.
     */
    push_samples(samples: Float64Array | number[]): boolean;
    /**
     * Reset ring buffers and exhalation continuity strictly in place.
     */
    reset(): void;
    /**
     * Update the user-selected target resonance frequency in hertz (`55..=600 Hz`).
     */
    set_target_hz(target_hz: number): void;
    /**
     * Return the 12-element scalar telemetry vector matching the AudioWorklet ABI.
     */
    telemetry(): Float64Array;
}

/**
 * Attach the unified causal N2/N3 sleep authenticity and micro-arousal veto gate to `SwsPlas`
 * using `1..=9` `f64` parameters staged in `closedloop_worklet_ingest_staging_ptr(handle)`.
 *
 * Staging layout: `[sample_rate_hz, min_sustained_n2_n3_seconds?, arousal_cooldown_seconds?,
 * min_delta_total_ratio?, min_slow_wave_rms_uv?, alpha_arousal_ratio_threshold?,
 * high_beta_arousal_ratio_threshold?, imu_movement_threshold_g?, min_arousal_rms_uv?]`.
 * Returns `1` on valid configuration, `0` on refusal.
 */
export function closedloop_worklet_configure_sleep_gate_from_staging(handle: number, param_count: number): number;

/**
 * Configure one preallocated real-time sensor slot (`0..8`) without string allocations.
 *
 * `mode_and_flags` encodes `estimator_mode_code` in bits `0..8` (`0 = Auto`,
 * `1 = CausalQuadraturePll`, `2 = IntervalBeatToPhase`) and `unit_is_seconds` in bit `8` (`0x100`).
 * Pass `kuramoto_obs_idx < 0` to leave the slot unbound from Kuramoto observation channels.
 */
export function closedloop_worklet_configure_slot(handle: number, slot_idx: number, mode_and_flags: number, center_hz: number, transport_latency_s: number, transport_jitter_s: number, kuramoto_obs_idx: number): number;

/**
 * Attach a causal State-Space Phase Estimator (SSPE) Kalman forecaster to `slot_idx` (`0..8`)
 * using 6 or 7 `f64` parameters staged in `closedloop_worklet_ingest_staging_ptr(handle)`.
 *
 * Staging layout: `[sample_rate_hz, center_hz, damping_a, process_noise_var,
 * observation_noise_var, initial_cov, adaptive_rms_flag?]`. Returns `1` on valid
 * configuration, `0` on invalid handle, slot, count, or parameters.
 */
export function closedloop_worklet_configure_sspe_from_staging(handle: number, slot_idx: number, param_count: number): number;

/**
 * Allocate a preallocated [`ClosedLoopAudioEngine`] inside the WASM linear-memory arena.
 *
 * Returns a 1-based non-zero handle on success, or `0` if `sample_rate`, `mode_code` (`0..=2`),
 * or handle capacity (`32`) is invalid.
 */
export function closedloop_worklet_create(sample_rate: number, mode_code: number): number;

/**
 * Release a previously created worklet engine handle (`1..=32`). Returns `1` if freed, `0` otherwise.
 */
export function closedloop_worklet_destroy(handle: number): number;

/**
 * Detach the unified causal sleep cue gate from `handle`. Returns `1` on valid handle.
 */
export function closedloop_worklet_disable_sleep_gate(handle: number): number;

/**
 * Detach any SSPE forecaster attached to `slot_idx` (`0..8`). Returns `1` on valid handle.
 */
export function closedloop_worklet_disable_sspe_slot(handle: number, slot_idx: number): number;

/**
 * Ingest `sample_count` (`1..=1024`) `f64` samples previously copied into [`closedloop_worklet_ingest_staging_ptr`].
 *
 * Executes with zero heap allocations. Returns `1` on success, `0` on validation refusal.
 */
export function closedloop_worklet_ingest_staged_samples(handle: number, slot_idx: number, sample_count: number, sample_rate_hz: number, clock_uncertainty_ns: number, quality_flag_code: number, host_enqueue_ms: number): number;

/**
 * Return linear-memory byte offset of the `MAX_STAGED_SENSOR_SAMPLES` (`1024`) `f64` staging buffer.
 */
export function closedloop_worklet_ingest_staging_ptr(handle: number): number;

/**
 * Return linear-memory byte offset of the rendered left-channel `f32` quantum buffer.
 */
export function closedloop_worklet_left_out_ptr(handle: number): number;

/**
 * Parse and install a UTF-8 `CompiledKuramotoProgramV1` JSON of `byte_len` bytes staged at
 * [`closedloop_worklet_program_scratch_ptr`]. Returns `1` on valid load, `0` on refusal.
 */
export function closedloop_worklet_load_program_utf8(handle: number, byte_len: number): number;

/**
 * Return the maximum frames supported per render quantum (`4096`).
 */
export function closedloop_worklet_max_quantum_frames(): number;

/**
 * Observe an asynchronous dynamic IMU acceleration magnitude (`g`) on the attached sleep gate.
 *
 * Returns `1` if the sleep gate is attached and currently admits cues, `0` otherwise.
 */
export function closedloop_worklet_observe_sleep_imu(handle: number, imu_delta_g: number): number;

/**
 * Return linear-memory byte offset of the UTF-8 scratch buffer (`MAX_PROGRAM_UTF8_BYTES` = `262144`)
 * used to load a custom `CompiledKuramotoProgramV1` JSON inside `AudioWorkletGlobalScope` without `TextDecoder`.
 */
export function closedloop_worklet_program_scratch_ptr(handle: number): number;

/**
 * Render `frames` (`1..=4096`) stereo PCM samples at `host_now_ms` with zero heap allocations.
 *
 * Returns `1` on success, `0` if `handle` is invalid or `frames > 4096`.
 */
export function closedloop_worklet_render_quantum(handle: number, frames: number, host_now_ms: number): number;

/**
 * Report `dropped_slots` dropped by the lock-free sensor ring at `host_now_ms`.
 *
 * Positive deltas immediately latch the trust gate `Off`; a zero delta delegates to silence
 * staleness checks at `host_now_ms` and never admits on its own. Executes with zero heap
 * allocations. Returns `1` on a valid handle, `0` otherwise.
 */
export function closedloop_worklet_report_ring_overflow(handle: number, dropped_slots: number, host_now_ms: number): number;

/**
 * Reset oscillator, filter, trust, and telemetry states on `handle`. Returns `1` on success.
 */
export function closedloop_worklet_reset(handle: number): number;

/**
 * Explicitly clear a latched `Off` trust state on `handle`. Returns `1` on success.
 */
export function closedloop_worklet_reset_trust(handle: number): number;

/**
 * Return linear-memory byte offset of the rendered right-channel `f32` quantum buffer.
 */
export function closedloop_worklet_right_out_ptr(handle: number): number;

/**
 * Configure the posterior circular phase-variance ceiling ($\text{rad}^2$) on the trust gate.
 *
 * Returns `1` on valid positive finite ceiling, `0` on refusal.
 */
export function closedloop_worklet_set_max_phase_variance(handle: number, limit_rad2: number): number;

/**
 * Switch closed-loop actuation mode (`0 = SwsPlas`, `1 = ThetaGammaPac`, `2 = RsaBaroreflex`).
 *
 * Returns `1` on success, or `0` if `handle` or `mode_code` is invalid or if the loaded
 * oscillator network does not declare the rhythm role required by the requested mode.
 */
export function closedloop_worklet_set_mode(handle: number, mode_code: number): number;

/**
 * Configure Theta-Gamma `PAC` target theta phase (radians) and modulation depth (`[0, 1]`).
 */
export function closedloop_worklet_set_pac_parameters(handle: number, target_theta_phase_rad: number, modulation_depth: number): number;

/**
 * Configure Slow-Wave Sleep `PLAS` target phase (radians) and amplitude threshold (`uV`).
 */
export function closedloop_worklet_set_plas_thresholds(handle: number, target_phase_rad: number, min_amplitude_uv: number): number;

/**
 * Update observed audio output route latency (ms), Bluetooth `A2DP` flag, and latency-measured flag.
 *
 * Passing `latency_measured == false` refuses Tier-1 sub-cycle modes with
 * `RouteRefusalCode::RouteLatencyUnmeasured` (`4`) while still admitting `0.1 Hz` RSA pacing.
 */
export function closedloop_worklet_set_route_profile(handle: number, output_latency_ms: number, is_bluetooth_a2dp: boolean, latency_measured: boolean): number;

/**
 * Return the most recently evaluated SSPE posterior circular phase variance ($\text{rad}^2$)
 * for `slot_idx` (`0..8`), or `NaN` if the handle/slot is invalid or no SSPE forecaster is attached.
 */
export function closedloop_worklet_sspe_last_variance_rad2(handle: number, slot_idx: number): number;

/**
 * Return the number of `f64` elements in the telemetry vector (`16`).
 */
export function closedloop_worklet_telemetry_len(): number;

/**
 * Return linear-memory byte offset of the 16-element `f64` telemetry vector.
 */
export function closedloop_worklet_telemetry_ptr(handle: number): number;

/**
 * Hot-unplug real-time sensor slot `slot_idx` (`0..8`). Returns `1` on valid handle.
 */
export function closedloop_worklet_unplug_slot(handle: number, slot_idx: number): number;

/**
 * Run Golay/MLS correlation and canonical timing-report generation on staged buffers.
 *
 * Returns `1` on success (bundle JSON readable via [`loopback_qual_bundle_ptr`] and
 * [`loopback_qual_bundle_len`]), or `0` on failure (error message written to bundle buffer).
 */
export function loopback_qual_analyze(handle: number, capture_len: number, meta_len: number): number;

/**
 * Byte length of the last UTF-8 bundle JSON or error message.
 */
export function loopback_qual_bundle_len(handle: number): number;

/**
 * Byte pointer in WASM linear memory to the last UTF-8 bundle JSON or error message.
 */
export function loopback_qual_bundle_ptr(handle: number): number;

/**
 * Required capture staging buffer length in `f32` samples.
 */
export function loopback_qual_capture_len(handle: number): number;

/**
 * Byte pointer in WASM linear memory to the preallocated `f32` capture staging buffer.
 */
export function loopback_qual_capture_ptr(handle: number): number;

/**
 * Allocate a guided acoustic loopback qualifier slot in WASM linear memory for direct
 * `WebAssembly.Instance` execution without JS glue.
 *
 * `probe_kind_code`: `0` for `golay_pair_2048`, `1` for `mls_2047`. Returns a 1-based handle
 * (`1..=16`) on success, or `0` when parameters or handle capacity are invalid.
 */
export function loopback_qual_create(sample_rate_hz: number, probe_kind_code: number, amplitude: number, repeats: number): number;

/**
 * Release a previously created loopback qualification handle. Returns `1` if freed, `0` otherwise.
 */
export function loopback_qual_destroy(handle: number): number;

/**
 * Capacity in bytes of the UTF-8 metadata JSON staging buffer.
 */
export function loopback_qual_meta_cap(handle: number): number;

/**
 * Byte pointer in WASM linear memory to the UTF-8 metadata JSON staging buffer.
 */
export function loopback_qual_meta_ptr(handle: number): number;

/**
 * Sample count of the generated `f32` loopback probe stimulus.
 */
export function loopback_qual_probe_len(handle: number): number;

/**
 * Byte pointer in WASM linear memory to the generated `f32` loopback probe stimulus.
 */
export function loopback_qual_probe_ptr(handle: number): number;

/**
 * Create a new vocal toning & Bhramari biofeedback worklet handle.
 *
 * Returns a positive 1-based handle on success, or `0` on invalid configuration
 * or handle-table exhaustion.
 */
export function vocal_worklet_create(sample_rate_hz: number, target_hz: number, lock_tolerance_cents: number): number;

/**
 * Destroy a vocal biofeedback worklet handle. Returns `1` on success, `0` otherwise.
 */
export function vocal_worklet_destroy(handle: number): number;

/**
 * Return a pointer to the preallocated `f64` input staging buffer (`4096` samples).
 */
export function vocal_worklet_input_ptr(handle: number): number;

/**
 * Return the maximum number of `f64` samples accepted per [`vocal_worklet_process`] call.
 */
export function vocal_worklet_max_staging_samples(): number;

/**
 * Process `sample_count` mono microphone samples written into the staging buffer.
 *
 * Returns `1` when at least one `20 ms` analysis hop updated telemetry, `0` when
 * accumulating without a new hop, or `u32::MAX` on invalid handle or count.
 */
export function vocal_worklet_process(handle: number, sample_count: number): number;

/**
 * Reset a vocal biofeedback tracker strictly in place. Returns `1` on success, `0` otherwise.
 */
export function vocal_worklet_reset(handle: number): number;

/**
 * Update the target resonance pitch in hertz (`55..=600 Hz`). Returns `1` on success, `0` otherwise.
 */
export function vocal_worklet_set_target_hz(handle: number, target_hz: number): number;

/**
 * Return the number of `f64` elements in the vocal telemetry vector (`12`).
 */
export function vocal_worklet_telemetry_len(): number;

/**
 * Return a pointer to the 12-element `f64` telemetry vector in linear memory.
 */
export function vocal_worklet_telemetry_ptr(handle: number): number;

/**
 * Analyse a complete mono PCM slice as a single vocal toning frame, returning the
 * 12-element scalar telemetry vector matching native Rust and PyO3.
 */
export function wasm_analyze_vocal_toning_frame(samples: Float64Array | number[], sample_rate_hz: number, target_hz: number, lock_tolerance_cents: number): Float64Array;

/**
 * Return the canonical JSON list of all primary-source tactile transducer calibration profiles.
 */
export function wasm_tactile_profiles_json(): string;

/**
 * Resolve an exact microtonal tuning lattice frequency in hertz for `lattice`, `anchor_hz`, and signed `degree`.
 */
export function wasm_tuning_lattice_frequency_hz(lattice: string, anchor_hz: number, degree: number): number;

export type InitInput = RequestInfo | URL | Response | BufferSource | WebAssembly.Module;

export interface InitOutput {
    readonly memory: WebAssembly.Memory;
    readonly __wbg_wasmartifactpipeline_free: (a: number, b: number) => void;
    readonly __wbg_wasmaudiosynthesizer_free: (a: number, b: number) => void;
    readonly __wbg_wasmburgarpredictor_free: (a: number, b: number) => void;
    readonly __wbg_wasmclosedloopengine_free: (a: number, b: number) => void;
    readonly __wbg_wasmcompiledkuramoto_free: (a: number, b: number) => void;
    readonly __wbg_wasmcompiledkuramotov2_free: (a: number, b: number) => void;
    readonly __wbg_wasmlookaheadtruepeaklimiter_free: (a: number, b: number) => void;
    readonly __wbg_wasmloopbackqualifier_free: (a: number, b: number) => void;
    readonly __wbg_wasmmonauralbeatgenerator_free: (a: number, b: number) => void;
    readonly __wbg_wasmpartitionedconvolver_free: (a: number, b: number) => void;
    readonly __wbg_wasmsensorprojector_free: (a: number, b: number) => void;
    readonly __wbg_wasmshokzboneconductionrouter_free: (a: number, b: number) => void;
    readonly __wbg_wasmsleepcuegate_free: (a: number, b: number) => void;
    readonly __wbg_wasmspatialamprocessor_free: (a: number, b: number) => void;
    readonly __wbg_wasmsspeforecaster_free: (a: number, b: number) => void;
    readonly __wbg_wasmstereopartitionedconvolver_free: (a: number, b: number) => void;
    readonly __wbg_wasmsymmetricdcblocker_free: (a: number, b: number) => void;
    readonly __wbg_wasmtactileprofileshaper_free: (a: number, b: number) => void;
    readonly __wbg_wasmtonnetzharmonyengine_free: (a: number, b: number) => void;
    readonly __wbg_wasmvirtualbassprocessor_free: (a: number, b: number) => void;
    readonly __wbg_wasmvocaltoningtracker_free: (a: number, b: number) => void;
    readonly closedloop_worklet_configure_sleep_gate_from_staging: (a: number, b: number) => number;
    readonly closedloop_worklet_configure_slot: (a: number, b: number, c: number, d: number, e: number, f: number, g: number) => number;
    readonly closedloop_worklet_configure_sspe_from_staging: (a: number, b: number, c: number) => number;
    readonly closedloop_worklet_create: (a: number, b: number) => number;
    readonly closedloop_worklet_destroy: (a: number) => number;
    readonly closedloop_worklet_disable_sleep_gate: (a: number) => number;
    readonly closedloop_worklet_disable_sspe_slot: (a: number, b: number) => number;
    readonly closedloop_worklet_ingest_staged_samples: (a: number, b: number, c: number, d: number, e: number, f: number, g: number) => number;
    readonly closedloop_worklet_ingest_staging_ptr: (a: number) => number;
    readonly closedloop_worklet_left_out_ptr: (a: number) => number;
    readonly closedloop_worklet_load_program_utf8: (a: number, b: number) => number;
    readonly closedloop_worklet_max_quantum_frames: () => number;
    readonly closedloop_worklet_observe_sleep_imu: (a: number, b: number) => number;
    readonly closedloop_worklet_program_scratch_ptr: (a: number) => number;
    readonly closedloop_worklet_render_quantum: (a: number, b: number, c: number) => number;
    readonly closedloop_worklet_report_ring_overflow: (a: number, b: number, c: number) => number;
    readonly closedloop_worklet_reset: (a: number) => number;
    readonly closedloop_worklet_reset_trust: (a: number) => number;
    readonly closedloop_worklet_right_out_ptr: (a: number) => number;
    readonly closedloop_worklet_set_max_phase_variance: (a: number, b: number) => number;
    readonly closedloop_worklet_set_mode: (a: number, b: number) => number;
    readonly closedloop_worklet_set_pac_parameters: (a: number, b: number, c: number) => number;
    readonly closedloop_worklet_set_plas_thresholds: (a: number, b: number, c: number) => number;
    readonly closedloop_worklet_set_route_profile: (a: number, b: number, c: number, d: number) => number;
    readonly closedloop_worklet_sspe_last_variance_rad2: (a: number, b: number) => number;
    readonly closedloop_worklet_telemetry_len: () => number;
    readonly closedloop_worklet_telemetry_ptr: (a: number) => number;
    readonly closedloop_worklet_unplug_slot: (a: number, b: number) => number;
    readonly loopback_qual_analyze: (a: number, b: number, c: number) => number;
    readonly loopback_qual_bundle_len: (a: number) => number;
    readonly loopback_qual_bundle_ptr: (a: number) => number;
    readonly loopback_qual_capture_len: (a: number) => number;
    readonly loopback_qual_capture_ptr: (a: number) => number;
    readonly loopback_qual_create: (a: number, b: number, c: number, d: number) => number;
    readonly loopback_qual_destroy: (a: number) => number;
    readonly loopback_qual_meta_cap: (a: number) => number;
    readonly loopback_qual_meta_ptr: (a: number) => number;
    readonly loopback_qual_probe_len: (a: number) => number;
    readonly loopback_qual_probe_ptr: (a: number) => number;
    readonly vocal_worklet_create: (a: number, b: number, c: number) => number;
    readonly vocal_worklet_destroy: (a: number) => number;
    readonly vocal_worklet_input_ptr: (a: number) => number;
    readonly vocal_worklet_max_staging_samples: () => number;
    readonly vocal_worklet_process: (a: number, b: number) => number;
    readonly vocal_worklet_reset: (a: number) => number;
    readonly vocal_worklet_set_target_hz: (a: number, b: number) => number;
    readonly vocal_worklet_telemetry_len: () => number;
    readonly vocal_worklet_telemetry_ptr: (a: number) => number;
    readonly wasm_analyze_vocal_toning_frame: (a: number, b: number, c: number, d: number, e: number, f: number) => void;
    readonly wasm_tactile_profiles_json: (a: number) => void;
    readonly wasm_tuning_lattice_frequency_hz: (a: number, b: number, c: number, d: number, e: number) => void;
    readonly wasmartifactpipeline_active_mains_hz: (a: number) => number;
    readonly wasmartifactpipeline_active_mode: (a: number, b: number) => void;
    readonly wasmartifactpipeline_calibrate_asr_flat: (a: number, b: number, c: number, d: number, e: number) => void;
    readonly wasmartifactpipeline_default_for: (a: number, b: number, c: number, d: number) => void;
    readonly wasmartifactpipeline_is_asr_calibrated: (a: number) => number;
    readonly wasmartifactpipeline_last_active_mains_hz: (a: number) => number;
    readonly wasmartifactpipeline_last_asr_rejected_components: (a: number) => number;
    readonly wasmartifactpipeline_last_block_vetoed: (a: number) => number;
    readonly wasmartifactpipeline_last_imu_cancelled_rms: (a: number) => number;
    readonly wasmartifactpipeline_last_micro_veto_mask: (a: number) => number;
    readonly wasmartifactpipeline_last_mode: (a: number, b: number) => void;
    readonly wasmartifactpipeline_new: (a: number, b: number, c: number, d: number, e: number, f: number) => void;
    readonly wasmartifactpipeline_process_block_flat: (a: number, b: number, c: number, d: number, e: number, f: number, g: number) => void;
    readonly wasmartifactpipeline_reset: (a: number) => void;
    readonly wasmaudiosynthesizer_generate_binaural: (a: number, b: number, c: number, d: number, e: number) => any;
    readonly wasmaudiosynthesizer_generate_isochronic: (a: number, b: number, c: number, d: number, e: number, f: number) => any;
    readonly wasmaudiosynthesizer_new: (a: number, b: number) => void;
    readonly wasmaudiosynthesizer_reset: (a: number) => void;
    readonly wasmaudiosynthesizer_sample_rate: (a: number) => number;
    readonly wasmburgarpredictor_coefficients: (a: number) => any;
    readonly wasmburgarpredictor_fit: (a: number, b: number) => void;
    readonly wasmburgarpredictor_forecast: (a: number, b: number, c: number) => void;
    readonly wasmburgarpredictor_forecast_phase_rad: (a: number, b: number, c: number, d: number, e: number) => void;
    readonly wasmburgarpredictor_new: (a: number, b: number, c: number) => void;
    readonly wasmburgarpredictor_push_batch: (a: number, b: number, c: number, d: number) => void;
    readonly wasmburgarpredictor_push_sample: (a: number, b: number, c: number) => void;
    readonly wasmburgarpredictor_reflection_coefficients: (a: number) => any;
    readonly wasmburgarpredictor_reset: (a: number) => void;
    readonly wasmclosedloopengine_configure_sspe_slot: (a: number, b: number, c: number, d: number, e: number) => void;
    readonly wasmclosedloopengine_disable_sspe_slot: (a: number, b: number) => void;
    readonly wasmclosedloopengine_ingest_samples: (a: number, b: number, c: number, d: number, e: number, f: number, g: number, h: number, i: number) => void;
    readonly wasmclosedloopengine_load_compiled_program: (a: number, b: number, c: number, d: number) => void;
    readonly wasmclosedloopengine_max_phase_variance_rad2: (a: number) => number;
    readonly wasmclosedloopengine_new: (a: number, b: number, c: number) => void;
    readonly wasmclosedloopengine_render_interleaved: (a: number, b: number, c: number, d: number) => void;
    readonly wasmclosedloopengine_report_ring_overflow: (a: number, b: number, c: number) => number;
    readonly wasmclosedloopengine_reset: (a: number) => void;
    readonly wasmclosedloopengine_reset_trust: (a: number) => void;
    readonly wasmclosedloopengine_ring_overflow_slots: (a: number) => number;
    readonly wasmclosedloopengine_set_max_phase_variance_rad2: (a: number, b: number, c: number) => void;
    readonly wasmclosedloopengine_set_mode: (a: number, b: number, c: number) => void;
    readonly wasmclosedloopengine_set_route_profile: (a: number, b: number, c: number, d: number, e: number) => void;
    readonly wasmclosedloopengine_sspe_last_variance_rad2: (a: number, b: number) => number;
    readonly wasmclosedloopengine_telemetry: (a: number) => any;
    readonly wasmcompiledkuramoto_clear_observations: (a: number) => void;
    readonly wasmcompiledkuramoto_new: (a: number, b: number, c: number) => void;
    readonly wasmcompiledkuramoto_phase_bits: (a: number) => any;
    readonly wasmcompiledkuramoto_phases: (a: number) => any;
    readonly wasmcompiledkuramoto_reset: (a: number) => void;
    readonly wasmcompiledkuramoto_set_observation: (a: number, b: number, c: number, d: number, e: number, f: number, g: number) => void;
    readonly wasmcompiledkuramoto_set_phases: (a: number, b: number, c: number, d: number) => void;
    readonly wasmcompiledkuramoto_set_stimulus_drives: (a: number, b: number, c: number, d: number) => void;
    readonly wasmcompiledkuramoto_snapshot: (a: number, b: number) => void;
    readonly wasmcompiledkuramoto_step: (a: number, b: number, c: number) => void;
    readonly wasmcompiledkuramotov2_delayed_state: (a: number, b: number, c: number, d: number, e: number, f: number) => void;
    readonly wasmcompiledkuramotov2_fast_ring_capacity: (a: number) => number;
    readonly wasmcompiledkuramotov2_im_hex: (a: number, b: number) => void;
    readonly wasmcompiledkuramotov2_new: (a: number, b: number, c: number) => void;
    readonly wasmcompiledkuramotov2_node_count: (a: number) => number;
    readonly wasmcompiledkuramotov2_re_hex: (a: number, b: number) => void;
    readonly wasmcompiledkuramotov2_reset: (a: number) => void;
    readonly wasmcompiledkuramotov2_slow_ring_capacity: (a: number) => number;
    readonly wasmcompiledkuramotov2_snapshot: (a: number, b: number) => void;
    readonly wasmcompiledkuramotov2_step: (a: number, b: number, c: number) => void;
    readonly wasmlookaheadtruepeaklimiter_latency_frames: (a: number) => number;
    readonly wasmlookaheadtruepeaklimiter_new: (a: number, b: number, c: number, d: number, e: number) => void;
    readonly wasmlookaheadtruepeaklimiter_process_interleaved: (a: number, b: number, c: number, d: number) => void;
    readonly wasmlookaheadtruepeaklimiter_reset: (a: number) => void;
    readonly wasmloopbackqualifier_analyze_and_build_bundle_json: (a: number, b: number, c: number, d: number, e: number, f: number, g: number, h: number, i: number, j: number, k: number, l: number) => void;
    readonly wasmloopbackqualifier_analyze_capture: (a: number, b: number, c: number, d: number) => void;
    readonly wasmloopbackqualifier_duration_s: (a: number) => number;
    readonly wasmloopbackqualifier_new: (a: number, b: number, c: number, d: number, e: number, f: number) => void;
    readonly wasmloopbackqualifier_probe_samples: (a: number) => any;
    readonly wasmloopbackqualifier_sample_rate_hz: (a: number) => number;
    readonly wasmloopbackqualifier_total_capture_samples: (a: number) => number;
    readonly wasmmonauralbeatgenerator_generate_interleaved: (a: number, b: number) => any;
    readonly wasmmonauralbeatgenerator_new: (a: number, b: number, c: number, d: number, e: number) => void;
    readonly wasmmonauralbeatgenerator_reset: (a: number) => void;
    readonly wasmmonauralbeatgenerator_set_params: (a: number, b: number, c: number, d: number, e: number) => void;
    readonly wasmpartitionedconvolver_estimated_memory_bytes: (a: number) => number;
    readonly wasmpartitionedconvolver_new: (a: number, b: number, c: number, d: number) => void;
    readonly wasmpartitionedconvolver_num_partitions: (a: number) => number;
    readonly wasmpartitionedconvolver_process: (a: number, b: number, c: number) => any;
    readonly wasmpartitionedconvolver_reset: (a: number) => void;
    readonly wasmsensorprojector_active_stream_count: (a: number) => number;
    readonly wasmsensorprojector_configure_channel: (a: number, b: number, c: number, d: number, e: number, f: number, g: number) => void;
    readonly wasmsensorprojector_empirical_shrinkage_pairs: (a: number, b: number) => void;
    readonly wasmsensorprojector_ingest_frame_json: (a: number, b: number, c: number, d: number) => void;
    readonly wasmsensorprojector_new: () => number;
    readonly wasmsensorprojector_reset: (a: number) => void;
    readonly wasmsensorprojector_unplug_stream: (a: number, b: number, c: number, d: number) => void;
    readonly wasmshokzboneconductionrouter_new: (a: number, b: number, c: number, d: number, e: number) => void;
    readonly wasmshokzboneconductionrouter_process_four_channel_interleaved: (a: number, b: number, c: number, d: number, e: number, f: number, g: number, h: number, i: number, j: number) => void;
    readonly wasmshokzboneconductionrouter_reset: (a: number) => void;
    readonly wasmshokzboneconductionrouter_set_safety_scale: (a: number, b: number) => void;
    readonly wasmsleepcuegate_cues_admitted: (a: number) => number;
    readonly wasmsleepcuegate_new: (a: number, b: number, c: number) => void;
    readonly wasmsleepcuegate_observe_imu_motion: (a: number, b: number) => any;
    readonly wasmsleepcuegate_reset: (a: number) => void;
    readonly wasmsleepcuegate_snapshot: (a: number) => any;
    readonly wasmsleepcuegate_update_block: (a: number, b: number, c: number, d: number) => void;
    readonly wasmsleepcuegate_update_sample: (a: number, b: number, c: number) => any;
    readonly wasmspatialamprocessor_new: (a: number, b: number, c: number, d: number, e: number) => void;
    readonly wasmspatialamprocessor_process_interleaved: (a: number, b: number, c: number, d: number) => void;
    readonly wasmspatialamprocessor_reset: (a: number) => void;
    readonly wasmspatialamprocessor_set_params: (a: number, b: number, c: number, d: number, e: number) => void;
    readonly wasmsspeforecaster_new: (a: number, b: number, c: number, d: number, e: number, f: number, g: number, h: number) => void;
    readonly wasmsspeforecaster_predict_horizon: (a: number, b: number, c: number) => void;
    readonly wasmsspeforecaster_reset: (a: number) => void;
    readonly wasmsspeforecaster_update: (a: number, b: number, c: number) => void;
    readonly wasmsspeforecaster_update_batch: (a: number, b: number, c: number, d: number) => void;
    readonly wasmstereopartitionedconvolver_estimated_memory_bytes: (a: number) => number;
    readonly wasmstereopartitionedconvolver_new: (a: number, b: number, c: number, d: number, e: number, f: number, g: number) => void;
    readonly wasmstereopartitionedconvolver_process_interleaved_128: (a: number, b: number, c: number, d: number) => void;
    readonly wasmstereopartitionedconvolver_reset: (a: number) => void;
    readonly wasmstereopartitionedconvolver_set_wet_mix: (a: number, b: number, c: number) => void;
    readonly wasmsymmetricdcblocker_new: (a: number, b: number, c: number) => void;
    readonly wasmsymmetricdcblocker_process_interleaved: (a: number, b: number, c: number, d: number) => void;
    readonly wasmsymmetricdcblocker_reset: (a: number) => void;
    readonly wasmtactileprofileshaper_configure_dose: (a: number, b: number, c: number, d: number, e: number, f: number, g: number, h: number) => void;
    readonly wasmtactileprofileshaper_dose_snapshot_json: (a: number, b: number) => void;
    readonly wasmtactileprofileshaper_effective_gain_linear: (a: number) => number;
    readonly wasmtactileprofileshaper_new: (a: number, b: number, c: number, d: number, e: number, f: number, g: number, h: number) => void;
    readonly wasmtactileprofileshaper_process_block: (a: number, b: number, c: number) => any;
    readonly wasmtactileprofileshaper_reset: (a: number) => void;
    readonly wasmtactileprofileshaper_set_safety_scale: (a: number, b: number) => void;
    readonly wasmtactileprofileshaper_set_user_level: (a: number, b: number) => void;
    readonly wasmtonnetzharmonyengine_apply_transform_code: (a: number, b: number, c: number) => void;
    readonly wasmtonnetzharmonyengine_configure_dynamics: (a: number, b: number, c: number, d: number, e: number, f: number, g: number) => void;
    readonly wasmtonnetzharmonyengine_new: (a: number, b: number, c: number, d: bigint, e: number, f: number, g: number) => void;
    readonly wasmtonnetzharmonyengine_render_stereo_interleaved: (a: number, b: number, c: number) => void;
    readonly wasmtonnetzharmonyengine_reset: (a: number) => void;
    readonly wasmtonnetzharmonyengine_snapshot_vec: (a: number, b: number) => void;
    readonly wasmtonnetzharmonyengine_step_procedural: (a: number, b: number) => void;
    readonly wasmvirtualbassprocessor_new: (a: number, b: number, c: number, d: number, e: number, f: number, g: number) => void;
    readonly wasmvirtualbassprocessor_process_interleaved: (a: number, b: number, c: number, d: number) => void;
    readonly wasmvirtualbassprocessor_reset: (a: number) => void;
    readonly wasmvirtualbassprocessor_set_enabled: (a: number, b: number) => void;
    readonly wasmvocaltoningtracker_new: (a: number, b: number, c: number, d: number) => void;
    readonly wasmvocaltoningtracker_push_samples: (a: number, b: number, c: number) => number;
    readonly wasmvocaltoningtracker_reset: (a: number) => void;
    readonly wasmvocaltoningtracker_set_target_hz: (a: number, b: number, c: number) => void;
    readonly wasmvocaltoningtracker_telemetry: (a: number, b: number) => void;
    readonly __wbindgen_export: (a: number, b: number, c: number) => void;
    readonly __wbindgen_export2: (a: number, b: number) => number;
    readonly __wbindgen_export3: (a: number, b: number, c: number, d: number) => number;
    readonly __wbindgen_externrefs: WebAssembly.Table;
    readonly __wbindgen_add_to_stack_pointer: (a: number) => number;
    readonly __wbindgen_export4: (a: number) => void;
    readonly __wbindgen_export5: (a: number, b: number) => void;
    readonly __wbindgen_start: () => void;
}

export type SyncInitInput = BufferSource | WebAssembly.Module;

/**
 * Instantiates the given `module`, which can either be bytes or
 * a precompiled `WebAssembly.Module`.
 *
 * @param {{ module: SyncInitInput }} module - Passing `SyncInitInput` directly is deprecated.
 *
 * @returns {InitOutput}
 */
export function initSync(module: { module: SyncInitInput } | SyncInitInput): InitOutput;

/**
 * If `module_or_path` is {RequestInfo} or {URL}, makes a request and
 * for everything else, calls `WebAssembly.instantiate` directly.
 *
 * @param {{ module_or_path: InitInput | Promise<InitInput> }} module_or_path - Passing `InitInput` directly is deprecated.
 *
 * @returns {Promise<InitOutput>}
 */
export default function __wbg_init (module_or_path?: { module_or_path: InitInput | Promise<InitInput> } | InitInput | Promise<InitInput>): Promise<InitOutput>;
