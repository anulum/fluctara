// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — WebAssembly Audio Synthesizer

//! Browser-facing WebAssembly bindings for deterministic audio generation.
//!
//! The crate builds `fluctara-audio` without its native ONNX/parallel feature.
//! [`WasmAudioSynthesizer::generate_binaural`] returns interleaved stereo
//! `Float32Array` data (`L, R, L, R, …`); isochronic generation returns mono
//! samples. Frequencies are hertz, amplitude is a floating-point sample scale,
//! and `num_samples` counts frames for binaural output.
//!
//! These calls allocate returned arrays and do not schedule Web Audio, calibrate
//! output level, negotiate a device, or prove that a browser delivered the
//! requested timing. The host must validate parameters, enforce exposure and
//! channel constraints, and handle browser permission/suspension behavior.

// This crate measures zero undocumented public items, so the ratchet becomes a
// denial here: a scope that reaches zero closes permanently rather than staying
// a figure someone has to re-check. Every item below is reached from JavaScript,
// where the compiler checks nothing about how it is called, so what the
// documentation says is the only contract a caller has.
#![deny(missing_docs)]

/// Sub-5 ms `AudioWorkletGlobalScope` and typed WebAssembly closed-loop engine bindings.
pub mod closedloop;
/// Main-thread and AudioWorklet WebAssembly bindings for real-time vocal toning and Bhramari biofeedback.
pub mod vocal;
pub use vocal::{
    WasmVocalToningTracker, vocal_worklet_create, vocal_worklet_destroy, vocal_worklet_input_ptr,
    vocal_worklet_max_staging_samples, vocal_worklet_process, vocal_worklet_reset,
    vocal_worklet_set_target_hz, vocal_worklet_telemetry_len, vocal_worklet_telemetry_ptr,
    wasm_analyze_vocal_toning_frame,
};

use fluctara_audio::{
    BoneConductionRouteConfig, DEFAULT_UNCALIBRATED_PROXY_EAV_A8_FS,
    DEFAULT_UNCALIBRATED_PROXY_ELV_A8_FS, LookaheadTruePeakLimiter, MonauralBeatGenerator,
    PartitionedConvolver, ShokzBoneConductionRouter, SomaticScreenConfirmation, SpatialAmProcessor,
    StatefulAudioSynthesizer, StereoPartitionedConvolver, SymmetricDcBlocker, TactileProfileShaper,
    TactileTransducerId, TonnetzConfig, TonnetzEntrainmentMode, TonnetzHarmonyEngine,
    TonnetzTransform, TriadMode, TuningLatticeKind, TuningProfile, VibrationDoseConfig,
    VirtualBassConfig, VirtualBassProcessor, all_tactile_transducer_profiles_json,
};
use fluctara_physics::{
    CompiledKuramotoV1, CompiledKuramotoV2, DelayRingKind, RuntimeSensorObservation,
};
use fluctara_signal::{
    ArtifactBlockScratch, ArtifactCleaningMode, ArtifactPipeline, ArtifactPipelineConfig,
    ImuCancellerMode, LoopbackProbeConfig, LoopbackProbeKind, LoopbackProbePlan,
    LoopbackReportMeta, MainsLineMode, SensorProjector, analyze_loopback_bundle_from_meta_json,
    analyze_loopback_capture_f32, build_loopback_bundle_json, build_loopback_probe,
};
use wasm_bindgen::prelude::*;

pub use closedloop::{
    MAX_PROGRAM_UTF8_BYTES, WasmBurgArPredictor, WasmClosedLoopEngine, WasmSleepCueGate,
    WasmSspeForecaster, closedloop_worklet_configure_sleep_gate_from_staging,
    closedloop_worklet_configure_slot, closedloop_worklet_configure_sspe_from_staging,
    closedloop_worklet_create, closedloop_worklet_destroy, closedloop_worklet_disable_sleep_gate,
    closedloop_worklet_disable_sspe_slot, closedloop_worklet_ingest_staged_samples,
    closedloop_worklet_ingest_staging_ptr, closedloop_worklet_left_out_ptr,
    closedloop_worklet_load_program_utf8, closedloop_worklet_max_quantum_frames,
    closedloop_worklet_observe_sleep_imu, closedloop_worklet_program_scratch_ptr,
    closedloop_worklet_render_quantum, closedloop_worklet_report_ring_overflow,
    closedloop_worklet_reset, closedloop_worklet_reset_trust, closedloop_worklet_right_out_ptr,
    closedloop_worklet_set_max_phase_variance, closedloop_worklet_set_mode,
    closedloop_worklet_set_pac_parameters, closedloop_worklet_set_plas_thresholds,
    closedloop_worklet_set_route_profile, closedloop_worklet_sspe_last_variance_rad2,
    closedloop_worklet_telemetry_len, closedloop_worklet_telemetry_ptr,
    closedloop_worklet_unplug_slot,
};

/// Deterministic audio generators bound to one sample rate, exposed to JavaScript.
///
/// The instance owns a binaural and an isochronic generator built for the rate
/// given at construction, retaining oscillator and pulse phases across consecutive
/// block calls so streamed chunks join without boundary clicks until [`Self::reset`].
/// A host whose audio context runs at another rate must construct a new synthesizer
/// rather than expect this one to follow.
#[wasm_bindgen]
pub struct WasmAudioSynthesizer {
    inner: StatefulAudioSynthesizer,
}

#[wasm_bindgen]
impl WasmAudioSynthesizer {
    /// Construct a synthesizer generating at `sample_rate` hertz.
    ///
    /// Installs the hook that forwards a Rust panic to the browser console;
    /// without it a panic in WebAssembly surfaces only as an `unreachable` trap
    /// with nothing naming its cause. Installing it more than once is harmless.
    ///
    /// The rate is taken as given. It is not checked against the rate the host's
    /// audio context actually runs at, so a mismatch is the host's to notice.
    #[wasm_bindgen(constructor)]
    pub fn new(sample_rate: u32) -> Result<WasmAudioSynthesizer, JsValue> {
        console_error_panic_hook::set_once();
        let inner = StatefulAudioSynthesizer::try_new(sample_rate).map_err(JsValue::from_str)?;
        Ok(Self { inner })
    }

    /// Return the sample rate this synthesizer generates for, in hertz.
    pub fn sample_rate(&self) -> u32 {
        self.inner.sample_rate()
    }

    /// Reset binaural and isochronic oscillator phases and parameter smoothers to time zero.
    pub fn reset(&mut self) {
        self.inner.reset();
    }

    /// Generate a phase-continuous block of binaural audio as interleaved stereo `Float32Array`.
    ///
    /// Changes to `carrier_hz`, `beat_hz`, or `amplitude` between consecutive blocks glide
    /// linearly per sample over 12 ms so live parameter updates produce no click or zipper noise.
    /// Generating zero samples is a state-preserving no-op matching `fluctara-host-core`.
    pub fn generate_binaural(
        &mut self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        num_samples: usize,
    ) -> js_sys::Float32Array {
        let interleaved = self.generate_binaural_vec(carrier_hz, beat_hz, amplitude, num_samples);
        js_sys::Float32Array::from(interleaved.as_slice())
    }

    /// Generate a phase-continuous block of isochronic audio as mono `Float32Array`.
    ///
    /// Changes to `carrier_hz`, `pulse_hz`, or `amplitude` between consecutive blocks glide
    /// linearly per sample over 12 ms so live parameter updates produce no click or zipper noise.
    /// Generating zero samples is a state-preserving no-op matching `fluctara-host-core`.
    pub fn generate_isochronic(
        &mut self,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        num_samples: usize,
    ) -> js_sys::Float32Array {
        let mono =
            self.generate_isochronic_vec(carrier_hz, pulse_hz, amplitude, duty_cycle, num_samples);
        js_sys::Float32Array::from(mono.as_slice())
    }
}

impl WasmAudioSynthesizer {
    fn generate_binaural_vec(
        &mut self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        num_samples: usize,
    ) -> Vec<f32> {
        self.inner
            .generate_binaural_vec(carrier_hz, beat_hz, amplitude, num_samples)
    }

    fn generate_isochronic_vec(
        &mut self,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        num_samples: usize,
    ) -> Vec<f32> {
        self.inner
            .generate_isochronic_vec(carrier_hz, pulse_hz, amplitude, duty_cycle, num_samples)
    }
}

/// Browser-facing WebAssembly wrapper for [`CompiledKuramotoV1`].
///
/// Executes the identical pure-Rust `libm` + `Pcg64Mcg` conduction-delayed
/// Kuramoto-Sakaguchi-PRC kernel as native `fluctara-physics` and PyO3
/// `RustCompiledKuramoto`, preserving IEEE-754 phase bit equality across targets.
/// Simulation outputs are mathematical model readouts, not physiological measurements.
#[wasm_bindgen]
pub struct WasmCompiledKuramoto {
    inner: CompiledKuramotoV1,
}

#[wasm_bindgen]
impl WasmCompiledKuramoto {
    /// Validate and compile a `fluctara.compiled-kuramoto-program.v1` JSON string.
    #[wasm_bindgen(constructor)]
    pub fn new(program_json: &str) -> Result<WasmCompiledKuramoto, JsValue> {
        console_error_panic_hook::set_once();
        let inner = CompiledKuramotoV1::from_json(program_json).map_err(JsValue::from_str)?;
        Ok(Self { inner })
    }

