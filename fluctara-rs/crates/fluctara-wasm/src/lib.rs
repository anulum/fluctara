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

use fluctara_audio::{BinauralGenerator, IsochronicGenerator};
use fluctara_physics::{CompiledKuramotoV1, RuntimeSensorObservation};
use fluctara_signal::SensorProjector;
use wasm_bindgen::prelude::*;

pub use closedloop::{
    closedloop_worklet_configure_slot, closedloop_worklet_create, closedloop_worklet_destroy,
    closedloop_worklet_ingest_staged_samples, closedloop_worklet_ingest_staging_ptr,
    closedloop_worklet_left_out_ptr, closedloop_worklet_load_program_utf8,
    closedloop_worklet_max_quantum_frames, closedloop_worklet_program_scratch_ptr,
    closedloop_worklet_render_quantum, closedloop_worklet_report_ring_overflow,
    closedloop_worklet_reset, closedloop_worklet_reset_trust, closedloop_worklet_right_out_ptr,
    closedloop_worklet_set_mode, closedloop_worklet_set_pac_parameters,
    closedloop_worklet_set_plas_thresholds, closedloop_worklet_set_route_profile,
    closedloop_worklet_telemetry_len, closedloop_worklet_telemetry_ptr,
    closedloop_worklet_unplug_slot, WasmClosedLoopEngine, MAX_PROGRAM_UTF8_BYTES,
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
    sample_rate: u32,
    binaural: BinauralGenerator,
    isochronic: IsochronicGenerator,
    binaural_phase_l: u32,
    binaural_phase_r: u32,
    isochronic_carrier_phase: f64,
    isochronic_pulse_cycle: f64,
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
    pub fn new(sample_rate: u32) -> Self {
        console_error_panic_hook::set_once();
        Self {
            sample_rate,
            binaural: BinauralGenerator::new(sample_rate),
            isochronic: IsochronicGenerator::new(sample_rate),
            binaural_phase_l: 0,
            binaural_phase_r: 0,
            isochronic_carrier_phase: 0.0,
            isochronic_pulse_cycle: 0.0,
        }
    }

    /// Return the sample rate this synthesizer generates for, in hertz.
    pub fn sample_rate(&self) -> u32 {
        self.sample_rate
    }

    /// Reset binaural and isochronic oscillator phases to time zero.
    pub fn reset(&mut self) {
        self.binaural_phase_l = 0;
        self.binaural_phase_r = 0;
        self.isochronic_carrier_phase = 0.0;
        self.isochronic_pulse_cycle = 0.0;
    }

    /// Generate a phase-continuous block of binaural audio as interleaved stereo `Float32Array`.
    pub fn generate_binaural(
        &mut self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        num_samples: usize,
    ) -> js_sys::Float32Array {
        let mut left = vec![0.0f32; num_samples];
        let mut right = vec![0.0f32; num_samples];
        self.binaural.generate_into_stateful(
            carrier_hz,
            beat_hz,
            amplitude,
            &mut self.binaural_phase_l,
            &mut self.binaural_phase_r,
            &mut left,
            &mut right,
        );
        let mut interleaved = vec![0.0f32; num_samples * 2];
        for i in 0..num_samples {
            interleaved[i * 2] = left[i];
            interleaved[i * 2 + 1] = right[i];
        }
        js_sys::Float32Array::from(interleaved.as_slice())
    }

    /// Generate a phase-continuous block of isochronic audio as mono `Float32Array`.
    pub fn generate_isochronic(
        &mut self,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        num_samples: usize,
    ) -> js_sys::Float32Array {
        let mut mono = vec![0.0f32; num_samples];
        self.isochronic.generate_into_stateful(
            carrier_hz,
            pulse_hz,
            amplitude,
            duty_cycle,
            220,
            &mut self.isochronic_carrier_phase,
            &mut self.isochronic_pulse_cycle,
            &mut mono,
        );
        js_sys::Float32Array::from(mono.as_slice())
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
