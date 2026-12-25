/* @ts-self-types="./fluctara_wasm.d.ts" */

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
    static __wrap(ptr) {
        const obj = Object.create(WasmArtifactPipeline.prototype);
        obj.__wbg_ptr = ptr;
        WasmArtifactPipelineFinalization.register(obj, obj.__wbg_ptr, obj);
        return obj;
    }
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmArtifactPipelineFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmartifactpipeline_free(ptr, 0);
    }
    /**
     * Return the locked mains notch frequency (`50.0`, `60.0`, or `NaN` when unlocked/off).
     * @returns {number}
     */
    active_mains_hz() {
        const ret = wasm.wasmartifactpipeline_active_mains_hz(this.__wbg_ptr);
        return ret;
    }
    /**
     * Return the currently active spatial cleaning mode (`"online_asr"` or `"channel_micro_veto_fallback"`).
     * @returns {string}
     */
    active_mode() {
        let deferred1_0;
        let deferred1_1;
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmartifactpipeline_active_mode(retptr, this.__wbg_ptr);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            deferred1_0 = r0;
            deferred1_1 = r1;
            return getStringFromWasm0(r0, r1);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
            wasm.__wbindgen_export(deferred1_0, deferred1_1, 1);
        }
    }
    /**
     * Calibrate Online ASR from a channel-major flat baseline buffer (`n_channels * n_samples`).
     * @param {Float64Array | number[]} baseline_flat
     * @param {number} n_samples
     */
    calibrate_asr_flat(baseline_flat, n_samples) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const val2 = +n_samples;
            const ptr0 = passArrayF64ToWasm0(baseline_flat, wasm.__wbindgen_export2);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmartifactpipeline_calibrate_asr_flat(retptr, this.__wbg_ptr, ptr0, len0, val2);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Construct a validated default [`WasmArtifactPipeline`] (`rls` + `auto` 50/60 Hz notch).
     * @param {number} sample_rate_hz
     * @param {number} n_channels
     * @param {number} imu_axes
     * @returns {WasmArtifactPipeline}
     */
    static default_for(sample_rate_hz, n_channels, imu_axes) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmartifactpipeline_default_for(retptr, sample_rate_hz, n_channels, imu_axes);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return WasmArtifactPipeline.__wrap(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Return whether Online ASR calibration is loaded (`n_channels >= 8`).
     * @returns {boolean}
     */
    is_asr_calibrated() {
        const ret = wasm.wasmartifactpipeline_is_asr_calibrated(this.__wbg_ptr);
        return ret !== 0;
    }
    /**
     * Return the locked mains frequency from the latest block (`50.0`, `60.0`, or `NaN`).
     * @returns {number}
     */
    last_active_mains_hz() {
        const ret = wasm.wasmartifactpipeline_last_active_mains_hz(this.__wbg_ptr);
        return ret;
    }
    /**
     * Return the number of ASR components reconstructed in the latest block.
     * @returns {number}
     */
    last_asr_rejected_components() {
        const ret = wasm.wasmartifactpipeline_last_asr_rejected_components(this.__wbg_ptr);
        return ret >>> 0;
    }
    /**
     * Return whether the latest block triggered micro-veto or full-rank ASR rejection.
     * @returns {boolean}
     */
    last_block_vetoed() {
        const ret = wasm.wasmartifactpipeline_last_block_vetoed(this.__wbg_ptr);
        return ret !== 0;
    }
    /**
     * Return the mean IMU-cancelled RMS ($\mu\text{V}$) from the latest block.
     * @returns {number}
     */
    last_imu_cancelled_rms() {
        const ret = wasm.wasmartifactpipeline_last_imu_cancelled_rms(this.__wbg_ptr);
        return ret;
    }
    /**
     * Return a bitmask (`bit ch == 1` iff channel `ch` triggered micro-veto) for up to 32 channels.
     * @returns {number}
     */
    last_micro_veto_mask() {
        const ret = wasm.wasmartifactpipeline_last_micro_veto_mask(this.__wbg_ptr);
        return ret >>> 0;
    }
    /**
     * Return the spatial cleaning mode of the latest processed block (`"online_asr"` or `"channel_micro_veto_fallback"`).
     * @returns {string}
     */
    last_mode() {
        let deferred1_0;
        let deferred1_1;
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmartifactpipeline_last_mode(retptr, this.__wbg_ptr);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            deferred1_0 = r0;
            deferred1_1 = r1;
            return getStringFromWasm0(r0, r1);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
            wasm.__wbindgen_export(deferred1_0, deferred1_1, 1);
        }
    }
    /**
     * Construct a validated default [`WasmArtifactPipeline`] for `n_channels` EEG and
     * `imu_axes` synchronised IMU channels at `sample_rate_hz` Hz (`imu_mode`: `0=rls`, `1=nlms`;
     * `mains_mode`: `0=auto`, `1=off`, `2=50hz`, `3=60hz`).
     * @param {number} sample_rate_hz
     * @param {number} n_channels
     * @param {number} imu_axes
     * @param {number} imu_mode
     * @param {number} mains_mode
     */
    constructor(sample_rate_hz, n_channels, imu_axes, imu_mode, mains_mode) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmartifactpipeline_new(retptr, sample_rate_hz, n_channels, imu_axes, imu_mode, mains_mode);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmArtifactPipelineFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Clean a channel-major EEG block (`n_channels * n_samples`) with optional channel-major
     * IMU reference (`imu_axes * n_samples`), returning the cleaned channel-major `Float64Array`
     * and updating the zero-allocation telemetry accessors (`last_*`).
     *
     * On error (shape mismatch or non-finite samples), resets telemetry fail-closed with
     * `last_block_vetoed() == true` so callers that catch the error never inspect stale data
     * from an earlier clean block.
     * @param {Float64Array | number[]} eeg_flat
     * @param {number} n_samples
     * @param {Float64Array | number[] | null} [imu_flat]
     * @returns {Float64Array}
     */
    process_block_flat(eeg_flat, n_samples, imu_flat) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const val3 = +n_samples;
            let ptr0, len0, ptr1, len1;
            try {
                ptr0 = passArrayF64ToWasm0(eeg_flat, wasm.__wbindgen_export2);
                len0 = WASM_VECTOR_LEN;
                ptr1 = isLikeNone(imu_flat) ? 0 : passArrayF64ToWasm0(imu_flat, wasm.__wbindgen_export2);
                len1 = WASM_VECTOR_LEN;
            } catch (e) {
                if (ptr1) { wasm.__wbindgen_export(ptr1, len1 * 8, 8); }
                if (ptr0) { wasm.__wbindgen_export(ptr0, len0 * 8, 8); }
                throw e;
            }
            wasm.wasmartifactpipeline_process_block_flat(retptr, this.__wbg_ptr, ptr0, len0, val3, ptr1, len1);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            var r3 = getDataViewMemory0().getInt32(retptr + 4 * 3, true);
            if (r3) {
                throw takeFromExternrefTable0(r2);
            }
            var v4 = getArrayF64FromWasm0(r0, r1).slice();
            wasm.__wbindgen_export(r0, r1 * 8, 8);
            return v4;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Reset notch, IMU adaptive weights, and ASR crossfade state while retaining calibration.
     */
    reset() {
        wasm.wasmartifactpipeline_reset(this.__wbg_ptr);
    }
}
if (Symbol.dispose) WasmArtifactPipeline.prototype[Symbol.dispose] = WasmArtifactPipeline.prototype.free;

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
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmAudioSynthesizerFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmaudiosynthesizer_free(ptr, 0);
    }
    /**
     * Generate a phase-continuous block of binaural audio as interleaved stereo `Float32Array`.
     *
     * Changes to `carrier_hz`, `beat_hz`, or `amplitude` between consecutive blocks glide
     * linearly per sample over 12 ms so live parameter updates produce no click or zipper noise.
     * Generating zero samples is a state-preserving no-op matching `fluctara-host-core`.
     * @param {number} carrier_hz
     * @param {number} beat_hz
     * @param {number} amplitude
     * @param {number} num_samples
     * @returns {Float32Array}
     */
    generate_binaural(carrier_hz, beat_hz, amplitude, num_samples) {
        const ret = wasm.wasmaudiosynthesizer_generate_binaural(this.__wbg_ptr, carrier_hz, beat_hz, amplitude, num_samples);
        return ret;
    }
    /**
     * Generate a phase-continuous block of isochronic audio as mono `Float32Array`.
     *
     * Changes to `carrier_hz`, `pulse_hz`, or `amplitude` between consecutive blocks glide
     * linearly per sample over 12 ms so live parameter updates produce no click or zipper noise.
     * Generating zero samples is a state-preserving no-op matching `fluctara-host-core`.
     * @param {number} carrier_hz
     * @param {number} pulse_hz
     * @param {number} amplitude
     * @param {number} duty_cycle
     * @param {number} num_samples
     * @returns {Float32Array}
     */
    generate_isochronic(carrier_hz, pulse_hz, amplitude, duty_cycle, num_samples) {
        const ret = wasm.wasmaudiosynthesizer_generate_isochronic(this.__wbg_ptr, carrier_hz, pulse_hz, amplitude, duty_cycle, num_samples);
        return ret;
    }
    /**
     * Construct a synthesizer generating at `sample_rate` hertz.
     *
     * Installs the hook that forwards a Rust panic to the browser console;
     * without it a panic in WebAssembly surfaces only as an `unreachable` trap
     * with nothing naming its cause. Installing it more than once is harmless.
     *
     * The rate is taken as given. It is not checked against the rate the host's
     * audio context actually runs at, so a mismatch is the host's to notice.
     * @param {number} sample_rate
     */
    constructor(sample_rate) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmaudiosynthesizer_new(retptr, sample_rate);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmAudioSynthesizerFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Reset binaural and isochronic oscillator phases and parameter smoothers to time zero.
     */
    reset() {
        wasm.wasmaudiosynthesizer_reset(this.__wbg_ptr);
    }
    /**
     * Return the sample rate this synthesizer generates for, in hertz.
     * @returns {number}
     */
    sample_rate() {
        const ret = wasm.wasmaudiosynthesizer_sample_rate(this.__wbg_ptr);
        return ret >>> 0;
    }
}
if (Symbol.dispose) WasmAudioSynthesizer.prototype[Symbol.dispose] = WasmAudioSynthesizer.prototype.free;

/**
 * Typed `wasm-bindgen` wrapper around [`BurgArPredictor`] (`1 <= order <= 24`).
 */