    /// Advance the network by `n_steps` and return a serialised `CompiledKuramotoSnapshot` object.
    pub fn step(&mut self, n_steps: usize) -> Result<JsValue, JsValue> {
        let snap = self.inner.step(n_steps).map_err(JsValue::from_str)?;
        serde_wasm_bindgen::to_value(&snap)
            .map_err(|_| JsValue::from_str("snapshot serialisation failed"))
    }

    /// Return the current `CompiledKuramotoSnapshot` object without advancing time.
    pub fn snapshot(&self) -> Result<JsValue, JsValue> {
        let snap = self.inner.snapshot();
        serde_wasm_bindgen::to_value(&snap)
            .map_err(|_| JsValue::from_str("snapshot serialisation failed"))
    }

    /// Return a copy of the current oscillator phases in radians as a `Float64Array`.
    pub fn phases(&self) -> js_sys::Float64Array {
        js_sys::Float64Array::from(self.inner.phases())
    }

    /// Return raw IEEE-754 `u64` bit patterns of the oscillator phases as a `BigUint64Array`.
    pub fn phase_bits(&self) -> js_sys::BigUint64Array {
        let bits: Vec<u64> = self.inner.phases().iter().map(|v| v.to_bits()).collect();
        js_sys::BigUint64Array::from(bits.as_slice())
    }

    /// Replace all oscillator phases atomically and re-seed the conduction-delay history ring.
    pub fn set_phases(&mut self, phases: &[f64]) -> Result<(), JsValue> {
        self.inner.set_phases(phases).map_err(JsValue::from_str)
    }

    /// Update normalised actuation drive envelopes `u_m` in `[0, 1]`.
    pub fn set_stimulus_drives(&mut self, drives: &[f64]) -> Result<(), JsValue> {
        self.inner
            .set_stimulus_drives(drives)
            .map_err(JsValue::from_str)
    }

    /// Attach or update one hot-plugged runtime sensor observation channel.
    pub fn set_observation(
        &mut self,
        obs_idx: usize,
        phase_rad: f64,
        omega_rad_s: f64,
        quality: f64,
        latency_s: f64,
    ) -> Result<(), JsValue> {
        self.inner
            .set_observations(&[RuntimeSensorObservation {
                obs_idx,
                phase_rad,
                omega_rad_s,
                quality,
                latency_s,
            }])
            .map_err(JsValue::from_str)
    }

    /// Clear all runtime sensor observations (`quality = 0.0`).
    pub fn clear_observations(&mut self) {
        self.inner.clear_observations();
    }

    /// Reset solver state, delay history, metastability ring, and RNG to `t = 0`.
    pub fn reset(&mut self) {
        self.inner.reset();
    }
}

/// Browser-facing WebAssembly wrapper for [`SensorProjector`].
///
/// Executes the identical `libm` causal complex baseband quadrature demodulator,
/// 2nd-order Costas PLL, and cardiac inter-beat-interval phase interpolator over
/// `fluctara.frame.v1` JSON frames as native `fluctara-signal` and PyO3
/// `RustSensorProjector`. Projected observables are mathematical DSP states, not
/// clinical measurements.
#[wasm_bindgen]
pub struct WasmSensorProjector {
    inner: SensorProjector,
}

impl Default for WasmSensorProjector {
    fn default() -> Self {
        Self::new()
    }
}

#[wasm_bindgen]
impl WasmSensorProjector {
    /// Construct an empty [`WasmSensorProjector`] with no active streams.
    #[wasm_bindgen(constructor)]
    pub fn new() -> Self {
        console_error_panic_hook::set_once();
        Self {
            inner: SensorProjector::new(),
        }
    }

    /// Configure causal phase-extraction parameters from a JSON `ChannelProjectionConfig` object.
    pub fn configure_channel(
        &mut self,
        stream_id: &str,
        channel_index: u16,
        config_json: &str,
    ) -> Result<(), JsValue> {
        self.inner
            .configure_channel_json(stream_id, channel_index, config_json)
            .map_err(|e| JsValue::from_str(&e.to_string()))
    }

    /// Validate and project one `fluctara.frame.v1` `SignalFrame` JSON string.
    pub fn ingest_frame_json(&mut self, frame_json: &str) -> Result<JsValue, JsValue> {
        let res = self
            .inner
            .ingest_frame_json(frame_json)
            .map_err(|e| JsValue::from_str(&e.to_string()))?;
        serde_wasm_bindgen::to_value(&res)
            .map_err(|_| JsValue::from_str("projection result serialisation failed"))
    }

    /// Hot-unplug `stream_id` and return zero-quality Kuramoto slot updates.
    pub fn unplug_stream(&mut self, stream_id: &str) -> Result<JsValue, JsValue> {
        let updates = self.inner.unplug_stream(stream_id);
        serde_wasm_bindgen::to_value(&updates)
            .map_err(|_| JsValue::from_str("unplug update serialisation failed"))
    }

    /// Return the count of currently active sensor streams.
    pub fn active_stream_count(&self) -> usize {
        self.inner.active_stream_count()
    }

    /// Return Tier-3 empirical `PLV` and `wPLI` shrinkage pairs across active channels.
    pub fn empirical_shrinkage_pairs(&self) -> Result<JsValue, JsValue> {
        let pairs = self.inner.empirical_shrinkage_pairs();
        serde_wasm_bindgen::to_value(&pairs)
            .map_err(|_| JsValue::from_str("shrinkage summary serialisation failed"))
    }

    /// Clear all active stream states and empirical shrinkage accumulators.
    pub fn reset(&mut self) {
        self.inner.reset();
    }
}

/// Browser-facing WebAssembly wrapper for [`CompiledKuramotoV2`].
///
/// Runs the identical pure-Rust `libm` + `Pcg64Mcg` complex Stuart-Landau
/// multi-organ oscillator integrator (with dual fast/slow delay rings, $n:m$
/// harmonic phase, RSA phase-to-frequency, and PAC phase-to-amplitude coupling)
/// as native `fluctara-physics` and PyO3 `RustCompiledKuramotoV2`, yielding
/// bit-identical IEEE-754 state trajectories across `x86_64` and `wasm32`.
///
/// Outputs are computational oscillator hypotheses, not biological or clinical
/// measurements.
#[wasm_bindgen]
pub struct WasmCompiledKuramotoV2 {
    inner: CompiledKuramotoV2,
}

#[wasm_bindgen]
impl WasmCompiledKuramotoV2 {
    /// Construct and validate a v2 Stuart-Landau solver from a JSON program string.
    #[wasm_bindgen(constructor)]
    pub fn new(program_json: &str) -> Result<Self, JsValue> {
        console_error_panic_hook::set_once();
        let inner =
            CompiledKuramotoV2::from_json(program_json).map_err(|e| JsValue::from_str(&e))?;
        Ok(Self { inner })
    }

    /// Advance the solver by `n_steps` and return a snapshot object.
    pub fn step(&mut self, n_steps: usize) -> Result<JsValue, JsValue> {
        let snap = self.inner.step_n(n_steps);
        serde_wasm_bindgen::to_value(&snap)
            .map_err(|_| JsValue::from_str("v2 snapshot serialisation failed"))
    }

    /// Return the current snapshot object without advancing simulation time.
    pub fn snapshot(&self) -> Result<JsValue, JsValue> {
        let snap = self.inner.snapshot();
        serde_wasm_bindgen::to_value(&snap)
            .map_err(|_| JsValue::from_str("v2 snapshot serialisation failed"))
    }

    /// Return current real coordinates $x_i$ as exact 16-digit lowercase IEEE-754 hex strings.
    pub fn re_hex(&self) -> Vec<String> {
        self.inner
            .snapshot()
            .re
            .iter()
            .map(|v| format!("{:016x}", v.to_bits()))
            .collect()
    }

    /// Return current imaginary coordinates $y_i$ as exact 16-digit lowercase IEEE-754 hex strings.
    pub fn im_hex(&self) -> Vec<String> {
        self.inner
            .snapshot()
            .im
            .iter()
            .map(|v| format!("{:016x}", v.to_bits()))
            .collect()
    }

    /// Query linearly interpolated delayed state `[re, im]` from `"fast"` or `"slow"` ring.
    pub fn delayed_state(
        &self,
        node: usize,
        delay_s: f64,
        ring: &str,
    ) -> Result<Vec<f64>, JsValue> {
        let kind = match ring {
            "fast" => DelayRingKind::Fast,
            "slow" => DelayRingKind::Slow,
            _ => return Err(JsValue::from_str("ring must be 'fast' or 'slow'")),
        };
        let (re, im) = self
            .inner
            .delayed_state(node, delay_s, kind)
            .map_err(|e| JsValue::from_str(&e))?;
        Ok(vec![re, im])
    }

    /// Return oscillator count $N$.
    pub fn node_count(&self) -> usize {
        self.inner.node_count()
    }

    /// Return fast delay ring sample capacity per node.
    pub fn fast_ring_capacity(&self) -> usize {
        self.inner.fast_ring_capacity()
    }

