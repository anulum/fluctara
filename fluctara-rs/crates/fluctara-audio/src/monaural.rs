// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Native Monaural Beat & Spatial-AM Synthesis

//! Native deterministic monaural-beat synthesis and phase-locked spatial
//! amplitude modulation (`Spatial-AM`) mirrored across Rust, PyO3, WebAssembly,
//! and TypeScript.
//!
//! Unlike dichotic binaural beats, monaural beats sum both coherent oscillators
//! acoustically into identical left and right channels, making the acoustic
//! modulation envelope audible on speakers, mono transducers, and for listeners
//! with single-sided hearing loss. `SpatialAmProcessor` applies a phase-locked
//! raised-cosine modulation envelope across stereo or spatialised audio beds.
//!
//! All real-time `process_block` / `process_stereo_in_place` methods use pure
//! `libm` transcendentals and perform zero heap allocations.

use std::f64::consts::{PI, TAU};

use crate::spatial::{Position3D, SpatialProcessor};
use crate::studio_stream::{LinearParameterRamp, studio_parameter_ramp_frames};

/// Native stateful monaural-beat generator (`0.5 * A * (sin(w1*t) + sin(w2*t))`).
///
/// Uses symmetric carrier spacing (`f1 = carrier_hz - 0.5 * beat_hz`,
/// `f2 = carrier_hz + 0.5 * beat_hz`) with deterministic 12 ms per-sample linear
/// parameter smoothing on retuning and identical stereo left/right output.
#[derive(Debug, Clone)]
pub struct MonauralBeatGenerator {
    sample_rate_hz: u32,
    inv_sr: f64,
    ramp_frames: usize,
    carrier_hz: LinearParameterRamp,
    beat_hz: LinearParameterRamp,
    amplitude: LinearParameterRamp,
    phase_1: f64,
    phase_2: f64,
}

impl MonauralBeatGenerator {
    /// Construct a monaural-beat generator validated against Nyquist.
    ///
    /// # Errors
    /// Rejects unsupported sample rates, non-finite parameters, carriers below
    /// `20 Hz`, beat rates outside `[0.0, 100.0] Hz`, tones reaching Nyquist, or
    /// amplitudes outside `[0.0, 1.0]`.
    pub fn new(
        sample_rate_hz: u32,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f64,
    ) -> Result<Self, String> {
        validate_monaural_params(sample_rate_hz, carrier_hz, beat_hz, amplitude)?;
        Ok(Self {
            sample_rate_hz,
            inv_sr: 1.0 / f64::from(sample_rate_hz),
            ramp_frames: studio_parameter_ramp_frames(sample_rate_hz),
            carrier_hz: LinearParameterRamp::new(carrier_hz),
            beat_hz: LinearParameterRamp::new(beat_hz),
            amplitude: LinearParameterRamp::new(amplitude),
            phase_1: 0.0,
            phase_2: 0.0,
        })
    }

    /// Return the configured sample rate in hertz.
    pub fn sample_rate_hz(&self) -> u32 {
        self.sample_rate_hz
    }

    /// Smoothly retune `carrier_hz`, `beat_hz`, and `amplitude` over 12 ms.
    ///
    /// # Errors
    /// Rejects out-of-range or non-finite parameters without mutating state.
    pub fn set_params(
        &mut self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f64,
    ) -> Result<(), String> {
        validate_monaural_params(self.sample_rate_hz, carrier_hz, beat_hz, amplitude)?;
        self.carrier_hz.set_target(carrier_hz, self.ramp_frames);
        self.beat_hz.set_target(beat_hz, self.ramp_frames);
        self.amplitude.set_target(amplitude, self.ramp_frames);
        Ok(())
    }

    /// Reset oscillator phases to zero and snap active ramps to their targets.
    pub fn reset(&mut self) {
        self.phase_1 = 0.0;
        self.phase_2 = 0.0;
        self.carrier_hz.snap(self.carrier_hz.target());
        self.beat_hz.snap(self.beat_hz.target());
        self.amplitude.snap(self.amplitude.target());
    }

