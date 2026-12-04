// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Noise

//! Colored noise generators.
//!
//! - White: flat spectrum
//! - Pink (1/f): rate-scaled Paul Kellet 3-tap IIR filter
//! - Brown (1/f^2): 16 Hz leaky high-pass integrated white noise
//! - Blue-labelled: half-scaled first difference of white noise
//! - Violet-labelled: quarter-scaled second difference of white noise

pub use fluctara_dsp_core::NoiseColor;
use fluctara_dsp_core::NoiseCore;

/// Seeded noise stream retaining the random sequence and each colour's filter state.
///
/// Sequential calls continue the stream. Changing colour shares the RNG but
/// retains each filter's previous state; [`Self::reset`] replays construction.
pub struct NoiseGenerator {
    core: NoiseCore,
}

impl NoiseGenerator {
    /// Construct a deterministic stream at the default 44,100 Hz clock; zero seed uses a fixed nonzero fallback.
    pub fn new(seed: u64) -> Self {
        Self::with_sample_rate(seed, crate::DEFAULT_SAMPLE_RATE)
    }

    /// Construct a validated deterministic stream whose pink-noise poles are mapped to `sample_rate` Hz.
    ///
    /// # Errors
    /// Returns an error string when `sample_rate` is zero.
    pub fn try_with_sample_rate(seed: u64, sample_rate: u32) -> Result<Self, &'static str> {
        Ok(Self {
            core: NoiseCore::try_with_sample_rate(seed, sample_rate)?,
        })
    }

    /// Construct a deterministic stream whose pink-noise poles are mapped to `sample_rate` Hz.
    ///
    /// # Panics
    /// Panics when `sample_rate` is zero. Prefer [`Self::try_with_sample_rate`] at FFI boundaries.
    pub fn with_sample_rate(seed: u64, sample_rate: u32) -> Self {
        Self::try_with_sample_rate(seed, sample_rate).expect("sample_rate must be > 0")
    }

    /// Return the configured sample rate in hertz.
    pub fn sample_rate(&self) -> u32 {
        self.core.sample_rate()
    }

    /// Create with time-based seed.
    pub fn from_clock() -> Self {
        use std::time::SystemTime;
        let seed = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos() as u64;
        Self::new(seed)
    }

    /// Reset RNG and filter state to deterministic construction state.
    pub fn reset(&mut self) {
        self.core.reset_state();
    }

    /// Generate colored noise into pre-allocated buffer.
    /// Samples replace the slice and are multiplied by the unchecked linear
    /// `amplitude`. White, brown, blue and violet are bounded for finite levels;
    /// pink uses an approximate scale and does not guarantee a hard peak cap.
    pub fn generate_into(&mut self, color: NoiseColor, amplitude: f32, out: &mut [f32]) {
        self.core.generate_into(color, amplitude, out);
    }

    /// Generate colored noise, returning a new buffer.
    pub fn generate(&mut self, color: NoiseColor, amplitude: f32, num_samples: usize) -> Vec<f32> {
        let mut out = vec![0.0f32; num_samples];
        self.generate_into(color, amplitude, &mut out);
        out
    }
}