    /// Return slow decimated delay ring sample capacity per node.
    pub fn slow_ring_capacity(&self) -> usize {
        self.inner.slow_ring_capacity()
    }

    /// Reset solver state, dual delay rings, and PRNG to `step_index = 0`.
    pub fn reset(&mut self) {
        self.inner.reset();
    }
}

/// Lean numeric-ABI WebAssembly binding for native monaural-beat synthesis.
#[wasm_bindgen]
pub struct WasmMonauralBeatGenerator {
    inner: MonauralBeatGenerator,
}

#[wasm_bindgen]
impl WasmMonauralBeatGenerator {
    /// Construct a monaural-beat generator at `sample_rate_hz`.
    #[wasm_bindgen(constructor)]
    pub fn new(
        sample_rate_hz: u32,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f64,
    ) -> Result<WasmMonauralBeatGenerator, JsValue> {
        console_error_panic_hook::set_once();
        let inner = MonauralBeatGenerator::new(sample_rate_hz, carrier_hz, beat_hz, amplitude)
            .map_err(|e| JsValue::from_str(&e))?;
        Ok(Self { inner })
    }

    /// Smoothly retune `carrier_hz`, `beat_hz`, and `amplitude` over 12 ms.
    pub fn set_params(
        &mut self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f64,
    ) -> Result<(), JsValue> {
        self.inner
            .set_params(carrier_hz, beat_hz, amplitude)
            .map_err(|e| JsValue::from_str(&e))
    }

    /// Reset oscillator phases to zero and snap active parameter ramps.
    pub fn reset(&mut self) {
        self.inner.reset();
    }

    /// Render `num_frames` of interleaved stereo (`L, R, …`) monaural-beat samples.
    pub fn generate_interleaved(&mut self, num_frames: usize) -> js_sys::Float32Array {
        let (left, right) = self.inner.generate_stereo(num_frames);
        let mut out = Vec::with_capacity(num_frames * 2);
        for (l, r) in left.into_iter().zip(right) {
            out.push(l);
            out.push(r);
        }
        js_sys::Float32Array::from(out.as_slice())
    }
}

/// Lean numeric-ABI WebAssembly binding for phase-locked `Spatial-AM` modulation.
#[wasm_bindgen]
pub struct WasmSpatialAmProcessor {
    inner: SpatialAmProcessor,
}

#[wasm_bindgen]
impl WasmSpatialAmProcessor {
    /// Construct a `Spatial-AM` envelope processor at `sample_rate_hz`.
    #[wasm_bindgen(constructor)]
    pub fn new(
        sample_rate_hz: u32,
        mod_hz: f64,
        depth: f64,
        interaural_phase_offset_rad: f64,
    ) -> Result<WasmSpatialAmProcessor, JsValue> {
        console_error_panic_hook::set_once();
        let inner =
            SpatialAmProcessor::new(sample_rate_hz, mod_hz, depth, interaural_phase_offset_rad)
                .map_err(|e| JsValue::from_str(&e))?;
        Ok(Self { inner })
    }

    /// Smoothly retune modulation rate, depth, and interaural phase offset over 12 ms.
    pub fn set_params(
        &mut self,
        mod_hz: f64,
        depth: f64,
        interaural_phase_offset_rad: f64,
    ) -> Result<(), JsValue> {
        self.inner
            .set_params(mod_hz, depth, interaural_phase_offset_rad)
            .map_err(|e| JsValue::from_str(&e))
    }

    /// Reset envelope phase to zero and snap parameter ramps.
    pub fn reset(&mut self) {
        self.inner.reset();
    }

    /// Process interleaved stereo (`L, R, …`) samples and return modulated interleaved PCM.
    pub fn process_interleaved(
        &mut self,
        interleaved: &[f32],
    ) -> Result<js_sys::Float32Array, JsValue> {
        if !interleaved.len().is_multiple_of(2) {
            return Err(JsValue::from_str(
                "interleaved stereo slice must have even length",
            ));
        }
        let frames = interleaved.len() / 2;
        let mut left = Vec::with_capacity(frames);
        let mut right = Vec::with_capacity(frames);
        for chunk in interleaved.as_chunks::<2>().0 {
            left.push(chunk[0]);
            right.push(chunk[1]);
        }
        self.inner
            .process_stereo_in_place(&mut left, &mut right)
            .map_err(|e| JsValue::from_str(&e))?;
        let mut out = Vec::with_capacity(interleaved.len());
        for (l, r) in left.into_iter().zip(right) {
            out.push(l);
            out.push(r);
        }
        Ok(js_sys::Float32Array::from(out.as_slice()))
    }
}

/// Lean numeric-ABI WebAssembly binding for psychoacoustic virtual bass synthesis.
#[wasm_bindgen]
pub struct WasmVirtualBassProcessor {
    inner: VirtualBassProcessor,
}

#[wasm_bindgen]
impl WasmVirtualBassProcessor {
    /// Construct a virtual-bass processor at `sample_rate_hz`.
    #[wasm_bindgen(constructor)]
    pub fn new(
        sample_rate_hz: u32,
        enabled: bool,
        crossover_hz: f64,
        upper_band_hz: f64,
        mix: f64,
        high_pass_sub: bool,
    ) -> Result<WasmVirtualBassProcessor, JsValue> {
        console_error_panic_hook::set_once();
        let cfg = VirtualBassConfig {
            sample_rate_hz,
            enabled,
            crossover_hz,
            upper_band_hz,
            mix,
            harmonic_weights: [0.55, 0.30, 0.15],
            high_pass_sub,
        };
        let inner = VirtualBassProcessor::new(cfg).map_err(|e| JsValue::from_str(&e))?;
        Ok(Self { inner })
    }

    /// Enable or disable virtual bass synthesis (bypassed bit-for-bit when false).
    pub fn set_enabled(&mut self, enabled: bool) {
        self.inner.set_enabled(enabled);
    }

    /// Reset crossover, harmonic bandpass, and envelope filter states.
    pub fn reset(&mut self) {
        self.inner.reset();
    }

    /// Process interleaved stereo (`L, R, …`) samples and return processed interleaved PCM.
    pub fn process_interleaved(
        &mut self,
        interleaved: &[f32],
    ) -> Result<js_sys::Float32Array, JsValue> {
        if !interleaved.len().is_multiple_of(2) {
            return Err(JsValue::from_str(
                "interleaved stereo slice must have even length",
            ));
        }
        let frames = interleaved.len() / 2;
        let mut left = Vec::with_capacity(frames);
        let mut right = Vec::with_capacity(frames);
        for chunk in interleaved.as_chunks::<2>().0 {
            left.push(chunk[0]);
            right.push(chunk[1]);
        }
        self.inner
            .process_stereo_in_place(&mut left, &mut right)
            .map_err(|e| JsValue::from_str(&e))?;
        let mut out = Vec::with_capacity(interleaved.len());
        for (l, r) in left.into_iter().zip(right) {
            out.push(l);
            out.push(r);
        }
        Ok(js_sys::Float32Array::from(out.as_slice()))
    }
}

/// Lean numeric-ABI WebAssembly binding for the lookahead true-peak brickwall limiter.
#[wasm_bindgen]
pub struct WasmLookaheadTruePeakLimiter {
    inner: LookaheadTruePeakLimiter,
}

#[wasm_bindgen]
impl WasmLookaheadTruePeakLimiter {
    /// Construct a lookahead true-peak limiter at `sample_rate_hz`.
    #[wasm_bindgen(constructor)]
    pub fn new(
        sample_rate_hz: u32,
        ceiling_dbtp: f64,
        lookahead_ms: f64,
        release_ms: f64,
    ) -> Result<WasmLookaheadTruePeakLimiter, JsValue> {
        console_error_panic_hook::set_once();
        let inner =
            LookaheadTruePeakLimiter::new(sample_rate_hz, ceiling_dbtp, lookahead_ms, release_ms)
                .map_err(|e| JsValue::from_str(&e))?;
        Ok(Self { inner })
    }

    /// Return the exact causal lookahead latency in sample frames.
    pub fn latency_frames(&self) -> usize {
        self.inner.latency_frames()
    }

    /// Reset delay lines, FIR histories, and gain state to unity.
    pub fn reset(&mut self) {
        self.inner.reset();
    }

    /// Process interleaved stereo (`L, R, …`) samples through the brickwall limiter.
    pub fn process_interleaved(
        &mut self,
        interleaved: &[f32],
    ) -> Result<js_sys::Float32Array, JsValue> {
        if !interleaved.len().is_multiple_of(2) {
            return Err(JsValue::from_str(
                "interleaved stereo slice must have even length",
            ));
        }
        let frames = interleaved.len() / 2;
        let mut left = Vec::with_capacity(frames);
        let mut right = Vec::with_capacity(frames);
        for chunk in interleaved.as_chunks::<2>().0 {
            left.push(chunk[0]);
            right.push(chunk[1]);
        }
        self.inner
            .process_stereo_in_place(&mut left, &mut right)
            .map_err(|e| JsValue::from_str(&e))?;
        let mut out = Vec::with_capacity(interleaved.len());
        for (l, r) in left.into_iter().zip(right) {
            out.push(l);
            out.push(r);
        }
        Ok(js_sys::Float32Array::from(out.as_slice()))
    }
}

