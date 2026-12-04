// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Bounded ports of the procedural Studio player streams

//! Sample kernels matching the existing browser tonal and noise worklets.
//!
//! These are ports of the player's arithmetic, not replacements for the existing
//! wavetable generators. Scene timing, gain automation, crossfades, account
//! admission and output encoding remain with their orchestration owners.
//!
//! The allocation-free `#![no_std]` sample kernels live in [`fluctara_dsp_core`]
//! and are wrapped and re-exported here with 100% API and bit-level compatibility.

use crate::NoiseColor;
use fluctara_dsp_core::{StudioNoiseCore, StudioTonalCore};

pub use fluctara_dsp_core::{
    DEFAULT_STUDIO_NOISE_RAMP_FRAMES, LinearParameterRamp, MAX_STUDIO_BLOCK_FRAMES,
    STUDIO_PARAMETER_RAMP_SECONDS, StudioStreamError, StudioTonalConfig,
    studio_parameter_ramp_frames,
};

/// Bounded phase-continuous stereo generator with per-sample parameter smoothing.
pub struct StudioTonalStream {
    core: StudioTonalCore,
}

impl StudioTonalStream {
    /// Validate the complete declaration before constructing mutable phase custody.
    pub fn new(config: StudioTonalConfig) -> Result<Self, StudioStreamError> {
        Ok(Self {
            core: StudioTonalCore::new(config)?,
        })
    }

    /// Override the per-sample parameter ramp length in frames (clamped to at least 1).
    #[must_use]
    pub fn with_ramp_frames(mut self, ramp_frames: usize) -> Self {
        self.core = self.core.with_ramp_frames(ramp_frames);
        self
    }

    /// Return the configured parameter ramp length in sample frames.
    #[must_use]
    pub const fn ramp_frames(&self) -> usize {
        self.core.ramp_frames()
    }

    /// Restore the exact declared initial phase and settle active parameter ramps.
    pub fn reset(&mut self) {
        self.core.reset();
    }

    /// Read wrapped left, right and pulse phases in radians after emitted frames.
    pub fn phase(&self) -> [f64; 3] {
        self.core.phase()
    }

    /// Retune left carrier, right carrier, pulse rate, and amplitude smoothly without phase jumps.
    ///
    /// Applies the identical Nyquist and full-scale validation bounds as [`Self::new`];
    /// invalid arguments return an error without modifying active targets, ramps, or phase.
    /// Changed values glide linearly per sample across [`Self::ramp_frames`] frames so
    /// amplitude or carrier updates introduce no step click or zipper noise.
    pub fn set_frequencies_and_amplitude(
        &mut self,
        left_hz: f64,
        right_hz: f64,
        pulse_hz: f64,
        amplitude: f64,
    ) -> Result<(), StudioStreamError> {
        self.core
            .set_frequencies_and_amplitude(left_hz, right_hz, pulse_hz, amplitude)
    }

    /// Fill caller-provided stereo buffers in place without heap allocation.
    ///
    /// Invalid buffer lengths or mismatched channel slice lengths advance no state.
    pub fn generate_into(
        &mut self,
        left_out: &mut [f32],
        right_out: &mut [f32],
    ) -> Result<(), StudioStreamError> {
        self.core.generate_into(left_out, right_out)
    }

    /// Emit a bounded consecutive stereo block; invalid lengths advance no state.
    pub fn generate(&mut self, frames: usize) -> Result<(Vec<f32>, Vec<f32>), StudioStreamError> {
        if frames > MAX_STUDIO_BLOCK_FRAMES {
            return Err(StudioStreamError::TooManyFrames);
        }
        let mut left = vec![0.0_f32; frames];
        let mut right = vec![0.0_f32; frames];
        self.generate_into(&mut left, &mut right)?;
        Ok((left, right))
    }
}

/// Seeded xorshift32 source matching the browser's noise worklet and f64 filters.
pub struct StudioNoiseStream {
    core: StudioNoiseCore,
}

impl StudioNoiseStream {
    /// Freeze colour/amplitude at the default 44,100 Hz filter clock and use the player's
    /// nonzero fallback for seed zero.
    pub fn new(seed: u32, color: NoiseColor, amplitude: f64) -> Result<Self, StudioStreamError> {
        Ok(Self {
            core: StudioNoiseCore::new(seed, color, amplitude)?,
        })
    }