export class WasmBurgArPredictor {
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmBurgArPredictorFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmburgarpredictor_free(ptr, 0);
    }
    /**
     * Return the fitted AR coefficients as a `Float64Array`.
     * @returns {Float64Array}
     */
    coefficients() {
        const ret = wasm.wasmburgarpredictor_coefficients(this.__wbg_ptr);
        return ret;
    }
    /**
     * Fit Burg AR(p) parameters and return the one-step prediction error variance.
     * @returns {number}
     */
    fit() {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmburgarpredictor_fit(retptr, this.__wbg_ptr);
            var r0 = getDataViewMemory0().getFloat64(retptr + 8 * 0, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            var r3 = getDataViewMemory0().getInt32(retptr + 4 * 3, true);
            if (r3) {
                throw takeFromExternrefTable0(r2);
            }
            return r0;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Forecast `steps` future samples as a `Float64Array`.
     * @param {number} steps
     * @returns {Float64Array}
     */
    forecast(steps) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmburgarpredictor_forecast(retptr, this.__wbg_ptr, steps);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Cross-validate phase at `horizon_s` seconds via causal Burg extrapolation.
     * @param {number} sample_rate_hz
     * @param {number} center_hz
     * @param {number} horizon_s
     * @returns {number}
     */
    forecast_phase_rad(sample_rate_hz, center_hz, horizon_s) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmburgarpredictor_forecast_phase_rad(retptr, this.__wbg_ptr, sample_rate_hz, center_hz, horizon_s);
            var r0 = getDataViewMemory0().getFloat64(retptr + 8 * 0, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            var r3 = getDataViewMemory0().getInt32(retptr + 4 * 3, true);
            if (r3) {
                throw takeFromExternrefTable0(r2);
            }
            return r0;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Construct a causal Burg AR(p) predictor.
     * @param {number} order
     * @param {number} window
     */
    constructor(order, window) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmburgarpredictor_new(retptr, order, window);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmBurgArPredictorFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Push a contiguous batch of causal samples into the sliding ring buffer.
     * @param {Float64Array | number[]} samples
     */
    push_batch(samples) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const ptr0 = passArrayF64ToWasm0(samples, wasm.__wbindgen_export2);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmburgarpredictor_push_batch(retptr, this.__wbg_ptr, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Push one causal sample into the sliding ring buffer.
     * @param {number} sample
     */
    push_sample(sample) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmburgarpredictor_push_sample(retptr, this.__wbg_ptr, sample);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Return the fitted reflection coefficients ($|k_m| < 1$) as a `Float64Array`.
     * @returns {Float64Array}
     */
    reflection_coefficients() {
        const ret = wasm.wasmburgarpredictor_reflection_coefficients(this.__wbg_ptr);
        return ret;
    }
    /**
     * Reset all buffered history and fitted parameters.
     */
    reset() {
        wasm.wasmburgarpredictor_reset(this.__wbg_ptr);
    }
}
if (Symbol.dispose) WasmBurgArPredictor.prototype[Symbol.dispose] = WasmBurgArPredictor.prototype.free;

/**
 * Typed `wasm-bindgen` wrapper around [`ClosedLoopAudioEngine`] for main-thread and Node parity callers.
 */
export class WasmClosedLoopEngine {
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmClosedLoopEngineFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmclosedloopengine_free(ptr, 0);
    }
    /**
     * Attach a causal State-Space Phase Estimator (SSPE) Kalman forecaster to `slot_idx`.
     *
     * `params` holds 6 or 7 `f64` values: `[sample_rate_hz, center_hz, damping_a,
     * process_noise_var, observation_noise_var, initial_cov, adaptive_rms_flag?]`.
     * @param {number} slot_idx
     * @param {Float64Array | number[]} params
     */
    configure_sspe_slot(slot_idx, params) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const val2 = +slot_idx;
            const ptr0 = passArrayF64ToWasm0(params, wasm.__wbindgen_export2);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmclosedloopengine_configure_sspe_slot(retptr, this.__wbg_ptr, val2, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Detach any SSPE forecaster attached to `slot_idx`.
     * @param {number} slot_idx
     */
    disable_sspe_slot(slot_idx) {
        wasm.wasmclosedloopengine_disable_sspe_slot(this.__wbg_ptr, slot_idx);
    }
    /**
     * Ingest contiguous sensor samples into preallocated slot `slot_idx` (`0..8`).
     * @param {number} slot_idx
     * @param {Float64Array | number[]} samples
     * @param {number} sample_rate_hz
     * @param {number} clock_uncertainty_ns
     * @param {number} quality_flag_code
     * @param {number} host_enqueue_ms
     */
    ingest_samples(slot_idx, samples, sample_rate_hz, clock_uncertainty_ns, quality_flag_code, host_enqueue_ms) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const val2 = +slot_idx;
            const val3 = +sample_rate_hz;
            const val4 = +clock_uncertainty_ns;
            const val5 = +quality_flag_code;
            const val6 = +host_enqueue_ms;
            const ptr0 = passArrayF64ToWasm0(samples, wasm.__wbindgen_export2);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmclosedloopengine_ingest_samples(retptr, this.__wbg_ptr, val2, ptr0, len0, val3, val4, val5, val6);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Load a validated `CompiledKuramotoProgramV1` JSON string into the internal oscillator twin.
     * @param {string} program_json
     */
    load_compiled_program(program_json) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const ptr0 = passStringToWasm0(program_json, wasm.__wbindgen_export2, wasm.__wbindgen_export3);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmclosedloopengine_load_compiled_program(retptr, this.__wbg_ptr, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Return the configured posterior circular phase-variance ceiling ($\text{rad}^2$).
     * @returns {number}
     */
    max_phase_variance_rad2() {
        const ret = wasm.wasmclosedloopengine_max_phase_variance_rad2(this.__wbg_ptr);
        return ret;
    }
    /**
     * Construct a typed WebAssembly closed-loop engine (`mode_code`: `0 = SwsPlas`, `1 = ThetaGammaPac`, `2 = RsaBaroreflex`).
     * @param {number} sample_rate
     * @param {number} mode_code
     */
    constructor(sample_rate, mode_code) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmclosedloopengine_new(retptr, sample_rate, mode_code);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmClosedLoopEngineFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Render `frames` stereo samples at `host_now_ms` and return interleaved stereo `Float32Array`.
     * @param {number} frames
     * @param {number} host_now_ms
     * @returns {Float32Array}
     */
    render_interleaved(frames, host_now_ms) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmclosedloopengine_render_interleaved(retptr, this.__wbg_ptr, frames, host_now_ms);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Report `dropped_slots` lost in the lock-free sensor ring at `host_now_ms` and return the trust admission code (`0 = Admit`, `1 = Hold`, `2 = Off`).
     * @param {number} dropped_slots
     * @param {number} host_now_ms
     * @returns {number}
     */
    report_ring_overflow(dropped_slots, host_now_ms) {
        const ret = wasm.wasmclosedloopengine_report_ring_overflow(this.__wbg_ptr, dropped_slots, host_now_ms);
        return ret >>> 0;
    }
    /**
     * Reset all internal engine states to `t = 0`.
     */
    reset() {
        wasm.wasmclosedloopengine_reset(this.__wbg_ptr);
    }
    /**
     * Clear a latched `Off` trust state.
     */
    reset_trust() {
        wasm.wasmclosedloopengine_reset_trust(this.__wbg_ptr);
    }
    /**
     * Return the cumulative count of dropped sensor ring slots observed since the last reset.
     * @returns {number}
     */
    ring_overflow_slots() {
        const ret = wasm.wasmclosedloopengine_ring_overflow_slots(this.__wbg_ptr);
        return ret >>> 0;
    }
    /**
     * Configure the posterior circular phase-variance ceiling ($\text{rad}^2$) on the trust gate.
     * @param {number} limit_rad2
     */
    set_max_phase_variance_rad2(limit_rad2) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmclosedloopengine_set_max_phase_variance_rad2(retptr, this.__wbg_ptr, limit_rad2);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Update the active closed-loop mode (`0..=2`).
     *
     * Refuses with a caller-safe message when the loaded oscillator network does not declare
     * the rhythm role required by the requested mode.
     * @param {number} mode_code
     */
    set_mode(mode_code) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmclosedloopengine_set_mode(retptr, this.__wbg_ptr, mode_code);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Update observed output route latency (ms), Bluetooth `A2DP` flag, and latency-measured flag.
     * @param {number} output_latency_ms
     * @param {boolean} is_bluetooth_a2dp
     * @param {boolean} latency_measured
     */
    set_route_profile(output_latency_ms, is_bluetooth_a2dp, latency_measured) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmclosedloopengine_set_route_profile(retptr, this.__wbg_ptr, output_latency_ms, is_bluetooth_a2dp, latency_measured);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Return the most recently evaluated SSPE posterior circular phase variance ($\text{rad}^2$)
     * for `slot_idx`, or `NaN` when no SSPE forecaster is attached.
     * @param {number} slot_idx
     * @returns {number}
     */
    sspe_last_variance_rad2(slot_idx) {
        const ret = wasm.wasmclosedloopengine_sspe_last_variance_rad2(this.__wbg_ptr, slot_idx);
        return ret;
    }
    /**
     * Return a copy of the 16-element telemetry vector as a `Float64Array`.
     * @returns {Float64Array}
     */
    telemetry() {
        const ret = wasm.wasmclosedloopengine_telemetry(this.__wbg_ptr);
        return ret;
    }
}
if (Symbol.dispose) WasmClosedLoopEngine.prototype[Symbol.dispose] = WasmClosedLoopEngine.prototype.free;

/**
 * Browser-facing WebAssembly wrapper for [`CompiledKuramotoV1`].
 *
 * Executes the identical pure-Rust `libm` + `Pcg64Mcg` conduction-delayed
 * Kuramoto-Sakaguchi-PRC kernel as native `fluctara-physics` and PyO3
 * `RustCompiledKuramoto`, preserving IEEE-754 phase bit equality across targets.
 * Simulation outputs are mathematical model readouts, not physiological measurements.
 */
export class WasmCompiledKuramoto {
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmCompiledKuramotoFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmcompiledkuramoto_free(ptr, 0);
    }
    /**
     * Clear all runtime sensor observations (`quality = 0.0`).
     */
    clear_observations() {
        wasm.wasmcompiledkuramoto_clear_observations(this.__wbg_ptr);
    }
    /**
     * Validate and compile a `fluctara.compiled-kuramoto-program.v1` JSON string.
     * @param {string} program_json
     */
    constructor(program_json) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const ptr0 = passStringToWasm0(program_json, wasm.__wbindgen_export2, wasm.__wbindgen_export3);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmcompiledkuramoto_new(retptr, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmCompiledKuramotoFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Return raw IEEE-754 `u64` bit patterns of the oscillator phases as a `BigUint64Array`.
     * @returns {BigUint64Array}
     */
    phase_bits() {
        const ret = wasm.wasmcompiledkuramoto_phase_bits(this.__wbg_ptr);
        return ret;
    }
    /**
     * Return a copy of the current oscillator phases in radians as a `Float64Array`.
     * @returns {Float64Array}
     */
    phases() {
        const ret = wasm.wasmcompiledkuramoto_phases(this.__wbg_ptr);
        return ret;
    }
    /**
     * Reset solver state, delay history, metastability ring, and RNG to `t = 0`.
     */
    reset() {
        wasm.wasmcompiledkuramoto_reset(this.__wbg_ptr);
    }
    /**
     * Attach or update one hot-plugged runtime sensor observation channel.
     * @param {number} obs_idx
     * @param {number} phase_rad
     * @param {number} omega_rad_s
     * @param {number} quality
     * @param {number} latency_s
     */
    set_observation(obs_idx, phase_rad, omega_rad_s, quality, latency_s) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmcompiledkuramoto_set_observation(retptr, this.__wbg_ptr, obs_idx, phase_rad, omega_rad_s, quality, latency_s);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Replace all oscillator phases atomically and re-seed the conduction-delay history ring.
     * @param {Float64Array | number[]} phases
     */
    set_phases(phases) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const ptr0 = passArrayF64ToWasm0(phases, wasm.__wbindgen_export2);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmcompiledkuramoto_set_phases(retptr, this.__wbg_ptr, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Update normalised actuation drive envelopes `u_m` in `[0, 1]`.
     * @param {Float64Array | number[]} drives
     */
    set_stimulus_drives(drives) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const ptr0 = passArrayF64ToWasm0(drives, wasm.__wbindgen_export2);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmcompiledkuramoto_set_stimulus_drives(retptr, this.__wbg_ptr, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Return the current `CompiledKuramotoSnapshot` object without advancing time.
     * @returns {any}
     */
    snapshot() {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmcompiledkuramoto_snapshot(retptr, this.__wbg_ptr);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Advance the network by `n_steps` and return a serialised `CompiledKuramotoSnapshot` object.
     * @param {number} n_steps
     * @returns {any}
     */
    step(n_steps) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmcompiledkuramoto_step(retptr, this.__wbg_ptr, n_steps);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
}
if (Symbol.dispose) WasmCompiledKuramoto.prototype[Symbol.dispose] = WasmCompiledKuramoto.prototype.free;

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
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmCompiledKuramotoV2Finalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmcompiledkuramotov2_free(ptr, 0);
    }
    /**
     * Query linearly interpolated delayed state `[re, im]` from `"fast"` or `"slow"` ring.
     * @param {number} node
     * @param {number} delay_s
     * @param {string} ring
     * @returns {Float64Array}
     */
    delayed_state(node, delay_s, ring) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const val2 = +node;
            const val3 = +delay_s;
            const ptr0 = passStringToWasm0(ring, wasm.__wbindgen_export2, wasm.__wbindgen_export3);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmcompiledkuramotov2_delayed_state(retptr, this.__wbg_ptr, val2, val3, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            var r3 = getDataViewMemory0().getInt32(retptr + 4 * 3, true);
            if (r3) {
                throw takeFromExternrefTable0(r2);
            }
            var v4 = getArrayF64FromWasm0(r0, r1).slice();
            wasm.__wbindgen_export(r0, r1 * 8, 8);
            return v4;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Return fast delay ring sample capacity per node.
     * @returns {number}
     */
    fast_ring_capacity() {
        const ret = wasm.wasmcompiledkuramotov2_fast_ring_capacity(this.__wbg_ptr);
        return ret >>> 0;
    }
    /**
     * Return current imaginary coordinates $y_i$ as exact 16-digit lowercase IEEE-754 hex strings.
     * @returns {string[]}
     */
    im_hex() {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmcompiledkuramotov2_im_hex(retptr, this.__wbg_ptr);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var v1 = getArrayJsValueFromWasm0(r0, r1);
            wasm.__wbindgen_export(r0, r1 * 4, 4);
            return v1;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Construct and validate a v2 Stuart-Landau solver from a JSON program string.
     * @param {string} program_json
     */
    constructor(program_json) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const ptr0 = passStringToWasm0(program_json, wasm.__wbindgen_export2, wasm.__wbindgen_export3);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmcompiledkuramotov2_new(retptr, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmCompiledKuramotoV2Finalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Return oscillator count $N$.
     * @returns {number}
     */
    node_count() {
        const ret = wasm.wasmcompiledkuramotov2_node_count(this.__wbg_ptr);
        return ret >>> 0;
    }
    /**
     * Return current real coordinates $x_i$ as exact 16-digit lowercase IEEE-754 hex strings.
     * @returns {string[]}
     */
    re_hex() {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmcompiledkuramotov2_re_hex(retptr, this.__wbg_ptr);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var v1 = getArrayJsValueFromWasm0(r0, r1);
            wasm.__wbindgen_export(r0, r1 * 4, 4);
            return v1;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Reset solver state, dual delay rings, and PRNG to `step_index = 0`.
     */
    reset() {
        wasm.wasmcompiledkuramotov2_reset(this.__wbg_ptr);
    }
    /**
     * Return slow decimated delay ring sample capacity per node.
     * @returns {number}
     */
    slow_ring_capacity() {
        const ret = wasm.wasmcompiledkuramotov2_slow_ring_capacity(this.__wbg_ptr);
        return ret >>> 0;
    }
    /**
     * Return the current snapshot object without advancing simulation time.
     * @returns {any}
     */
    snapshot() {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmcompiledkuramotov2_snapshot(retptr, this.__wbg_ptr);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Advance the solver by `n_steps` and return a snapshot object.
     * @param {number} n_steps
     * @returns {any}
     */
    step(n_steps) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmcompiledkuramotov2_step(retptr, this.__wbg_ptr, n_steps);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
}
if (Symbol.dispose) WasmCompiledKuramotoV2.prototype[Symbol.dispose] = WasmCompiledKuramotoV2.prototype.free;

/**
 * Lean numeric-ABI WebAssembly binding for the lookahead true-peak brickwall limiter.
 */
export class WasmLookaheadTruePeakLimiter {
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmLookaheadTruePeakLimiterFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmlookaheadtruepeaklimiter_free(ptr, 0);
    }
    /**
     * Return the exact causal lookahead latency in sample frames.
     * @returns {number}
     */
    latency_frames() {
        const ret = wasm.wasmlookaheadtruepeaklimiter_latency_frames(this.__wbg_ptr);
        return ret >>> 0;
    }
    /**
     * Construct a lookahead true-peak limiter at `sample_rate_hz`.
     * @param {number} sample_rate_hz
     * @param {number} ceiling_dbtp
     * @param {number} lookahead_ms
     * @param {number} release_ms
     */
    constructor(sample_rate_hz, ceiling_dbtp, lookahead_ms, release_ms) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmlookaheadtruepeaklimiter_new(retptr, sample_rate_hz, ceiling_dbtp, lookahead_ms, release_ms);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmLookaheadTruePeakLimiterFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Process interleaved stereo (`L, R, …`) samples through the brickwall limiter.
     * @param {Float32Array | number[]} interleaved
     * @returns {Float32Array}
     */
    process_interleaved(interleaved) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const ptr0 = passArrayF32ToWasm0(interleaved, wasm.__wbindgen_export2);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmlookaheadtruepeaklimiter_process_interleaved(retptr, this.__wbg_ptr, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Reset delay lines, FIR histories, and gain state to unity.
     */
    reset() {
        wasm.wasmlookaheadtruepeaklimiter_reset(this.__wbg_ptr);
    }
}
if (Symbol.dispose) WasmLookaheadTruePeakLimiter.prototype[Symbol.dispose] = WasmLookaheadTruePeakLimiter.prototype.free;

/**
 * Browser-facing WebAssembly wrapper for guided 3-second acoustic round-trip loopback qualification.
 *
 * Generates a `<= -20 dBFS` complementary Golay (`L = 2048`) or 11-stage MLS (`L = 2047`)
 * stimulus and correlates the recorded microphone capture to estimate the conservative
 * round-trip (output + input) upper bound on audio output latency. Outputs are user-attested
 * client timing estimates, never hardware cryptographic attestation or clinical instrumentation.
 */
export class WasmLoopbackQualifier {
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmLoopbackQualifierFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmloopbackqualifier_free(ptr, 0);
    }
    /**
     * Correlate a recorded mono `Float32Array` capture and return a JSON bundle containing
     * both `result` and the canonical SHA-256-bound `timing_report` (`fluctara.timing-qualification.v1`).
     * @param {Float32Array | number[]} recorded
     * @param {string} output_device_label
     * @param {string} observed_at_utc
     * @param {string} expires_at_utc
     * @param {string} environment_tag
     * @returns {string}
     */
    analyze_and_build_bundle_json(recorded, output_device_label, observed_at_utc, expires_at_utc, environment_tag) {
        let deferred7_0;
        let deferred7_1;
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            let ptr0, len0, ptr1, len1, ptr2, len2, ptr3, len3, ptr4, len4;
            try {
                ptr0 = passArrayF32ToWasm0(recorded, wasm.__wbindgen_export2);
                len0 = WASM_VECTOR_LEN;
                ptr1 = passStringToWasm0(output_device_label, wasm.__wbindgen_export2, wasm.__wbindgen_export3);
                len1 = WASM_VECTOR_LEN;
                ptr2 = passStringToWasm0(observed_at_utc, wasm.__wbindgen_export2, wasm.__wbindgen_export3);
                len2 = WASM_VECTOR_LEN;
                ptr3 = passStringToWasm0(expires_at_utc, wasm.__wbindgen_export2, wasm.__wbindgen_export3);
                len3 = WASM_VECTOR_LEN;
                ptr4 = passStringToWasm0(environment_tag, wasm.__wbindgen_export2, wasm.__wbindgen_export3);
                len4 = WASM_VECTOR_LEN;
            } catch (e) {
                if (ptr4) { wasm.__wbindgen_export(ptr4, len4 * 1, 1); }
                if (ptr3) { wasm.__wbindgen_export(ptr3, len3 * 1, 1); }
                if (ptr2) { wasm.__wbindgen_export(ptr2, len2 * 1, 1); }
                if (ptr1) { wasm.__wbindgen_export(ptr1, len1 * 1, 1); }
                if (ptr0) { wasm.__wbindgen_export(ptr0, len0 * 4, 4); }
                throw e;
            }
            wasm.wasmloopbackqualifier_analyze_and_build_bundle_json(retptr, this.__wbg_ptr, ptr0, len0, ptr1, len1, ptr2, len2, ptr3, len3, ptr4, len4);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            var r3 = getDataViewMemory0().getInt32(retptr + 4 * 3, true);
            var ptr6 = r0;
            var len6 = r1;
            if (r3) {
                ptr6 = 0; len6 = 0;
                throw takeFromExternrefTable0(r2);
            }
            deferred7_0 = ptr6;
            deferred7_1 = len6;
            return getStringFromWasm0(ptr6, len6);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
            wasm.__wbindgen_export(deferred7_0, deferred7_1, 1);
        }
    }
    /**
     * Correlate a recorded mono `Float32Array` capture and return the qualification result object.
     * @param {Float32Array | number[]} recorded
     * @returns {any}
     */
    analyze_capture(recorded) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const ptr0 = passArrayF32ToWasm0(recorded, wasm.__wbindgen_export2);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmloopbackqualifier_analyze_capture(retptr, this.__wbg_ptr, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Return the total guided capture duration in seconds.
     * @returns {number}
     */
    duration_s() {
        const ret = wasm.wasmloopbackqualifier_duration_s(this.__wbg_ptr);
        return ret;
    }
    /**
     * Construct a loopback qualifier for `sample_rate_hz`, `probe_kind` (`"golay_pair_2048"` or
     * `"mls_2047"`), peak `amplitude` (`<= 0.1` / `-20 dBFS`), and `repeats` (`1..=5`).
     * @param {number} sample_rate_hz
     * @param {string} probe_kind
     * @param {number} amplitude
     * @param {number} repeats
     */
    constructor(sample_rate_hz, probe_kind, amplitude, repeats) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const val2 = +sample_rate_hz;
            const val3 = +amplitude;
            const val4 = +repeats;
            const ptr0 = passStringToWasm0(probe_kind, wasm.__wbindgen_export2, wasm.__wbindgen_export3);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmloopbackqualifier_new(retptr, val2, ptr0, len0, val3, val4);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmLoopbackQualifierFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Return the bounded `<= -20 dBFS` mono playback stimulus as a `Float32Array`.
     * @returns {Float32Array}
     */
    probe_samples() {
        const ret = wasm.wasmloopbackqualifier_probe_samples(this.__wbg_ptr);
        return ret;
    }
    /**
     * Return the configured sample rate in hertz.
     * @returns {number}
     */
    sample_rate_hz() {
        const ret = wasm.wasmloopbackqualifier_sample_rate_hz(this.__wbg_ptr);
        return ret >>> 0;
    }
    /**
     * Return the required total microphone capture length in samples.
     * @returns {number}
     */
    total_capture_samples() {
        const ret = wasm.wasmloopbackqualifier_total_capture_samples(this.__wbg_ptr);
        return ret >>> 0;
    }
}
if (Symbol.dispose) WasmLoopbackQualifier.prototype[Symbol.dispose] = WasmLoopbackQualifier.prototype.free;

/**
 * Lean numeric-ABI WebAssembly binding for native monaural-beat synthesis.
 */
export class WasmMonauralBeatGenerator {
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmMonauralBeatGeneratorFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmmonauralbeatgenerator_free(ptr, 0);
    }
    /**
     * Render `num_frames` of interleaved stereo (`L, R, …`) monaural-beat samples.
     * @param {number} num_frames
     * @returns {Float32Array}
     */
    generate_interleaved(num_frames) {
        const ret = wasm.wasmmonauralbeatgenerator_generate_interleaved(this.__wbg_ptr, num_frames);
        return ret;
    }
    /**
     * Construct a monaural-beat generator at `sample_rate_hz`.
     * @param {number} sample_rate_hz
     * @param {number} carrier_hz
     * @param {number} beat_hz
     * @param {number} amplitude
     */
    constructor(sample_rate_hz, carrier_hz, beat_hz, amplitude) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmmonauralbeatgenerator_new(retptr, sample_rate_hz, carrier_hz, beat_hz, amplitude);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmMonauralBeatGeneratorFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Reset oscillator phases to zero and snap active parameter ramps.
     */
    reset() {
        wasm.wasmmonauralbeatgenerator_reset(this.__wbg_ptr);
    }
    /**
     * Smoothly retune `carrier_hz`, `beat_hz`, and `amplitude` over 12 ms.
     * @param {number} carrier_hz
     * @param {number} beat_hz
     * @param {number} amplitude
     */
    set_params(carrier_hz, beat_hz, amplitude) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmmonauralbeatgenerator_set_params(retptr, this.__wbg_ptr, carrier_hz, beat_hz, amplitude);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
}
if (Symbol.dispose) WasmMonauralBeatGenerator.prototype[Symbol.dispose] = WasmMonauralBeatGenerator.prototype.free;

/**
 * Lean numeric-ABI WebAssembly binding for the `128`-frame non-uniform Gardner partitioned FFT convolver.
 */
export class WasmPartitionedConvolver {
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmPartitionedConvolverFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmpartitionedconvolver_free(ptr, 0);
    }
    /**
     * Return the estimated heap memory footprint of this convolver in bytes.
     * @returns {number}
     */
    estimated_memory_bytes() {
        const ret = wasm.wasmpartitionedconvolver_estimated_memory_bytes(this.__wbg_ptr);
        return ret >>> 0;
    }
    /**
     * Construct a partitioned overlap-save convolver from `ir` at `sample_rate_hz`.
     * @param {Float32Array | number[]} ir
     * @param {number} sample_rate_hz
     */
    constructor(ir, sample_rate_hz) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const val2 = +sample_rate_hz;
            const ptr0 = passArrayF32ToWasm0(ir, wasm.__wbindgen_export2);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmpartitionedconvolver_new(retptr, ptr0, len0, val2);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmPartitionedConvolverFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Return the number of `128`-sample uniform-equivalent FFT partitions.
     * @returns {number}
     */
    num_partitions() {
        const ret = wasm.wasmpartitionedconvolver_num_partitions(this.__wbg_ptr);
        return ret >>> 0;
    }
    /**
     * Convolve an input slice and return the linear convolution as a `Float32Array`.
     * @param {Float32Array | number[]} input
     * @returns {Float32Array}
     */
    process(input) {
        const ptr0 = passArrayF32ToWasm0(input, wasm.__wbindgen_export2);
        const len0 = WASM_VECTOR_LEN;
        const ret = wasm.wasmpartitionedconvolver_process(this.__wbg_ptr, ptr0, len0);
        return ret;
    }
    /**
     * Reset input overlap memory and frequency-domain delay lines to zero.
     */
    reset() {
        wasm.wasmpartitionedconvolver_reset(this.__wbg_ptr);
    }
}
if (Symbol.dispose) WasmPartitionedConvolver.prototype[Symbol.dispose] = WasmPartitionedConvolver.prototype.free;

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
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmSensorProjectorFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmsensorprojector_free(ptr, 0);
    }
    /**
     * Return the count of currently active sensor streams.
     * @returns {number}
     */
    active_stream_count() {
        const ret = wasm.wasmsensorprojector_active_stream_count(this.__wbg_ptr);
        return ret >>> 0;
    }
    /**
     * Configure causal phase-extraction parameters from a JSON `ChannelProjectionConfig` object.
     * @param {string} stream_id
     * @param {number} channel_index
     * @param {string} config_json
     */
    configure_channel(stream_id, channel_index, config_json) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const val3 = +channel_index;
            let ptr0, len0, ptr1, len1;
            try {
                ptr0 = passStringToWasm0(stream_id, wasm.__wbindgen_export2, wasm.__wbindgen_export3);
                len0 = WASM_VECTOR_LEN;
                ptr1 = passStringToWasm0(config_json, wasm.__wbindgen_export2, wasm.__wbindgen_export3);
                len1 = WASM_VECTOR_LEN;
            } catch (e) {
                if (ptr1) { wasm.__wbindgen_export(ptr1, len1 * 1, 1); }
                if (ptr0) { wasm.__wbindgen_export(ptr0, len0 * 1, 1); }
                throw e;
            }
            wasm.wasmsensorprojector_configure_channel(retptr, this.__wbg_ptr, ptr0, len0, val3, ptr1, len1);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Return Tier-3 empirical `PLV` and `wPLI` shrinkage pairs across active channels.
     * @returns {any}
     */
    empirical_shrinkage_pairs() {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmsensorprojector_empirical_shrinkage_pairs(retptr, this.__wbg_ptr);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Validate and project one `fluctara.frame.v1` `SignalFrame` JSON string.
     * @param {string} frame_json
     * @returns {any}
     */
    ingest_frame_json(frame_json) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const ptr0 = passStringToWasm0(frame_json, wasm.__wbindgen_export2, wasm.__wbindgen_export3);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmsensorprojector_ingest_frame_json(retptr, this.__wbg_ptr, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Construct an empty [`WasmSensorProjector`] with no active streams.
     */
    constructor() {
        const ret = wasm.wasmsensorprojector_new();
        this.__wbg_ptr = ret;
        WasmSensorProjectorFinalization.register(this, this.__wbg_ptr, this);
        return this;
    }
    /**
     * Clear all active stream states and empirical shrinkage accumulators.
     */
    reset() {
        wasm.wasmsensorprojector_reset(this.__wbg_ptr);
    }
    /**
     * Hot-unplug `stream_id` and return zero-quality Kuramoto slot updates.
     * @param {string} stream_id
     * @returns {any}
     */
    unplug_stream(stream_id) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const ptr0 = passStringToWasm0(stream_id, wasm.__wbindgen_export2, wasm.__wbindgen_export3);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmsensorprojector_unplug_stream(retptr, this.__wbg_ptr, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
}
if (Symbol.dispose) WasmSensorProjector.prototype[Symbol.dispose] = WasmSensorProjector.prototype.free;

/**
 * Browser-facing WebAssembly wrapper for [`ShokzBoneConductionRouter`].
 */
export class WasmShokzBoneConductionRouter {
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmShokzBoneConductionRouterFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmshokzboneconductionrouter_free(ptr, 0);
    }
    /**
     * Construct a validated air+bone phase router at `sample_rate_hz`.
     * @param {number} sample_rate_hz
     * @param {number} bone_delay_ms
     * @param {number} bone_trim_db
     * @param {boolean} invert_bone_polarity
     */
    constructor(sample_rate_hz, bone_delay_ms, bone_trim_db, invert_bone_polarity) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmshokzboneconductionrouter_new(retptr, sample_rate_hz, bone_delay_ms, bone_trim_db, invert_bone_polarity);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmShokzBoneConductionRouterFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Route stereo air and stereo bone buffers into 4-channel interleaved `Float32Array` (`[aL, aR, bL, bR, ...]`).
     * @param {Float32Array | number[]} air_l
     * @param {Float32Array | number[]} air_r
     * @param {Float32Array | number[]} bone_l
     * @param {Float32Array | number[]} bone_r
     * @returns {Float32Array}
     */
    process_four_channel_interleaved(air_l, air_r, bone_l, bone_r) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            let ptr0, len0, ptr1, len1, ptr2, len2, ptr3, len3;
            try {
                ptr0 = passArrayF32ToWasm0(air_l, wasm.__wbindgen_export2);
                len0 = WASM_VECTOR_LEN;
                ptr1 = passArrayF32ToWasm0(air_r, wasm.__wbindgen_export2);
                len1 = WASM_VECTOR_LEN;
                ptr2 = passArrayF32ToWasm0(bone_l, wasm.__wbindgen_export2);
                len2 = WASM_VECTOR_LEN;
                ptr3 = passArrayF32ToWasm0(bone_r, wasm.__wbindgen_export2);
                len3 = WASM_VECTOR_LEN;
            } catch (e) {
                if (ptr3) { wasm.__wbindgen_export(ptr3, len3 * 4, 4); }
                if (ptr2) { wasm.__wbindgen_export(ptr2, len2 * 4, 4); }
                if (ptr1) { wasm.__wbindgen_export(ptr1, len1 * 4, 4); }
                if (ptr0) { wasm.__wbindgen_export(ptr0, len0 * 4, 4); }
                throw e;
            }
            wasm.wasmshokzboneconductionrouter_process_four_channel_interleaved(retptr, this.__wbg_ptr, ptr0, len0, ptr1, len1, ptr2, len2, ptr3, len3);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Reset fractional delay-line histories to zero.
     */
    reset() {
        wasm.wasmshokzboneconductionrouter_reset(this.__wbg_ptr);
    }
    /**
     * Set the single physiological-safety scale factor in `[0.0, 1.0]` for the bone stem.
     * @param {number} scale
     */
    set_safety_scale(scale) {
        wasm.wasmshokzboneconductionrouter_set_safety_scale(this.__wbg_ptr, scale);
    }
}
if (Symbol.dispose) WasmShokzBoneConductionRouter.prototype[Symbol.dispose] = WasmShokzBoneConductionRouter.prototype.free;

/**
 * Lean numeric-ABI `wasm-bindgen` wrapper around [`SleepCueGate`].
 *
 * Telemetry snapshots are returned as a 10-element `Float64Array`:
 * `[stage_code, veto_reason_code, cues_admitted, cooldown_remaining_s, sustained_n2_n3_s,
 * delta_total_ratio, slow_wave_rms_uv, alpha_fast_ratio, high_beta_fast_ratio, arousal_veto_count]`.
 */
export class WasmSleepCueGate {
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmSleepCueGateFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmsleepcuegate_free(ptr, 0);
    }
    /**
     * Return whether cues are currently admitted.
     * @returns {boolean}
     */
    cues_admitted() {
        const ret = wasm.wasmsleepcuegate_cues_admitted(this.__wbg_ptr);
        return ret !== 0;
    }
    /**
     * Construct a [`SleepCueGate`] from `1..=9` numeric configuration parameters.
     * @param {Float64Array | number[]} params
     */
    constructor(params) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const ptr0 = passArrayF64ToWasm0(params, wasm.__wbindgen_export2);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmsleepcuegate_new(retptr, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmSleepCueGateFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Observe asynchronous dynamic IMU acceleration (`g`) without stepping EEG filters.
     * @param {number} imu_delta_g
     * @returns {Float64Array}
     */
    observe_imu_motion(imu_delta_g) {
        const ret = wasm.wasmsleepcuegate_observe_imu_motion(this.__wbg_ptr, imu_delta_g);
        return ret;
    }
    /**
     * Reset all filter state, hysteresis, and arousal cooldown counters.
     */
    reset() {
        wasm.wasmsleepcuegate_reset(this.__wbg_ptr);
    }
    /**
     * Return the current 10-element telemetry snapshot without advancing state.
     * @returns {Float64Array}
     */
    snapshot() {
        const ret = wasm.wasmsleepcuegate_snapshot(this.__wbg_ptr);
        return ret;
    }
    /**
     * Ingest a contiguous block of EEG samples (`µV`), returning the final 10-element snapshot.
     * @param {Float64Array | number[]} eeg_uv
     * @returns {Float64Array}
     */
    update_block(eeg_uv) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const ptr0 = passArrayF64ToWasm0(eeg_uv, wasm.__wbindgen_export2);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmsleepcuegate_update_block(retptr, this.__wbg_ptr, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Ingest one causal EEG sample (`µV`) and dynamic IMU magnitude (`g`), returning the 10-element snapshot.
     * @param {number} eeg_uv
     * @param {number} imu_delta_g
     * @returns {Float64Array}
     */
    update_sample(eeg_uv, imu_delta_g) {
        const ret = wasm.wasmsleepcuegate_update_sample(this.__wbg_ptr, eeg_uv, imu_delta_g);
        return ret;
    }
}
if (Symbol.dispose) WasmSleepCueGate.prototype[Symbol.dispose] = WasmSleepCueGate.prototype.free;

/**
 * Lean numeric-ABI WebAssembly binding for phase-locked `Spatial-AM` modulation.
 */
export class WasmSpatialAmProcessor {
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmSpatialAmProcessorFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmspatialamprocessor_free(ptr, 0);
    }
    /**
     * Construct a `Spatial-AM` envelope processor at `sample_rate_hz`.
     * @param {number} sample_rate_hz
     * @param {number} mod_hz
     * @param {number} depth
     * @param {number} interaural_phase_offset_rad
     */
    constructor(sample_rate_hz, mod_hz, depth, interaural_phase_offset_rad) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmspatialamprocessor_new(retptr, sample_rate_hz, mod_hz, depth, interaural_phase_offset_rad);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmSpatialAmProcessorFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Process interleaved stereo (`L, R, …`) samples and return modulated interleaved PCM.
     * @param {Float32Array | number[]} interleaved
     * @returns {Float32Array}
     */
    process_interleaved(interleaved) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const ptr0 = passArrayF32ToWasm0(interleaved, wasm.__wbindgen_export2);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmspatialamprocessor_process_interleaved(retptr, this.__wbg_ptr, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Reset envelope phase to zero and snap parameter ramps.
     */
    reset() {
        wasm.wasmspatialamprocessor_reset(this.__wbg_ptr);
    }
    /**
     * Smoothly retune modulation rate, depth, and interaural phase offset over 12 ms.
     * @param {number} mod_hz
     * @param {number} depth
     * @param {number} interaural_phase_offset_rad
     */
    set_params(mod_hz, depth, interaural_phase_offset_rad) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmspatialamprocessor_set_params(retptr, this.__wbg_ptr, mod_hz, depth, interaural_phase_offset_rad);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
}
if (Symbol.dispose) WasmSpatialAmProcessor.prototype[Symbol.dispose] = WasmSpatialAmProcessor.prototype.free;

/**
 * Typed `wasm-bindgen` wrapper around [`SspePhaseForecaster`] for exact `wasm32 == x86_64 == PyO3` parity.
 */
export class WasmSspeForecaster {
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmSspeForecasterFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmsspeforecaster_free(ptr, 0);
    }
    /**
     * Construct a validated State-Space Phase Estimator (SSPE) forecaster.
     *
     * When `adaptive_rms` is `true`, incoming samples are causally normalised by a 2-second
     * running RMS estimate so `process_noise_var` and `observation_noise_var` act as
     * dimensionless ratios to input variance.
     * @param {number} sample_rate_hz
     * @param {number} center_hz
     * @param {number} damping_a
     * @param {number} process_noise_var
     * @param {number} observation_noise_var
     * @param {number} initial_cov
     * @param {boolean} adaptive_rms
     */
    constructor(sample_rate_hz, center_hz, damping_a, process_noise_var, observation_noise_var, initial_cov, adaptive_rms) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmsspeforecaster_new(retptr, sample_rate_hz, center_hz, damping_a, process_noise_var, observation_noise_var, initial_cov, adaptive_rms);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmSspeForecasterFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Predict forward by `horizon_s` seconds and return the 13-element forecast vector.
     * @param {number} horizon_s
     * @returns {Float64Array}
     */
    predict_horizon(horizon_s) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmsspeforecaster_predict_horizon(retptr, this.__wbg_ptr, horizon_s);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Reset Kalman state mean and covariance to initial values.
     */
    reset() {
        wasm.wasmsspeforecaster_reset(this.__wbg_ptr);
    }
    /**
     * Ingest a contiguous slice of causal samples and return the final 13-element forecast vector.
     * @param {Float64Array | number[]} samples
     * @returns {Float64Array}
     */
    update_batch(samples) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const ptr0 = passArrayF64ToWasm0(samples, wasm.__wbindgen_export2);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmsspeforecaster_update_batch(retptr, this.__wbg_ptr, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Ingest one causal sample and return the 13-element forecast vector as `Float64Array`.
     * @param {number} sample
     * @returns {Float64Array}
     */
    update(sample) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmsspeforecaster_update(retptr, this.__wbg_ptr, sample);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
}
if (Symbol.dispose) WasmSspeForecaster.prototype[Symbol.dispose] = WasmSspeForecaster.prototype.free;

/**
 * Lean numeric-ABI WebAssembly binding for stereo loudness-normalised partitioned convolution.
 */
export class WasmStereoPartitionedConvolver {
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmStereoPartitionedConvolverFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmstereopartitionedconvolver_free(ptr, 0);
    }
    /**
     * Return the estimated total heap memory footprint of this stereo convolver in bytes.
     * @returns {number}
     */
    estimated_memory_bytes() {
        const ret = wasm.wasmstereopartitionedconvolver_estimated_memory_bytes(this.__wbg_ptr);
        return ret >>> 0;
    }
    /**
     * Construct a stereo partitioned convolver from `(ir_left, ir_right)` at `sample_rate_hz`.
     * @param {Float32Array | number[]} ir_left
     * @param {Float32Array | number[]} ir_right
     * @param {number} sample_rate_hz
     * @param {number} wet_mix
     */
    constructor(ir_left, ir_right, sample_rate_hz, wet_mix) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const val3 = +sample_rate_hz;
            const val4 = +wet_mix;
            let ptr0, len0, ptr1, len1;
            try {
                ptr0 = passArrayF32ToWasm0(ir_left, wasm.__wbindgen_export2);
                len0 = WASM_VECTOR_LEN;
                ptr1 = passArrayF32ToWasm0(ir_right, wasm.__wbindgen_export2);
                len1 = WASM_VECTOR_LEN;
            } catch (e) {
                if (ptr1) { wasm.__wbindgen_export(ptr1, len1 * 4, 4); }
                if (ptr0) { wasm.__wbindgen_export(ptr0, len0 * 4, 4); }
                throw e;
            }
            wasm.wasmstereopartitionedconvolver_new(retptr, ptr0, len0, ptr1, len1, val3, val4);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmStereoPartitionedConvolverFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Process one exact `128`-frame interleaved stereo block (`256` floats) and return output.
     * @param {Float32Array | number[]} interleaved
     * @returns {Float32Array}
     */
    process_interleaved_128(interleaved) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const ptr0 = passArrayF32ToWasm0(interleaved, wasm.__wbindgen_export2);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmstereopartitionedconvolver_process_interleaved_128(retptr, this.__wbg_ptr, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Reset left and right convolver histories.
     */
    reset() {
        wasm.wasmstereopartitionedconvolver_reset(this.__wbg_ptr);
    }
    /**
     * Update wet mix in `[0.0, 1.0]`.
     * @param {number} wet_mix
     */
    set_wet_mix(wet_mix) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmstereopartitionedconvolver_set_wet_mix(retptr, this.__wbg_ptr, wet_mix);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
}
if (Symbol.dispose) WasmStereoPartitionedConvolver.prototype[Symbol.dispose] = WasmStereoPartitionedConvolver.prototype.free;

/**
 * Lean numeric-ABI WebAssembly binding for the symmetric stereo DC blocker.
 */
export class WasmSymmetricDcBlocker {
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmSymmetricDcBlockerFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmsymmetricdcblocker_free(ptr, 0);
    }
    /**
     * Construct a symmetric stereo 2nd-order high-pass DC blocker.
     * @param {number} sample_rate_hz
     * @param {number} cutoff_hz
     */
    constructor(sample_rate_hz, cutoff_hz) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmsymmetricdcblocker_new(retptr, sample_rate_hz, cutoff_hz);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmSymmetricDcBlockerFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Process interleaved stereo (`L, R, …`) samples symmetrically.
     * @param {Float32Array | number[]} interleaved
     * @returns {Float32Array}
     */
    process_interleaved(interleaved) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const ptr0 = passArrayF32ToWasm0(interleaved, wasm.__wbindgen_export2);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmsymmetricdcblocker_process_interleaved(retptr, this.__wbg_ptr, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Reset left and right filter memory symmetrically to zero.
     */
    reset() {
        wasm.wasmsymmetricdcblocker_reset(this.__wbg_ptr);
    }
}
if (Symbol.dispose) WasmSymmetricDcBlocker.prototype[Symbol.dispose] = WasmSymmetricDcBlocker.prototype.free;

/**
 * Browser-facing WebAssembly wrapper for [`TactileProfileShaper`].
 *
 * Runs the identical pure-Rust `libm` `[25, 80] Hz` crossover, optional passive
 * in-band resonance damping notch, single physiological-safety scale point,
 * ISO 2631-1 / ISO 5349-1 vibration-dose tracker, and hard `-12 dBFS` ceiling
 * as native `fluctara-audio`, preserving bit-exact IEEE-754 parity across targets.
 */
export class WasmTactileProfileShaper {
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmTactileProfileShaperFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmtactileprofileshaper_free(ptr, 0);
    }
    /**
     * Configure optional accelerometer sensitivity and uncalibrated digital proxy taper bounds.
     * @param {number | null} [calibration_m_s2_per_fs]
     * @param {number | null} [proxy_eav_a8_fs]
     * @param {number | null} [proxy_elv_a8_fs]
     */
    configure_dose(calibration_m_s2_per_fs, proxy_eav_a8_fs, proxy_elv_a8_fs) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmtactileprofileshaper_configure_dose(retptr, this.__wbg_ptr, !isLikeNone(calibration_m_s2_per_fs), isLikeNone(calibration_m_s2_per_fs) ? 0 : calibration_m_s2_per_fs, !isLikeNone(proxy_eav_a8_fs), isLikeNone(proxy_eav_a8_fs) ? 0 : proxy_eav_a8_fs, !isLikeNone(proxy_elv_a8_fs), isLikeNone(proxy_elv_a8_fs) ? 0 : proxy_elv_a8_fs);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Return the current cumulative ISO vibration-dose snapshot as a canonical JSON string.
     * @returns {string}
     */
    dose_snapshot_json() {
        let deferred2_0;
        let deferred2_1;
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmtactileprofileshaper_dose_snapshot_json(retptr, this.__wbg_ptr);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            var r3 = getDataViewMemory0().getInt32(retptr + 4 * 3, true);
            var ptr1 = r0;
            var len1 = r1;
            if (r3) {
                ptr1 = 0; len1 = 0;
                throw takeFromExternrefTable0(r2);
            }
            deferred2_0 = ptr1;
            deferred2_1 = len1;
            return getStringFromWasm0(ptr1, len1);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
            wasm.__wbindgen_export(deferred2_0, deferred2_1, 1);
        }
    }
    /**
     * Return the current effective pre-ceiling linear scale (`<= TACTILE_CEILING_GAIN`).
     * @returns {number}
     */
    effective_gain_linear() {
        const ret = wasm.wasmtactileprofileshaper_effective_gain_linear(this.__wbg_ptr);
        return ret;
    }
    /**
     * Construct a somatic-screen-gated tactile shaper for `profile_id` at `sample_rate_hz`.
     *
     * Fails closed if any of the four somatic screening checks is `false` or `profile_id`
     * is unknown.
     * @param {string} profile_id
     * @param {number} sample_rate_hz
     * @param {boolean} no_pacemaker_or_implant
     * @param {boolean} no_acute_thrombosis
     * @param {boolean} not_pregnant
     * @param {boolean} intact_contact_skin
     */
    constructor(profile_id, sample_rate_hz, no_pacemaker_or_implant, no_acute_thrombosis, not_pregnant, intact_contact_skin) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const val2 = +sample_rate_hz;
            const val3 = +no_pacemaker_or_implant;
            const val4 = +no_acute_thrombosis;
            const val5 = +not_pregnant;
            const val6 = +intact_contact_skin;
            const ptr0 = passStringToWasm0(profile_id, wasm.__wbindgen_export2, wasm.__wbindgen_export3);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmtactileprofileshaper_new(retptr, ptr0, len0, val2, val3, val4, val5, val6);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmTactileProfileShaperFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Process a mono input block and return the bounded tactile samples as a `Float32Array`.
     * @param {Float32Array | number[]} input
     * @returns {Float32Array}
     */
    process_block(input) {
        const ptr0 = passArrayF32ToWasm0(input, wasm.__wbindgen_export2);
        const len0 = WASM_VECTOR_LEN;
        const ret = wasm.wasmtactileprofileshaper_process_block(this.__wbg_ptr, ptr0, len0);
        return ret;
    }
    /**
     * Reset crossover filters, resonance notch, and vibration-dose accumulators.
     */
    reset() {
        wasm.wasmtactileprofileshaper_reset(this.__wbg_ptr);
    }
    /**
     * Set the single physiological-safety supervisor scale factor in `[0.0, 1.0]`.
     * @param {number} scale
     */
    set_safety_scale(scale) {
        wasm.wasmtactileprofileshaper_set_safety_scale(this.__wbg_ptr, scale);
    }
    /**
     * Set the listener's relative tactile level in `[0.0, 1.0]`.
     * @param {number} level
     */
    set_user_level(level) {
        wasm.wasmtactileprofileshaper_set_user_level(this.__wbg_ptr, level);
    }
}
if (Symbol.dispose) WasmTactileProfileShaper.prototype[Symbol.dispose] = WasmTactileProfileShaper.prototype.free;

/**
 * Lean numeric-ABI WebAssembly binding for [`TonnetzHarmonyEngine`]: deterministic
 * Neo-Riemannian (`P, L, R, N, S`) 5-limit Just-Intonation procedural harmony engine with a
 * bounded tonic lattice preventing `81/80` syntonic-comma pitch drift.
 */
export class WasmTonnetzHarmonyEngine {
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmTonnetzHarmonyEngineFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmtonnetzharmonyengine_free(ptr, 0);
    }
    /**
     * Apply one Neo-Riemannian transform (`0=P, 1=L, 2=R, 3=N, 4=S`) and return the packed
     * snapshot `[root_pc, mode (0=Major,1=Minor), transition_count, anchor_hz, f0, f1, f2, tonic_drift_cents]`.
     * @param {number} transform_code
     * @returns {Float64Array}
     */
    apply_transform_code(transform_code) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmtonnetzharmonyengine_apply_transform_code(retptr, this.__wbg_ptr, transform_code);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            var r3 = getDataViewMemory0().getInt32(retptr + 4 * 3, true);
            if (r3) {
                throw takeFromExternrefTable0(r2);
            }
            var v1 = getArrayF64FromWasm0(r0, r1).slice();
            wasm.__wbindgen_export(r0, r1 * 8, 8);
            return v1;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Reconfigure timing, warmth, amplitude modulation depth, and nominal gain smoothly
     * over 12 ms without resetting oscillator phases or progression state.
     * @param {number} chord_duration_s
     * @param {number} transition_s
     * @param {number} harmonic_warmth
     * @param {number} am_depth
     * @param {number} gain
     */
    configure_dynamics(chord_duration_s, transition_s, harmonic_warmth, am_depth, gain) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmtonnetzharmonyengine_configure_dynamics(retptr, this.__wbg_ptr, chord_duration_s, transition_s, harmonic_warmth, am_depth, gain);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Construct a validated [`WasmTonnetzHarmonyEngine`].
     *
     * - `tuning_profile_code`: `0 = Standard440`, `1 = Verdi432`, `2 = CosmicOctave13610`,
     *   `3 = SchumannHarmonic783`, `4 = GoldenLatticePhi`.
     * - `anchor_hz`: pass `<= 0.0` to use the tuning profile's default root frequency.
     * - `entrainment_mode_code`: `0 = BinauralDichotic`, `1 = AmplitudeModulated`, `2 = Hybrid`.
     * @param {number} sample_rate
     * @param {number} beat_hz
     * @param {bigint} seed
     * @param {number} tuning_profile_code
     * @param {number} anchor_hz
     * @param {number} entrainment_mode_code
     */
    constructor(sample_rate, beat_hz, seed, tuning_profile_code, anchor_hz, entrainment_mode_code) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmtonnetzharmonyengine_new(retptr, sample_rate, beat_hz, seed, tuning_profile_code, anchor_hz, entrainment_mode_code);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmTonnetzHarmonyEngineFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Render `frames` interleaved stereo samples (`L, R, L, R, ...`) matching `x86_64`/PyO3 bit-for-bit.
     * @param {number} frames
     * @returns {Float32Array}
     */
    render_stereo_interleaved(frames) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmtonnetzharmonyengine_render_stereo_interleaved(retptr, this.__wbg_ptr, frames);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            var r3 = getDataViewMemory0().getInt32(retptr + 4 * 3, true);
            if (r3) {
                throw takeFromExternrefTable0(r2);
            }
            var v1 = getArrayF32FromWasm0(r0, r1).slice();
            wasm.__wbindgen_export(r0, r1 * 4, 4);
            return v1;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Reset progression state, voice phases, and PRNG back to initial tonic state.
     */
    reset() {
        wasm.wasmtonnetzharmonyengine_reset(this.__wbg_ptr);
    }
    /**
     * Return the current packed snapshot `[root_pc, mode, transition_count, anchor_hz, f0, f1, f2, tonic_drift_cents]`.
     * @returns {Float64Array}
     */
    snapshot_vec() {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmtonnetzharmonyengine_snapshot_vec(retptr, this.__wbg_ptr);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var v1 = getArrayF64FromWasm0(r0, r1).slice();
            wasm.__wbindgen_export(r0, r1 * 8, 8);
            return v1;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Advance one seeded procedural Neo-Riemannian step and return the packed snapshot vector.
     * @returns {Float64Array}
     */
    step_procedural() {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmtonnetzharmonyengine_step_procedural(retptr, this.__wbg_ptr);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var v1 = getArrayF64FromWasm0(r0, r1).slice();
            wasm.__wbindgen_export(r0, r1 * 8, 8);
            return v1;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
}
if (Symbol.dispose) WasmTonnetzHarmonyEngine.prototype[Symbol.dispose] = WasmTonnetzHarmonyEngine.prototype.free;

/**
 * Lean numeric-ABI WebAssembly binding for psychoacoustic virtual bass synthesis.
 */
export class WasmVirtualBassProcessor {
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmVirtualBassProcessorFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmvirtualbassprocessor_free(ptr, 0);
    }
    /**
     * Construct a virtual-bass processor at `sample_rate_hz`.
     * @param {number} sample_rate_hz
     * @param {boolean} enabled
     * @param {number} crossover_hz
     * @param {number} upper_band_hz
     * @param {number} mix
     * @param {boolean} high_pass_sub
     */
    constructor(sample_rate_hz, enabled, crossover_hz, upper_band_hz, mix, high_pass_sub) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmvirtualbassprocessor_new(retptr, sample_rate_hz, enabled, crossover_hz, upper_band_hz, mix, high_pass_sub);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmVirtualBassProcessorFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Process interleaved stereo (`L, R, …`) samples and return processed interleaved PCM.
     * @param {Float32Array | number[]} interleaved
     * @returns {Float32Array}
     */
    process_interleaved(interleaved) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            const ptr0 = passArrayF32ToWasm0(interleaved, wasm.__wbindgen_export2);
            const len0 = WASM_VECTOR_LEN;
            wasm.wasmvirtualbassprocessor_process_interleaved(retptr, this.__wbg_ptr, ptr0, len0);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            return takeFromExternrefTable0(r0);
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Reset crossover, harmonic bandpass, and envelope filter states.
     */
    reset() {
        wasm.wasmvirtualbassprocessor_reset(this.__wbg_ptr);
    }
    /**
     * Enable or disable virtual bass synthesis (bypassed bit-for-bit when false).
     * @param {boolean} enabled
     */
    set_enabled(enabled) {
        wasm.wasmvirtualbassprocessor_set_enabled(this.__wbg_ptr, enabled);
    }
}
if (Symbol.dispose) WasmVirtualBassProcessor.prototype[Symbol.dispose] = WasmVirtualBassProcessor.prototype.free;

/**
 * Stateful streaming vocal toning and Bhramari humming biofeedback tracker for JS/TS.
 */
export class WasmVocalToningTracker {
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        WasmVocalToningTrackerFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_wasmvocaltoningtracker_free(ptr, 0);
    }
    /**
     * Construct a validated vocal toning tracker for `sample_rate_hz`, `target_hz`,
     * and `lock_tolerance_cents`.
     * @param {number} sample_rate_hz
     * @param {number} target_hz
     * @param {number} lock_tolerance_cents
     */
    constructor(sample_rate_hz, target_hz, lock_tolerance_cents) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmvocaltoningtracker_new(retptr, sample_rate_hz, target_hz, lock_tolerance_cents);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
            if (r2) {
                throw takeFromExternrefTable0(r1);
            }
            this.__wbg_ptr = r0;
            WasmVocalToningTrackerFinalization.register(this, this.__wbg_ptr, this);
            return this;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Push a chunk of mono samples; returns `true` when at least one `20 ms` hop updated telemetry.
     * @param {Float64Array | number[]} samples
     * @returns {boolean}
     */
    push_samples(samples) {
        const ptr0 = passArrayF64ToWasm0(samples, wasm.__wbindgen_export2);
        const len0 = WASM_VECTOR_LEN;
        const ret = wasm.wasmvocaltoningtracker_push_samples(this.__wbg_ptr, ptr0, len0);
        return ret !== 0;
    }
    /**
     * Reset ring buffers and exhalation continuity strictly in place.
     */
    reset() {
        wasm.wasmvocaltoningtracker_reset(this.__wbg_ptr);
    }
    /**
     * Update the user-selected target resonance frequency in hertz (`55..=600 Hz`).
     * @param {number} target_hz
     */
    set_target_hz(target_hz) {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmvocaltoningtracker_set_target_hz(retptr, this.__wbg_ptr, target_hz);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            if (r1) {
                throw takeFromExternrefTable0(r0);
            }
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
    /**
     * Return the 12-element scalar telemetry vector matching the AudioWorklet ABI.
     * @returns {Float64Array}
     */
    telemetry() {
        try {
            const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
            wasm.wasmvocaltoningtracker_telemetry(retptr, this.__wbg_ptr);
            var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
            var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
            var v1 = getArrayF64FromWasm0(r0, r1).slice();
            wasm.__wbindgen_export(r0, r1 * 8, 8);
            return v1;
        } finally {
            wasm.__wbindgen_add_to_stack_pointer(16);
        }
    }
}
if (Symbol.dispose) WasmVocalToningTracker.prototype[Symbol.dispose] = WasmVocalToningTracker.prototype.free;

/**
 * Attach the unified causal N2/N3 sleep authenticity and micro-arousal veto gate to `SwsPlas`
 * using `1..=9` `f64` parameters staged in `closedloop_worklet_ingest_staging_ptr(handle)`.
 *
 * Staging layout: `[sample_rate_hz, min_sustained_n2_n3_seconds?, arousal_cooldown_seconds?,
 * min_delta_total_ratio?, min_slow_wave_rms_uv?, alpha_arousal_ratio_threshold?,
 * high_beta_arousal_ratio_threshold?, imu_movement_threshold_g?, min_arousal_rms_uv?]`.
 * Returns `1` on valid configuration, `0` on refusal.
 * @param {number} handle
 * @param {number} param_count
 * @returns {number}
 */
export function closedloop_worklet_configure_sleep_gate_from_staging(handle, param_count) {
    const ret = wasm.closedloop_worklet_configure_sleep_gate_from_staging(handle, param_count);
    return ret >>> 0;
}

/**
 * Configure one preallocated real-time sensor slot (`0..8`) without string allocations.
 *
 * `mode_and_flags` encodes `estimator_mode_code` in bits `0..8` (`0 = Auto`,
 * `1 = CausalQuadraturePll`, `2 = IntervalBeatToPhase`) and `unit_is_seconds` in bit `8` (`0x100`).
 * Pass `kuramoto_obs_idx < 0` to leave the slot unbound from Kuramoto observation channels.
 * @param {number} handle
 * @param {number} slot_idx
 * @param {number} mode_and_flags
 * @param {number} center_hz
 * @param {number} transport_latency_s
 * @param {number} transport_jitter_s
 * @param {number} kuramoto_obs_idx
 * @returns {number}
 */
export function closedloop_worklet_configure_slot(handle, slot_idx, mode_and_flags, center_hz, transport_latency_s, transport_jitter_s, kuramoto_obs_idx) {
    const ret = wasm.closedloop_worklet_configure_slot(handle, slot_idx, mode_and_flags, center_hz, transport_latency_s, transport_jitter_s, kuramoto_obs_idx);
    return ret >>> 0;
}

/**
 * Attach a causal State-Space Phase Estimator (SSPE) Kalman forecaster to `slot_idx` (`0..8`)
 * using 6 or 7 `f64` parameters staged in `closedloop_worklet_ingest_staging_ptr(handle)`.
 *
 * Staging layout: `[sample_rate_hz, center_hz, damping_a, process_noise_var,
 * observation_noise_var, initial_cov, adaptive_rms_flag?]`. Returns `1` on valid
 * configuration, `0` on invalid handle, slot, count, or parameters.
 * @param {number} handle
 * @param {number} slot_idx
 * @param {number} param_count
 * @returns {number}
 */
export function closedloop_worklet_configure_sspe_from_staging(handle, slot_idx, param_count) {
    const ret = wasm.closedloop_worklet_configure_sspe_from_staging(handle, slot_idx, param_count);
    return ret >>> 0;
}

/**
 * Allocate a preallocated [`ClosedLoopAudioEngine`] inside the WASM linear-memory arena.
 *
 * Returns a 1-based non-zero handle on success, or `0` if `sample_rate`, `mode_code` (`0..=2`),
 * or handle capacity (`32`) is invalid.
 * @param {number} sample_rate
 * @param {number} mode_code
 * @returns {number}
 */
export function closedloop_worklet_create(sample_rate, mode_code) {
    const ret = wasm.closedloop_worklet_create(sample_rate, mode_code);
    return ret >>> 0;
}

/**
 * Release a previously created worklet engine handle (`1..=32`). Returns `1` if freed, `0` otherwise.
 * @param {number} handle
 * @returns {number}
 */
export function closedloop_worklet_destroy(handle) {
    const ret = wasm.closedloop_worklet_destroy(handle);
    return ret >>> 0;
}

/**
 * Detach the unified causal sleep cue gate from `handle`. Returns `1` on valid handle.
 * @param {number} handle
 * @returns {number}
 */
export function closedloop_worklet_disable_sleep_gate(handle) {
    const ret = wasm.closedloop_worklet_disable_sleep_gate(handle);
    return ret >>> 0;
}

/**
 * Detach any SSPE forecaster attached to `slot_idx` (`0..8`). Returns `1` on valid handle.
 * @param {number} handle
 * @param {number} slot_idx
 * @returns {number}
 */
export function closedloop_worklet_disable_sspe_slot(handle, slot_idx) {
    const ret = wasm.closedloop_worklet_disable_sspe_slot(handle, slot_idx);
    return ret >>> 0;
}

/**
 * Ingest `sample_count` (`1..=1024`) `f64` samples previously copied into [`closedloop_worklet_ingest_staging_ptr`].
 *
 * Executes with zero heap allocations. Returns `1` on success, `0` on validation refusal.
 * @param {number} handle
 * @param {number} slot_idx
 * @param {number} sample_count
 * @param {number} sample_rate_hz
 * @param {number} clock_uncertainty_ns
 * @param {number} quality_flag_code
 * @param {number} host_enqueue_ms
 * @returns {number}
 */
export function closedloop_worklet_ingest_staged_samples(handle, slot_idx, sample_count, sample_rate_hz, clock_uncertainty_ns, quality_flag_code, host_enqueue_ms) {
    const ret = wasm.closedloop_worklet_ingest_staged_samples(handle, slot_idx, sample_count, sample_rate_hz, clock_uncertainty_ns, quality_flag_code, host_enqueue_ms);
    return ret >>> 0;
}

/**
 * Return linear-memory byte offset of the `MAX_STAGED_SENSOR_SAMPLES` (`1024`) `f64` staging buffer.
 * @param {number} handle
 * @returns {number}
 */
export function closedloop_worklet_ingest_staging_ptr(handle) {
    const ret = wasm.closedloop_worklet_ingest_staging_ptr(handle);
    return ret >>> 0;
}

/**
 * Return linear-memory byte offset of the rendered left-channel `f32` quantum buffer.
 * @param {number} handle
 * @returns {number}
 */
export function closedloop_worklet_left_out_ptr(handle) {
    const ret = wasm.closedloop_worklet_left_out_ptr(handle);
    return ret >>> 0;
}

/**
 * Parse and install a UTF-8 `CompiledKuramotoProgramV1` JSON of `byte_len` bytes staged at
 * [`closedloop_worklet_program_scratch_ptr`]. Returns `1` on valid load, `0` on refusal.
 * @param {number} handle
 * @param {number} byte_len
 * @returns {number}
 */
export function closedloop_worklet_load_program_utf8(handle, byte_len) {
    const ret = wasm.closedloop_worklet_load_program_utf8(handle, byte_len);
    return ret >>> 0;
}

/**
 * Return the maximum frames supported per render quantum (`4096`).
 * @returns {number}
 */
export function closedloop_worklet_max_quantum_frames() {
    const ret = wasm.closedloop_worklet_max_quantum_frames();
    return ret >>> 0;
}

/**
 * Observe an asynchronous dynamic IMU acceleration magnitude (`g`) on the attached sleep gate.
 *
 * Returns `1` if the sleep gate is attached and currently admits cues, `0` otherwise.
 * @param {number} handle
 * @param {number} imu_delta_g
 * @returns {number}
 */
export function closedloop_worklet_observe_sleep_imu(handle, imu_delta_g) {
    const ret = wasm.closedloop_worklet_observe_sleep_imu(handle, imu_delta_g);
    return ret >>> 0;
}

/**
 * Return linear-memory byte offset of the UTF-8 scratch buffer (`MAX_PROGRAM_UTF8_BYTES` = `262144`)
 * used to load a custom `CompiledKuramotoProgramV1` JSON inside `AudioWorkletGlobalScope` without `TextDecoder`.
 * @param {number} handle
 * @returns {number}
 */
export function closedloop_worklet_program_scratch_ptr(handle) {
    const ret = wasm.closedloop_worklet_program_scratch_ptr(handle);
    return ret >>> 0;
}

/**
 * Render `frames` (`1..=4096`) stereo PCM samples at `host_now_ms` with zero heap allocations.
 *
 * Returns `1` on success, `0` if `handle` is invalid or `frames > 4096`.
 * @param {number} handle
 * @param {number} frames
 * @param {number} host_now_ms
 * @returns {number}
 */
export function closedloop_worklet_render_quantum(handle, frames, host_now_ms) {
    const ret = wasm.closedloop_worklet_render_quantum(handle, frames, host_now_ms);
    return ret >>> 0;
}

/**
 * Report `dropped_slots` dropped by the lock-free sensor ring at `host_now_ms`.
 *
 * Positive deltas immediately latch the trust gate `Off`; a zero delta delegates to silence
 * staleness checks at `host_now_ms` and never admits on its own. Executes with zero heap
 * allocations. Returns `1` on a valid handle, `0` otherwise.
 * @param {number} handle
 * @param {number} dropped_slots
 * @param {number} host_now_ms
 * @returns {number}
 */
export function closedloop_worklet_report_ring_overflow(handle, dropped_slots, host_now_ms) {
    const ret = wasm.closedloop_worklet_report_ring_overflow(handle, dropped_slots, host_now_ms);
    return ret >>> 0;
}

/**
 * Reset oscillator, filter, trust, and telemetry states on `handle`. Returns `1` on success.
 * @param {number} handle
 * @returns {number}
 */
export function closedloop_worklet_reset(handle) {
    const ret = wasm.closedloop_worklet_reset(handle);
    return ret >>> 0;
}

/**
 * Explicitly clear a latched `Off` trust state on `handle`. Returns `1` on success.
 * @param {number} handle
 * @returns {number}
 */
export function closedloop_worklet_reset_trust(handle) {
    const ret = wasm.closedloop_worklet_reset_trust(handle);
    return ret >>> 0;
}

/**
 * Return linear-memory byte offset of the rendered right-channel `f32` quantum buffer.
 * @param {number} handle
 * @returns {number}
 */
export function closedloop_worklet_right_out_ptr(handle) {
    const ret = wasm.closedloop_worklet_right_out_ptr(handle);
    return ret >>> 0;
}

/**
 * Configure the posterior circular phase-variance ceiling ($\text{rad}^2$) on the trust gate.
 *
 * Returns `1` on valid positive finite ceiling, `0` on refusal.
 * @param {number} handle
 * @param {number} limit_rad2
 * @returns {number}
 */
export function closedloop_worklet_set_max_phase_variance(handle, limit_rad2) {
    const ret = wasm.closedloop_worklet_set_max_phase_variance(handle, limit_rad2);
    return ret >>> 0;
}

/**
 * Switch closed-loop actuation mode (`0 = SwsPlas`, `1 = ThetaGammaPac`, `2 = RsaBaroreflex`).
 *
 * Returns `1` on success, or `0` if `handle` or `mode_code` is invalid or if the loaded
 * oscillator network does not declare the rhythm role required by the requested mode.
 * @param {number} handle
 * @param {number} mode_code
 * @returns {number}
 */
export function closedloop_worklet_set_mode(handle, mode_code) {
    const ret = wasm.closedloop_worklet_set_mode(handle, mode_code);
    return ret >>> 0;
}

/**
 * Configure Theta-Gamma `PAC` target theta phase (radians) and modulation depth (`[0, 1]`).
 * @param {number} handle
 * @param {number} target_theta_phase_rad
 * @param {number} modulation_depth
 * @returns {number}
 */
export function closedloop_worklet_set_pac_parameters(handle, target_theta_phase_rad, modulation_depth) {
    const ret = wasm.closedloop_worklet_set_pac_parameters(handle, target_theta_phase_rad, modulation_depth);
    return ret >>> 0;
}

/**
 * Configure Slow-Wave Sleep `PLAS` target phase (radians) and amplitude threshold (`uV`).
 * @param {number} handle
 * @param {number} target_phase_rad
 * @param {number} min_amplitude_uv
 * @returns {number}
 */
export function closedloop_worklet_set_plas_thresholds(handle, target_phase_rad, min_amplitude_uv) {
    const ret = wasm.closedloop_worklet_set_plas_thresholds(handle, target_phase_rad, min_amplitude_uv);
    return ret >>> 0;
}

/**
 * Update observed audio output route latency (ms), Bluetooth `A2DP` flag, and latency-measured flag.
 *
 * Passing `latency_measured == false` refuses Tier-1 sub-cycle modes with
 * `RouteRefusalCode::RouteLatencyUnmeasured` (`4`) while still admitting `0.1 Hz` RSA pacing.
 * @param {number} handle
 * @param {number} output_latency_ms
 * @param {boolean} is_bluetooth_a2dp
 * @param {boolean} latency_measured
 * @returns {number}
 */
export function closedloop_worklet_set_route_profile(handle, output_latency_ms, is_bluetooth_a2dp, latency_measured) {
    const ret = wasm.closedloop_worklet_set_route_profile(handle, output_latency_ms, is_bluetooth_a2dp, latency_measured);
    return ret >>> 0;
}

/**
 * Return the most recently evaluated SSPE posterior circular phase variance ($\text{rad}^2$)
 * for `slot_idx` (`0..8`), or `NaN` if the handle/slot is invalid or no SSPE forecaster is attached.
 * @param {number} handle
 * @param {number} slot_idx
 * @returns {number}
 */
export function closedloop_worklet_sspe_last_variance_rad2(handle, slot_idx) {
    const ret = wasm.closedloop_worklet_sspe_last_variance_rad2(handle, slot_idx);
    return ret;
}

/**
 * Return the number of `f64` elements in the telemetry vector (`16`).
 * @returns {number}
 */
export function closedloop_worklet_telemetry_len() {
    const ret = wasm.closedloop_worklet_telemetry_len();
    return ret >>> 0;
}

/**
 * Return linear-memory byte offset of the 16-element `f64` telemetry vector.
 * @param {number} handle
 * @returns {number}
 */
export function closedloop_worklet_telemetry_ptr(handle) {
    const ret = wasm.closedloop_worklet_telemetry_ptr(handle);
    return ret >>> 0;
}

/**
 * Hot-unplug real-time sensor slot `slot_idx` (`0..8`). Returns `1` on valid handle.
 * @param {number} handle
 * @param {number} slot_idx
 * @returns {number}
 */
export function closedloop_worklet_unplug_slot(handle, slot_idx) {
    const ret = wasm.closedloop_worklet_unplug_slot(handle, slot_idx);
    return ret >>> 0;
}

/**
 * Run Golay/MLS correlation and canonical timing-report generation on staged buffers.
 *
 * Returns `1` on success (bundle JSON readable via [`loopback_qual_bundle_ptr`] and
 * [`loopback_qual_bundle_len`]), or `0` on failure (error message written to bundle buffer).
 * @param {number} handle
 * @param {number} capture_len
 * @param {number} meta_len
 * @returns {number}
 */
export function loopback_qual_analyze(handle, capture_len, meta_len) {
    const ret = wasm.loopback_qual_analyze(handle, capture_len, meta_len);
    return ret >>> 0;
}

/**
 * Byte length of the last UTF-8 bundle JSON or error message.
 * @param {number} handle
 * @returns {number}
 */
export function loopback_qual_bundle_len(handle) {
    const ret = wasm.loopback_qual_bundle_len(handle);
    return ret >>> 0;
}

/**
 * Byte pointer in WASM linear memory to the last UTF-8 bundle JSON or error message.
 * @param {number} handle
 * @returns {number}
 */
export function loopback_qual_bundle_ptr(handle) {
    const ret = wasm.loopback_qual_bundle_ptr(handle);
    return ret >>> 0;
}

/**
 * Required capture staging buffer length in `f32` samples.
 * @param {number} handle
 * @returns {number}
 */
export function loopback_qual_capture_len(handle) {
    const ret = wasm.loopback_qual_capture_len(handle);
    return ret >>> 0;
}

/**
 * Byte pointer in WASM linear memory to the preallocated `f32` capture staging buffer.
 * @param {number} handle
 * @returns {number}
 */
export function loopback_qual_capture_ptr(handle) {
    const ret = wasm.loopback_qual_capture_ptr(handle);
    return ret >>> 0;
}

/**
 * Allocate a guided acoustic loopback qualifier slot in WASM linear memory for direct
 * `WebAssembly.Instance` execution without JS glue.
 *
 * `probe_kind_code`: `0` for `golay_pair_2048`, `1` for `mls_2047`. Returns a 1-based handle
 * (`1..=16`) on success, or `0` when parameters or handle capacity are invalid.
 * @param {number} sample_rate_hz
 * @param {number} probe_kind_code
 * @param {number} amplitude
 * @param {number} repeats
 * @returns {number}
 */
export function loopback_qual_create(sample_rate_hz, probe_kind_code, amplitude, repeats) {
    const ret = wasm.loopback_qual_create(sample_rate_hz, probe_kind_code, amplitude, repeats);
    return ret >>> 0;
}

/**
 * Release a previously created loopback qualification handle. Returns `1` if freed, `0` otherwise.
 * @param {number} handle
 * @returns {number}
 */
export function loopback_qual_destroy(handle) {
    const ret = wasm.loopback_qual_destroy(handle);
    return ret >>> 0;
}

/**
 * Capacity in bytes of the UTF-8 metadata JSON staging buffer.
 * @param {number} handle
 * @returns {number}
 */
export function loopback_qual_meta_cap(handle) {
    const ret = wasm.loopback_qual_meta_cap(handle);
    return ret >>> 0;
}

/**
 * Byte pointer in WASM linear memory to the UTF-8 metadata JSON staging buffer.
 * @param {number} handle
 * @returns {number}
 */
export function loopback_qual_meta_ptr(handle) {
    const ret = wasm.loopback_qual_meta_ptr(handle);
    return ret >>> 0;
}

/**
 * Sample count of the generated `f32` loopback probe stimulus.
 * @param {number} handle
 * @returns {number}
 */
export function loopback_qual_probe_len(handle) {
    const ret = wasm.loopback_qual_probe_len(handle);
    return ret >>> 0;
}

/**
 * Byte pointer in WASM linear memory to the generated `f32` loopback probe stimulus.
 * @param {number} handle
 * @returns {number}
 */
export function loopback_qual_probe_ptr(handle) {
    const ret = wasm.loopback_qual_probe_ptr(handle);
    return ret >>> 0;
}

/**
 * Create a new vocal toning & Bhramari biofeedback worklet handle.
 *
 * Returns a positive 1-based handle on success, or `0` on invalid configuration
 * or handle-table exhaustion.
 * @param {number} sample_rate_hz
 * @param {number} target_hz
 * @param {number} lock_tolerance_cents
 * @returns {number}
 */
export function vocal_worklet_create(sample_rate_hz, target_hz, lock_tolerance_cents) {
    const ret = wasm.vocal_worklet_create(sample_rate_hz, target_hz, lock_tolerance_cents);
    return ret >>> 0;
}

/**
 * Destroy a vocal biofeedback worklet handle. Returns `1` on success, `0` otherwise.
 * @param {number} handle
 * @returns {number}
 */
export function vocal_worklet_destroy(handle) {
    const ret = wasm.vocal_worklet_destroy(handle);
    return ret >>> 0;
}

/**
 * Return a pointer to the preallocated `f64` input staging buffer (`4096` samples).
 * @param {number} handle
 * @returns {number}
 */
export function vocal_worklet_input_ptr(handle) {
    const ret = wasm.vocal_worklet_input_ptr(handle);
    return ret >>> 0;
}

/**
 * Return the maximum number of `f64` samples accepted per [`vocal_worklet_process`] call.
 * @returns {number}
 */
export function vocal_worklet_max_staging_samples() {
    const ret = wasm.vocal_worklet_max_staging_samples();
    return ret >>> 0;
}

/**
 * Process `sample_count` mono microphone samples written into the staging buffer.
 *
 * Returns `1` when at least one `20 ms` analysis hop updated telemetry, `0` when
 * accumulating without a new hop, or `u32::MAX` on invalid handle or count.
 * @param {number} handle
 * @param {number} sample_count
 * @returns {number}
 */
export function vocal_worklet_process(handle, sample_count) {
    const ret = wasm.vocal_worklet_process(handle, sample_count);
    return ret >>> 0;
}

/**
 * Reset a vocal biofeedback tracker strictly in place. Returns `1` on success, `0` otherwise.
 * @param {number} handle
 * @returns {number}
 */
export function vocal_worklet_reset(handle) {
    const ret = wasm.vocal_worklet_reset(handle);
    return ret >>> 0;
}

/**
 * Update the target resonance pitch in hertz (`55..=600 Hz`). Returns `1` on success, `0` otherwise.
 * @param {number} handle
 * @param {number} target_hz
 * @returns {number}
 */
export function vocal_worklet_set_target_hz(handle, target_hz) {
    const ret = wasm.vocal_worklet_set_target_hz(handle, target_hz);
    return ret >>> 0;
}

/**
 * Return the number of `f64` elements in the vocal telemetry vector (`12`).
 * @returns {number}
 */
export function vocal_worklet_telemetry_len() {
    const ret = wasm.vocal_worklet_telemetry_len();
    return ret >>> 0;
}

/**
 * Return a pointer to the 12-element `f64` telemetry vector in linear memory.
 * @param {number} handle
 * @returns {number}
 */
export function vocal_worklet_telemetry_ptr(handle) {
    const ret = wasm.vocal_worklet_telemetry_ptr(handle);
    return ret >>> 0;
}

/**
 * Analyse a complete mono PCM slice as a single vocal toning frame, returning the
 * 12-element scalar telemetry vector matching native Rust and PyO3.
 * @param {Float64Array | number[]} samples
 * @param {number} sample_rate_hz
 * @param {number} target_hz
 * @param {number} lock_tolerance_cents
 * @returns {Float64Array}
 */
export function wasm_analyze_vocal_toning_frame(samples, sample_rate_hz, target_hz, lock_tolerance_cents) {
    try {
        const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
        const val2 = +sample_rate_hz;
        const val3 = +target_hz;
        const val4 = +lock_tolerance_cents;
        const ptr0 = passArrayF64ToWasm0(samples, wasm.__wbindgen_export2);
        const len0 = WASM_VECTOR_LEN;
        wasm.wasm_analyze_vocal_toning_frame(retptr, ptr0, len0, val2, val3, val4);
        var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
        var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
        var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
        var r3 = getDataViewMemory0().getInt32(retptr + 4 * 3, true);
        if (r3) {
            throw takeFromExternrefTable0(r2);
        }
        var v5 = getArrayF64FromWasm0(r0, r1).slice();
        wasm.__wbindgen_export(r0, r1 * 8, 8);
        return v5;
    } finally {
        wasm.__wbindgen_add_to_stack_pointer(16);
    }
}

/**
 * Return the canonical JSON list of all primary-source tactile transducer calibration profiles.
 * @returns {string}
 */
export function wasm_tactile_profiles_json() {
    let deferred2_0;
    let deferred2_1;
    try {
        const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
        wasm.wasm_tactile_profiles_json(retptr);
        var r0 = getDataViewMemory0().getInt32(retptr + 4 * 0, true);
        var r1 = getDataViewMemory0().getInt32(retptr + 4 * 1, true);
        var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
        var r3 = getDataViewMemory0().getInt32(retptr + 4 * 3, true);
        var ptr1 = r0;
        var len1 = r1;
        if (r3) {
            ptr1 = 0; len1 = 0;
            throw takeFromExternrefTable0(r2);
        }
        deferred2_0 = ptr1;
        deferred2_1 = len1;
        return getStringFromWasm0(ptr1, len1);
    } finally {
        wasm.__wbindgen_add_to_stack_pointer(16);
        wasm.__wbindgen_export(deferred2_0, deferred2_1, 1);
    }
}

/**
 * Resolve an exact microtonal tuning lattice frequency in hertz for `lattice`, `anchor_hz`, and signed `degree`.
 * @param {string} lattice
 * @param {number} anchor_hz
 * @param {number} degree
 * @returns {number}
 */
export function wasm_tuning_lattice_frequency_hz(lattice, anchor_hz, degree) {
    try {
        const retptr = wasm.__wbindgen_add_to_stack_pointer(-16) >>> 0;
        const val2 = +anchor_hz;
        const val3 = +degree;
        const ptr0 = passStringToWasm0(lattice, wasm.__wbindgen_export2, wasm.__wbindgen_export3);
        const len0 = WASM_VECTOR_LEN;
        wasm.wasm_tuning_lattice_frequency_hz(retptr, ptr0, len0, val2, val3);
        var r0 = getDataViewMemory0().getFloat64(retptr + 8 * 0, true);
        var r2 = getDataViewMemory0().getInt32(retptr + 4 * 2, true);
        var r3 = getDataViewMemory0().getInt32(retptr + 4 * 3, true);
        if (r3) {
            throw takeFromExternrefTable0(r2);
        }
        return r0;
    } finally {
        wasm.__wbindgen_add_to_stack_pointer(16);
    }
}
function __wbg_get_imports() {
    const import0 = {
        __proto__: null,
        __wbg_Error_562e9416b3d784fb: function(arg0, arg1) {
            const ret = Error(getStringFromWasm0(arg0, arg1));
            return ret;
        },
        __wbg___wbindgen_throw_a69a1cfc42edeaa0: function(arg0, arg1) {
            throw new Error(getStringFromWasm0(arg0, arg1));
        },
        __wbg_error_757e9472f8410341: function(arg0, arg1) {
            let deferred0_0;
            let deferred0_1;
            try {
                deferred0_0 = arg0;
                deferred0_1 = arg1;
                console.error(getStringFromWasm0(arg0, arg1));
            } finally {
                wasm.__wbindgen_export(deferred0_0, deferred0_1, 1);
            }
        },
        __wbg_new_6c8302ee24a11b7b: function() {
            const ret = new Object();
            return ret;
        },
        __wbg_new_bb74001155cb8ca8: function() {
            const ret = new Error();
            return ret;
        },
        __wbg_new_faf1c9a2329cf89c: function() {
            const ret = new Array();
            return ret;
        },
        __wbg_new_from_slice_4bd4024164ba6f8a: function(arg0, arg1) {
            const ret = new Float64Array(getArrayF64FromWasm0(arg0, arg1));
            return ret;
        },
        __wbg_new_from_slice_583ed92f9846c7db: function(arg0, arg1) {
            const ret = new Float32Array(getArrayF32FromWasm0(arg0, arg1));
            return ret;
        },
        __wbg_new_from_slice_8566c91220d7adf7: function(arg0, arg1) {
            const ret = new BigUint64Array(getArrayU64FromWasm0(arg0, arg1));
            return ret;
        },
        __wbg_new_with_length_b48048cd23ad86d6: function(arg0) {
            const ret = new Float32Array(arg0 >>> 0);
            return ret;
        },
        __wbg_set_7bc5962bc5c5e39a: function(arg0, arg1, arg2) {
            arg0[arg1 >>> 0] = arg2;
        },
        __wbg_set_e4b9a833d288759a: function(arg0, arg1, arg2) {
            arg0[arg1] = arg2;
        },
        __wbg_stack_575c4e0918581b9c: function(arg0, arg1) {
            const ret = arg1.stack;
            const ptr1 = passStringToWasm0(ret, wasm.__wbindgen_export2, wasm.__wbindgen_export3);
            const len1 = WASM_VECTOR_LEN;
            getDataViewMemory0().setInt32((arg0 >>> 0) + 4 * 1, len1, true);
            getDataViewMemory0().setInt32((arg0 >>> 0) + 4 * 0, ptr1, true);
        },
        __wbindgen_generic_0000000000000001: function(arg0) {
            // Cast intrinsic for `F64 -> Externref`.
            const ret = arg0;
            return ret;
        },
        __wbindgen_generic_0000000000000002: function(arg0, arg1) {
            // Cast intrinsic for `Ref(String) -> Externref`.
            const ret = getStringFromWasm0(arg0, arg1);
            return ret;
        },
        __wbindgen_generic_0000000000000003: function(arg0) {
            // Cast intrinsic for `U64 -> Externref`.
            const ret = BigInt.asUintN(64, arg0);
            return ret;
        },
        __wbindgen_init_externref_table: function() {
            const table = wasm.__wbindgen_externrefs;
            table.set(0, undefined);
            table.set(1024, undefined);
            table.set(1025, null);
            table.set(1026, true);
            table.set(1027, false);
        },
    };
    return {
        __proto__: null,
        "./fluctara_wasm_bg.js": import0,
    };
}

const WasmArtifactPipelineFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmartifactpipeline_free(ptr, 1));
const WasmAudioSynthesizerFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmaudiosynthesizer_free(ptr, 1));
const WasmBurgArPredictorFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmburgarpredictor_free(ptr, 1));
const WasmClosedLoopEngineFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmclosedloopengine_free(ptr, 1));
const WasmCompiledKuramotoFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmcompiledkuramoto_free(ptr, 1));
const WasmCompiledKuramotoV2Finalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmcompiledkuramotov2_free(ptr, 1));
const WasmLookaheadTruePeakLimiterFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmlookaheadtruepeaklimiter_free(ptr, 1));
const WasmLoopbackQualifierFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmloopbackqualifier_free(ptr, 1));
const WasmMonauralBeatGeneratorFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmmonauralbeatgenerator_free(ptr, 1));
const WasmPartitionedConvolverFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmpartitionedconvolver_free(ptr, 1));
const WasmSensorProjectorFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmsensorprojector_free(ptr, 1));
const WasmShokzBoneConductionRouterFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmshokzboneconductionrouter_free(ptr, 1));
const WasmSleepCueGateFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmsleepcuegate_free(ptr, 1));
const WasmSpatialAmProcessorFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmspatialamprocessor_free(ptr, 1));
const WasmSspeForecasterFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmsspeforecaster_free(ptr, 1));
const WasmStereoPartitionedConvolverFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmstereopartitionedconvolver_free(ptr, 1));
const WasmSymmetricDcBlockerFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmsymmetricdcblocker_free(ptr, 1));
const WasmTactileProfileShaperFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmtactileprofileshaper_free(ptr, 1));
const WasmTonnetzHarmonyEngineFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmtonnetzharmonyengine_free(ptr, 1));
const WasmVirtualBassProcessorFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmvirtualbassprocessor_free(ptr, 1));
const WasmVocalToningTrackerFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_wasmvocaltoningtracker_free(ptr, 1));

