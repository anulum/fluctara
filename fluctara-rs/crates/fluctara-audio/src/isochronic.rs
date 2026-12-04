// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Isochronic

//! Isochronic tone generator.
//!
//! Amplitude-modulated carrier with duty-cycled pulse envelope.
//! Uses raised cosine smoothing to prevent click artifacts.

use std::f64::consts::{PI, TAU};

use crate::DEFAULT_SAMPLE_RATE;
use crate::studio_stream::LinearParameterRamp;

/// Maximum opt-in raised-cosine edge duration in milliseconds (`100 ms`,
/// corresponding to `4410` samples at `44.1 kHz`).
pub const MAX_EDGE_MS: f64 = 100.0;

/// Per-sample linear parameter ramps that drive a smoothed isochronic block.
///
/// The three ramps advance together, one step per output sample, so carrier, pulse rate and
/// gain glide in lockstep between blocks.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct IsochronicParameterRamps {
    /// Carrier frequency in hertz.
    pub carrier_hz: LinearParameterRamp,
    /// Pulse repetition rate in hertz.
    pub pulse_hz: LinearParameterRamp,
    /// Linear output amplitude.
    pub amplitude: LinearParameterRamp,
}

/// Fixed-clock mono carrier with a duty-cycled raised-cosine pulse envelope.
pub struct IsochronicGenerator {
    sample_rate: u32,
    inv_sr: f64,
}