    /// Render a phase-continuous stereo block with identical L and R samples and zero heap allocations.
    ///
    /// # Errors
    /// Rejects unequal left and right slice lengths.
    pub fn process_block(&mut self, left: &mut [f32], right: &mut [f32]) -> Result<(), String> {
        if left.len() != right.len() {
            return Err("left and right buffers must have equal length".into());
        }
        for (l, r) in left.iter_mut().zip(right.iter_mut()) {
            let fc = self.carrier_hz.next_sample();
            let fb = self.beat_hz.next_sample();
            let amp = self.amplitude.next_sample();
            let f1 = fc - 0.5 * fb;
            let f2 = fc + 0.5 * fb;

            let sample = (0.5 * amp * (libm::sin(self.phase_1) + libm::sin(self.phase_2))) as f32;
            *l = sample;
            *r = sample;

            self.phase_1 += TAU * f1 * self.inv_sr;
            if self.phase_1 >= TAU {
                self.phase_1 = libm::fmod(self.phase_1, TAU);
            }
            self.phase_2 += TAU * f2 * self.inv_sr;
            if self.phase_2 >= TAU {
                self.phase_2 = libm::fmod(self.phase_2, TAU);
            }
        }
        Ok(())
    }

    /// Render `num_frames` of stereo monaural-beat PCM into fresh `(left, right)` vectors.
    pub fn generate_stereo(&mut self, num_frames: usize) -> (Vec<f32>, Vec<f32>) {
        let mut left = vec![0.0_f32; num_frames];
        let mut right = vec![0.0_f32; num_frames];
        let _ = self.process_block(&mut left, &mut right);
        (left, right)
    }
}

/// Phase-locked stereo / spatial amplitude-modulation processor (`Spatial-AM`).
///
/// Multiplies stereo channels by a smooth raised-cosine envelope:
/// `env_L(t) = (1 - depth) + depth * 0.5 * (1 + cos(phi(t)))`,
/// `env_R(t) = (1 - depth) + depth * 0.5 * (1 + cos(phi(t) + delta_phi))`,
/// with deterministic 12 ms linear smoothing on modulation rate and depth.
#[derive(Debug, Clone)]
pub struct SpatialAmProcessor {
    sample_rate_hz: u32,
    inv_sr: f64,
    ramp_frames: usize,
    mod_hz: LinearParameterRamp,
    depth: LinearParameterRamp,
    interaural_phase_offset_rad: LinearParameterRamp,
    phase: f64,
}

impl SpatialAmProcessor {
    /// Construct a `Spatial-AM` envelope processor.
    ///
    /// # Errors
    /// Rejects unsupported sample rates, `mod_hz` outside `[0.1, 100.0] Hz`,
    /// `depth` outside `[0.0, 1.0]`, or `interaural_phase_offset_rad` outside `[-pi, pi]`.
    pub fn new(
        sample_rate_hz: u32,
        mod_hz: f64,
        depth: f64,
        interaural_phase_offset_rad: f64,
    ) -> Result<Self, String> {
        validate_spatial_am_params(sample_rate_hz, mod_hz, depth, interaural_phase_offset_rad)?;
        Ok(Self {
            sample_rate_hz,
            inv_sr: 1.0 / f64::from(sample_rate_hz),
            ramp_frames: studio_parameter_ramp_frames(sample_rate_hz),
            mod_hz: LinearParameterRamp::new(mod_hz),
            depth: LinearParameterRamp::new(depth),
            interaural_phase_offset_rad: LinearParameterRamp::new(interaural_phase_offset_rad),
            phase: 0.0,
        })
    }

    /// Return the configured sample rate in hertz.
    pub fn sample_rate_hz(&self) -> u32 {
        self.sample_rate_hz
    }

    /// Smoothly retune modulation frequency, depth, and interaural phase offset over 12 ms.
    ///
    /// # Errors
    /// Rejects invalid parameters without mutating state.
    pub fn set_params(
        &mut self,
        mod_hz: f64,
        depth: f64,
        interaural_phase_offset_rad: f64,
    ) -> Result<(), String> {
        validate_spatial_am_params(
            self.sample_rate_hz,
            mod_hz,
            depth,
            interaural_phase_offset_rad,
        )?;
        self.mod_hz.set_target(mod_hz, self.ramp_frames);
        self.depth.set_target(depth, self.ramp_frames);
        // Unwrap target phase offset along the shortest circular arc from current offset (n1).
        let cur_offset = self.interaural_phase_offset_rad.current();
        let mut delta = (interaural_phase_offset_rad - cur_offset) % TAU;
        if delta > PI {
            delta -= TAU;
        } else if delta < -PI {
            delta += TAU;
        }
        self.interaural_phase_offset_rad
            .set_target(cur_offset + delta, self.ramp_frames);
        Ok(())
    }