function getArrayF32FromWasm0(ptr, len) {
    ptr = ptr >>> 0;
    return getFloat32ArrayMemory0().subarray(ptr / 4, ptr / 4 + len);
}

function getArrayF64FromWasm0(ptr, len) {
    ptr = ptr >>> 0;
    return getFloat64ArrayMemory0().subarray(ptr / 8, ptr / 8 + len);
}

function getArrayJsValueFromWasm0(ptr, len) {
    ptr = ptr >>> 0;
    const mem = getDataViewMemory0();
    const result = [];
    for (let i = ptr; i < ptr + 4 * len; i += 4) {
        result.push(wasm.__wbindgen_externrefs.get(mem.getUint32(i, true)));
    }
    wasm.__wbindgen_export5(ptr, len);
    return result;
}

function getArrayU64FromWasm0(ptr, len) {
    ptr = ptr >>> 0;
    return getBigUint64ArrayMemory0().subarray(ptr / 8, ptr / 8 + len);
}

let cachedBigUint64ArrayMemory0 = null;
function getBigUint64ArrayMemory0() {
    if (cachedBigUint64ArrayMemory0 === null || cachedBigUint64ArrayMemory0.byteLength === 0) {
        cachedBigUint64ArrayMemory0 = new BigUint64Array(wasm.memory.buffer);
    }
    return cachedBigUint64ArrayMemory0;
}

