// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Filters

//! Biquad IIR digital filters: lowpass, highpass, bandpass, notch.
//!
//! Standard second-order sections (SOS) using the Audio EQ Cookbook
//! (Robert Bristow-Johnson).

use std::f64::consts::PI;

/// Threshold below which internal filter delay states are flushed to zero to prevent
/// IEEE-754 subnormal CPU stalls during silence tails.
const DENORMAL_FLUSH_THRESHOLD: f64 = 1.0e-25;

#[inline]
fn flush_denormal(value: f64) -> f64 {
    if value.abs() < DENORMAL_FLUSH_THRESHOLD {
        0.0
    } else {
        value
    }
}

/// Response of one Audio EQ Cookbook second-order section.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum FilterType {
    /// Pass lower frequencies with unity DC gain.
    Lowpass,
    /// Pass higher frequencies with unity Nyquist gain.
    Highpass,
    /// Constant-peak-gain band-pass centred on the design frequency.
    Bandpass,
    /// Reject the design frequency with a notch response.
    Notch,
}

/// Second-order IIR filter in transposed direct form II.
///
/// Coefficients are divided by `a0` and two delay states persist between calls.
/// The transfer function is `(b0+b1*z⁻¹+b2*z⁻²)/(1+a1*z⁻¹+a2*z⁻²)`.
///
/// ```
/// use fluctara_signal::{BiquadFilter, FilterType};
/// let mut split = BiquadFilter::new(FilterType::Lowpass, 256.0, 10.0, 0.707);
/// let mut whole = split.clone();
/// let input = [1.0, 0.0, 0.0, 0.0];
/// let expected = whole.filter(&input);
/// let mut actual = split.filter(&input[..2]);
/// actual.extend(split.filter(&input[2..]));
/// assert_eq!(actual, expected);
/// split.reset();
/// assert_eq!(split.filter(&input), expected);
/// ```
#[derive(Debug, Clone)]
pub struct BiquadFilter {
    b0: f64,
    b1: f64,
    b2: f64,
    a1: f64,
    a2: f64,
    // State (direct form II transposed)
    z1: f64,
    z2: f64,
}

impl BiquadFilter {
    /// Construct a unity pass-through section with zero delay state.
    #[must_use]
    pub const fn identity() -> Self {
        Self {
            b0: 1.0,
            b1: 0.0,
            b2: 0.0,
            a1: 0.0,
            a2: 0.0,
            z1: 0.0,
            z2: 0.0,
        }
    }

    /// Validate parameters and design a stable second-order section with zero delay state.
    ///
    /// # Errors
    ///
    /// Returns an error string unless `sample_rate` is finite and positive, `freq` is finite
    /// and strictly inside `(0, 0.495 * sample_rate)`, and `q` is finite and strictly positive.
    pub fn try_new(
        filter_type: FilterType,
        sample_rate: f64,
        freq: f64,
        q: f64,
    ) -> Result<Self, String> {
        if !sample_rate.is_finite() || sample_rate <= 0.0 {
            return Err("sample_rate must be finite and positive".into());
        }
        if !freq.is_finite() || freq <= 0.0 || freq >= 0.495 * sample_rate {
            return Err("freq must be finite and strictly inside (0, 0.495 * sample_rate)".into());
        }
        if !q.is_finite() || q <= 0.0 {
            return Err("q must be finite and positive".into());
        }
        let w0 = 2.0 * PI * freq / sample_rate;
        let cos_w0 = w0.cos();
        let sin_w0 = w0.sin();
        let alpha = sin_w0 / (2.0 * q);
        let a0 = 1.0 + alpha;
        if !a0.is_finite() || a0 <= 0.0 {
            return Err("filter denominator a0 must be finite and positive".into());
        }

        let (b0, b1, b2, a1, a2) = match filter_type {
            FilterType::Lowpass => {
                let b1 = 1.0 - cos_w0;
                let b0 = b1 / 2.0;
                let b2 = b0;
                (b0, b1, b2, -2.0 * cos_w0, 1.0 - alpha)
            }
            FilterType::Highpass => {
                let b1 = -(1.0 + cos_w0);
                let b0 = (1.0 + cos_w0) / 2.0;
                let b2 = b0;
                (b0, b1, b2, -2.0 * cos_w0, 1.0 - alpha)
            }
            FilterType::Bandpass => (alpha, 0.0, -alpha, -2.0 * cos_w0, 1.0 - alpha),
            FilterType::Notch => (1.0, -2.0 * cos_w0, 1.0, -2.0 * cos_w0, 1.0 - alpha),
        };

        Ok(Self {
            b0: b0 / a0,
            b1: b1 / a0,
            b2: b2 / a0,
            a1: a1 / a0,
            a2: a2 / a0,
            z1: 0.0,
            z2: 0.0,
        })
    }