/// Lean numeric-ABI WebAssembly binding for the symmetric stereo DC blocker.
#[wasm_bindgen]
pub struct WasmSymmetricDcBlocker {
    inner: SymmetricDcBlocker,
}

#[wasm_bindgen]
impl WasmSymmetricDcBlocker {
    /// Construct a symmetric stereo 2nd-order high-pass DC blocker.
    #[wasm_bindgen(constructor)]
    pub fn new(sample_rate_hz: u32, cutoff_hz: f64) -> Result<WasmSymmetricDcBlocker, JsValue> {
        console_error_panic_hook::set_once();
        let inner = SymmetricDcBlocker::new(sample_rate_hz, cutoff_hz)
            .map_err(|e| JsValue::from_str(&e))?;
        Ok(Self { inner })
    }

    /// Reset left and right filter memory symmetrically to zero.
    pub fn reset(&mut self) {
        self.inner.reset();
    }

    /// Process interleaved stereo (`L, R, …`) samples symmetrically.
    pub fn process_interleaved(
        &mut self,
        interleaved: &[f32],
    ) -> Result<js_sys::Float32Array, JsValue> {
        if !interleaved.len().is_multiple_of(2) {
            return Err(JsValue::from_str(
                "interleaved stereo slice must have even length",
            ));
        }
        let frames = interleaved.len() / 2;
        let mut left = Vec::with_capacity(frames);
        let mut right = Vec::with_capacity(frames);
        for chunk in interleaved.as_chunks::<2>().0 {
            left.push(chunk[0]);
            right.push(chunk[1]);
        }
        self.inner
            .process_stereo_in_place(&mut left, &mut right)
            .map_err(|e| JsValue::from_str(&e))?;
        let mut out = Vec::with_capacity(interleaved.len());
        for (l, r) in left.into_iter().zip(right) {
            out.push(l);
            out.push(r);
        }
        Ok(js_sys::Float32Array::from(out.as_slice()))
    }
}

fn parse_tuning_profile_code(code: u8) -> Result<TuningProfile, JsValue> {
    match code {
        0 => Ok(TuningProfile::Standard440),
        1 => Ok(TuningProfile::Verdi432),
        2 => Ok(TuningProfile::CosmicOctave13610),
        3 => Ok(TuningProfile::SchumannHarmonic783),
        4 => Ok(TuningProfile::GoldenLatticePhi),
        _ => Err(JsValue::from_str(
            "tuning_profile_code must be 0..=4 (Standard440, Verdi432, Cosmic136.10, Schumann7.83, GoldenPhi)",
        )),
    }
}

fn parse_entrainment_mode_code(code: u8) -> Result<TonnetzEntrainmentMode, JsValue> {
    match code {
        0 => Ok(TonnetzEntrainmentMode::BinauralDichotic),
        1 => Ok(TonnetzEntrainmentMode::AmplitudeModulated),
        2 => Ok(TonnetzEntrainmentMode::Hybrid),
        _ => Err(JsValue::from_str(
            "entrainment_mode_code must be 0 (BinauralDichotic), 1 (AmplitudeModulated), or 2 (Hybrid)",
        )),
    }
}

fn parse_transform_code(code: u8) -> Result<TonnetzTransform, JsValue> {
    match code {
        0 => Ok(TonnetzTransform::P),
        1 => Ok(TonnetzTransform::L),
        2 => Ok(TonnetzTransform::R),
        3 => Ok(TonnetzTransform::N),
        4 => Ok(TonnetzTransform::S),
        _ => Err(JsValue::from_str(
            "transform_code must be 0 (P), 1 (L), 2 (R), 3 (N), or 4 (S)",
        )),
    }
}

/// Lean numeric-ABI WebAssembly binding for [`TonnetzHarmonyEngine`]: deterministic
/// Neo-Riemannian (`P, L, R, N, S`) 5-limit Just-Intonation procedural harmony engine with a
/// bounded tonic lattice preventing `81/80` syntonic-comma pitch drift.
#[wasm_bindgen]
pub struct WasmTonnetzHarmonyEngine {
    inner: TonnetzHarmonyEngine,
    left_scratch: Vec<f32>,
    right_scratch: Vec<f32>,
}

#[wasm_bindgen]
impl WasmTonnetzHarmonyEngine {
    /// Construct a validated [`WasmTonnetzHarmonyEngine`].
    ///
    /// - `tuning_profile_code`: `0 = Standard440`, `1 = Verdi432`, `2 = CosmicOctave13610`,
    ///   `3 = SchumannHarmonic783`, `4 = GoldenLatticePhi`.
    /// - `anchor_hz`: pass `<= 0.0` to use the tuning profile's default root frequency.
    /// - `entrainment_mode_code`: `0 = BinauralDichotic`, `1 = AmplitudeModulated`, `2 = Hybrid`.
    #[wasm_bindgen(constructor)]
    pub fn new(
        sample_rate: u32,
        beat_hz: f64,
        seed: u64,
        tuning_profile_code: u8,
        anchor_hz: f64,
        entrainment_mode_code: u8,
    ) -> Result<WasmTonnetzHarmonyEngine, JsValue> {
        let mut cfg = TonnetzConfig::default_for(sample_rate, beat_hz, seed);
        cfg.tuning_profile = parse_tuning_profile_code(tuning_profile_code)?;
        cfg.anchor_hz = if anchor_hz > 0.0 {
            Some(anchor_hz)
        } else {
            None
        };
        cfg.entrainment_mode = parse_entrainment_mode_code(entrainment_mode_code)?;
        let inner = TonnetzHarmonyEngine::new(cfg).map_err(|e| JsValue::from_str(&e))?;
        Ok(Self {
            inner,
            left_scratch: Vec::new(),
            right_scratch: Vec::new(),
        })
    }

    /// Reconfigure timing, warmth, amplitude modulation depth, and nominal gain smoothly
    /// over 12 ms without resetting oscillator phases or progression state.
    pub fn configure_dynamics(
        &mut self,
        chord_duration_s: f64,
        transition_s: f64,
        harmonic_warmth: f64,
        am_depth: f64,
        gain: f64,
    ) -> Result<(), JsValue> {
        self.inner
            .configure_dynamics(
                chord_duration_s,
                transition_s,
                harmonic_warmth,
                am_depth,
                gain,
            )
            .map_err(|e| JsValue::from_str(&e))
    }

    /// Apply one Neo-Riemannian transform (`0=P, 1=L, 2=R, 3=N, 4=S`) and return the packed
    /// snapshot `[root_pc, mode (0=Major,1=Minor), transition_count, anchor_hz, f0, f1, f2, tonic_drift_cents]`.
    pub fn apply_transform_code(&mut self, transform_code: u8) -> Result<Vec<f64>, JsValue> {
        let t = parse_transform_code(transform_code)?;
        let s = self.inner.apply_transform(t);
        Ok(vec![
            f64::from(s.triad.root_pc),
            match s.triad.mode {
                TriadMode::Major => 0.0,
                TriadMode::Minor => 1.0,
            },
            s.transition_count as f64,
            s.anchor_hz,
            s.voice_freqs_hz[0],
            s.voice_freqs_hz[1],
            s.voice_freqs_hz[2],
            s.tonic_drift_cents,
        ])
    }

    /// Advance one seeded procedural Neo-Riemannian step and return the packed snapshot vector.
    pub fn step_procedural(&mut self) -> Vec<f64> {
        let s = self.inner.step_procedural();
        vec![
            f64::from(s.triad.root_pc),
            match s.triad.mode {
                TriadMode::Major => 0.0,
                TriadMode::Minor => 1.0,
            },
            s.transition_count as f64,
            s.anchor_hz,
            s.voice_freqs_hz[0],
            s.voice_freqs_hz[1],
            s.voice_freqs_hz[2],
            s.tonic_drift_cents,
        ]
    }

    /// Return the current packed snapshot `[root_pc, mode, transition_count, anchor_hz, f0, f1, f2, tonic_drift_cents]`.
    pub fn snapshot_vec(&self) -> Vec<f64> {
        let s = self.inner.snapshot();
        vec![
            f64::from(s.triad.root_pc),
            match s.triad.mode {
                TriadMode::Major => 0.0,
                TriadMode::Minor => 1.0,
            },
            s.transition_count as f64,
            s.anchor_hz,
            s.voice_freqs_hz[0],
            s.voice_freqs_hz[1],
            s.voice_freqs_hz[2],
            s.tonic_drift_cents,
        ]
    }

    /// Render `frames` interleaved stereo samples (`L, R, L, R, ...`) matching `x86_64`/PyO3 bit-for-bit.
    pub fn render_stereo_interleaved(&mut self, frames: usize) -> Result<Vec<f32>, JsValue> {
        if frames == 0 || frames > fluctara_audio::MAX_FUNCTIONAL_SAMPLES {
            return Err(JsValue::from_str("frames out of valid range"));
        }
        if self.left_scratch.len() < frames {
            self.left_scratch.resize(frames, 0.0);
            self.right_scratch.resize(frames, 0.0);
        }
        self.inner
            .process_block(
                &mut self.left_scratch[..frames],
                &mut self.right_scratch[..frames],
            )
            .map_err(|e| JsValue::from_str(&e))?;
        let mut out = Vec::with_capacity(frames * 2);
        for i in 0..frames {
            out.push(self.left_scratch[i]);
            out.push(self.right_scratch[i]);
        }
        Ok(out)
    }