impl IsochronicGenerator {
    /// Construct a validated generator at a positive clock in frames per second.
    ///
    /// # Errors
    /// Returns an error string when `sample_rate` is zero.
    pub fn try_new(sample_rate: u32) -> Result<Self, &'static str> {
        if sample_rate == 0 {
            return Err("sample_rate must be > 0");
        }
        Ok(Self {
            sample_rate,
            inv_sr: 1.0 / sample_rate as f64,
        })
    }

    /// Construct at a positive clock in frames per second.
    ///
    /// # Panics
    /// Panics when `sample_rate` is zero. Prefer [`Self::try_new`] at FFI boundaries.
    pub fn new(sample_rate: u32) -> Self {
        Self::try_new(sample_rate).expect("sample_rate must be > 0")
    }

    /// Return the configured clock in frames per second.
    pub fn sample_rate(&self) -> u32 {
        self.sample_rate
    }

    /// Convert a raised-cosine edge duration in milliseconds (`0.0..=100.0`) into
    /// sample frames at `sample_rate`, using half-up rounding matching Python.
    ///
    /// # Errors
    /// Returns an error string when `sample_rate == 0` or `edge_ms` is non-finite
    /// or outside `[0.0, MAX_EDGE_MS]`.
    pub fn edge_samples_from_ms(sample_rate: u32, edge_ms: f64) -> Result<usize, &'static str> {
        if sample_rate == 0 {
            return Err("sample_rate must be > 0");
        }
        if !edge_ms.is_finite() || !(0.0..=MAX_EDGE_MS).contains(&edge_ms) {
            return Err("edge_ms must be finite and within [0.0, 100.0]");
        }
        Ok((edge_ms * 1.0e-3 * sample_rate as f64 + 0.5).floor() as usize)
    }

    /// Convert an opt-in edge duration in milliseconds into sample frames for
    /// this generator's configured sample rate.
    ///
    /// # Errors
    /// Returns an error string when `edge_ms` is non-finite or outside
    /// `[0.0, MAX_EDGE_MS]`.
    pub fn edge_samples_for_ms(&self, edge_ms: f64) -> Result<usize, &'static str> {
        Self::edge_samples_from_ms(self.sample_rate, edge_ms)
    }

    /// Generate isochronic tone into pre-allocated buffer (mono).
    ///
    /// `duty_cycle` in [0, 1]: fraction of each pulse period that is "on".
    /// Edges are smoothed with a raised cosine over `edge_samples` samples.
    /// This replaces output from time zero, using carrier/pulse frequencies in
    /// hertz and linear amplitude. The effective half-edge is limited to half
    /// the on-time. Zero edge length gives a hard gate. Supply a finite positive
    /// pulse frequency and valid sub-Nyquist carrier; only duty cycle is clamped.
    pub fn generate_into(
        &self,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        edge_samples: usize,
        out: &mut [f32],
    ) {
        let amp = amplitude as f64;
        let dt = self.inv_sr;
        let pulse_period = 1.0 / pulse_hz;
        let on_time = pulse_period * duty_cycle.clamp(0.0, 1.0);
        let omega = std::f64::consts::TAU * carrier_hz;
        let half_edge = (edge_samples as f64 * dt).min(on_time * 0.5);

        for (i, sample) in out.iter_mut().enumerate() {
            let t = i as f64 * dt;
            let cycle_pos = t % pulse_period;

            let envelope = if cycle_pos >= on_time {
                0.0
            } else if cycle_pos < half_edge {
                0.5 * (1.0 - (std::f64::consts::PI * cycle_pos / half_edge).cos())
            } else if cycle_pos > on_time - half_edge {
                0.5 * (1.0 - (std::f64::consts::PI * (on_time - cycle_pos) / half_edge).cos())
            } else {
                1.0
            };

            let carrier = crate::fast_sin(omega * t);
            *sample = (amp * envelope * carrier as f64) as f32;
        }
    }

    /// Render a mono isochronic block continuing from caller-held wrapped carrier and pulse phases.
    ///
    /// `carrier_phase` is maintained in `[0, 2π)` radians and `pulse_cycle` in `[0, 1)`.
    /// Non-positive or non-finite `pulse_hz` yields silence without corrupting state.
    #[allow(clippy::too_many_arguments)]
    pub fn generate_into_stateful(
        &self,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        edge_samples: usize,
        carrier_phase: &mut f64,
        pulse_cycle: &mut f64,
        out: &mut [f32],
    ) {
        if !pulse_hz.is_finite() || pulse_hz <= 0.0 || !carrier_hz.is_finite() {
            out.fill(0.0);
            return;
        }
        let amp = amplitude as f64;
        let dt = self.inv_sr;
        let duty = duty_cycle.clamp(0.0, 1.0);
        let pulse_period = 1.0 / pulse_hz;
        let on_time = pulse_period * duty;
        let half_edge = (edge_samples as f64 * dt).min(on_time * 0.5);
        let d_carrier = TAU * carrier_hz * dt;
        let d_pulse = pulse_hz * dt;

        let mut cp = carrier_phase.rem_euclid(TAU);
        let mut pc = pulse_cycle.rem_euclid(1.0);

        for sample in out.iter_mut() {
            let cycle_pos = pc * pulse_period;
            let envelope = if cycle_pos >= on_time {
                0.0
            } else if half_edge > 0.0 && cycle_pos < half_edge {
                0.5 * (1.0 - (PI * cycle_pos / half_edge).cos())
            } else if half_edge > 0.0 && cycle_pos > on_time - half_edge {
                0.5 * (1.0 - (PI * (on_time - cycle_pos) / half_edge).cos())
            } else {
                1.0
            };
            let carrier = crate::fast_sin(cp);
            *sample = (amp * envelope * carrier as f64) as f32;
            cp = (cp + d_carrier).rem_euclid(TAU);
            pc = (pc + d_pulse).rem_euclid(1.0);
        }
        *carrier_phase = cp;
        *pulse_cycle = pc;
    }

    /// Render a phase-continuous mono isochronic block with per-sample parameter smoothing.
    ///
    /// When all ramps are settled, every sample matches [`Self::generate_into_stateful`].
    /// Active ramps glide carrier, pulse rate, and amplitude per sample to prevent click
    /// or zipper artefacts across blocks.
    pub fn generate_into_stateful_smoothed(
        &self,
        ramps: &mut IsochronicParameterRamps,
        duty_cycle: f64,
        edge_samples: usize,
        carrier_phase: &mut f64,
        pulse_cycle: &mut f64,
        out: &mut [f32],
    ) {
        let dt = self.inv_sr;
        let duty = duty_cycle.clamp(0.0, 1.0);
        let mut cp = carrier_phase.rem_euclid(TAU);
        let mut pc = pulse_cycle.rem_euclid(1.0);

        for sample in out.iter_mut() {
            let c_hz = ramps.carrier_hz.next_sample();
            let p_hz = ramps.pulse_hz.next_sample();
            let amp = ramps.amplitude.next_sample();
            if !p_hz.is_finite() || p_hz <= 0.0 || !c_hz.is_finite() {
                *sample = 0.0;
                continue;
            }
            let pulse_period = 1.0 / p_hz;
            let on_time = pulse_period * duty;
            let half_edge = (edge_samples as f64 * dt).min(on_time * 0.5);
            let cycle_pos = pc * pulse_period;
            let envelope = if cycle_pos >= on_time {
                0.0
            } else if half_edge > 0.0 && cycle_pos < half_edge {
                0.5 * (1.0 - (PI * cycle_pos / half_edge).cos())
            } else if half_edge > 0.0 && cycle_pos > on_time - half_edge {
                0.5 * (1.0 - (PI * (on_time - cycle_pos) / half_edge).cos())
            } else {
                1.0
            };
            let carrier = crate::fast_sin(cp);
            *sample = (amp * envelope * carrier as f64) as f32;
            cp = (cp + TAU * c_hz * dt).rem_euclid(TAU);
            pc = (pc + p_hz * dt).rem_euclid(1.0);
        }
        *carrier_phase = cp;
        *pulse_cycle = pc;
    }
    /// Add the pulse-gated carrier to existing mono samples from time zero.
    ///
    /// Parameters and unchecked input requirements match [`Self::generate_into`];
    /// each contribution is accumulated instead of replacing the buffer.
    pub fn generate_add_into(
        &self,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        edge_samples: usize,
        out: &mut [f32],
    ) {
        let amp = amplitude as f64;
        let dt = self.inv_sr;
        let pulse_period = 1.0 / pulse_hz;
        let on_time = pulse_period * duty_cycle.clamp(0.0, 1.0);
        let omega = std::f64::consts::TAU * carrier_hz;
        let half_edge = (edge_samples as f64 * dt).min(on_time * 0.5);

        for (i, sample) in out.iter_mut().enumerate() {
            let t = i as f64 * dt;
            let cycle_pos = t % pulse_period;

            let envelope = if cycle_pos >= on_time {
                0.0
            } else if cycle_pos < half_edge {
                0.5 * (1.0 - (std::f64::consts::PI * cycle_pos / half_edge).cos())
            } else if cycle_pos > on_time - half_edge {
                0.5 * (1.0 - (std::f64::consts::PI * (on_time - cycle_pos) / half_edge).cos())
            } else {
                1.0
            };

            let carrier = crate::fast_sin(omega * t);
            *sample += (amp * envelope * carrier as f64) as f32;
        }
    }

    /// A mono isochronic tone of `num_samples` samples whose level follows `chaos_engine` by
    /// `chaos_intensity`, starting at sample zero.
    /// The engine advances once per frame; modulation is floored at zero but
    /// has no upper level cap. Frequencies are hertz and amplitude is linear.
    #[allow(clippy::too_many_arguments)]
    pub fn generate_chaos_modulated(
        &self,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        edge_samples: usize,
        chaos_engine: &mut crate::chaos::ChaosEngine,
        chaos_intensity: f32,
        num_samples: usize,
    ) -> Vec<f32> {
        self.generate_chaos_modulated_from(
            carrier_hz,
            pulse_hz,
            amplitude,
            duty_cycle,
            edge_samples,
            chaos_engine,
            chaos_intensity,
            0,
            num_samples,
        )
    }

    #[expect(
        clippy::too_many_arguments,
        reason = "the block form takes the whole-render arguments plus the start sample and length"
    )]
    /// Samples `start..start + num_samples` of a chaos-modulated isochronic tone.
    ///
    /// Time is `(start + i) / sample_rate` and the chaos engine continues from its current state,
    /// so consecutive blocks with the same engine equal one long render.
    /// The caller must have advanced the engine to the same `start` already.
    /// Pulse/duty/edge requirements match [`Self::generate_into`], but this path
    /// uses standard sine and unchecked, potentially greater-than-unity modulation.
    pub fn generate_chaos_modulated_from(
        &self,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        edge_samples: usize,
        chaos_engine: &mut crate::chaos::ChaosEngine,
        chaos_intensity: f32,
        start: usize,
        num_samples: usize,
    ) -> Vec<f32> {
        let mut out = vec![0.0f32; num_samples];
        let amp = amplitude as f64;
        let dt = self.inv_sr;
        let pulse_period = 1.0 / pulse_hz;
        let on_time = pulse_period * duty_cycle.clamp(0.0, 1.0);
        let omega = TAU * carrier_hz;
        let intensity = chaos_intensity as f64;

        let half_edge = (edge_samples as f64 * dt).min(on_time * 0.5);

        for (i, sample) in out.iter_mut().enumerate() {
            let t = (start + i) as f64 * dt;
            let cycle_pos = t % pulse_period;
            let p = chaos_engine.step();
            let chaos_val = 0.5 * p.x + 0.3 * p.y + 0.2 * p.z;
            let mod_amp = amp * (1.0 + intensity * (chaos_val / 20.0)).max(0.0);

            let envelope = if cycle_pos >= on_time {
                0.0
            } else if cycle_pos < half_edge {
                0.5 * (1.0 - (PI * cycle_pos / half_edge).cos())
            } else if cycle_pos > on_time - half_edge {
                0.5 * (1.0 - (PI * (on_time - cycle_pos) / half_edge).cos())
            } else {
                1.0
            };

            let carrier = (omega * t).sin();
            *sample = (mod_amp * envelope * carrier) as f32;
        }
        out
    }

    /// Allocate a mono buffer of `num_samples` and replace it with a fresh render.
    ///
    /// Parameters and validation obligations match [`Self::generate_into`].
    pub fn generate(
        &self,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        edge_samples: usize,
        num_samples: usize,
    ) -> Vec<f32> {
        let mut out = vec![0.0f32; num_samples];
        self.generate_into(
            carrier_hz,
            pulse_hz,
            amplitude,
            duty_cycle,
            edge_samples,
            &mut out,
        );
        out
    }
}

