// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Binaural

//! Binaural beat generator.
//!
//! Left ear receives carrier frequency f_c, right ear receives f_c + f_beat.
//! The brain perceives an interference beat at f_beat Hz.

use std::f64::consts::TAU;
use once_cell::sync::Lazy;

use crate::DEFAULT_SAMPLE_RATE;

const SIN_LUT_SIZE: usize = 8192;
static SIN_LUT: Lazy<Vec<f32>> = Lazy::new(|| {
    (0..=SIN_LUT_SIZE)
        .map(|i| (i as f64 * TAU / SIN_LUT_SIZE as f64).sin() as f32)
        .collect()
});

#[inline(always)]
fn fast_sin(x: f64) -> f32 {
    let x_pos = x.rem_euclid(TAU);
    let idx_f = x_pos * (SIN_LUT_SIZE as f64 / TAU);
    let idx = (idx_f as usize).min(SIN_LUT_SIZE - 1);
    let frac = (idx_f - idx as f64) as f32;
    
    let v1 = SIN_LUT[idx];
    let v2 = SIN_LUT[idx + 1];
    v1 + (v2 - v1) * frac
}

pub struct BinauralGenerator {
    sample_rate: u32,
    inv_sr: f64,
}

impl BinauralGenerator {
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

    /// Generate stereo binaural beat into pre-allocated buffers.
    ///
    /// `left[i] = amplitude * sin(2pi * carrier_hz * t_i + phase_offset)`
    /// `right[i] = amplitude * sin(2pi * (carrier_hz + beat_hz) * t_i + phase_offset)`
    pub fn generate_into(
        &self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        phase_offset: f64,
        left: &mut [f32],
        right: &mut [f32],
    ) {
        debug_assert_eq!(left.len(), right.len());
        // let amp = amplitude as f64;
        let omega_l = TAU * carrier_hz;
        let omega_r = TAU * (carrier_hz + beat_hz);
        let dt = self.inv_sr;

        let amp_f32 = amplitude;
        for (i, (l, r)) in left.iter_mut().zip(right.iter_mut()).enumerate() {
            let t = i as f64 * dt;
            *l = amp_f32 * fast_sin(omega_l * t + phase_offset);
            *r = amp_f32 * fast_sin(omega_r * t + phase_offset);
        }
    }

    /// Generate stereo binaural beat, returning (left, right) buffers.
    /// Generate chaos-modulated binaural beat.
    #[allow(clippy::too_many_arguments)]
    pub fn generate_chaos_modulated(
        &self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        phase_offset: f64,
        chaos_engine: &mut crate::chaos::ChaosEngine,
        chaos_intensity: f32,
        num_samples: usize,
    ) -> (Vec<f32>, Vec<f32>) {
        let mut left = vec![0.0f32; num_samples];
        let mut right = vec![0.0f32; num_samples];
        // let amp = amplitude as f64;
        let omega_l = TAU * carrier_hz;
        let omega_r = TAU * (carrier_hz + beat_hz);
        let dt = self.inv_sr;
        let intensity = chaos_intensity as f64;

        for i in 0..num_samples {
            let t = i as f64 * dt;
            let p = chaos_engine.step();
            let chaos_val = 0.5 * p.x + 0.3 * p.y + 0.2 * p.z;
            let mod_amp = amp * (1.0 + intensity * (chaos_val / 20.0)).max(0.0);

            left[i] = (mod_amp * (omega_l * t + phase_offset).sin()) as f32;
            right[i] = (mod_amp * (omega_r * t + phase_offset).sin()) as f32;
        }
        (left, right)
    }

    pub fn generate(
        &self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        phase_offset: f64,
        num_samples: usize,
    ) -> (Vec<f32>, Vec<f32>) {
        let mut left = vec![0.0f32; num_samples];
        let mut right = vec![0.0f32; num_samples];
        self.generate_into(
            carrier_hz,
            beat_hz,
            amplitude,
            phase_offset,
            &mut left,
            &mut right,
        );
        (left, right)
    }
}

/// Chirp mode: how the beat frequency sweeps within each chirp period.
#[derive(Debug, Clone, Copy)]
pub enum ChirpMode {
    /// Linear sweep from (beat - depth) to (beat + depth).
    Linear,
    /// Sinusoidal modulation around beat frequency.
    Sinusoidal,
}

impl BinauralGenerator {
    /// Generate chirped binaural beat — frequency sweeps within each chirp cycle.
    ///
    /// `chirp_depth_hz`: ± deviation from beat_hz (e.g., 2.0 → sweeps 8–12 Hz for beat=10).
    /// `chirp_period_s`: duration of one full sweep cycle.
    #[allow(clippy::too_many_arguments)]
    pub fn generate_chirped(
        &self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        chirp_depth_hz: f64,
        chirp_period_s: f64,
        chirp_mode: ChirpMode,
        num_samples: usize,
    ) -> (Vec<f32>, Vec<f32>) {
        let mut left = vec![0.0f32; num_samples];
        let mut right = vec![0.0f32; num_samples];
        // let amp = amplitude as f64;
        let dt = self.inv_sr;

        let mut phase_l = 0.0f64;
        let mut phase_r = 0.0f64;

        for i in 0..num_samples {
            let t = i as f64 * dt;
            let chirp_phase = t / chirp_period_s;

            let instantaneous_beat = match chirp_mode {
                ChirpMode::Linear => {
                    let frac = (chirp_phase % 1.0) * 2.0 - 1.0; // [-1, 1]
                    beat_hz + chirp_depth_hz * frac
                }
                ChirpMode::Sinusoidal => beat_hz + chirp_depth_hz * (TAU * chirp_phase).sin(),
            };

            let freq_l = carrier_hz;
            let freq_r = carrier_hz + instantaneous_beat.max(0.1);

            phase_l += TAU * freq_l * dt;
            phase_r += TAU * freq_r * dt;

            left[i] = (amp * phase_l.sin()) as f32;
            right[i] = (amp * phase_r.sin()) as f32;
        }

        (left, right)
    }
}

