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

pub struct IsochronicGenerator {
    sample_rate: u32,
    inv_sr: f64,
}

impl IsochronicGenerator {
    pub fn new(sample_rate: u32) -> Self {
        assert!(sample_rate > 0, "sample_rate must be > 0");
        Self {
            sample_rate,
            inv_sr: 1.0 / sample_rate as f64,
        }
    }

    pub fn sample_rate(&self) -> u32 {
        self.sample_rate
    }

    /// Generate isochronic tone into pre-allocated buffer (mono).
    ///
    /// `duty_cycle` in [0, 1]: fraction of each pulse period that is "on".
    /// Edges are smoothed with a raised cosine over `edge_samples` samples.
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

    /// Generate isochronic tone, returning a mono buffer.
    /// Generate chaos-modulated isochronic tone.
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
        let mut out = vec![0.0f32; num_samples];
        let amp = amplitude as f64;
        let dt = self.inv_sr;
        let pulse_period = 1.0 / pulse_hz;
        let on_time = pulse_period * duty_cycle.clamp(0.0, 1.0);
        let omega = TAU * carrier_hz;
        let intensity = chaos_intensity as f64;

        let half_edge = (edge_samples as f64 * dt).min(on_time * 0.5);

        for (i, sample) in out.iter_mut().enumerate() {
            let t = i as f64 * dt;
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
}