    /// Reset progression state, voice phases, and PRNG back to initial tonic state.
    pub fn reset(&mut self) {
        self.inner.reset();
    }
}

/// Lean numeric-ABI WebAssembly binding for the `128`-frame non-uniform Gardner partitioned FFT convolver.
#[wasm_bindgen]
pub struct WasmPartitionedConvolver {
    inner: PartitionedConvolver,
}

#[wasm_bindgen]
impl WasmPartitionedConvolver {
    /// Construct a partitioned overlap-save convolver from `ir` at `sample_rate_hz`.
    #[wasm_bindgen(constructor)]
    pub fn new(ir: &[f32], sample_rate_hz: u32) -> Result<WasmPartitionedConvolver, JsValue> {
        console_error_panic_hook::set_once();
        let inner =
            PartitionedConvolver::new(ir, sample_rate_hz).map_err(|e| JsValue::from_str(&e))?;
        Ok(Self { inner })
    }

    /// Return the number of `128`-sample uniform-equivalent FFT partitions.
    pub fn num_partitions(&self) -> usize {
        self.inner.num_partitions()
    }

    /// Return the estimated heap memory footprint of this convolver in bytes.
    pub fn estimated_memory_bytes(&self) -> usize {
        self.inner.estimated_memory_bytes()
    }

    /// Reset input overlap memory and frequency-domain delay lines to zero.
    pub fn reset(&mut self) {
        self.inner.reset();
    }

    /// Convolve an input slice and return the linear convolution as a `Float32Array`.
    pub fn process(&mut self, input: &[f32]) -> js_sys::Float32Array {
        let out = self.inner.process_slice(input);
        js_sys::Float32Array::from(out.as_slice())
    }
}

/// Lean numeric-ABI WebAssembly binding for stereo loudness-normalised partitioned convolution.
#[wasm_bindgen]
pub struct WasmStereoPartitionedConvolver {
    inner: StereoPartitionedConvolver,
}

#[wasm_bindgen]
impl WasmStereoPartitionedConvolver {
    /// Construct a stereo partitioned convolver from `(ir_left, ir_right)` at `sample_rate_hz`.
    #[wasm_bindgen(constructor)]
    pub fn new(
        ir_left: &[f32],
        ir_right: &[f32],
        sample_rate_hz: u32,
        wet_mix: f64,
    ) -> Result<WasmStereoPartitionedConvolver, JsValue> {
        console_error_panic_hook::set_once();
        let inner = StereoPartitionedConvolver::new(ir_left, ir_right, sample_rate_hz, wet_mix)
            .map_err(|e| JsValue::from_str(&e))?;
        Ok(Self { inner })
    }

    /// Update wet mix in `[0.0, 1.0]`.
    pub fn set_wet_mix(&mut self, wet_mix: f64) -> Result<(), JsValue> {
        self.inner
            .set_wet_mix(wet_mix)
            .map_err(|e| JsValue::from_str(&e))
    }

    /// Return the estimated total heap memory footprint of this stereo convolver in bytes.
    pub fn estimated_memory_bytes(&self) -> usize {
        self.inner.estimated_memory_bytes()
    }

    /// Reset left and right convolver histories.
    pub fn reset(&mut self) {
        self.inner.reset();
    }

    /// Process one exact `128`-frame interleaved stereo block (`256` floats) and return output.
    pub fn process_interleaved_128(
        &mut self,
        interleaved: &[f32],
    ) -> Result<js_sys::Float32Array, JsValue> {
        if interleaved.len() != 256 {
            return Err(JsValue::from_str(
                "process_interleaved_128 requires exactly 256 stereo floats (128 frames)",
            ));
        }
        let mut left = [0.0_f32; 128];
        let mut right = [0.0_f32; 128];
        for (i, chunk) in interleaved.as_chunks::<2>().0.iter().enumerate() {
            left[i] = chunk[0];
            right[i] = chunk[1];
        }
        self.inner
            .process_stereo_block_128(&mut left, &mut right)
            .map_err(|e| JsValue::from_str(&e))?;
        let mut out = [0.0_f32; 256];
        for i in 0..128 {
            out[2 * i] = left[i];
            out[2 * i + 1] = right[i];
        }
        Ok(js_sys::Float32Array::from(out.as_slice()))
    }
}

/// Resolve an exact microtonal tuning lattice frequency in hertz for `lattice`, `anchor_hz`, and signed `degree`.
#[wasm_bindgen]
pub fn wasm_tuning_lattice_frequency_hz(
    lattice: &str,
    anchor_hz: f64,
    degree: i32,
) -> Result<f64, JsValue> {
    let kind = TuningLatticeKind::parse(lattice).map_err(|e| JsValue::from_str(&e))?;
    kind.degree_frequency_hz(anchor_hz, degree)
        .map_err(|e| JsValue::from_str(&e))
}

/// Browser-facing WebAssembly wrapper for [`ArtifactPipeline`] (Online ASR `>= 8 ch` + 4-ch
/// micro-veto fallback, IMU-referenced RLS/NLMS motion canceller, and adaptive 50/60 Hz notch).
///
/// Uses a lean numeric/typed-array ABI (zero JSON/serde runtime overhead) backed by preallocated
/// [`ArtifactBlockScratch`] telemetry and the exact pure-`libm` mathematics of native
/// `fluctara-signal` and PyO3 `RustArtifactPipeline`. Outputs are signal-conditioning estimates
/// and artefact flags, not clinical EEG interpretation or diagnostic determinations.
#[wasm_bindgen]
pub struct WasmArtifactPipeline {
    inner: ArtifactPipeline,
    scratch: ArtifactBlockScratch,
}

#[wasm_bindgen]
impl WasmArtifactPipeline {
    /// Construct a validated default [`WasmArtifactPipeline`] for `n_channels` EEG and
    /// `imu_axes` synchronised IMU channels at `sample_rate_hz` Hz (`imu_mode`: `0=rls`, `1=nlms`;
    /// `mains_mode`: `0=auto`, `1=off`, `2=50hz`, `3=60hz`).
    #[wasm_bindgen(constructor)]
    pub fn new(
        sample_rate_hz: f64,
        n_channels: usize,
        imu_axes: usize,
        imu_mode: u8,
        mains_mode: u8,
    ) -> Result<Self, JsValue> {
        console_error_panic_hook::set_once();
        let mut cfg = ArtifactPipelineConfig::default_for(sample_rate_hz, n_channels, imu_axes)
            .map_err(|e| JsValue::from_str(&e.to_string()))?;
        cfg.imu_mode = match imu_mode {
            0 => ImuCancellerMode::Rls,
            1 => ImuCancellerMode::Nlms,
            _ => return Err(JsValue::from_str("imu_mode must be 0 (rls) or 1 (nlms)")),
        };
        cfg.mains_mode = match mains_mode {
            0 => MainsLineMode::Auto50Or60Hz,
            1 => MainsLineMode::Off,
            2 => MainsLineMode::Fixed50Hz,
            3 => MainsLineMode::Fixed60Hz,
            _ => {
                return Err(JsValue::from_str(
                    "mains_mode must be 0 (auto), 1 (off), 2 (50hz), or 3 (60hz)",
                ));
            }
        };
        let inner = ArtifactPipeline::new(cfg).map_err(|e| JsValue::from_str(&e.to_string()))?;
        Ok(Self {
            inner,
            scratch: ArtifactBlockScratch::new(n_channels),
        })
    }

    /// Construct a validated default [`WasmArtifactPipeline`] (`rls` + `auto` 50/60 Hz notch).
    pub fn default_for(
        sample_rate_hz: f64,
        n_channels: usize,
        imu_axes: usize,
    ) -> Result<Self, JsValue> {
        Self::new(sample_rate_hz, n_channels, imu_axes, 0, 0)
    }

    /// Return the currently active spatial cleaning mode (`"online_asr"` or `"channel_micro_veto_fallback"`).
    pub fn active_mode(&self) -> String {
        match self.inner.active_mode() {
            ArtifactCleaningMode::OnlineAsr => "online_asr".to_string(),
            ArtifactCleaningMode::ChannelMicroVetoFallback => {
                "channel_micro_veto_fallback".to_string()
            }
        }
    }

    /// Return whether Online ASR calibration is loaded (`n_channels >= 8`).
    pub fn is_asr_calibrated(&self) -> bool {
        self.inner.is_asr_calibrated()
    }

    /// Return the locked mains notch frequency (`50.0`, `60.0`, or `NaN` when unlocked/off).
    pub fn active_mains_hz(&self) -> f64 {
        self.inner.active_mains_hz().unwrap_or(f64::NAN)
    }

    /// Calibrate Online ASR from a channel-major flat baseline buffer (`n_channels * n_samples`).
    pub fn calibrate_asr_flat(
        &mut self,
        baseline_flat: &[f64],
        n_samples: usize,
    ) -> Result<(), JsValue> {
        let n_ch = self.inner.config().n_channels;
        if n_samples == 0 || baseline_flat.len() != n_ch.saturating_mul(n_samples) {
            return Err(JsValue::from_str("baseline_flat shape mismatch"));
        }
        let slices: Vec<&[f64]> = baseline_flat.chunks_exact(n_samples).collect();
        self.inner
            .calibrate_asr(&slices)
            .map_err(|e| JsValue::from_str(&e.to_string()))
    }