    /// Design a section with zero initial delay state.
    ///
    /// Rate and cutoff/centre `freq` are Hz; `q` is dimensionless.
    /// Returns [`Self::identity`] when parameters fail stability validation
    /// (`sample_rate <= 0`, `freq` outside `(0, 0.495 * sample_rate)`, or `q <= 0` / non-finite).
    /// Prefer [`Self::try_new`] when explicit error reporting is required.
    pub fn new(filter_type: FilterType, sample_rate: f64, freq: f64, q: f64) -> Self {
        Self::try_new(filter_type, sample_rate, freq, q).unwrap_or_else(|_| Self::identity())
    }

    /// Filter one sample and advance both delay states; output retains input units.
    ///
    /// Flushes subnormal delay states below `1e-25` to zero and resets internal state
    /// to zero on non-finite inputs so one corrupted sample cannot permanently poison the filter.
    pub fn process_sample(&mut self, input: f64) -> f64 {
        if !input.is_finite() {
            self.reset();
            return 0.0;
        }
        let output = self.b0 * input + self.z1;
        let next_z1 = self.b1 * input - self.a1 * output + self.z2;
        let next_z2 = self.b2 * input - self.a2 * output;
        if !output.is_finite() || !next_z1.is_finite() || !next_z2.is_finite() {
            self.reset();
            return 0.0;
        }
        self.z1 = flush_denormal(next_z1);
        self.z2 = flush_denormal(next_z2);
        output
    }

    /// Replace samples in order, retaining filter state across buffers; empty input is a no-op.
    pub fn process_buffer(&mut self, buffer: &mut [f64]) {
        for sample in buffer.iter_mut() {
            *sample = self.process_sample(*sample);
        }
    }

    /// Allocate equal-length filtered output and advance existing state; input is unchanged.
    pub fn filter(&mut self, input: &[f64]) -> Vec<f64> {
        input.iter().map(|&s| self.process_sample(s)).collect()
    }

    /// Clear both delay states without redesigning coefficients.
    pub fn reset(&mut self) {
        self.z1 = 0.0;
        self.z2 = 0.0;
    }
}

/// Butterworth Q for a maximally-flat second-order section (1/√2).
const BUTTERWORTH_Q: f64 = std::f64::consts::FRAC_1_SQRT_2;

/// Cascade of a second-order high-pass then second-order low-pass.
///
/// Both sections use `Q=1/√2`. The combined response is the product of the
/// sections, so its two edges are not guaranteed exact −3 dB points.
/// Forward/backward processing squares the amplitude response; it is not an
/// unbiased amplitude estimator or a full Gustafsson initial-state solver.
#[derive(Debug, Clone)]
pub struct ButterworthBandpass {
    highpass: BiquadFilter,
    lowpass: BiquadFilter,
    sample_rate: f64,
    low_hz: f64,
}

impl ButterworthBandpass {
    /// Maximum reflection pad length per end in [`Self::filtfilt`].
    const MAX_FILTFILT_PAD: usize = 2048;