    /// Freeze colour, amplitude, and sample clock (`8_000..=192_000` Hz), scaling both Kellet
    /// pink poles and the 16 Hz leaky brown high-pass pole to `sample_rate`.
    pub fn with_sample_rate(
        seed: u32,
        color: NoiseColor,
        amplitude: f64,
        sample_rate: u32,
    ) -> Result<Self, StudioStreamError> {
        Ok(Self {
            core: StudioNoiseCore::with_sample_rate(seed, color, amplitude, sample_rate)?,
        })
    }

    /// Return the configured filter sample rate in hertz.
    #[must_use]
    pub const fn sample_rate(&self) -> u32 {
        self.core.sample_rate()
    }

    /// Override the per-sample amplitude ramp length in frames (clamped to at least 1).
    #[must_use]
    pub fn with_ramp_frames(mut self, ramp_frames: usize) -> Self {
        self.core = self.core.with_ramp_frames(ramp_frames);
        self
    }

    /// Return the configured amplitude ramp length in sample frames.
    #[must_use]
    pub const fn ramp_frames(&self) -> usize {
        self.core.ramp_frames()
    }

    /// Restore random/filter states and settle any active amplitude ramp for exact replay.
    pub fn reset(&mut self) {
        self.core.reset();
    }

    /// Smoothly glide output amplitude over [`Self::ramp_frames`] frames without resetting filters.
    pub fn set_amplitude(&mut self, amplitude: f64) -> Result<(), StudioStreamError> {
        self.core.set_amplitude(amplitude)
    }

    /// Fill `out` in place with shaped mono samples without heap allocation.
    pub fn generate_into(&mut self, out: &mut [f32]) -> Result<(), StudioStreamError> {
        self.core.generate_into(out)
    }