impl Default for IsochronicGenerator {
    fn default() -> Self {
        Self::new(DEFAULT_SAMPLE_RATE)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::chaos::{AttractorType, ChaosEngine};

    #[test]
    fn chaos_modulated_blocks_equal_one_render() {
        let ig = IsochronicGenerator::new(44_100);
        let mut whole_engine = ChaosEngine::new(AttractorType::Rossler, 0.02);
        let whole =
            ig.generate_chaos_modulated(340.0, 9.0, 0.6, 0.4, 200, &mut whole_engine, 0.5, 9_001);
        let mut block_engine = ChaosEngine::new(AttractorType::Rossler, 0.02);
        let mut blocks = Vec::new();
        for (start, stop) in [(0usize, 3_000usize), (3_000, 6_000), (6_000, 9_001)] {
            blocks.extend(ig.generate_chaos_modulated_from(
                340.0,
                9.0,
                0.6,
                0.4,
                200,
                &mut block_engine,
                0.5,
                start,
                stop - start,
            ));
        }
        assert_eq!(whole, blocks);
    }

    #[test]
    fn output_length() {
        let ig = IsochronicGenerator::default();
        let buf = ig.generate(340.0, 40.0, 0.6, 0.5, 220, 44100);
        assert_eq!(buf.len(), 44100);
    }

    #[test]
    fn amplitude_bounded() {
        let ig = IsochronicGenerator::default();
        let buf = ig.generate(340.0, 40.0, 0.7, 0.5, 220, 44100);
        assert!(buf.iter().all(|&s| s.abs() <= 0.7 + 1e-6));
    }

    #[test]
    fn has_silent_gaps() {
        // 50% duty cycle means roughly half the samples should be near zero
        let ig = IsochronicGenerator::default();
        let buf = ig.generate(340.0, 10.0, 1.0, 0.5, 0, 44100);
        let near_zero = buf.iter().filter(|&&s| s.abs() < 0.01).count();
        // With 50% duty and no edge smoothing, ~50% of samples are in the off phase.
        // The carrier passes through zero regularly too, so expect >40%.
        let pct = near_zero as f64 / buf.len() as f64;
        assert!(
            pct > 0.3,
            "expected >30% near-zero samples, got {:.1}%",
            pct * 100.0
        );
    }

    #[test]
    fn zero_duty_is_silent() {
        let ig = IsochronicGenerator::default();
        let buf = ig.generate(340.0, 40.0, 1.0, 0.0, 0, 1000);
        assert!(buf.iter().all(|&s| s.abs() < 1e-10));
    }

    #[test]
    fn full_duty_is_continuous_carrier() {
        let ig = IsochronicGenerator::default();
        let buf = ig.generate(340.0, 40.0, 1.0, 1.0, 0, 44100);
        // Should have energy throughout (no silent gaps)
        let rms: f64 =
            (buf.iter().map(|&s| (s as f64).powi(2)).sum::<f64>() / buf.len() as f64).sqrt();
        // Pure sine RMS = 1/sqrt(2) ≈ 0.707
        assert!(
            rms > 0.5,
            "rms={rms:.3}, expected >0.5 for continuous carrier"
        );
    }

    #[test]
    fn generate_into_matches_generate() {
        let ig = IsochronicGenerator::default();
        let buf1 = ig.generate(340.0, 40.0, 0.6, 0.5, 220, 4410);
        let mut buf2 = vec![0.0f32; 4410];
        ig.generate_into(340.0, 40.0, 0.6, 0.5, 220, &mut buf2);
        assert_eq!(buf1, buf2);
    }

    #[test]
    fn generate_add_into_accumulates() {
        let ig = IsochronicGenerator::default();
        let mut buf = vec![1.0f32; 4410];
        ig.generate_add_into(340.0, 40.0, 0.6, 0.5, 220, &mut buf);
        let changed = buf.iter().filter(|&&s| (s - 1.0).abs() > 1e-6).count();
        assert!(
            changed > 0,
            "generate_add_into should add to existing buffer"
        );
    }

    #[test]
    fn edge_smoothing_eliminates_clicks() {
        let ig = IsochronicGenerator::default();
        // No smoothing
        let buf_hard = ig.generate(340.0, 10.0, 1.0, 0.5, 0, 44100);
        // With smoothing (5ms = 220 samples at 44100)
        let buf_smooth = ig.generate(340.0, 10.0, 1.0, 0.5, 220, 44100);

        // Max sample-to-sample jump should be smaller with smoothing
        let max_jump = |buf: &[f32]| -> f32 {
            buf.windows(2)
                .map(|w| (w[1] - w[0]).abs())
                .fold(0.0f32, f32::max)
        };
        assert!(max_jump(&buf_smooth) <= max_jump(&buf_hard) + 1e-6);
    }

    #[test]
    fn stateful_blocks_preserve_phase_continuity_across_boundaries() {
        let ig = IsochronicGenerator::new(48_000);
        let whole = ig.generate(340.0, 11.5, 0.7, 0.45, 220, 2_000);
        let mut carrier_phase = 0.0f64;
        let mut pulse_cycle = 0.0f64;
        let mut joined = Vec::new();
        for count in [128usize, 256, 513, 1_103] {
            let mut block = vec![0.0f32; count];
            ig.generate_into_stateful(
                340.0,
                11.5,
                0.7,
                0.45,
                220,
                &mut carrier_phase,
                &mut pulse_cycle,
                &mut block,
            );
            joined.extend(block);
        }
        let max_err = joined
            .iter()
            .zip(whole.iter())
            .map(|(a, b)| (a - b).abs())
            .fold(0.0f32, f32::max);
        assert!(max_err < 1e-4, "max_err={max_err}");

        let mut silent = vec![1.0f32; 16];
        ig.generate_into_stateful(
            340.0,
            0.0,
            0.7,
            0.45,
            220,
            &mut carrier_phase,
            &mut pulse_cycle,
            &mut silent,
        );
        assert!(silent.iter().all(|&s| s == 0.0));
    }

    #[test]
    fn stateful_smoothed_ramps_amplitude_without_click() {
        let ig = IsochronicGenerator::new(48_000);
        let mut ramps = IsochronicParameterRamps {
            carrier_hz: LinearParameterRamp::new(300.0),
            pulse_hz: LinearParameterRamp::new(10.0),
            amplitude: LinearParameterRamp::new(0.1),
        };
        let mut cp = std::f64::consts::FRAC_PI_2;
        let mut pc = 0.25_f64; // middle of duty-on plateau (envelope = 1.0)
        let mut pre = [0.0f32; 1];
        ig.generate_into_stateful_smoothed(&mut ramps, 0.5, 220, &mut cp, &mut pc, &mut pre);
        let ramp = crate::studio_parameter_ramp_frames(48_000);
        ramps.amplitude.set_target(0.9, ramp);
        let mut out = vec![0.0f32; ramp + 64];
        ig.generate_into_stateful_smoothed(&mut ramps, 0.5, 220, &mut cp, &mut pc, &mut out);
        let bound = ((TAU * 300.0 / 48_000.0) * 0.9 + (0.8 / ramp as f64)) as f32 + 2e-3;
        assert!((out[0] - pre[0]).abs() <= bound);
        assert_eq!(ramps.amplitude.remaining(), 0);
    }

    #[test]
    fn edge_samples_from_ms_scales_consistently_across_sample_rates_and_validates() {
        assert_eq!(
            IsochronicGenerator::edge_samples_from_ms(44_100, 5.0),
            Ok(221)
        );
        assert_eq!(
            IsochronicGenerator::edge_samples_from_ms(48_000, 5.0),
            Ok(240)
        );
        assert_eq!(
            IsochronicGenerator::edge_samples_from_ms(96_000, 5.0),
            Ok(480)
        );
        assert_eq!(
            IsochronicGenerator::edge_samples_from_ms(192_000, 5.0),
            Ok(960)
        );
        assert_eq!(
            IsochronicGenerator::edge_samples_from_ms(48_000, 0.0),
            Ok(0)
        );
        assert_eq!(
            IsochronicGenerator::edge_samples_from_ms(48_000, 100.0),
            Ok(4800)
        );

        // Physical edge duration in milliseconds stays within 0.05 ms across 44.1..192 kHz.
        for sr in [44_100u32, 48_000, 96_000, 192_000] {
            let ig = IsochronicGenerator::new(sr);
            let samples = ig.edge_samples_for_ms(5.0).expect("valid 5 ms");
            let actual_ms = samples as f64 / sr as f64 * 1000.0;
            assert!(
                (actual_ms - 5.0).abs() < 0.05,
                "sr={sr}: actual_ms={actual_ms}"
            );
        }

        // Validation refuses invalid sample_rate and out-of-range / non-finite edge_ms.
        assert!(IsochronicGenerator::edge_samples_from_ms(0, 5.0).is_err());
        for bad_ms in [-0.1, 100.1, f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            assert!(
                IsochronicGenerator::edge_samples_from_ms(48_000, bad_ms).is_err(),
                "edge_ms={bad_ms} must be rejected"
            );
        }
    }
}