    /// Clean a channel-major EEG block (`n_channels * n_samples`) with optional channel-major
    /// IMU reference (`imu_axes * n_samples`), returning the cleaned channel-major `Float64Array`
    /// and updating the zero-allocation telemetry accessors (`last_*`).
    ///
    /// On error (shape mismatch or non-finite samples), resets telemetry fail-closed with
    /// `last_block_vetoed() == true` so callers that catch the error never inspect stale data
    /// from an earlier clean block.
    pub fn process_block_flat(
        &mut self,
        eeg_flat: &[f64],
        n_samples: usize,
        imu_flat: Option<Vec<f64>>,
    ) -> Result<Vec<f64>, JsValue> {
        let n_ch = self.inner.config().n_channels;
        let imu_axes = self.inner.config().imu_axes;
        let fail_closed =
            |scratch: &mut ArtifactBlockScratch, mode: ArtifactCleaningMode, mains: Option<f64>| {
                scratch.mode = mode;
                scratch.asr_rejected_components = 0;
                scratch.active_mains_hz = mains;
                scratch.imu_cancelled_rms = 0.0;
                scratch.channel_peak_to_peak.fill(0.0);
                scratch.channel_excess_kurtosis.fill(0.0);
                scratch.channel_emg_ratio.fill(0.0);
                scratch.micro_veto_channels.fill(true);
                scratch.block_vetoed = true;
            };
        if n_samples == 0 || eeg_flat.len() != n_ch.saturating_mul(n_samples) {
            fail_closed(
                &mut self.scratch,
                self.inner.active_mode(),
                self.inner.active_mains_hz(),
            );
            return Err(JsValue::from_str("eeg_flat shape mismatch"));
        }
        if let Some(ref imu_buf) = imu_flat
            && imu_axes > 0
            && imu_buf.len() != imu_axes.saturating_mul(n_samples)
        {
            fail_closed(
                &mut self.scratch,
                self.inner.active_mode(),
                self.inner.active_mains_hz(),
            );
            return Err(JsValue::from_str("imu_flat shape mismatch"));
        }
        let mut cleaned_flat = eeg_flat.to_vec();
        let mut eeg_slices: Vec<&mut [f64]> = cleaned_flat.chunks_exact_mut(n_samples).collect();
        let imu_slices: Option<Vec<&[f64]>> = imu_flat.as_deref().and_then(|buf| {
            if imu_axes > 0 {
                Some(buf.chunks_exact(n_samples).collect())
            } else {
                None
            }
        });
        if let Err(err) =
            self.inner
                .process_block_into(&mut eeg_slices, imu_slices.as_deref(), &mut self.scratch)
        {
            fail_closed(
                &mut self.scratch,
                self.inner.active_mode(),
                self.inner.active_mains_hz(),
            );
            return Err(JsValue::from_str(&err.to_string()));
        }
        Ok(cleaned_flat)
    }

    /// Return the spatial cleaning mode of the latest processed block (`"online_asr"` or `"channel_micro_veto_fallback"`).
    pub fn last_mode(&self) -> String {
        match self.scratch.mode {
            ArtifactCleaningMode::OnlineAsr => "online_asr".to_string(),
            ArtifactCleaningMode::ChannelMicroVetoFallback => {
                "channel_micro_veto_fallback".to_string()
            }
        }
    }

    /// Return the number of ASR components reconstructed in the latest block.
    pub fn last_asr_rejected_components(&self) -> usize {
        self.scratch.asr_rejected_components
    }

    /// Return the locked mains frequency from the latest block (`50.0`, `60.0`, or `NaN`).
    pub fn last_active_mains_hz(&self) -> f64 {
        self.scratch.active_mains_hz.unwrap_or(f64::NAN)
    }

    /// Return the mean IMU-cancelled RMS ($\mu\text{V}$) from the latest block.
    pub fn last_imu_cancelled_rms(&self) -> f64 {
        self.scratch.imu_cancelled_rms
    }

    /// Return whether the latest block triggered micro-veto or full-rank ASR rejection.
    pub fn last_block_vetoed(&self) -> bool {
        self.scratch.block_vetoed
    }

    /// Return a bitmask (`bit ch == 1` iff channel `ch` triggered micro-veto) for up to 32 channels.
    pub fn last_micro_veto_mask(&self) -> u32 {
        let mut mask = 0_u32;
        for (idx, &vetoed) in self.scratch.micro_veto_channels.iter().enumerate() {
            if vetoed && idx < 32 {
                mask |= 1_u32 << idx;
            }
        }
        mask
    }

    /// Reset notch, IMU adaptive weights, and ASR crossfade state while retaining calibration.
    pub fn reset(&mut self) {
        self.inner.reset_runtime();
    }
}

/// Browser-facing WebAssembly wrapper for guided 3-second acoustic round-trip loopback qualification.
///
/// Generates a `<= -20 dBFS` complementary Golay (`L = 2048`) or 11-stage MLS (`L = 2047`)
/// stimulus and correlates the recorded microphone capture to estimate the conservative
/// round-trip (output + input) upper bound on audio output latency. Outputs are user-attested
/// client timing estimates, never hardware cryptographic attestation or clinical instrumentation.
#[wasm_bindgen]
pub struct WasmLoopbackQualifier {
    plan: LoopbackProbePlan,
}

#[wasm_bindgen]
impl WasmLoopbackQualifier {
    /// Construct a loopback qualifier for `sample_rate_hz`, `probe_kind` (`"golay_pair_2048"` or
    /// `"mls_2047"`), peak `amplitude` (`<= 0.1` / `-20 dBFS`), and `repeats` (`1..=5`).
    #[wasm_bindgen(constructor)]
    pub fn new(
        sample_rate_hz: u32,
        probe_kind: &str,
        amplitude: f64,
        repeats: usize,
    ) -> Result<WasmLoopbackQualifier, JsValue> {
        console_error_panic_hook::set_once();
        let kind = LoopbackProbeKind::from_wire(probe_kind)
            .map_err(|e| JsValue::from_str(&e.to_string()))?;
        let config = LoopbackProbeConfig {
            probe_kind: kind,
            sample_rate_hz,
            amplitude,
            repeats,
        };
        let plan = build_loopback_probe(config).map_err(|e| JsValue::from_str(&e.to_string()))?;
        Ok(Self { plan })
    }

    /// Return the bounded `<= -20 dBFS` mono playback stimulus as a `Float32Array`.
    pub fn probe_samples(&self) -> js_sys::Float32Array {
        js_sys::Float32Array::from(self.plan.samples.as_slice())
    }

    /// Return the required total microphone capture length in samples.
    pub fn total_capture_samples(&self) -> usize {
        self.plan.total_capture_samples
    }

    /// Return the total guided capture duration in seconds.
    pub fn duration_s(&self) -> f64 {
        self.plan.duration_s
    }

    /// Return the configured sample rate in hertz.
    pub fn sample_rate_hz(&self) -> u32 {
        self.plan.config.sample_rate_hz
    }

    /// Correlate a recorded mono `Float32Array` capture and return the qualification result object.
    pub fn analyze_capture(&self, recorded: &[f32]) -> Result<JsValue, JsValue> {
        let res = analyze_loopback_capture_f32(self.plan.config, recorded)
            .map_err(|e| JsValue::from_str(&e.to_string()))?;
        serde_wasm_bindgen::to_value(&res)
            .map_err(|_| JsValue::from_str("loopback qualification serialisation failed"))
    }

    /// Correlate a recorded mono `Float32Array` capture and return a JSON bundle containing
    /// both `result` and the canonical SHA-256-bound `timing_report` (`fluctara.timing-qualification.v1`).
    pub fn analyze_and_build_bundle_json(
        &self,
        recorded: &[f32],
        output_device_label: &str,
        observed_at_utc: &str,
        expires_at_utc: &str,
        environment_tag: &str,
    ) -> Result<String, JsValue> {
        let meta = LoopbackReportMeta {
            output_device_label: output_device_label.to_string(),
            observed_at_utc: observed_at_utc.to_string(),
            expires_at_utc: expires_at_utc.to_string(),
            environment_tag: environment_tag.to_string(),
        };
        build_loopback_bundle_json(self.plan.config, recorded, &meta)
            .map_err(|e| JsValue::from_str(&e.to_string()))
    }
}

/// Maximum concurrent numeric-handle loopback qualification slots in WASM linear memory.
const MAX_LOOPBACK_HANDLES: usize = 16;

/// Maximum UTF-8 metadata JSON payload bytes staged for one loopback qualification analysis.
const MAX_LOOPBACK_META_BYTES: usize = 4096;

struct LoopbackArenaSlot {
    plan: LoopbackProbePlan,
    capture_buf: Vec<f32>,
    meta_buf: Vec<u8>,
    bundle_buf: Vec<u8>,
}

static LOOPBACK_SLOTS: std::sync::LazyLock<std::sync::Mutex<Vec<Option<LoopbackArenaSlot>>>> =
    std::sync::LazyLock::new(|| std::sync::Mutex::new(Vec::new()));