    /// Reset envelope phase to zero and snap active ramps to their targets.
    pub fn reset(&mut self) {
        self.phase = 0.0;
        self.mod_hz.snap(self.mod_hz.target());
        self.depth.snap(self.depth.target());
        self.interaural_phase_offset_rad
            .snap(self.interaural_phase_offset_rad.target());
    }

    /// Apply phase-locked `Spatial-AM` envelope modulation in place with zero heap allocations.
    ///
    /// # Errors
    /// Rejects unequal left and right slice lengths.
    pub fn process_stereo_in_place(
        &mut self,
        left: &mut [f32],
        right: &mut [f32],
    ) -> Result<(), String> {
        if left.len() != right.len() {
            return Err("left and right buffers must have equal length".into());
        }
        for (l, r) in left.iter_mut().zip(right.iter_mut()) {
            let f_mod = self.mod_hz.next_sample();
            let d = self.depth.next_sample();
            let offset = self.interaural_phase_offset_rad.next_sample();

            let env_l = (1.0 - d) + d * 0.5 * (1.0 + libm::cos(self.phase));
            let env_r = (1.0 - d) + d * 0.5 * (1.0 + libm::cos(self.phase + offset));
            *l = (f64::from(*l) * env_l) as f32;
            *r = (f64::from(*r) * env_r) as f32;

            self.phase += TAU * f_mod * self.inv_sr;
            if self.phase >= TAU {
                self.phase = libm::fmod(self.phase, TAU);
            }
        }
        Ok(())
    }

    /// Spatialise a mono source with [`SpatialProcessor`] and apply `Spatial-AM` modulation.
    ///
    /// # Errors
    /// Rejects non-finite positions, dominant frequency, or samples.
    pub fn spatialize_and_modulate(
        &mut self,
        mono: &[f32],
        position: &Position3D,
        dominant_freq_hz: f64,
    ) -> Result<(Vec<f32>, Vec<f32>), String> {
        if !position.azimuth.is_finite()
            || !position.elevation.is_finite()
            || !position.distance.is_finite()
            || !dominant_freq_hz.is_finite()
            || dominant_freq_hz <= 0.0
        {
            return Err("spatial position and dominant_freq_hz must be finite and valid".into());
        }
        if mono.iter().any(|s| !s.is_finite()) {
            return Err("mono samples must be finite".into());
        }
        let sp = SpatialProcessor::new(self.sample_rate_hz);
        let (mut left, mut right) = sp.spatialize(mono, position, dominant_freq_hz);
        self.process_stereo_in_place(&mut left, &mut right)?;
        Ok((left, right))
    }
}

fn validate_monaural_params(
    sample_rate_hz: u32,
    carrier_hz: f64,
    beat_hz: f64,
    amplitude: f64,
) -> Result<(), String> {
    if !(8_000..=192_000).contains(&sample_rate_hz) {
        return Err("sample_rate_hz must lie in 8000..=192000".into());
    }
    if !carrier_hz.is_finite() || !beat_hz.is_finite() || !amplitude.is_finite() {
        return Err("monaural parameters must be finite".into());
    }
    if !(0.0..=100.0).contains(&beat_hz) {
        return Err("beat_hz must lie in 0.0..=100.0".into());
    }
    let nyquist = 0.5 * f64::from(sample_rate_hz);
    let f1 = carrier_hz - 0.5 * beat_hz;
    let f2 = carrier_hz + 0.5 * beat_hz;
    if f1 < 20.0 || f2 >= nyquist {
        return Err("carrier_hz +/- 0.5*beat_hz must lie strictly inside [20.0, Nyquist)".into());
    }
    if !(0.0..=1.0).contains(&amplitude) {
        return Err("amplitude must lie in 0.0..=1.0".into());
    }
    Ok(())
}