let cachedDataViewMemory0 = null;
function getDataViewMemory0() {
    if (cachedDataViewMemory0 === null || cachedDataViewMemory0.buffer.detached === true || (cachedDataViewMemory0.buffer.detached === undefined && cachedDataViewMemory0.buffer !== wasm.memory.buffer)) {
        cachedDataViewMemory0 = new DataView(wasm.memory.buffer);
    }
    return cachedDataViewMemory0;
}

let cachedFloat32ArrayMemory0 = null;
function getFloat32ArrayMemory0() {
    if (cachedFloat32ArrayMemory0 === null || cachedFloat32ArrayMemory0.byteLength === 0) {
        cachedFloat32ArrayMemory0 = new Float32Array(wasm.memory.buffer);
    }
    return cachedFloat32ArrayMemory0;
}

let cachedFloat64ArrayMemory0 = null;
function getFloat64ArrayMemory0() {
    if (cachedFloat64ArrayMemory0 === null || cachedFloat64ArrayMemory0.byteLength === 0) {
        cachedFloat64ArrayMemory0 = new Float64Array(wasm.memory.buffer);
    }
    return cachedFloat64ArrayMemory0;
}

function getStringFromWasm0(ptr, len) {
    ptr = ptr >>> 0;
    if (len <= 12) {
        const mem = getUint8ArrayMemory0();
        const end = ptr + len;
        let str = '';
        let i = ptr;
        for (; i + 4 <= end; i += 4) {
            const a = mem[i], b = mem[i + 1], c = mem[i + 2], d = mem[i + 3];
            if ((a | b | c | d) > 0x7F) break;
            str += String.fromCharCode(a, b, c, d);
        }
        for (; i < end; i++) {
            if (mem[i] > 0x7F) break;
            str += String.fromCharCode(mem[i]);
        }
        if (i === end) return str;
    }
    return decodeText(getUint8ArrayMemory0().subarray(ptr, ptr + len));
}