    /// Validate parameters and create zero-state high-pass + low-pass Butterworth sections.
    ///
    /// # Errors
    ///
    /// Returns an error string unless `sample_rate` is finite and positive, and
    /// `0 < low_hz < high_hz < 0.495 * sample_rate`.
    pub fn try_new(sample_rate: f64, low_hz: f64, high_hz: f64) -> Result<Self, String> {
        if !sample_rate.is_finite() || sample_rate <= 0.0 {
            return Err("sample_rate must be finite and positive".into());
        }
        if !low_hz.is_finite() || !high_hz.is_finite() || low_hz >= high_hz {
            return Err("bandpass requires finite 0 < low_hz < high_hz".into());
        }
        let max_edge = sample_rate * 0.495;
        let high = high_hz.min(max_edge * (1.0 - 1.0e-9));
        Ok(Self {
            highpass: BiquadFilter::try_new(
                FilterType::Highpass,
                sample_rate,
                low_hz,
                BUTTERWORTH_Q,
            )?,
            lowpass: BiquadFilter::try_new(FilterType::Lowpass, sample_rate, high, BUTTERWORTH_Q)?,
            sample_rate,
            low_hz,
        })
    }

    /// Create zero-state sections from Hz-valued rate and edges.
    ///
    /// The upper edge is limited strictly below `0.495 * sample_rate`. Invalid parameters
    /// degrade safely to unity pass-through sections via [`BiquadFilter::new`].
    pub fn new(sample_rate: f64, low_hz: f64, high_hz: f64) -> Self {
        let high = high_hz.min(sample_rate * 0.494_999);
        Self {
            highpass: BiquadFilter::new(FilterType::Highpass, sample_rate, low_hz, BUTTERWORTH_Q),
            lowpass: BiquadFilter::new(FilterType::Lowpass, sample_rate, high, BUTTERWORTH_Q),
            sample_rate,
            low_hz,
        }
    }

    /// Reset both sections to zero state.
    pub fn reset(&mut self) {
        self.highpass.reset();
        self.lowpass.reset();
    }

    /// Allocate one forward cascade pass, retaining both section states.
    ///
    /// Input units and length are preserved; the IIR response has phase lag.
    pub fn filter(&mut self, input: &[f64]) -> Vec<f64> {
        let hp = self.highpass.filter(input);
        self.lowpass.filter(&hp)
    }

