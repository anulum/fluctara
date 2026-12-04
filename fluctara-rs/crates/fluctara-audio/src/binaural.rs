// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Binaural

//! Binaural beat generator.

use crate::DEFAULT_SAMPLE_RATE;
use crate::SIN_LUT;
use crate::studio_stream::LinearParameterRamp;
use std::f64::consts::TAU;

/// Per-sample linear parameter ramps that drive a smoothed binaural block.
///
/// The three ramps advance together, one step per output frame, so carrier, beat and gain
/// glide in lockstep between blocks.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct BinauralParameterRamps {
    /// Left-ear carrier frequency in hertz.
    pub carrier_hz: LinearParameterRamp,
    /// Right-ear offset (beat) frequency in hertz.
    pub beat_hz: LinearParameterRamp,
    /// Linear output amplitude.
    pub amplitude: LinearParameterRamp,
}

/// Fixed-clock stereo oscillator using wrapping 32-bit phase accumulators.
///
/// Left frequency is `carrier_hz`; right is `carrier_hz + beat_hz`. Calls start
/// from their supplied phase rather than retaining an internal oscillator clock.
pub struct BinauralGenerator {
    sample_rate: u32,
    inv_sr: f64,
}

impl BinauralGenerator {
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

    /// Add a binaural pair to caller-owned planar buffers from `phase_offset` radians.
    ///
    /// Frequencies are hertz and amplitude is an unchecked linear multiplier.
    /// This **adds** to existing samples; clear both slices for a fresh render.
    /// Supply finite nonnegative frequencies below Nyquist and finite levels;
    /// frequency-to-phase integer casts do not validate physical ranges.
    ///
    /// # Panics
    /// Debug builds require equal lengths. Release builds visit only the shorter
    /// slice and leave the unmatched tail unchanged.
    ///
    /// # Example
    /// ```
    /// use fluctara_audio::BinauralGenerator;
    /// let generator = BinauralGenerator::new(48_000);
    /// let mut left = vec![0.0; 480];
    /// let mut right = vec![0.0; 480];
    /// generator.generate_into(220.0, 6.0, 0.1, 0.0, &mut left, &mut right);
    /// let once = left.clone();
    /// generator.generate_into(220.0, 6.0, 0.1, 0.0, &mut left, &mut right);
    /// assert!(left.iter().zip(once).all(|(sum, single)| *sum == 2.0 * single));
    /// ```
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
        let sr = self.sample_rate as f64;
        let scale = 4294967296.0; // 2^32

        let d_phase_l = (carrier_hz / sr * scale) as u32;
        let d_phase_r = ((carrier_hz + beat_hz) / sr * scale) as u32;

        let mut phase_l = (phase_offset.rem_euclid(TAU) / TAU * scale) as u32;
        let mut phase_r = phase_l; // same offset for both initially

        let amp_f32 = amplitude;