let cachedUint8ArrayMemory0 = null;
function getUint8ArrayMemory0() {
    if (cachedUint8ArrayMemory0 === null || cachedUint8ArrayMemory0.byteLength === 0) {
        cachedUint8ArrayMemory0 = new Uint8Array(wasm.memory.buffer);
    }
    return cachedUint8ArrayMemory0;
}

function isLikeNone(x) {
    return x === undefined || x === null;
}

function passArrayF32ToWasm0(arg, malloc) {
    const ptr = malloc(arg.length * 4, 4) >>> 0;
    getFloat32ArrayMemory0().set(arg, ptr / 4);
    WASM_VECTOR_LEN = arg.length;
    return ptr;
}

function passArrayF64ToWasm0(arg, malloc) {
    const ptr = malloc(arg.length * 8, 8) >>> 0;
    getFloat64ArrayMemory0().set(arg, ptr / 8);
    WASM_VECTOR_LEN = arg.length;
    return ptr;
}

function passStringToWasm0(arg, malloc, realloc) {
    if (realloc === undefined) {
        const buf = cachedTextEncoder.encode(arg);
        const ptr = malloc(buf.length, 1) >>> 0;
        getUint8ArrayMemory0().subarray(ptr, ptr + buf.length).set(buf);
        WASM_VECTOR_LEN = buf.length;
        return ptr;
    }

    let len = arg.length;
    let ptr = malloc(len, 1) >>> 0;

    const mem = getUint8ArrayMemory0();

    let offset = 0;

    for (; offset < len; offset++) {
        const code = arg.charCodeAt(offset);
        if (code > 0x7F) break;
        mem[ptr + offset] = code;
    }
    if (offset !== len) {
        if (offset !== 0) {
            arg = arg.slice(offset);
        }
        ptr = realloc(ptr, len, len = offset + arg.length * 3, 1) >>> 0;
        const view = getUint8ArrayMemory0().subarray(ptr + offset, ptr + len);
        const ret = cachedTextEncoder.encodeInto(arg, view);

        offset += ret.written;
        ptr = realloc(ptr, len, offset, 1) >>> 0;
    }

    WASM_VECTOR_LEN = offset;
    return ptr;
}