    /// Apply forward/backward filtering with cutoff-aware reflected endpoint padding.
    ///
    /// For length at least two, pad each end by
    /// `min(max(15, min(ceil(2 * sample_rate / low_hz), 2048)), N - 1)` samples
    /// (covering two cycles of the low-frequency cutoff within the cap), reset
    /// before each pass, reverse between passes, and return the original-length
    /// centre slice. This cancels steady-state phase while squaring the amplitude
    /// response; finite-window edge transients remain when the input is shorter
    /// than the cutoff settling length. State after return is that of the reversed
    /// padded pass, not a continuation of the input's forward pass. Empty or
    /// one-sample inputs use a forward pass without resetting.
    ///
    /// ```
    /// use fluctara_signal::ButterworthBandpass;
    /// let mut filter = ButterworthBandpass::new(4.0, 0.15, 0.40);
    /// let signal: Vec<_> = (0..256)
    ///     .map(|i| (std::f64::consts::TAU * 0.25 * i as f64 / 4.0).sin())
    ///     .collect();
    /// let once = filter.filtfilt(&signal);
    /// let twice = filter.filtfilt(&signal);
    /// assert_eq!(once.len(), signal.len());
    /// assert_eq!(once, twice); // Each multi-sample call resets before both passes.
    /// ```
    pub fn filtfilt(&mut self, input: &[f64]) -> Vec<f64> {
        let n = input.len();
        // Reflection pad on each end to absorb the start-up transient: at least 3×5
        // samples (4th-order cascade), scaling to ~2 periods of the low-frequency cutoff
        // (capped at MAX_FILTFILT_PAD and n - 1).
        let cutoff_pad = if self.sample_rate.is_finite()
            && self.sample_rate > 0.0
            && self.low_hz.is_finite()
            && self.low_hz > 0.0
        {
            (2.0 * self.sample_rate / self.low_hz)
                .min(Self::MAX_FILTFILT_PAD as f64)
                .ceil() as usize
        } else {
            0
        };
        let pad = (3 * 5).max(cutoff_pad).min(n.saturating_sub(1));
        if pad == 0 {
            return self.filter(input);
        }
        let mut padded = Vec::with_capacity(n + 2 * pad);
        for i in (1..=pad).rev() {
            padded.push(2.0 * input[0] - input[i]);
        }
        padded.extend_from_slice(input);
        for i in 1..=pad {
            padded.push(2.0 * input[n - 1] - input[n - 1 - i]);
        }

        self.reset();
        let forward = self.filter(&padded);
        let mut reversed: Vec<f64> = forward.into_iter().rev().collect();
        self.reset();
        let back = self.filter(&reversed);
        reversed = back.into_iter().rev().collect();

        reversed[pad..pad + n].to_vec()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_lowpass_attenuates_high_freq() {
        let sr = 256.0;
        let mut lp = BiquadFilter::new(FilterType::Lowpass, sr, 10.0, 0.707);

        // 5 Hz signal (below cutoff) → passes through
        let low: Vec<f64> = (0..256)
            .map(|i| (2.0 * PI * 5.0 * i as f64 / sr).sin())
            .collect();
        let filtered_low = lp.filter(&low);
        let power_low: f64 = filtered_low.iter().map(|x| x * x).sum::<f64>();

        lp.reset();

        // 50 Hz signal (above cutoff) → attenuated
        let high: Vec<f64> = (0..256)
            .map(|i| (2.0 * PI * 50.0 * i as f64 / sr).sin())
            .collect();
        let filtered_high = lp.filter(&high);
        let power_high: f64 = filtered_high.iter().map(|x| x * x).sum::<f64>();

        assert!(
            power_low > power_high * 5.0,
            "lowpass should pass 5Hz more than 50Hz"
        );
    }

    #[test]
    fn test_highpass_attenuates_low_freq() {
        let sr = 256.0;
        let mut hp = BiquadFilter::new(FilterType::Highpass, sr, 20.0, 0.707);

        let low: Vec<f64> = (0..256)
            .map(|i| (2.0 * PI * 2.0 * i as f64 / sr).sin())
            .collect();
        let filtered_low = hp.filter(&low);
        let power_low: f64 = filtered_low.iter().map(|x| x * x).sum::<f64>();

        hp.reset();

        let high: Vec<f64> = (0..256)
            .map(|i| (2.0 * PI * 50.0 * i as f64 / sr).sin())
            .collect();
        let filtered_high = hp.filter(&high);
        let power_high: f64 = filtered_high.iter().map(|x| x * x).sum::<f64>();

        assert!(
            power_high > power_low * 3.0,
            "highpass should pass 50Hz more than 2Hz"
        );
    }

    #[test]
    fn test_notch_rejects_target() {
        let sr = 256.0;
        let notch_freq = 50.0;
        let mut notch = BiquadFilter::new(FilterType::Notch, sr, notch_freq, 10.0);

        let target: Vec<f64> = (0..512)
            .map(|i| (2.0 * PI * notch_freq * i as f64 / sr).sin())
            .collect();
        let filtered = notch.filter(&target);
        // Skip transient (first 100 samples)
        let power_in: f64 = target[100..].iter().map(|x| x * x).sum::<f64>();
        let power_out: f64 = filtered[100..].iter().map(|x| x * x).sum::<f64>();

        assert!(
            power_out < power_in * 0.2,
            "notch should reject target freq"
        );
    }

    #[test]
    fn test_bandpass_passes_center() {
        let sr = 256.0;
        let mut bp = BiquadFilter::new(FilterType::Bandpass, sr, 10.0, 2.0);

        let center: Vec<f64> = (0..512)
            .map(|i| (2.0 * PI * 10.0 * i as f64 / sr).sin())
            .collect();
        let filtered = bp.filter(&center);
        let power_out: f64 = filtered[100..].iter().map(|x| x * x).sum::<f64>();
        assert!(power_out > 0.0);
    }

    #[test]
    fn test_filter_reset() {
        let mut f = BiquadFilter::new(FilterType::Lowpass, 256.0, 10.0, 0.707);
        f.process_sample(1.0);
        assert!(f.z1 != 0.0 || f.z2 != 0.0);
        f.reset();
        assert_eq!(f.z1, 0.0);
        assert_eq!(f.z2, 0.0);
    }

    fn tone(sr: f64, hz: f64, n: usize) -> Vec<f64> {
        (0..n)
            .map(|i| (2.0 * PI * hz * i as f64 / sr).sin())
            .collect()
    }

    fn power(x: &[f64]) -> f64 {
        // Skip the settling transient before measuring band power.
        x[x.len() / 4..].iter().map(|v| v * v).sum::<f64>()
    }

    #[test]
    fn butterworth_bandpass_passes_centre_rejects_out_of_band() {
        let sr = 4.0;
        // Band 0.15–0.40 Hz: 0.25 Hz is inside, 0.05 Hz and 1.0 Hz are outside.
        let inside = ButterworthBandpass::new(sr, 0.15, 0.40).filtfilt(&tone(sr, 0.25, 1024));
        let below = ButterworthBandpass::new(sr, 0.15, 0.40).filtfilt(&tone(sr, 0.05, 1024));
        let above = ButterworthBandpass::new(sr, 0.15, 0.40).filtfilt(&tone(sr, 1.0, 1024));
        let (p_in, p_below, p_above) = (power(&inside), power(&below), power(&above));
        assert!(p_in > 8.0 * p_below, "in-band {p_in} vs below {p_below}");
        assert!(p_in > 8.0 * p_above, "in-band {p_in} vs above {p_above}");
    }

    #[test]
    fn butterworth_bandpass_filtfilt_is_zero_phase() {
        // A zero-phase filter leaves an in-band tone's peaks aligned with the
        // input (no time lag): the cross-correlation at lag 0 is near maximal.
        let sr = 4.0;
        let x = tone(sr, 0.25, 512);
        let y = ButterworthBandpass::new(sr, 0.15, 0.40).filtfilt(&x);
        let mid = 128..384; // steady-state window
        let dot: f64 = mid.clone().map(|i| x[i] * y[i]).sum();
        let nx: f64 = mid.clone().map(|i| x[i] * x[i]).sum::<f64>().sqrt();
        let ny: f64 = mid.map(|i| y[i] * y[i]).sum::<f64>().sqrt();
        let corr = dot / (nx * ny);
        assert!(corr > 0.95, "zero-phase alignment expected, got {corr}");
    }

    #[test]
    fn butterworth_bandpass_short_signal_falls_back_to_forward() {
        // Shorter than the reflection pad: must not panic, returns same length.
        let sr = 4.0;
        let out = ButterworthBandpass::new(sr, 0.15, 0.40).filtfilt(&[1.0]);
        assert_eq!(out.len(), 1);
    }

    #[test]
    fn biquad_validates_poles_flushes_denormals_and_recovers_from_nan() {
        assert!(BiquadFilter::try_new(FilterType::Lowpass, 0.0, 10.0, 0.707).is_err());
        assert!(BiquadFilter::try_new(FilterType::Lowpass, 48_000.0, 0.0, 0.707).is_err());
        assert!(BiquadFilter::try_new(FilterType::Lowpass, 48_000.0, 23_800.0, 0.707).is_err());
        assert!(BiquadFilter::try_new(FilterType::Lowpass, 48_000.0, 1_000.0, 0.0).is_err());
        assert!(BiquadFilter::try_new(FilterType::Lowpass, 48_000.0, 1_000.0, -0.5).is_err());
        assert!(BiquadFilter::try_new(FilterType::Lowpass, 48_000.0, f64::NAN, 0.707).is_err());

        // Infallible new() falls back to stable unity pass-through instead of exploding poles.
        let mut fallback = BiquadFilter::new(FilterType::Lowpass, 48_000.0, 1_000.0, -0.5);
        assert_eq!(fallback.process_sample(1.0), 1.0);
        assert_eq!(fallback.process_sample(0.0), 0.0);

        // Denormal flush prevents subnormal state stalls.
        let mut f = BiquadFilter::new(FilterType::Lowpass, 48_000.0, 1_000.0, 0.707);
        let _ = f.process_sample(1.0);
        for _ in 0..200_000 {
            let _ = f.process_sample(0.0);
            assert!(f.z1 == 0.0 || f.z1.abs() >= DENORMAL_FLUSH_THRESHOLD);
            assert!(f.z2 == 0.0 || f.z2.abs() >= DENORMAL_FLUSH_THRESHOLD);
        }
        assert_eq!(f.z1, 0.0);
        assert_eq!(f.z2, 0.0);

        // Non-finite inputs reset internal delay states cleanly instead of permanent NaN poisoning.
        assert_eq!(f.process_sample(f64::NAN), 0.0);
        assert_eq!(f.process_sample(f64::INFINITY), 0.0);
        let next = f.process_sample(1.0);
        assert!(next.is_finite() && next > 0.0);
    }

    #[test]
    fn butterworth_filtfilt_cutoff_aware_pad_suppresses_low_freq_edge_transient() {
        // Odd reflection around x[0] is exact for C + sin(2*pi*f*t). With only a 6-sample pad
        // at 4 Hz (< 1/4 cycle of the 0.15 Hz high-pass cutoff), the zero-state start-up
        // transient swamps the first period (rel_err > 14.0 with DC=100, and 0.0425 even at
        // DC=0). Cutoff-aware padding (~2 cycles = 54 samples) suppresses both below 1% / 0.1%.
        let sr = 4.0;
        let n = 512;
        for (dc_offset, max_rel_err) in [(0.0_f64, 0.001_f64), (100.0_f64, 0.02_f64)] {
            let x: Vec<f64> = (0..n)
                .map(|i| dc_offset + (2.0 * PI * 0.25 * i as f64 / sr).sin())
                .collect();
            let y = ButterworthBandpass::new(sr, 0.15, 0.40).filtfilt(&x);
            let steady_peak = y[256..272].iter().map(|v| v.abs()).fold(0.0_f64, f64::max);
            let max_edge_err = y[..16]
                .iter()
                .zip(&y[256..272])
                .map(|(a, b)| (a - b).abs())
                .fold(0.0_f64, f64::max);
            let rel_err = max_edge_err / steady_peak;
            assert!(
                rel_err < max_rel_err,
                "filtfilt start-edge transient too large (dc={dc_offset}): max_edge_err={max_edge_err:.5}, steady_peak={steady_peak:.4}, rel_err={rel_err:.4}"
            );
        }

        // Short inputs (shorter than cutoff_pad) and invalid degraded filters stay finite and
        // never panic out of bounds.
        let short: Vec<f64> = (0..32)
            .map(|i| (2.0 * PI * 0.25 * i as f64 / sr).sin())
            .collect();
        let short_out = ButterworthBandpass::new(sr, 0.15, 0.40).filtfilt(&short);
        assert_eq!(short_out.len(), short.len());
        assert!(short_out.iter().all(|v| v.is_finite()));

        let degraded = ButterworthBandpass::new(-1.0, 0.0, 10.0).filtfilt(&short);
        assert_eq!(degraded.len(), short.len());
        assert!(degraded.iter().all(|v| v.is_finite()));
    }
}