fn with_loopback_slot<R>(handle: u32, f: impl FnOnce(&LoopbackArenaSlot) -> R) -> Option<R> {
    if handle == 0 {
        return None;
    }
    let table = LOOPBACK_SLOTS.lock().ok()?;
    let slot = table.get((handle - 1) as usize)?.as_ref()?;
    Some(f(slot))
}

fn with_loopback_slot_mut<R>(
    handle: u32,
    f: impl FnOnce(&mut LoopbackArenaSlot) -> R,
) -> Option<R> {
    if handle == 0 {
        return None;
    }
    let mut table = LOOPBACK_SLOTS.lock().ok()?;
    let slot = table.get_mut((handle - 1) as usize)?.as_mut()?;
    Some(f(slot))
}

/// Allocate a guided acoustic loopback qualifier slot in WASM linear memory for direct
/// `WebAssembly.Instance` execution without JS glue.
///
/// `probe_kind_code`: `0` for `golay_pair_2048`, `1` for `mls_2047`. Returns a 1-based handle
/// (`1..=16`) on success, or `0` when parameters or handle capacity are invalid.
#[wasm_bindgen]
pub fn loopback_qual_create(
    sample_rate_hz: u32,
    probe_kind_code: u32,
    amplitude: f64,
    repeats: u32,
) -> u32 {
    let probe_kind = match probe_kind_code {
        0 => LoopbackProbeKind::GolayPair2048,
        1 => LoopbackProbeKind::Mls2047,
        _ => return 0,
    };
    let config = LoopbackProbeConfig {
        probe_kind,
        sample_rate_hz,
        amplitude,
        repeats: repeats as usize,
    };
    let Ok(plan) = build_loopback_probe(config) else {
        return 0;
    };
    let capture_buf = vec![0.0_f32; plan.total_capture_samples];
    let slot = LoopbackArenaSlot {
        plan,
        capture_buf,
        meta_buf: vec![0_u8; MAX_LOOPBACK_META_BYTES],
        bundle_buf: Vec::new(),
    };
    let Ok(mut table) = LOOPBACK_SLOTS.lock() else {
        return 0;
    };
    for (idx, entry) in table.iter_mut().enumerate() {
        if entry.is_none() {
            *entry = Some(slot);
            return (idx + 1) as u32;
        }
    }
    if table.len() >= MAX_LOOPBACK_HANDLES {
        return 0;
    }
    table.push(Some(slot));
    table.len() as u32
}

/// Release a previously created loopback qualification handle. Returns `1` if freed, `0` otherwise.
#[wasm_bindgen]
pub fn loopback_qual_destroy(handle: u32) -> u32 {
    if handle == 0 {
        return 0;
    }
    let Ok(mut table) = LOOPBACK_SLOTS.lock() else {
        return 0;
    };
    let Some(entry) = table.get_mut((handle - 1) as usize) else {
        return 0;
    };
    u32::from(entry.take().is_some())
}

/// Byte pointer in WASM linear memory to the generated `f32` loopback probe stimulus.
#[wasm_bindgen]
pub fn loopback_qual_probe_ptr(handle: u32) -> u32 {
    with_loopback_slot(handle, |s| s.plan.samples.as_ptr() as usize as u32).unwrap_or(0)
}

/// Sample count of the generated `f32` loopback probe stimulus.
#[wasm_bindgen]
pub fn loopback_qual_probe_len(handle: u32) -> u32 {
    with_loopback_slot(handle, |s| s.plan.samples.len() as u32).unwrap_or(0)
}

/// Byte pointer in WASM linear memory to the preallocated `f32` capture staging buffer.
#[wasm_bindgen]
pub fn loopback_qual_capture_ptr(handle: u32) -> u32 {
    with_loopback_slot_mut(handle, |s| s.capture_buf.as_mut_ptr() as usize as u32).unwrap_or(0)
}

/// Required capture staging buffer length in `f32` samples.
#[wasm_bindgen]
pub fn loopback_qual_capture_len(handle: u32) -> u32 {
    with_loopback_slot(handle, |s| s.capture_buf.len() as u32).unwrap_or(0)
}

/// Byte pointer in WASM linear memory to the UTF-8 metadata JSON staging buffer.
#[wasm_bindgen]
pub fn loopback_qual_meta_ptr(handle: u32) -> u32 {
    with_loopback_slot_mut(handle, |s| s.meta_buf.as_mut_ptr() as usize as u32).unwrap_or(0)
}

/// Capacity in bytes of the UTF-8 metadata JSON staging buffer.
#[wasm_bindgen]
pub fn loopback_qual_meta_cap(handle: u32) -> u32 {
    with_loopback_slot(handle, |s| s.meta_buf.len() as u32).unwrap_or(0)
}

/// Run Golay/MLS correlation and canonical timing-report generation on staged buffers.
///
/// Returns `1` on success (bundle JSON readable via [`loopback_qual_bundle_ptr`] and
/// [`loopback_qual_bundle_len`]), or `0` on failure (error message written to bundle buffer).
#[wasm_bindgen]
pub fn loopback_qual_analyze(handle: u32, capture_len: u32, meta_len: u32) -> u32 {
    with_loopback_slot_mut(handle, |s| {
        let cap_n = (capture_len as usize).min(s.capture_buf.len());
        let meta_n = (meta_len as usize).min(s.meta_buf.len());
        match analyze_loopback_bundle_from_meta_json(
            s.plan.config,
            &s.capture_buf[..cap_n],
            &s.meta_buf[..meta_n],
        ) {
            Ok(json) => {
                s.bundle_buf = json.into_bytes();
                1
            }
            Err(err) => {
                s.bundle_buf = err.to_string().into_bytes();
                0
            }
        }
    })
    .unwrap_or(0)
}

/// Byte pointer in WASM linear memory to the last UTF-8 bundle JSON or error message.
#[wasm_bindgen]
pub fn loopback_qual_bundle_ptr(handle: u32) -> u32 {
    with_loopback_slot(handle, |s| s.bundle_buf.as_ptr() as usize as u32).unwrap_or(0)
}

/// Byte length of the last UTF-8 bundle JSON or error message.
#[wasm_bindgen]
pub fn loopback_qual_bundle_len(handle: u32) -> u32 {
    with_loopback_slot(handle, |s| s.bundle_buf.len() as u32).unwrap_or(0)
}

/// Return the canonical JSON list of all primary-source tactile transducer calibration profiles.
#[wasm_bindgen]
pub fn wasm_tactile_profiles_json() -> Result<String, JsValue> {
    all_tactile_transducer_profiles_json().map_err(|e| JsValue::from_str(&e))
}

/// Browser-facing WebAssembly wrapper for [`TactileProfileShaper`].
///
/// Runs the identical pure-Rust `libm` `[25, 80] Hz` crossover, optional passive
/// in-band resonance damping notch, single physiological-safety scale point,
/// ISO 2631-1 / ISO 5349-1 vibration-dose tracker, and hard `-12 dBFS` ceiling
/// as native `fluctara-audio`, preserving bit-exact IEEE-754 parity across targets.
#[wasm_bindgen]
pub struct WasmTactileProfileShaper {
    inner: TactileProfileShaper,
}

#[wasm_bindgen]
impl WasmTactileProfileShaper {
    /// Construct a somatic-screen-gated tactile shaper for `profile_id` at `sample_rate_hz`.
    ///
    /// Fails closed if any of the four somatic screening checks is `false` or `profile_id`
    /// is unknown.
    #[wasm_bindgen(constructor)]
    pub fn new(
        profile_id: &str,
        sample_rate_hz: u32,
        no_pacemaker_or_implant: bool,
        no_acute_thrombosis: bool,
        not_pregnant: bool,
        intact_contact_skin: bool,
    ) -> Result<WasmTactileProfileShaper, JsValue> {
        console_error_panic_hook::set_once();
        let id = TactileTransducerId::parse(profile_id).map_err(|e| JsValue::from_str(&e))?;
        let screen = SomaticScreenConfirmation {
            no_pacemaker_or_implant,
            no_acute_thrombosis,
            not_pregnant,
            intact_contact_skin,
        };
        let inner = TactileProfileShaper::try_new(id, sample_rate_hz, screen, None)
            .map_err(|e| JsValue::from_str(&e))?;
        Ok(Self { inner })
    }

    /// Configure optional accelerometer sensitivity and uncalibrated digital proxy taper bounds.
    pub fn configure_dose(
        &mut self,
        calibration_m_s2_per_fs: Option<f64>,
        proxy_eav_a8_fs: Option<f64>,
        proxy_elv_a8_fs: Option<f64>,
    ) -> Result<(), JsValue> {
        let cfg = VibrationDoseConfig {
            weighting: self.inner.profile().default_weighting,
            calibration_m_s2_per_fs,
            proxy_eav_a8_fs: proxy_eav_a8_fs.unwrap_or(DEFAULT_UNCALIBRATED_PROXY_EAV_A8_FS),
            proxy_elv_a8_fs: proxy_elv_a8_fs.unwrap_or(DEFAULT_UNCALIBRATED_PROXY_ELV_A8_FS),
        };
        self.inner
            .set_dose_config(cfg)
            .map_err(|e| JsValue::from_str(&e))
    }