function takeFromExternrefTable0(idx) {
    const value = wasm.__wbindgen_externrefs.get(idx);
    wasm.__wbindgen_export4(idx);
    return value;
}

let cachedTextDecoder = new TextDecoder('utf-8', { ignoreBOM: true });
cachedTextDecoder.decode();
const MAX_SAFARI_DECODE_BYTES = 2146435072;
let numBytesDecoded = 0;
function decodeText(bytes) {
    numBytesDecoded += bytes.length;
    if (numBytesDecoded >= MAX_SAFARI_DECODE_BYTES) {
        cachedTextDecoder = new TextDecoder('utf-8', { ignoreBOM: true });
        cachedTextDecoder.decode();
        numBytesDecoded = bytes.length;
    }
    return cachedTextDecoder.decode(bytes);
}

const cachedTextEncoder = new TextEncoder();

if (!('encodeInto' in cachedTextEncoder)) {
    cachedTextEncoder.encodeInto = function (arg, view) {
        const buf = cachedTextEncoder.encode(arg);
        view.set(buf);
        return {
            read: arg.length,
            written: buf.length
        };
    };
}

let WASM_VECTOR_LEN = 0;

let wasmModule, wasmInstance, wasm;
function __wbg_finalize_init(instance, module) {
    wasmInstance = instance;
    wasm = instance.exports;
    wasmModule = module;
    cachedBigUint64ArrayMemory0 = null;
    cachedDataViewMemory0 = null;
    cachedFloat32ArrayMemory0 = null;
    cachedFloat64ArrayMemory0 = null;
    cachedUint8ArrayMemory0 = null;
    wasm.__wbindgen_start();
    return wasm;
}