impl Default for BinauralGenerator {
    fn default() -> Self {
        Self::new(DEFAULT_SAMPLE_RATE)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stereo_output_length() {
        let bg = BinauralGenerator::default();
        let (l, r) = bg.generate(400.0, 10.0, 0.8, 0.0, 44100);
        assert_eq!(l.len(), 44100);
        assert_eq!(r.len(), 44100);
    }

    #[test]
    fn amplitude_bounded() {
        let bg = BinauralGenerator::default();
        let (l, r) = bg.generate(400.0, 10.0, 0.6, 0.0, 44100);
        assert!(l.iter().all(|&s| s.abs() <= 0.6 + 1e-6));
        assert!(r.iter().all(|&s| s.abs() <= 0.6 + 1e-6));
    }

    #[test]
    fn zero_beat_gives_identical_channels() {
        let bg = BinauralGenerator::default();
        let (l, r) = bg.generate(400.0, 0.0, 0.5, 0.0, 1000);
        for (a, b) in l.iter().zip(r.iter()) {
            assert!((a - b).abs() < 1e-6);
        }
    }

    #[test]
    fn phase_offset_shifts_start() {
        let bg = BinauralGenerator::default();
        let (l_no_offset, _) = bg.generate(400.0, 10.0, 1.0, 0.0, 1);
        let (l_offset, _) = bg.generate(400.0, 10.0, 1.0, std::f64::consts::FRAC_PI_2, 1);
        // sin(0) = 0, sin(pi/2) = 1
        assert!(l_no_offset[0].abs() < 1e-6);
        assert!((l_offset[0] - 1.0).abs() < 1e-3);
    }

    #[test]
    fn generate_into_matches_generate() {
        let bg = BinauralGenerator::default();
        let (l1, r1) = bg.generate(340.0, 40.0, 0.7, 0.0, 512);
        let mut l2 = vec![0.0f32; 512];
        let mut r2 = vec![0.0f32; 512];
        bg.generate_into(340.0, 40.0, 0.7, 0.0, &mut l2, &mut r2);
        assert_eq!(l1, l2);
        assert_eq!(r1, r2);
    }

    #[test]
    fn high_sample_rate_192khz() {
        let bg = BinauralGenerator::new(192000);
        assert_eq!(bg.sample_rate(), 192000);
        let (l, r) = bg.generate(400.0, 10.0, 0.8, 0.0, 192000);
        assert_eq!(l.len(), 192000);
        assert_eq!(r.len(), 192000);
        assert!(l.iter().all(|&s| s.abs() <= 0.8 + 1e-6));
        assert!(r.iter().all(|&s| s.abs() <= 0.8 + 1e-6));
    }

    #[test]
    fn chirped_sinusoidal_output_length() {
        let bg = BinauralGenerator::default();
        let (l, r) = bg.generate_chirped(400.0, 10.0, 0.8, 2.0, 5.0, ChirpMode::Sinusoidal, 44100);
        assert_eq!(l.len(), 44100);
        assert_eq!(r.len(), 44100);
        assert!(l.iter().all(|&s| s.abs() <= 0.8 + 1e-3));
    }

    #[test]
    fn chirped_linear_bounded() {
        let bg = BinauralGenerator::default();
        let (l, r) = bg.generate_chirped(400.0, 10.0, 0.5, 3.0, 2.0, ChirpMode::Linear, 44100);
        assert!(l.iter().all(|&s| s.abs() <= 0.5 + 1e-3));
        assert!(r.iter().all(|&s| s.abs() <= 0.5 + 1e-3));
    }

    #[test]
    fn beat_frequency_present() {
        // Generate 1 second at 44100 Hz with 10 Hz beat
        let bg = BinauralGenerator::default();
        let (l, r) = bg.generate(400.0, 10.0, 1.0, 0.0, 44100);
        // The difference signal should oscillate at beat_hz
        let diff: Vec<f32> = l.iter().zip(r.iter()).map(|(a, b)| a - b).collect();
        // Count zero crossings in the difference signal (should be ~2*beat_hz per second)
        let crossings: usize = diff
            .windows(2)
            .filter(|w| w[0].signum() != w[1].signum())
            .count();
        // 10 Hz beat → ~20 zero crossings/sec. Allow wide margin for carrier interaction.
        assert!(
            crossings > 10,
            "crossings={crossings}, expected >10 for 10Hz beat"
        );
    }
}
