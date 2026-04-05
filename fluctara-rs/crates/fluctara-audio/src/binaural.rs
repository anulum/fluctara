// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Binaural

//! Binaural beat generator.

use std::f64::consts::TAU;
use once_cell::sync::Lazy;
use crate::DEFAULT_SAMPLE_RATE;

const SIN_LUT_SIZE: usize = 8192;
static SIN_LUT: Lazy<Vec<f32>> = Lazy::new(|| {
    (0..=SIN_LUT_SIZE)
        .map(|i| (i as f64 * TAU / SIN_LUT_SIZE as f64).sin() as f32)
        .collect()
});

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
        let omega_l = TAU * carrier_hz;
        let omega_r = TAU * (carrier_hz + beat_hz);
        let dt = self.inv_sr;

        let amp_f32 = amplitude;
        let d_phase_l = omega_l * dt;
        let d_phase_r = omega_r * dt;
        let mut phase_l = phase_offset.rem_euclid(TAU);
        let mut phase_r = phase_offset.rem_euclid(TAU);
        let lut_factor = SIN_LUT_SIZE as f64 / TAU;

        for (l, r) in left.iter_mut().zip(right.iter_mut()) {
            let idx_f_l = phase_l * lut_factor;
            let idx_l = (idx_f_l as usize).min(SIN_LUT_SIZE - 1);
            let frac_l = (idx_f_l - idx_l as f64) as f32;
            let v1_l = SIN_LUT[idx_l];
            let v2_l = SIN_LUT[idx_l + 1];
            *l = amp_f32 * (v1_l + (v2_l - v1_l) * frac_l);

            let idx_f_r = phase_r * lut_factor;
            let idx_r = (idx_f_r as usize).min(SIN_LUT_SIZE - 1);
            let frac_r = (idx_f_r - idx_r as f64) as f32;
            let v1_r = SIN_LUT[idx_r];
            let v2_r = SIN_LUT[idx_r + 1];
            *r = amp_f32 * (v1_r + (v2_r - v1_r) * frac_r);

            phase_l += d_phase_l;
            if phase_l >= TAU { phase_l -= TAU; }
            phase_r += d_phase_r;
            if phase_r >= TAU { phase_r -= TAU; }
        }
    }

    pub fn generate_add_into(
        &self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        phase_offset: f64,
        left: &mut [f32],
        right: &mut [f32],
    ) {
        debug_assert_eq!(left.len(), right.len());
        let omega_l = TAU * carrier_hz;
        let omega_r = TAU * (carrier_hz + beat_hz);
        let dt = self.inv_sr;

        let amp_f32 = amplitude;
        let d_phase_l = omega_l * dt;
        let d_phase_r = omega_r * dt;
        let mut phase_l = phase_offset.rem_euclid(TAU);
        let mut phase_r = phase_offset.rem_euclid(TAU);
        let lut_factor = SIN_LUT_SIZE as f64 / TAU;

        for (l, r) in left.iter_mut().zip(right.iter_mut()) {
            let idx_f_l = phase_l * lut_factor;
            let idx_l = (idx_f_l as usize).min(SIN_LUT_SIZE - 1);
            let frac_l = (idx_f_l - idx_l as f64) as f32;
            let v1_l = SIN_LUT[idx_l];
            let v2_l = SIN_LUT[idx_l + 1];
            *l += amp_f32 * (v1_l + (v2_l - v1_l) * frac_l);

            let idx_f_r = phase_r * lut_factor;
            let idx_r = (idx_f_r as usize).min(SIN_LUT_SIZE - 1);
            let frac_r = (idx_f_r - idx_r as f64) as f32;
            let v1_r = SIN_LUT[idx_r];
            let v2_r = SIN_LUT[idx_r + 1];
            *r += amp_f32 * (v1_r + (v2_r - v1_r) * frac_r);

            phase_l += d_phase_l;
            if phase_l >= TAU { phase_l -= TAU; }
            phase_r += d_phase_r;
            if phase_r >= TAU { phase_r -= TAU; }
        }
    }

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
        let amp = amplitude as f64;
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

#[derive(Debug, Clone, Copy)]
pub enum ChirpMode {
    Linear,
    Sinusoidal,
}

impl BinauralGenerator {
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
        let amp = amplitude as f64;
        let dt = self.inv_sr;

        let mut phase_l = 0.0f64;
        let mut phase_r = 0.0f64;

        for i in 0..num_samples {
            let t = i as f64 * dt;
            let chirp_phase = t / chirp_period_s;

            let instantaneous_beat = match chirp_mode {
                ChirpMode::Linear => {
                    let frac = (chirp_phase % 1.0) * 2.0 - 1.0;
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
    fn beat_frequency_present() {
        let bg = BinauralGenerator::default();
        let (l, r) = bg.generate(400.0, 10.0, 1.0, 0.0, 44100);
        let diff: Vec<f32> = l.iter().zip(r.iter()).map(|(a, b)| a - b).collect();
        let crossings: usize = diff
            .windows(2)
            .filter(|w| w[0].signum() != w[1].signum())
            .count();
        assert!(crossings > 10);
    }
}