fn validate_spatial_am_params(
    sample_rate_hz: u32,
    mod_hz: f64,
    depth: f64,
    interaural_phase_offset_rad: f64,
) -> Result<(), String> {
    if !(8_000..=192_000).contains(&sample_rate_hz) {
        return Err("sample_rate_hz must lie in 8000..=192000".into());
    }
    if !mod_hz.is_finite() || !(0.1..=100.0).contains(&mod_hz) {
        return Err("mod_hz must lie in 0.1..=100.0".into());
    }
    if !depth.is_finite() || !(0.0..=1.0).contains(&depth) {
        return Err("depth must lie in 0.0..=1.0".into());
    }
    if !interaural_phase_offset_rad.is_finite()
        || !(-PI..=PI).contains(&interaural_phase_offset_rad)
    {
        return Err("interaural_phase_offset_rad must lie in -pi..=pi".into());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn monaural_beat_is_stereo_identical_and_beats_at_exact_difference_rate() {
        let sr = 48_000_u32;
        let mut generator = MonauralBeatGenerator::new(sr, 220.0, 10.0, 0.8).expect("generator");
        let (l, r) = generator.generate_stereo(sr as usize);
        assert_eq!(l, r, "monaural L and R must be bit-identical");

        // Envelope of squared signal `y^2` has a spectral peak at exact `beat_hz` (10 Hz).
        let mut re = 0.0_f64;
        let mut im = 0.0_f64;
        for (i, &s) in l.iter().enumerate() {
            let p = f64::from(s) * f64::from(s);
            let angle = TAU * 10.0 * i as f64 / f64::from(sr);
            re += p * libm::cos(angle);
            im -= p * libm::sin(angle);
        }
        let mag_10hz = 2.0 * libm::hypot(re, im) / l.len() as f64;
        // Analytical envelope component of [0.5*A*(sin w1 + sin w2)]^2 at w2 - w1 is 0.25 * A^2.
        let expected = 0.25 * 0.8 * 0.8;
        assert!(
            (mag_10hz - expected).abs() < 1e-3,
            "expected 10 Hz beat envelope power {expected:.4}, got {mag_10hz:.4}"
        );
    }

    #[test]
    fn spatial_am_modulates_at_exact_rate_and_respects_interaural_phase_offset() {
        let sr = 48_000_u32;
        let mut proc = SpatialAmProcessor::new(sr, 8.0, 0.75, PI).expect("spatial am");
        let n = sr as usize;
        let mut l = vec![1.0_f32; n];
        let mut r = vec![1.0_f32; n];
        proc.process_stereo_in_place(&mut l, &mut r).expect("proc");
        // At t = 0: cos(0) = +1 => env_L = 1.0; cos(pi) = -1 => env_R = 1 - depth = 0.25.
        assert!((f64::from(l[0]) - 1.0).abs() < 1e-6);
        assert!((f64::from(r[0]) - 0.25).abs() < 1e-6);
        // At t = 1/(2*8) s (pi radians later): roles invert exactly.
        let half_cycle = (sr / 16) as usize;
        assert!((f64::from(l[half_cycle]) - 0.25).abs() < 1e-5);
        assert!((f64::from(r[half_cycle]) - 1.0).abs() < 1e-5);
    }

    #[test]
    fn spatial_am_phase_offset_retune_takes_shortest_circular_arc() {
        let sr = 48_000_u32;
        let mut proc = SpatialAmProcessor::new(sr, 0.1, 1.0, 3.0).expect("spatial am");
        // Retune 3.0 -> -3.0 rad: shortest arc crosses +pi (+0.283 rad), staying near cos(pi) = -1
        // (env_R near 0.0), NOT sweeping through 0 rad (where env_R would hit 1.0).
        proc.set_params(0.1, 1.0, -3.0).expect("set params");
        let ramp_frames = studio_parameter_ramp_frames(sr);
        let mut l = vec![1.0_f32; ramp_frames];
        let mut r = vec![1.0_f32; ramp_frames];
        proc.process_stereo_in_place(&mut l, &mut r).expect("proc");
        let max_r = r.iter().copied().fold(0.0_f32, f32::max);
        assert!(
            max_r < 0.05,
            "shortest-arc unwrap across +-pi must keep env_R near 0, got max_r={max_r:.4}"
        );
    }
}