    /// Emit mono samples duplicated by the caller into the player's stereo route.
    pub fn generate(&mut self, frames: usize) -> Result<Vec<f32>, StudioStreamError> {
        if frames > MAX_STUDIO_BLOCK_FRAMES {
            return Err(StudioStreamError::TooManyFrames);
        }
        let mut samples = vec![0.0_f32; frames];
        self.generate_into(&mut samples)?;
        Ok(samples)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::f64::consts::TAU;

    #[test]
    fn generate_into_matches_generate_and_retunes_without_phase_jump() {
        let cfg = StudioTonalConfig {
            sample_rate: 48_000,
            left_hz: 200.0,
            right_hz: 210.0,
            pulse_hz: 10.0,
            amplitude: 0.4,
            isochronic: true,
            duty_cycle: 0.5,
            edge_samples: 240,
            initial_phase: [0.3, 0.7, 0.1],
        };
        let mut alloc_stream = StudioTonalStream::new(cfg).expect("valid tonal config");
        let mut inplace_stream = StudioTonalStream::new(cfg).expect("valid tonal config");

        let (exp_l, exp_r) = alloc_stream.generate(128).expect("alloc generate");
        let mut got_l = [0.0_f32; 128];
        let mut got_r = [0.0_f32; 128];
        inplace_stream
            .generate_into(&mut got_l, &mut got_r)
            .expect("inplace generate");
        assert_eq!(exp_l.as_slice(), &got_l);
        assert_eq!(exp_r.as_slice(), &got_r);
        assert_eq!(alloc_stream.phase(), inplace_stream.phase());

        let phase_before = inplace_stream.phase();
        assert_eq!(
            inplace_stream.set_frequencies_and_amplitude(0.0, 210.0, 10.0, 0.4),
            Err(StudioStreamError::InvalidTonalConfiguration)
        );
        assert_eq!(
            inplace_stream.set_frequencies_and_amplitude(200.0, 210.0, 10.0, 1.5),
            Err(StudioStreamError::InvalidAmplitude)
        );
        assert_eq!(inplace_stream.phase(), phase_before);

        inplace_stream
            .set_frequencies_and_amplitude(205.0, 212.0, 7.0, 0.35)
            .expect("valid retune");
        assert_eq!(inplace_stream.phase(), phase_before);

        let mut bad_r = [0.0_f32; 64];
        assert_eq!(
            inplace_stream.generate_into(&mut got_l, &mut bad_r),
            Err(StudioStreamError::InvalidTonalConfiguration)
        );

        // Zero-ULP bit-for-bit parity between fluctara-audio wrapper and #![no_std] fluctara-dsp-core.
        let mut audio_tonal = StudioTonalStream::new(cfg).expect("audio tonal");
        let mut core_tonal = fluctara_dsp_core::StudioTonalCore::new(cfg).expect("core tonal");
        let (a_l, a_r) = audio_tonal.generate(256).expect("audio render");
        let mut c_l = [0.0_f32; 256];
        let mut c_r = [0.0_f32; 256];
        fluctara_dsp_core::StereoBlockProcessor::process_block(&mut core_tonal, &mut c_l, &mut c_r);
        assert!(
            a_l.iter()
                .zip(c_l.iter())
                .all(|(a, b)| a.to_bits() == b.to_bits())
        );
        assert!(
            a_r.iter()
                .zip(c_r.iter())
                .all(|(a, b)| a.to_bits() == b.to_bits())
        );
    }

    #[test]
    fn noise_stream_generate_into_matches_generate_and_updates_amplitude() {
        let mut s1 = StudioNoiseStream::new(1234, NoiseColor::Pink, 0.5).expect("valid noise");
        let mut s2 = StudioNoiseStream::new(1234, NoiseColor::Pink, 0.5).expect("valid noise");
        let exp = s1.generate(128).expect("alloc noise");
        let mut got = [0.0_f32; 128];
        s2.generate_into(&mut got).expect("inplace noise");
        assert_eq!(exp.as_slice(), &got);

        assert_eq!(
            s2.set_amplitude(f64::NAN),
            Err(StudioStreamError::InvalidAmplitude)
        );
        s2.set_amplitude(0.25).expect("valid amplitude");
        s2.generate_into(&mut got).expect("inplace after retune");
        assert!(got.iter().any(|&v| v != 0.0));
    }

    #[test]
    fn tonal_amplitude_and_frequency_steps_ramp_without_discontinuity() {
        let sr = 48_000_u32;
        let ramp_frames = studio_parameter_ramp_frames(sr);
        assert_eq!(ramp_frames, 576);
        // Start right at sin(pi/2) = 1.0 so an unsmoothed 0.1 -> 0.9 amplitude jump
        // would produce an immediate ~0.8 sample click at the boundary.
        let cfg = StudioTonalConfig {
            sample_rate: sr,
            left_hz: 200.0,
            right_hz: 210.0,
            pulse_hz: 10.0,
            amplitude: 0.1,
            isochronic: false,
            duty_cycle: 0.5,
            edge_samples: 220,
            initial_phase: [
                std::f64::consts::FRAC_PI_2,
                std::f64::consts::FRAC_PI_2,
                0.0,
            ],
        };
        let mut stream = StudioTonalStream::new(cfg).expect("valid tonal config");
        assert_eq!(stream.ramp_frames(), ramp_frames);
        let (pre_l, _pre_r) = stream.generate(1).expect("pre block");
        let prev_sample = pre_l[0];

        stream
            .set_frequencies_and_amplitude(260.0, 272.0, 12.0, 0.9)
            .expect("valid retune");
        // Calling again with identical target must NOT restart or extend the ramp.
        let (chunk_a_l, _) = stream.generate(128).expect("chunk a");
        stream
            .set_frequencies_and_amplitude(260.0, 272.0, 12.0, 0.9)
            .expect("idempotent retune");
        let (chunk_b_l, _) = stream.generate(ramp_frames).expect("chunk b");

        let max_carrier_step = (TAU * 260.0 / f64::from(sr)) * 0.9;
        let max_amp_step = (0.9 - 0.1) / (ramp_frames as f64);
        let ramp_bound = (max_carrier_step + max_amp_step) as f32 + 1e-4;

        let boundary_jump = (chunk_a_l[0] - prev_sample).abs();
        assert!(
            boundary_jump <= ramp_bound,
            "boundary jump {boundary_jump} exceeded ramp bound {ramp_bound}"
        );
        // After ramp_frames samples total, amplitude must have converged to exact 0.9.
        let mut all = Vec::with_capacity(128 + ramp_frames);
        all.extend_from_slice(&chunk_a_l);
        all.extend_from_slice(&chunk_b_l);
        let settled_peak = all[ramp_frames..]
            .iter()
            .fold(0.0_f32, |acc, &s| acc.max(s.abs()));
        assert!(
            (settled_peak - 0.9).abs() < 0.01,
            "settled peak {settled_peak} did not converge to 0.9"
        );
        // Verify every consecutive delta through the transition respects the ramp bound.
        let worst_delta = all
            .windows(2)
            .map(|w| (w[1] - w[0]).abs())
            .fold(0.0_f32, f32::max);
        assert!(
            worst_delta <= ramp_bound,
            "worst_delta {worst_delta} exceeded ramp_bound {ramp_bound}"
        );
    }

    #[test]
    fn linear_parameter_ramp_lands_on_exact_target_bits() {
        // Non-dyadic step counts where repeated `current += step` accumulates IEEE-754 drift
        // and would fail exact equality without the final `remaining == 0` target landing.
        for &(start, target, frames) in &[
            (0.1_f64, 0.3_f64, 576_usize),
            (0.0_f64, 0.7_f64, 529_usize),
            (200.0_f64, 260.3_f64, 576_usize),
            (0.9_f64, 0.1_f64, 576_usize),
        ] {
            let mut ramp = LinearParameterRamp::new(start);
            ramp.set_target(target, frames);
            assert_eq!(ramp.remaining(), frames);
            for _ in 0..(frames - 1) {
                let _ = ramp.next_sample();
            }
            assert_eq!(ramp.remaining(), 1);
            assert_ne!(ramp.current().to_bits(), target.to_bits());
            let final_val = ramp.next_sample();
            assert_eq!(ramp.remaining(), 0);
            assert_eq!(
                final_val.to_bits(),
                target.to_bits(),
                "ramp {start} -> {target} over {frames} frames must land on exact target bits"
            );
            assert_eq!(ramp.current().to_bits(), target.to_bits());
            // Subsequent settled calls must keep exact target bits with zero drift.
            assert_eq!(ramp.next_sample().to_bits(), target.to_bits());
        }
    }

    #[test]
    fn noise_amplitude_step_ramps_smoothly_and_converges() {
        // Exercise StudioNoiseStream::new directly without `.with_ramp_frames(...)` so the
        // default 12 ms (576-frame at 48 kHz) ramp length is pinned.
        let mut ramped = StudioNoiseStream::new(9876, NoiseColor::White, 0.0).expect("valid noise");
        let ramp_frames = ramped.ramp_frames();
        assert_eq!(ramp_frames, DEFAULT_STUDIO_NOISE_RAMP_FRAMES);
        assert_eq!(ramp_frames, 576);
        let mut ref_unit =
            StudioNoiseStream::new(9876, NoiseColor::White, 1.0).expect("valid unit noise");

        ramped.set_amplitude(0.8).expect("retune noise");
        // Idempotent call mid-ramp does not reset progression.
        let first_half = ramped.generate(288).expect("first half");
        ramped.set_amplitude(0.8).expect("idempotent retune");
        let second_half = ramped.generate(ramp_frames).expect("second half");
        let unit = ref_unit
            .generate(288 + ramp_frames)
            .expect("unit reference");

        let mut combined = Vec::with_capacity(288 + ramp_frames);
        combined.extend_from_slice(&first_half);
        combined.extend_from_slice(&second_half);

        // First sample must be scaled by 0.8 / 576, not 0.8 (kills 1-frame snap mutations).
        let first_ratio = (combined[0] as f64) / (unit[0] as f64);
        assert!(
            (first_ratio - 0.8 / (ramp_frames as f64)).abs() < 1e-5,
            "first sample ratio {first_ratio}"
        );
        // Mid-ramp sample must sit near 0.4, well below target 0.8.
        let mid_idx = (ramp_frames / 2) - 1;
        let mid_ratio = (combined[mid_idx] as f64) / (unit[mid_idx] as f64);
        assert!(
            (mid_ratio - 0.4).abs() < 1e-4,
            "mid-ramp ratio {mid_ratio} != 0.4"
        );
        // After ramp_frames samples, scaling equals exact 0.8.
        for i in ramp_frames..combined.len() {
            if unit[i].abs() > 0.1 {
                let ratio = (combined[i] as f64) / (unit[i] as f64);
                assert!(
                    (ratio - 0.8).abs() < 1e-5,
                    "post-ramp sample {i} ratio {ratio} != 0.8"
                );
            }
        }
    }
}