    /// Set the listener's relative tactile level in `[0.0, 1.0]`.
    pub fn set_user_level(&mut self, level: f64) {
        self.inner.set_user_level(level);
    }

    /// Set the single physiological-safety supervisor scale factor in `[0.0, 1.0]`.
    pub fn set_safety_scale(&mut self, scale: f64) {
        self.inner.set_safety_scale(scale);
    }

    /// Return the current effective pre-ceiling linear scale (`<= TACTILE_CEILING_GAIN`).
    pub fn effective_gain_linear(&self) -> f64 {
        self.inner.effective_gain_linear()
    }

    /// Process a mono input block and return the bounded tactile samples as a `Float32Array`.
    pub fn process_block(&mut self, input: &[f32]) -> js_sys::Float32Array {
        let out = self.inner.process_block(input);
        js_sys::Float32Array::from(out.as_slice())
    }

    /// Return the current cumulative ISO vibration-dose snapshot as a canonical JSON string.
    pub fn dose_snapshot_json(&self) -> Result<String, JsValue> {
        self.inner
            .dose_snapshot_json()
            .map_err(|e| JsValue::from_str(&e))
    }

    /// Reset crossover filters, resonance notch, and vibration-dose accumulators.
    pub fn reset(&mut self) {
        self.inner.reset();
    }
}

/// Browser-facing WebAssembly wrapper for [`ShokzBoneConductionRouter`].
#[wasm_bindgen]
pub struct WasmShokzBoneConductionRouter {
    inner: ShokzBoneConductionRouter,
}

#[wasm_bindgen]
impl WasmShokzBoneConductionRouter {
    /// Construct a validated air+bone phase router at `sample_rate_hz`.
    #[wasm_bindgen(constructor)]
    pub fn new(
        sample_rate_hz: u32,
        bone_delay_ms: f64,
        bone_trim_db: f64,
        invert_bone_polarity: bool,
    ) -> Result<WasmShokzBoneConductionRouter, JsValue> {
        console_error_panic_hook::set_once();
        let cfg = BoneConductionRouteConfig {
            bone_delay_ms,
            bone_trim_db,
            invert_bone_polarity,
        };
        let inner = ShokzBoneConductionRouter::try_new(sample_rate_hz, cfg)
            .map_err(|e| JsValue::from_str(&e))?;
        Ok(Self { inner })
    }

    /// Set the single physiological-safety scale factor in `[0.0, 1.0]` for the bone stem.
    pub fn set_safety_scale(&mut self, scale: f64) {
        self.inner.set_safety_scale(scale);
    }

    /// Route stereo air and stereo bone buffers into 4-channel interleaved `Float32Array` (`[aL, aR, bL, bR, ...]`).
    pub fn process_four_channel_interleaved(
        &mut self,
        air_l: &[f32],
        air_r: &[f32],
        bone_l: &[f32],
        bone_r: &[f32],
    ) -> Result<js_sys::Float32Array, JsValue> {
        let out = self
            .inner
            .process_four_channel(air_l, air_r, bone_l, bone_r)
            .map_err(|e| JsValue::from_str(&e))?;
        let n = out.air_left.len();
        let mut interleaved = Vec::with_capacity(n * 4);
        for i in 0..n {
            interleaved.push(out.air_left[i]);
            interleaved.push(out.air_right[i]);
            interleaved.push(out.bone_left[i]);
            interleaved.push(out.bone_right[i]);
        }
        Ok(js_sys::Float32Array::from(interleaved.as_slice()))
    }

    /// Reset fractional delay-line histories to zero.
    pub fn reset(&mut self) {
        self.inner.reset();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use fluctara_dsp_core::studio_parameter_ramp_frames;

    #[test]
    fn wasm_binaural_amplitude_and_frequency_steps_ramp_smoothly() {
        let sr = 48_000_u32;
        let ramp_frames = studio_parameter_ramp_frames(sr);
        assert_eq!(ramp_frames, 576);

        let mut synth = WasmAudioSynthesizer::new(sr).expect("valid sample rate");
        // Prime binaural state to 60 samples (right near the 200 Hz quarter-cycle peak sin(pi/2)=1)
        // so an unsmoothed 0.1 -> 0.9 amplitude snap creates an immediate ~0.8 step click.
        let pre = synth.generate_binaural_vec(200.0, 10.0, 0.1, 60);
        let prev_left = pre[(60 - 1) * 2];

        // Retune across two blocks with an idempotent mid-ramp call; must glide linearly over 576 frames.
        let chunk_a = synth.generate_binaural_vec(260.0, 12.0, 0.9, 128);
        let chunk_b = synth.generate_binaural_vec(260.0, 12.0, 0.9, ramp_frames + 128);

        let mut left = Vec::with_capacity(128 + ramp_frames + 128);
        for chunk in [&chunk_a, &chunk_b] {
            for frame in chunk.as_chunks::<2>().0 {
                left.push(frame[0]);
            }
        }

        let max_carrier_step = (core::f64::consts::TAU * 266.0 / f64::from(sr)) * 0.9;
        let max_amp_step = (0.9 - 0.1) / (ramp_frames as f64);
        let ramp_bound = (max_carrier_step + max_amp_step) as f32 + 1e-4;

        let boundary_jump = (left[0] - prev_left).abs();
        assert!(
            boundary_jump <= ramp_bound,
            "binaural boundary jump {boundary_jump} exceeded smooth ramp bound {ramp_bound}"
        );
        // Peak inside the first 128 samples (~22% into the 576-frame ramp) must stay below 0.35;
        // an unsmoothed amplitude snap jumps immediately to ~0.9.
        let early_peak = left[..128].iter().fold(0.0_f32, |acc, &s| acc.max(s.abs()));
        assert!(
            early_peak < 0.35,
            "early ramp peak {early_peak} indicates unsmoothed amplitude snap"
        );
        // After 576 frames, the ramp must have settled cleanly to 0.9.
        let settled_peak = left[ramp_frames..]
            .iter()
            .fold(0.0_f32, |acc, &s| acc.max(s.abs()));
        assert!(
            (settled_peak - 0.9).abs() < 0.01,
            "settled peak {settled_peak} did not converge to 0.9"
        );
        // Reset snaps cleanly on the next initial block.
        synth.reset();
        let after_reset = synth.generate_binaural_vec(200.0, 10.0, 0.8, 120);
        let reset_peak = after_reset
            .as_chunks::<2>()
            .0
            .iter()
            .map(|f| f[0].abs())
            .fold(0.0_f32, f32::max);
        assert!(
            (reset_peak - 0.8).abs() < 0.02,
            "post-reset first block peak {reset_peak} != 0.8"
        );
    }

    #[test]
    fn wasm_isochronic_amplitude_and_frequency_steps_ramp_smoothly() {
        let sr = 48_000_u32;
        let ramp_frames = studio_parameter_ramp_frames(sr);
        let mut synth = WasmAudioSynthesizer::new(sr).expect("valid sample rate");
        let pre = synth.generate_isochronic_vec(200.0, 10.0, 0.1, 0.5, 600);
        let prev = pre[599];

        let block = synth.generate_isochronic_vec(260.0, 12.0, 0.9, 0.5, ramp_frames + 480);
        let max_carrier_step = (core::f64::consts::TAU * 260.0 / f64::from(sr)) * 0.9;
        let max_amp_step = (0.9 - 0.1) / (ramp_frames as f64);
        let ramp_bound = (max_carrier_step + max_amp_step) as f32 + 5e-3;
        assert!(
            (block[0] - prev).abs() <= ramp_bound,
            "isochronic boundary jump {} exceeded {ramp_bound}",
            (block[0] - prev).abs()
        );
        let early_peak = block[..128]
            .iter()
            .fold(0.0_f32, |acc, &s| acc.max(s.abs()));
        assert!(
            early_peak < 0.35,
            "isochronic early peak {early_peak} indicates unsmoothed amplitude snap"
        );
    }

    #[test]
    fn wasm_loopback_numeric_handle_lifecycle_works() {
        assert_eq!(loopback_qual_create(8_000, 0, 0.1, 3), 0);
        assert_eq!(loopback_qual_create(48_000, 9, 0.1, 3), 0);
        assert_eq!(loopback_qual_create(48_000, 0, 0.5, 3), 0);
        let h = loopback_qual_create(48_000, 0, 0.1, 3);
        assert!(h > 0);
        assert!(loopback_qual_probe_len(h) > 0);
        assert!(loopback_qual_capture_len(h) >= loopback_qual_probe_len(h));
        assert_eq!(loopback_qual_meta_cap(h), MAX_LOOPBACK_META_BYTES as u32);
        // Empty capture + empty metadata fails cleanly with 0 and writes diagnostic bytes.
        assert_eq!(loopback_qual_analyze(h, 10, 0), 0);
        assert!(loopback_qual_bundle_len(h) > 0);
        assert_eq!(loopback_qual_destroy(h), 1);
        assert_eq!(loopback_qual_destroy(h), 0);
    }

    #[test]
    fn stateful_synth_try_new_rejects_zero_sample_rate() {
        assert!(StatefulAudioSynthesizer::try_new(0).is_err());
        assert!(StatefulAudioSynthesizer::try_new(48_000).is_ok());
    }
}
