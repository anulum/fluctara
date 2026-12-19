// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Stateful synthesis and stereo processing

//! Stateful synthesis and stereo processing for WebAssembly hosts.

use fluctara_audio::{
    LookaheadTruePeakLimiter, MonauralBeatGenerator, SpatialAmProcessor, StatefulAudioSynthesizer,
    SymmetricDcBlocker, VirtualBassConfig, VirtualBassProcessor,
};
use wasm_bindgen::prelude::*;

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
    fn stateful_synth_try_new_rejects_zero_sample_rate() {
        assert!(StatefulAudioSynthesizer::try_new(0).is_err());
        assert!(StatefulAudioSynthesizer::try_new(48_000).is_ok());
    }
}