async function __wbg_load(module, imports) {
    if (typeof Response === 'function' && module instanceof Response) {
        if (!module.ok) {
            throw new Error(`failed to fetch Wasm: ${module.status} ${module.statusText} fetching '${module.url}'`);
        }

        if (typeof WebAssembly.instantiateStreaming === 'function') {
            try {
                return await WebAssembly.instantiateStreaming(module, imports);
            } catch (e) {
                const validResponse = expectedResponseType(module.type);

                if (validResponse && module.headers.get('Content-Type') !== 'application/wasm') {
                    console.warn("`WebAssembly.instantiateStreaming` failed because your server does not serve Wasm with `application/wasm` MIME type. Falling back to `WebAssembly.instantiate` which is slower. Original error:\n", e);

                } else { throw e; }
            }
        }

        const bytes = await module.arrayBuffer();
        return await WebAssembly.instantiate(bytes, imports);
    } else {
        const instance = await WebAssembly.instantiate(module, imports);

        if (instance instanceof WebAssembly.Instance) {
            return { instance, module };
        } else {
            return instance;
        }
    }

    function expectedResponseType(type) {
        switch (type) {
            case 'basic': case 'cors': case 'default': return true;
        }
        return false;
    }
}

function initSync(module) {
    if (wasm !== undefined) return wasm;


    if (module !== undefined) {
        if (Object.getPrototypeOf(module) === Object.prototype) {
            ({module} = module)
        } else {
            console.warn('using deprecated parameters for `initSync()`; pass a single object instead')
        }
    }

    const imports = __wbg_get_imports();
    if (!(module instanceof WebAssembly.Module)) {
        module = new WebAssembly.Module(module);
    }
    const instance = new WebAssembly.Instance(module, imports);
    return __wbg_finalize_init(instance, module);
}

let __wbg_init_promise;
async function __wbg_init(module_or_path) {
    if (wasm !== undefined) return wasm;
    if (__wbg_init_promise === undefined) {
        __wbg_init_promise = __wbg_init_once(module_or_path);
        __wbg_init_promise.catch(() => { __wbg_init_promise = undefined; });
    }
    return __wbg_init_promise;
}

async function __wbg_init_once(module_or_path) {

    if (module_or_path !== undefined) {
        if (Object.getPrototypeOf(module_or_path) === Object.prototype) {
            ({module_or_path} = module_or_path)
        } else {
            console.warn('using deprecated parameters for the initialization function; pass a single object instead')
        }
    }

    if (module_or_path === undefined) {
        module_or_path = new URL('fluctara_wasm_bg.wasm', import.meta.url);
    }
    const imports = __wbg_get_imports();

    if (typeof module_or_path === 'string' || (typeof Request === 'function' && module_or_path instanceof Request) || (typeof URL === 'function' && module_or_path instanceof URL)) {
        module_or_path = fetch(module_or_path);
    }

    const { instance, module } = await __wbg_load(await module_or_path, imports);

    return __wbg_finalize_init(instance, module);
}

export { initSync, __wbg_init as default };