        for (l, r) in left.iter_mut().zip(right.iter_mut()) {
            // Left
            let idx_l = (phase_l >> 19) as usize;
            let frac_bits_l = (phase_l & 0x7FFFF) as f32;
            *l += amp_f32 * (SIN_LUT[idx_l * 2] + SIN_LUT[idx_l * 2 + 1] * frac_bits_l);

            let idx_r = (phase_r >> 19) as usize;
            let frac_bits_r = (phase_r & 0x7FFFF) as f32;
            *r += amp_f32 * (SIN_LUT[idx_r * 2] + SIN_LUT[idx_r * 2 + 1] * frac_bits_r);

            phase_l = phase_l.wrapping_add(d_phase_l);
            phase_r = phase_r.wrapping_add(d_phase_r);
        }
    }

    /// Render a binaural block continuing from and updating caller-held 32-bit phases.
    ///
    /// Unlike [`Self::generate_into`], this replaces `left` and `right` and advances
    /// `phase_l` and `phase_r` in place so consecutive blocks join without phase jumps
    /// even when `carrier_hz` or `beat_hz` changes between blocks.
    #[allow(clippy::too_many_arguments)]
    pub fn generate_into_stateful(
        &self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        phase_l: &mut u32,
        phase_r: &mut u32,
        left: &mut [f32],
        right: &mut [f32],
    ) {
        debug_assert_eq!(left.len(), right.len());
        let sr = self.sample_rate as f64;
        let scale = 4294967296.0;

        let d_phase_l = (carrier_hz / sr * scale) as u32;
        let d_phase_r = ((carrier_hz + beat_hz) / sr * scale) as u32;

        let mut pl = *phase_l;
        let mut pr = *phase_r;

        for (l, r) in left.iter_mut().zip(right.iter_mut()) {
            let idx_l = (pl >> 19) as usize;
            let frac_bits_l = (pl & 0x7FFFF) as f32;
            *l = amplitude * (SIN_LUT[idx_l * 2] + SIN_LUT[idx_l * 2 + 1] * frac_bits_l);

            let idx_r = (pr >> 19) as usize;
            let frac_bits_r = (pr & 0x7FFFF) as f32;
            *r = amplitude * (SIN_LUT[idx_r * 2] + SIN_LUT[idx_r * 2 + 1] * frac_bits_r);

            pl = pl.wrapping_add(d_phase_l);
            pr = pr.wrapping_add(d_phase_r);
        }
        *phase_l = pl;
        *phase_r = pr;
    }

    /// Render a phase-continuous binaural block with per-sample smoothed carrier, beat, and gain.
    ///
    /// When all ramps have zero remaining frames, every sample uses the exact same arithmetic
    /// as [`Self::generate_into_stateful`]. When a ramp is active, amplitude and carrier/beat
    /// increments glide linearly per sample so block-to-block parameter changes emit no click.
    pub fn generate_into_stateful_smoothed(
        &self,
        ramps: &mut BinauralParameterRamps,
        phase_l: &mut u32,
        phase_r: &mut u32,
        left: &mut [f32],
        right: &mut [f32],
    ) {
        debug_assert_eq!(left.len(), right.len());
        let sr = self.sample_rate as f64;
        let scale = 4294967296.0;
        let mut pl = *phase_l;
        let mut pr = *phase_r;
        for (l, r) in left.iter_mut().zip(right.iter_mut()) {
            let c_hz = ramps.carrier_hz.next_sample();
            let b_hz = ramps.beat_hz.next_sample();
            let amp = ramps.amplitude.next_sample() as f32;
            let idx_l = (pl >> 19) as usize;
            let frac_bits_l = (pl & 0x7FFFF) as f32;
            *l = amp * (SIN_LUT[idx_l * 2] + SIN_LUT[idx_l * 2 + 1] * frac_bits_l);

            let idx_r = (pr >> 19) as usize;
            let frac_bits_r = (pr & 0x7FFFF) as f32;
            *r = amp * (SIN_LUT[idx_r * 2] + SIN_LUT[idx_r * 2 + 1] * frac_bits_r);

            pl = pl.wrapping_add((c_hz / sr * scale) as u32);
            pr = pr.wrapping_add(((c_hz + b_hz) / sr * scale) as u32);
        }
        *phase_l = pl;
        *phase_r = pr;
    }

    /// A binaural beat of `num_samples` samples whose level follows `chaos_engine` by
    /// `chaos_intensity`, starting at sample zero.
    /// The engine advances once per output frame. Level is multiplied by
    /// `max(0, 1 + chaos_intensity * (0.5x + 0.3y + 0.2z) / 20)` and is not
    /// peak-limited. All frequencies are hertz and phase is radians.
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
        self.generate_chaos_modulated_from(
            carrier_hz,
            beat_hz,
            amplitude,
            phase_offset,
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
    /// Samples `start..start + num_samples` of a chaos-modulated binaural beat.
    ///
    /// The oscillator phases are those the beat has reached at sample `start`, and the chaos
    /// engine continues from its current state, so consecutive blocks with the same engine
    /// equal one long render.
    /// The supplied engine must already correspond to `start`: this method
    /// advances oscillator phase but does not fast-forward the attractor.
    /// It allocates two `num_samples` buffers and applies no peak limiter.
    pub fn generate_chaos_modulated_from(
        &self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        phase_offset: f64,
        chaos_engine: &mut crate::chaos::ChaosEngine,
        chaos_intensity: f32,
        start: usize,
        num_samples: usize,
    ) -> (Vec<f32>, Vec<f32>) {
        let mut left = vec![0.0f32; num_samples];
        let mut right = vec![0.0f32; num_samples];
        let sr = self.sample_rate as f64;
        let scale = 4294967296.0;

        let d_phase_l = (carrier_hz / sr * scale) as u32;
        let d_phase_r = ((carrier_hz + beat_hz) / sr * scale) as u32;

        let phase_0 =
            (phase_offset.rem_euclid(std::f64::consts::TAU) / std::f64::consts::TAU * scale) as u32;
        // Accumulating `start` wrapping additions of an increment is `start × increment` mod 2^32.
        let mut phase_l =
            phase_0.wrapping_add((start as u64).wrapping_mul(d_phase_l as u64) as u32);
        let mut phase_r =
            phase_0.wrapping_add((start as u64).wrapping_mul(d_phase_r as u64) as u32);
        let amp = amplitude as f64;
        let intensity = chaos_intensity as f64;

        for i in 0..num_samples {
            let p = chaos_engine.step();
            let chaos_val = 0.5 * p.x + 0.3 * p.y + 0.2 * p.z;
            let mod_amp = (amp * (1.0 + intensity * (chaos_val / 20.0)).max(0.0)) as f32;

            let idx_l = (phase_l >> 19) as usize;
            let frac_l = (phase_l & 0x7FFFF) as f32;
            left[i] = mod_amp * (SIN_LUT[idx_l * 2] + SIN_LUT[idx_l * 2 + 1] * frac_l);

            let idx_r = (phase_r >> 19) as usize;
            let frac_r = (phase_r & 0x7FFFF) as f32;
            right[i] = mod_amp * (SIN_LUT[idx_r * 2] + SIN_LUT[idx_r * 2 + 1] * frac_r);

            phase_l = phase_l.wrapping_add(d_phase_l);
            phase_r = phase_r.wrapping_add(d_phase_r);
        }
        (left, right)
    }

    /// Allocate two zeroed `num_samples` buffers and render a fresh binaural pair.
    ///
    /// Uses [`Self::generate_into`] with frequencies in hertz, linear amplitude
    /// and phase in radians; its unchecked input requirements still apply.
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
/// Shape of the periodic beat-frequency excursion used by the chirped renderer.
pub enum ChirpMode {
    /// Ramp from minus to plus the depth each period, resetting discontinuously.
    Linear,
    /// Smooth sine excursion of the configured depth about the centre beat.
    Sinusoidal,
}

impl BinauralGenerator {
    #[allow(clippy::too_many_arguments)]
    /// Allocate a chirped stereo pair using integrated floating-point phases.
    ///
    /// Carrier, beat and depth are hertz; period is seconds and amplitude is
    /// linear. The instantaneous right-ear offset is floored at 0.1 Hz. Phases
    /// begin at zero and advance before the first output sample. Unlike the
    /// fixed-beat path, this uses standard sine rather than the lookup table.
    /// Callers must provide a finite positive period, finite levels and valid
    /// sub-Nyquist frequencies; these conditions are not checked here.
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
    use crate::chaos::{AttractorType, ChaosEngine};

    #[test]
    fn chaos_modulated_blocks_equal_one_render() {
        let bg = BinauralGenerator::new(48_000);
        let mut whole_engine = ChaosEngine::new(AttractorType::Lorenz, 0.01);
        let (left, right) =
            bg.generate_chaos_modulated(432.0, 6.5, 0.8, 1.3, &mut whole_engine, 0.7, 10_007);
        let mut block_engine = ChaosEngine::new(AttractorType::Lorenz, 0.01);
        let mut block_left = Vec::new();
        let mut block_right = Vec::new();
        for (start, stop) in [(0usize, 4_096usize), (4_096, 8_192), (8_192, 10_007)] {
            let (l, r) = bg.generate_chaos_modulated_from(
                432.0,
                6.5,
                0.8,
                1.3,
                &mut block_engine,
                0.7,
                start,
                stop - start,
            );
            block_left.extend(l);
            block_right.extend(r);
        }
        assert_eq!(left, block_left);
        assert_eq!(right, block_right);
    }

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
        let bg = BinauralGenerator::default();
        let (l, r) = bg.generate(400.0, 10.0, 1.0, 0.0, 44100);
        let diff: Vec<f32> = l.iter().zip(r.iter()).map(|(a, b)| a - b).collect();
        let crossings: usize = diff
            .windows(2)
            .filter(|w| w[0].signum() != w[1].signum())
            .count();
        assert!(crossings > 10);
    }

    #[test]
    fn stateful_blocks_equal_continuous_render_and_stay_continuous_on_carrier_change() {
        let bg = BinauralGenerator::new(48_000);
        let (whole_l, whole_r) = bg.generate(257.3, 7.83, 0.75, 0.0, 2_005);
        let mut phase_l = 0u32;
        let mut phase_r = 0u32;
        let mut joined_l = Vec::new();
        let mut joined_r = Vec::new();
        for count in [128usize, 513, 1_364] {
            let mut l = vec![0.0f32; count];
            let mut r = vec![0.0f32; count];
            bg.generate_into_stateful(
                257.3,
                7.83,
                0.75,
                &mut phase_l,
                &mut phase_r,
                &mut l,
                &mut r,
            );
            joined_l.extend(l);
            joined_r.extend(r);
        }
        assert_eq!(joined_l, whole_l);
        assert_eq!(joined_r, whole_r);

        let last_l = *joined_l.last().unwrap();
        let mut next_l = vec![0.0f32; 64];
        let mut next_r = vec![0.0f32; 64];
        bg.generate_into_stateful(
            310.0,
            10.0,
            0.75,
            &mut phase_l,
            &mut phase_r,
            &mut next_l,
            &mut next_r,
        );
        let max_step = (TAU * 310.0 / 48_000.0) as f32 * 0.75 + 0.01;
        assert!((next_l[0] - last_l).abs() <= max_step);
    }

    #[test]
    fn stateful_smoothed_ramps_amplitude_and_matches_unsmoothed_when_settled() {
        let bg = BinauralGenerator::new(48_000);
        let mut ramps = BinauralParameterRamps {
            carrier_hz: LinearParameterRamp::new(200.0),
            beat_hz: LinearParameterRamp::new(10.0),
            amplitude: LinearParameterRamp::new(0.1),
        };
        let mut pl = (0.25_f64 * 4294967296.0) as u32; // sin = 1.0 peak
        let mut pr = pl;
        let mut pre_l = [0.0f32; 1];
        let mut pre_r = [0.0f32; 1];
        bg.generate_into_stateful_smoothed(&mut ramps, &mut pl, &mut pr, &mut pre_l, &mut pre_r);
        let ramp = crate::studio_parameter_ramp_frames(48_000);
        ramps.amplitude.set_target(0.9, ramp);
        ramps.carrier_hz.set_target(240.0, ramp);
        let mut out_l = vec![0.0f32; ramp + 256];
        let mut out_r = vec![0.0f32; ramp + 256];
        bg.generate_into_stateful_smoothed(&mut ramps, &mut pl, &mut pr, &mut out_l, &mut out_r);
        let bound = ((TAU * 250.0 / 48_000.0) * 0.9 + (0.8 / ramp as f64)) as f32 + 1e-3;
        assert!((out_l[0] - pre_l[0]).abs() <= bound);
        assert_eq!(ramps.amplitude.remaining(), 0);
        // Once settled, smoothed path is bit-exact identical to generate_into_stateful.
        let mut pl_ref = pl;
        let mut pr_ref = pr;
        let mut sm_l = [0.0f32; 128];
        let mut sm_r = [0.0f32; 128];
        let mut ref_l = [0.0f32; 128];
        let mut ref_r = [0.0f32; 128];
        bg.generate_into_stateful_smoothed(&mut ramps, &mut pl, &mut pr, &mut sm_l, &mut sm_r);
        bg.generate_into_stateful(
            240.0,
            10.0,
            0.9,
            &mut pl_ref,
            &mut pr_ref,
            &mut ref_l,
            &mut ref_r,
        );
        assert_eq!(sm_l, ref_l);
        assert_eq!(sm_r, ref_r);
    }
}