/// Add deterministic pink noise at `signal_rms * clamp(noise_ratio, 0.1, 0.8)`.
///
/// Returns the same number of samples as `signal`; empty input stays empty and
/// silence adds zero noise. Inputs must be finite. The output is not peak-limited.
/// This signal construction does not measure an optimal biological noise level
/// or demonstrate enhanced perception or stochastic resonance in a listener.
pub fn apply_stochastic_resonance(signal: &[f32], noise_ratio: f64, seed: u64) -> Vec<f32> {
    let ratio = noise_ratio.clamp(0.1, 0.8);

    // Compute signal RMS
    let rms = (signal.iter().map(|&s| (s as f64).powi(2)).sum::<f64>()
        / signal.len().max(1) as f64)
        .sqrt();

    let noise_amp = (rms * ratio) as f32;

    let mut ng = NoiseGenerator::new(seed);
    let mut result = signal.to_vec();
    let mut noise = vec![0.0f32; signal.len()];
    ng.generate_into(NoiseColor::Pink, noise_amp, &mut noise);
    for (r, n) in result.iter_mut().zip(noise.iter()) {
        *r += *n;
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn output_length() {
        let mut ng = NoiseGenerator::new(42);
        for color in [
            NoiseColor::White,
            NoiseColor::Pink,
            NoiseColor::Brown,
            NoiseColor::Blue,
            NoiseColor::Violet,
        ] {
            ng.reset();
            let buf = ng.generate(color, 1.0, 10000);
            assert_eq!(buf.len(), 10000, "{color:?}");
        }
    }

    #[test]
    fn white_noise_has_variance() {
        let mut ng = NoiseGenerator::new(42);
        let buf = ng.generate(NoiseColor::White, 1.0, 10000);
        let mean: f64 = buf.iter().map(|&s| s as f64).sum::<f64>() / buf.len() as f64;
        let var: f64 = buf
            .iter()
            .map(|&s| ((s as f64) - mean).powi(2))
            .sum::<f64>()
            / buf.len() as f64;
        assert!(var > 0.1, "white noise variance={var:.4}, expected >0.1");
    }

    #[test]
    fn white_noise_mean_near_zero() {
        let mut ng = NoiseGenerator::new(42);
        let buf = ng.generate(NoiseColor::White, 1.0, 100_000);
        let mean: f64 = buf.iter().map(|&s| s as f64).sum::<f64>() / buf.len() as f64;
        assert!(mean.abs() < 0.02, "white noise mean={mean:.4}, expected ~0");
    }

    #[test]
    fn pink_noise_bounded() {
        let mut ng = NoiseGenerator::new(42);
        let buf = ng.generate(NoiseColor::Pink, 1.0, 44100);
        let max = buf.iter().map(|s| s.abs()).fold(0.0f32, f32::max);
        assert!(max < 2.0, "pink noise max={max:.3}, expected <2.0");
    }

    #[test]
    fn brown_noise_bounded() {
        let mut ng = NoiseGenerator::new(42);
        let buf = ng.generate(NoiseColor::Brown, 1.0, 44100);
        assert!(buf.iter().all(|&s| s.abs() <= 1.0 + 1e-6));
    }

    #[test]
    fn amplitude_scaling() {
        let mut ng = NoiseGenerator::new(42);
        let buf_full = ng.generate(NoiseColor::White, 1.0, 10000);
        ng = NoiseGenerator::new(42);
        let buf_half = ng.generate(NoiseColor::White, 0.5, 10000);
        for (a, b) in buf_full.iter().zip(buf_half.iter()) {
            assert!((a * 0.5 - b).abs() < 1e-6);
        }
    }

    #[test]
    fn deterministic_with_same_seed() {
        let mut g1 = NoiseGenerator::new(123);
        let mut g2 = NoiseGenerator::new(123);
        let b1 = g1.generate(NoiseColor::Pink, 0.8, 1000);
        let b2 = g2.generate(NoiseColor::Pink, 0.8, 1000);
        assert_eq!(b1, b2);
    }

    #[test]
    fn chunked_generation_matches_one_continuous_render_for_every_color() {
        for color in [
            NoiseColor::White,
            NoiseColor::Pink,
            NoiseColor::Brown,
            NoiseColor::Blue,
            NoiseColor::Violet,
        ] {
            let mut chunked = NoiseGenerator::new(42);
            let mut chunks = chunked.generate(color, 0.3, 4_096);
            chunks.extend(chunked.generate(color, 0.3, 8_192));

            let mut whole = NoiseGenerator::new(42);
            assert_eq!(chunks, whole.generate(color, 0.3, 12_288), "{color:?}");
        }
    }

    #[test]
    fn reset_replays_rng_and_filter_state_exactly() {
        let mut generator = NoiseGenerator::new(73);
        let first = generator.generate(NoiseColor::Pink, 0.4, 8_192);
        let _advanced = generator.generate(NoiseColor::Pink, 0.4, 1_024);
        generator.reset();
        assert_eq!(first, generator.generate(NoiseColor::Pink, 0.4, 8_192));
    }

    #[test]
    fn different_seeds_differ() {
        let mut g1 = NoiseGenerator::new(111);
        let mut g2 = NoiseGenerator::new(222);
        let b1 = g1.generate(NoiseColor::White, 1.0, 100);
        let b2 = g2.generate(NoiseColor::White, 1.0, 100);
        assert_ne!(b1, b2);
    }

    #[test]
    fn stochastic_resonance_adds_noise() {
        let signal: Vec<f32> = (0..4410)
            .map(|i| 0.3 * (2.0 * std::f64::consts::PI * 10.0 * i as f64 / 44100.0).sin() as f32)
            .collect();
        let enhanced = apply_stochastic_resonance(&signal, 0.3, 42);
        assert_eq!(enhanced.len(), signal.len());
        // Enhanced should differ from original
        let diff_sum: f64 = signal
            .iter()
            .zip(enhanced.iter())
            .map(|(a, b)| (a - b).abs() as f64)
            .sum();
        assert!(
            diff_sum > 1.0,
            "stochastic resonance should add perceptible noise"
        );
    }

    #[test]
    fn stochastic_resonance_preserves_length() {
        let signal = vec![0.1f32; 1000];
        let result = apply_stochastic_resonance(&signal, 0.5, 99);
        assert_eq!(result.len(), 1000);
    }

    #[test]
    fn brown_is_smoother_than_white() {
        let mut ng = NoiseGenerator::new(42);
        let white = ng.generate(NoiseColor::White, 1.0, 10000);
        ng.reset();
        let brown = ng.generate(NoiseColor::Brown, 1.0, 10000);
        let avg_jump = |buf: &[f32]| -> f64 {
            buf.windows(2)
                .map(|w| (w[1] - w[0]).abs() as f64)
                .sum::<f64>()
                / (buf.len() - 1) as f64
        };
        assert!(
            avg_jump(&brown) < avg_jump(&white),
            "brown avg_jump={:.4} should be < white avg_jump={:.4}",
            avg_jump(&brown),
            avg_jump(&white)
        );
    }

    #[test]
    fn pink_noise_poles_adapt_between_44100_and_48000_hz() {
        let mut g_default = NoiseGenerator::new(77);
        let mut g_44k1 = NoiseGenerator::with_sample_rate(77, 44_100);
        let mut g_48k = NoiseGenerator::with_sample_rate(77, 48_000);
        let mut g_8k = NoiseGenerator::with_sample_rate(77, 8_000);
        assert_eq!(g_default.sample_rate(), 44_100);
        assert_eq!(g_48k.sample_rate(), 48_000);
        let b_default = g_default.generate(NoiseColor::Pink, 0.8, 4_096);
        let b_44k1 = g_44k1.generate(NoiseColor::Pink, 0.8, 4_096);
        let b_48k = g_48k.generate(NoiseColor::Pink, 0.8, 4_096);
        let b_8k = g_8k.generate(NoiseColor::Pink, 0.8, 4_096);
        assert_eq!(b_default, b_44k1);
        assert_ne!(b_44k1, b_48k);
        assert!(b_48k.iter().all(|s| s.is_finite() && s.abs() <= 0.8 + 1e-6));
        assert!(b_8k.iter().all(|s| s.is_finite() && s.abs() <= 0.8 + 1e-6));
    }
}
