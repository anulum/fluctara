// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Eeg

//! EEG band sums, peak frequency and independent artifact heuristics.
//!
//! Ported from CCW's eeg_integration.py FFTProcessor + BandPower.
//!
//! Two band models live here and they answer different questions.
//! [`BrainwaveBand`] classifies a *target* frequency: 13–15 Hz is SMR and beta
//! targets start at 15 Hz, as in the entrainment crate. [`BandPower`] *measures*
//! a spectrum: the five primary bands are contiguous and half-open, as in the
//! CCW source — delta [0.5, 4), theta [4, 8), alpha [8, 13), beta [13, 30),
//! gamma [30, 100] — so every bin between 0.5 and 100 Hz is counted exactly
//! once. SMR, 12–15 Hz, is measured separately because it overlaps alpha and
//! beta.

use crate::fft::FFTProcessor;

/// Target-frequency class; measured band powers use different overlapping SMR boundaries.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum BrainwaveBand {
    /// Target below 4 Hz; nominal range 0.5–4 Hz.
    Delta,
    /// Target 4≤f<8 Hz.
    Theta,
    /// Target 8≤f<13 Hz.
    Alpha,
    /// Target 13≤f<15 Hz; nominal/measured SMR range 12–15 Hz.
    Smr,
    /// Target 15≤f<30 Hz; measured beta power begins at 13 Hz.
    Beta,
    /// Target f≥30 Hz; nominal measured range 30–100 Hz.
    Gamma,
}

impl BrainwaveBand {
    /// Frequency range of the band as a target class, in Hz.
    ///
    /// Beta starts at 15 Hz here because 13–15 Hz targets classify as SMR; the
    /// beta *power* in [`BandPower`] still covers 13–30 Hz.
    pub fn freq_range(self) -> (f64, f64) {
        match self {
            Self::Delta => (0.5, 4.0),
            Self::Theta => (4.0, 8.0),
            Self::Alpha => (8.0, 13.0),
            Self::Smr => (12.0, 15.0),
            Self::Beta => (15.0, 30.0),
            Self::Gamma => (30.0, 100.0),
        }
    }

    /// Classify using strict upper boundaries 4, 8, 13, 15 and 30 Hz.
    ///
    /// No range/finiteness validation occurs: negative values classify Delta,
    /// and NaN/+infinity classify Gamma. See freq_range for nominal ranges.
    pub fn from_frequency(hz: f64) -> Self {
        if hz < 4.0 {
            Self::Delta
        } else if hz < 8.0 {
            Self::Theta
        } else if hz < 13.0 {
            Self::Alpha
        } else if hz < 15.0 {
            Self::Smr
        } else if hz < 30.0 {
            Self::Beta
        } else {
            Self::Gamma
        }
    }

    /// Primary bands (excluding SMR which overlaps Alpha/Beta).
    pub fn all() -> &'static [Self] {
        &[
            Self::Delta,
            Self::Theta,
            Self::Alpha,
            Self::Beta,
            Self::Gamma,
        ]
    }
}

/// Bin-value sums in five primary bands and an overlapping SMR sub-band.
///
/// Power uses the supplied spectrum's units. EEGProcessor's raw FFT path gives
/// input-unit squared; supplying PSD directly does not add a bin-width integral.
/// Fields are public and not validated, so relative/ordering guarantees assume
/// finite nonnegative values.
#[derive(Debug, Clone)]
pub struct BandPower {
    /// Delta, [0.5, 4) Hz.
    pub delta: f64,
    /// Theta, [4, 8) Hz.
    pub theta: f64,
    /// Alpha, [8, 13) Hz.
    pub alpha: f64,
    /// Beta, [13, 30) Hz.
    pub beta: f64,
    /// Gamma, [30, 100] Hz.
    pub gamma: f64,
    /// Sensorimotor rhythm, [12, 15] Hz. It overlaps alpha and beta, so it is
    /// not part of [`Self::total`] or [`Self::dominant_band`].
    pub smr: f64,
}

impl BandPower {
    /// Sum of the five primary bands: the spectrum's power from 0.5 to 100 Hz.
    pub fn total(&self) -> f64 {
        self.delta + self.theta + self.alpha + self.beta + self.gamma
    }

    /// Divide all six fields by the five-primary-band total.
    ///
    /// For finite total at least 1e-15 the primary fractions sum to one; SMR remains an
    /// overlapping share. A total below 1e-15 returns an unchanged clone, including
    /// negative caller-supplied totals; it does not return a newly zeroed object.
    pub fn relative(&self) -> BandPower {
        let total = self.total();
        if total < 1e-15 {
            return self.clone();
        }
        BandPower {
            delta: self.delta / total,
            theta: self.theta / total,
            alpha: self.alpha / total,
            beta: self.beta / total,
            gamma: self.gamma / total,
            smr: self.smr / total,
        }
    }

    /// Select the primary band with greatest power; SMR is excluded.
    ///
    /// Ties select the last band in Delta/Theta/Alpha/Beta/Gamma order, so an
    /// all-zero spectrum selects Gamma. NaN comparisons are treated as equal.
    pub fn dominant_band(&self) -> BrainwaveBand {
        let powers = [
            (self.delta, BrainwaveBand::Delta),
            (self.theta, BrainwaveBand::Theta),
            (self.alpha, BrainwaveBand::Alpha),
            (self.beta, BrainwaveBand::Beta),
            (self.gamma, BrainwaveBand::Gamma),
        ];
        powers
            .iter()
            .max_by(|a, b| a.0.partial_cmp(&b.0).unwrap_or(std::cmp::Ordering::Equal))
            .expect("powers array is never empty")
            .1
    }

    /// Measured power for a target band; SMR reads the 12–15 Hz sub-band.
    pub fn power_for_band(&self, band: BrainwaveBand) -> f64 {
        match band {
            BrainwaveBand::Delta => self.delta,
            BrainwaveBand::Theta => self.theta,
            BrainwaveBand::Alpha => self.alpha,
            BrainwaveBand::Smr => self.smr,
            BrainwaveBand::Beta => self.beta,
            BrainwaveBand::Gamma => self.gamma,
        }
    }
}

/// Sum the power of bins with `lo <= f < hi`.
fn half_open_power(freqs: &[f64], power: &[f64], lo: f64, hi: f64) -> f64 {
    freqs
        .iter()
        .zip(power.iter())
        .filter(|(f, _)| **f >= lo && **f < hi)
        .map(|(_, p)| *p)
        .sum()
}

/// Default artifact threshold: a window whose peak-to-peak amplitude exceeds
/// 150 µV is rejected. A fixed heuristic; no source for the value is recorded.
const ARTIFACT_THRESHOLD_UV: f64 = 150.0;

/// Default absolute excess-kurtosis threshold (`5.0`) above which a single-channel
/// window is flagged as containing an impulsive transient such as a frontal eye blink
/// or electrode pop.
///
/// Motivated by kurtosis-based EEG artefact rejection (Delorme, Sejnowski & Makeig,
/// *NeuroImage* 34(4):1443–1449, 2007, which thresholds z-scored kurtosis across
/// trials or components), adapted here as an unnormalised single-channel gate for
/// streaming 8 s (`2048`-sample at `256 Hz`) windows where no cross-trial reference
/// distribution exists. Verified operating point: sinusoids (`-1.5`), uniform noise
/// (`-1.2`), and synthetic resting EEG (`1/f` background + waxing/waning 10 Hz alpha;
/// max excess kurtosis `2.91` across 400 clean 8 s windows) produce `0/400` false
/// rejections, while `250 ms` half-sine blinks at `80–120 µV` are detected in
/// `80–100%` of windows alongside the `150 µV` peak-to-peak ceiling. Low-amplitude
/// blinks (`<= 60 µV` over `250 ms`) in 8 s windows mostly pass without rejection.
pub const DEFAULT_EXCESS_KURTOSIS_THRESHOLD: f64 = 5.0;

/// Compute population excess kurtosis ($\mu_4 / \mu_2^2 - 3$) of a sample slice.
///
/// Returns `None` when fewer than four samples are provided, any sample is
/// non-finite, or the variance $\mu_2 \le 10^{-24}$ (constant/flat-line slice
/// where kurtosis is undefined). This is a descriptive moment statistic, not a
/// clinical qualification or standalone artifact classifier.
pub fn excess_kurtosis(signal: &[f64]) -> Option<f64> {
    if signal.len() < 4 || !signal.iter().all(|v| v.is_finite()) {
        return None;
    }
    let n = signal.len() as f64;
    let mean = signal.iter().sum::<f64>() / n;
    let mut m2 = 0.0_f64;
    let mut m4 = 0.0_f64;
    for &x in signal {
        let d = x - mean;
        let d2 = d * d;
        m2 += d2;
        m4 += d2 * d2;
    }
    m2 /= n;
    if !m2.is_finite() || m2 <= 1.0e-24 {
        return None;
    }
    m4 /= n;
    let kurt = m4 / (m2 * m2) - 3.0;
    kurt.is_finite().then_some(kurt)
}

/// Single-channel, first-window FFT summaries and artifact heuristics.
///
/// Spectral methods delegate to one Hann-windowed FFT, not Welch averaging.
/// Artifact checks and spectral summaries are independent: band_powers does
/// not automatically reject artifacts.
///
/// ```
/// use fluctara_signal::{EEGProcessor, BrainwaveBand};
/// let eeg = EEGProcessor::new(256.0, 256);
/// let signal: Vec<_> = (0..256)
///     .map(|i| (std::f64::consts::TAU * 10.0 * i as f64 / 256.0).sin())
///     .collect();
/// assert_eq!(eeg.band_powers(&signal).dominant_band(), BrainwaveBand::Alpha);
/// assert_eq!(eeg.peak_frequency(&signal), Some(10.0));
/// let bands = eeg.band_powers_from_spectrum(&[8.0, 13.0, 30.0], &[2.0, 3.0, 4.0]);
/// assert_eq!((bands.alpha, bands.beta, bands.gamma, bands.smr), (2.0, 3.0, 4.0, 3.0));
/// assert!(!eeg.has_artifact(&signal)); // These samples are interpreted as uV.
/// ```
pub struct EEGProcessor {
    fft: FFTProcessor,
    sample_rate: f64,
}

impl EEGProcessor {
    /// Construct a plan for a known valid EEG configuration.
    ///
    /// # Panics
    ///
    /// Panics if the configuration fails [Self::try_new]. Use that method for external input.
    pub fn new(sample_rate: f64, window_size: usize) -> Self {
        Self::try_new(sample_rate, window_size).expect("invalid EEG configuration")
    }

    /// Validate the sampling frequency in Hz and FFT length before building the plan.
    ///
    /// # Errors
    ///
    /// Rejects nonpositive or nonfinite rates and windows that cannot index
    /// a power-of-two buffer of complex samples.
    pub fn try_new(sample_rate: f64, window_size: usize) -> Result<Self, &'static str> {
        if !sample_rate.is_finite() || sample_rate <= 0.0 {
            return Err("sample_rate must be finite and positive");
        }
        if !window_size.is_power_of_two() {
            return Err("window_size must be a positive power of two");
        }
        if std::alloc::Layout::array::<[f64; 2]>(window_size).is_err() {
            return Err("window_size exceeds FFT buffer capacity");
        }
        Ok(Self {
            fft: FFTProcessor::new(sample_rate, window_size),
            sample_rate,
        })
    }

    /// Return the configured sample rate in Hz.
    pub fn sample_rate(&self) -> f64 {
        self.sample_rate
    }
    /// Borrow the underlying FFT plan, including its exact bin-power convention.
    pub fn fft(&self) -> &FFTProcessor {
        &self.fft
    }

    /// Delegate to FFTProcessor::power_spectrum over the first configured window.
    ///
    /// Returns Hz and input-unit squared bin power; panics if the input is short.
    pub fn power_spectrum(&self, signal: &[f64]) -> (Vec<f64>, Vec<f64>) {
        self.fft.power_spectrum(signal)
    }

    /// Check the whole input for peak-to-peak amplitude strictly above 150 uV.
    ///
    /// Empty input is false. This fixed heuristic does not establish sensor quality,
    /// artifact type or clinical validity; use has_artifact_above for another threshold.
    pub fn has_artifact(&self, signal: &[f64]) -> bool {
        self.has_artifact_above(signal, ARTIFACT_THRESHOLD_UV)
    }

    /// Compare whole-input peak-to-peak amplitude with a threshold in microvolts.
    ///
    /// Empty input is false; equality is false. Rate and FFT length are irrelevant.
    /// A non-finite sample (NaN or ±∞) is always an artifact: `f64::min` and
    /// `f64::max` would otherwise skip a NaN and let the window through to the
    /// spectrum. A finite nonnegative threshold is a caller precondition; there is no
    /// validation of units or acquisition quality.
    pub fn has_artifact_above(&self, signal: &[f64], threshold_uv: f64) -> bool {
        if signal.is_empty() {
            return false;
        }
        if signal.iter().any(|v| !v.is_finite()) {
            return true;
        }
        let min = signal.iter().cloned().reduce(f64::min).unwrap();
        let max = signal.iter().cloned().reduce(f64::max).unwrap();
        (max - min) > threshold_uv
    }

    /// Check whether population excess kurtosis exceeds `max_excess_kurtosis`.
    ///
    /// Delegates to [`excess_kurtosis`]. Returns `false` when kurtosis is undefined
    /// (fewer than four samples, flat-line zero variance, or non-finite samples —
    /// callers should reject non-finite samples explicitly before spectral analysis).
    pub fn has_kurtosis_artifact(&self, signal: &[f64], max_excess_kurtosis: f64) -> bool {
        excess_kurtosis(signal).is_some_and(|k| k > max_excess_kurtosis)
    }

    /// Summarise the first configured window with no automatic artifact rejection.
    ///
    /// Uses FFT bin power and band_powers_from_spectrum boundaries, not PSD
    /// integration. Panics for fewer than window_size samples; tails are ignored.
    pub fn band_powers(&self, signal: &[f64]) -> BandPower {
        let (freqs, power) = self.fft.power_spectrum(signal);
        self.band_powers_from_spectrum(&freqs, &power)
    }

    /// Sum paired bin values in the measured EEG bands.
    ///
    /// Delta/theta/alpha/beta are half-open at 4, 8, 13, 30 Hz. Gamma includes 30 and
    /// 100 Hz; SMR includes 12 and 15 Hz and overlaps alpha/beta. Pairs stop at the
    /// shorter slice with no validation or bin-width factor. No artifact rejection
    /// or Nyquist extrapolation is performed.
    pub fn band_powers_from_spectrum(&self, freqs: &[f64], power: &[f64]) -> BandPower {
        BandPower {
            delta: half_open_power(freqs, power, 0.5, 4.0),
            theta: half_open_power(freqs, power, 4.0, 8.0),
            alpha: half_open_power(freqs, power, 8.0, 13.0),
            beta: half_open_power(freqs, power, 13.0, 30.0),
            gamma: self.fft.band_power(freqs, power, 30.0, 100.0),
            smr: self.fft.band_power(freqs, power, 12.0, 15.0),
        }
    }

    /// Find the greatest bin in inclusive 0.5–100 Hz, including zero-power bins.
    ///
    /// Uses the first configured window and FFTProcessor's last-tie convention.
    /// None means no bin in range, not necessarily silence; short input panics.
    pub fn peak_frequency(&self, signal: &[f64]) -> Option<f64> {
        let (freqs, power) = self.fft.power_spectrum(signal);
        self.fft.peak_frequency(&freqs, &power, 0.5, 100.0)
    }

    /// Find a peak using both inclusive nominal endpoints from freq_range.
    ///
    /// The peak-search boundaries differ from half-open measured power bands.
    /// Uses the first window; short input panics and no eligible bin returns None.
    pub fn peak_in_band(&self, signal: &[f64], band: BrainwaveBand) -> Option<f64> {
        let (lo, hi) = band.freq_range();
        let (freqs, power) = self.fft.power_spectrum(signal);
        self.fft.peak_frequency(&freqs, &power, lo, hi)
    }

    /// Shannon entropy in bits of all nonnegative FFT bin-power shares.
    ///
    /// Zero/nonpositive total returns 0; shares above 1e-30 contribute. For finite
    /// nonnegative power, range is 0..log2(window_size/2+1). First-window/short-input
    /// rules are those of power_spectrum. This is a descriptive statistic,
    /// not a consciousness, anaesthesia-depth or entrainment measurement.
    pub fn spectral_entropy(&self, signal: &[f64]) -> f64 {
        let (_, power) = self.fft.power_spectrum(signal);
        let total: f64 = power.iter().sum();
        if total <= 0.0 {
            return 0.0;
        }
        let mut entropy = 0.0;
        for &p in &power {
            let prob = p / total;
            if prob > 1e-30 {
                entropy -= prob * prob.ln();
            }
        }
        entropy / std::f64::consts::LN_2 // convert nats to bits
    }

    /// Least-squares slope of log(power) versus log(Hz) over inclusive 1–40 Hz.
    ///
    /// Only powers above 1e-30 contribute. Fewer than three bins or a regression
    /// denominator below 1e-30 returns the sentinel −1, not a measured healthy
    /// baseline. Uses the first FFT window and panics on short input; it does not
    /// separate periodic peaks or validate a physiological interpretation.
    pub fn spectral_slope(&self, signal: &[f64]) -> f64 {
        let (freqs, power) = self.fft.power_spectrum(signal);
        let mut log_f = Vec::new();
        let mut log_p = Vec::new();
        for (f, p) in freqs.iter().zip(power.iter()) {
            if *f >= 1.0 && *f <= 40.0 && *p > 1e-30 {
                log_f.push(f.ln());
                log_p.push(p.ln());
            }
        }
        if log_f.len() < 3 {
            return -1.0; // default pink
        }
        let n = log_f.len() as f64;
        let sx: f64 = log_f.iter().sum();
        let sy: f64 = log_p.iter().sum();
        let sxy: f64 = log_f.iter().zip(log_p.iter()).map(|(x, y)| x * y).sum();
        let sxx: f64 = log_f.iter().map(|x| x * x).sum();
        let denom = n * sxx - sx * sx;
        if denom.abs() < 1e-30 {
            return -1.0;
        }
        (n * sxy - sx * sy) / denom
    }
}

/// Ordinal-pattern Shannon entropy divided by ln(order!).
///
/// Order is clamped to 2..8; delay is in samples and zero is accepted.
/// Too few samples for one embedded pattern returns 0. Strict greater-than
/// swaps determine tied-value order; no random tie-breaking is added.
/// Callers supply finite values and delay arithmetic that fits usize.
/// This is no seizure or consciousness classifier.
///
/// ```
/// use fluctara_signal::permutation_entropy;
/// let increasing: Vec<_> = (0..20).map(|x| x as f64).collect();
/// assert_eq!(permutation_entropy(&increasing, 3, 1), 0.0);
/// assert_eq!(permutation_entropy(&[1.0, 2.0], 3, 1), 0.0);
/// assert_eq!(permutation_entropy(&increasing, 3, 0), 0.0);
/// ```
pub fn permutation_entropy(signal: &[f64], order: usize, delay: usize) -> f64 {
    let order = order.clamp(2, 8); // typical range
    if signal.len() < (order - 1) * delay + 1 {
        return 0.0;
    }

    let n_patterns = signal.len() - (order - 1) * delay;
    // For order <= 8, max permutations = 8! = 40320.
    // Use factorial array for Lehmer code mapping.
    let mut fact = [1usize; 9];
    for i in 2..=8 {
        fact[i] = fact[i - 1] * i;
    }

    let mut counts = vec![0u64; fact[order]];

    let mut values = [0.0f64; 8];
    let mut items = [0usize; 8];

    for i in 0..n_patterns {
        for k in 0..order {
            values[k] = signal[i + k * delay];
            items[k] = k;
        }

        // Sort items by values
        for a in 0..order {
            for b in (a + 1)..order {
                if values[items[a]] > values[items[b]] {
                    items.swap(a, b);
                }
            }
        }

        // Compute Lehmer-like rank for the permutation
        let mut rank = 0;
        let temp_items = items;
        for a in 0..order {
            let mut count = 0;
            for b in (a + 1)..order {
                if temp_items[b] < temp_items[a] {
                    count += 1;
                }
            }
            rank += count * fact[order - 1 - a];
        }
        counts[rank] += 1;
    }

    let n = n_patterns as f64;
    let mut entropy = 0.0;
    for &count in &counts {
        if count > 0 {
            let p = count as f64 / n;
            entropy -= p * p.ln();
        }
    }

    let max_entropy = (fact[order] as f64).ln();
    if max_entropy > 0.0 {
        entropy / max_entropy
    } else {
        0.0
    }
}

/// Outcome of a fixed single-window heuristic; labels are not validated diagnoses.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ArtifactType {
    /// No heuristic threshold triggered; not a sensor-quality certificate.
    Clean,
    /// Amplitude-only or low-frequency/high-amplitude heuristic triggered.
    Blink,
    /// High-frequency/moderate-amplitude heuristic triggered.
    Muscle,
    /// An adjacent-sample step was an outlier among the window's own steps
    /// (robust z above [`MOVEMENT_STEP_ROBUST_Z`]).
    Movement,
}

/// Robust z-score above which an adjacent-sample step is classified as movement.
///
/// Dimensionless, so independent of units, amplitude and sample rate. The step
/// detector follows the derivative ("absdiff") z-scoring that FieldTrip uses for
/// jump artefacts (Oostenveld, Fries, Maris & Schoffelen, *Comput. Intell.
/// Neurosci.* 2011:156869), made robust within one window with the median
/// absolute deviation (Leys et al., *J. Exp. Soc. Psychol.* 49(4):764–766, 2013),
/// so the jump being tested does not inflate its own reference spread.
///
/// Operating point checked on synthetic 256 Hz windows of 256 and 2048 samples
/// (200 seeds each): clean 10 Hz alpha at 5–100 µV, 20 Hz beta, 1/f background
/// EEG and white (EMG-like) noise reach at most 5.0; a 300 µV step or spike on a
/// 15 µV RMS background reaches at least 16.5; 100 µV steps reach a median of
/// about 9.5 and are caught in most windows; steps of 50 µV or less mostly are
/// not.
pub const MOVEMENT_STEP_ROBUST_Z: f64 = 8.0;

/// Largest robust z-score among the adjacent-sample steps of `signal`.
///
/// With steps `d[i] = x[i+1] - x[i]`, returns `max |d[i] - median(d)| / s`
/// where `s = 1.4826 × median(|d - median(d)|)` (Leys et al. 2013).
///
/// - A window with fewer than two steps scores 0.
/// - A non-finite sample scores `f64::INFINITY`: the window is not clean.
/// - A largest deviation within floating-point rounding of the window's
///   magnitude (`64 × f64::EPSILON × max|x|`) scores 0, so an exact constant
///   slope at any offset (a linear drift) is not a step.
/// - When more than half the deviations are exactly zero, the median absolute
///   deviation is zero (it "implodes"; Rousseeuw & Croux, *J. Am. Stat. Assoc.*
///   88:1273–1283, 1993). The spread then falls back to the mean absolute
///   deviation from the median step times √(π/2), its consistency constant for
///   Gaussian data. A single step of size A on an otherwise flat window of n
///   samples then scores (n − 1)/√(π/2) (50.3 for n = 64), whatever A is, and
///   an `f32`-widened ramp scores about 4.
///
/// Known edge: a window that sits mostly on one ADC code, such as a slow wave of
/// a few quantisation steps, scores high because its isolated one-step changes
/// look like jumps. At 0.488 µV per step and 256 Hz, a 0.5 Hz wave of 3 µV
/// scores about 17, 5 µV about 10 and 10 µV about 5; a 10 Hz alpha of 5–20 µV
/// scores about 1.
#[must_use]
pub fn max_step_robust_z(signal: &[f64]) -> f64 {
    if signal.len() < 3 {
        return 0.0;
    }
    if signal.iter().any(|v| !v.is_finite()) {
        return f64::INFINITY;
    }
    let steps: Vec<f64> = signal.windows(2).map(|w| w[1] - w[0]).collect();
    let centre = median(&steps);
    let deviations: Vec<f64> = steps.iter().map(|d| (d - centre).abs()).collect();
    let largest = deviations.iter().copied().fold(0.0_f64, f64::max);
    let magnitude = signal.iter().fold(0.0_f64, |m, v| m.max(v.abs()));
    if largest <= 64.0 * f64::EPSILON * magnitude {
        return 0.0;
    }
    let mut spread = 1.4826 * median(&deviations);
    if spread == 0.0 {
        let mean_deviation = deviations.iter().sum::<f64>() / deviations.len() as f64;
        spread = core::f64::consts::FRAC_PI_2.sqrt() * mean_deviation;
    }
    largest / spread
}

/// Median of a non-empty slice (the mean of the two middle values for even length).
fn median(values: &[f64]) -> f64 {
    let mut sorted = values.to_vec();
    sorted.sort_by(f64::total_cmp);
    let mid = sorted.len() / 2;
    if sorted.len().is_multiple_of(2) {
        0.5 * (sorted[mid - 1] + sorted[mid])
    } else {
        sorted[mid]
    }
}

/// Classify microvolt samples with a positive finite sample rate in Hz.
///
/// Empty input is Clean. Movement has priority: it fires when the largest
/// adjacent-sample step is an outlier among the window's own steps, i.e. its
/// robust z-score (deviation from the median step over 1.4826 × the median
/// absolute deviation) exceeds [`MOVEMENT_STEP_ROBUST_Z`]; see
/// [`max_step_robust_z`]. The test has no units and does not use the sample
/// rate, so a clean rhythm of any amplitude or frequency is not a movement.
/// Until 2026-11-26 the rule was a fixed 500 µV/s slope, which a clean 10 Hz
/// alpha wave of 8 µV or more exceeds (peak slope 2π·10·A µV/s).
/// Otherwise a length below 32 uses only peak-to-peak>150 uV for Blink.
/// For any length ≥ 32, the signal is Hann-windowed over its actual length and
/// zero-padded to the next power of two via [`FFTProcessor::padded_power_spectrum`]:
/// Blink needs p-p>100 uV and >60% bin power in inclusive 0.5–4 Hz; Muscle needs
/// p-p>50 uV and >40% in inclusive 30–100 Hz.
/// Total FFT bin power below 1e-30 is Clean. No finite/unit/rate validation or
/// clinical qualification is performed; Clean means no rule fired.
pub fn classify_artifact(signal: &[f64], sample_rate: f64) -> ArtifactType {
    if signal.is_empty() {
        return ArtifactType::Clean;
    }

    let min = signal.iter().cloned().fold(f64::INFINITY, f64::min);
    let max = signal.iter().cloned().fold(f64::NEG_INFINITY, f64::max);
    let pp = max - min;

    // Movement: an adjacent-sample step that is an outlier among the window's own steps.
    if max_step_robust_z(signal) > MOVEMENT_STEP_ROBUST_Z {
        return ArtifactType::Movement;
    }

    // Need at least 32 samples for spectral frequency analysis.
    if signal.len() < 32 {
        return if pp > 150.0 {
            ArtifactType::Blink
        } else {
            ArtifactType::Clean
        };
    }

    let n = signal.len().next_power_of_two();
    let proc = crate::fft::FFTProcessor::new(sample_rate, n);
    let (freqs, power) = proc.padded_power_spectrum(signal);

    let low_power = proc.band_power(&freqs, &power, 0.5, 4.0);
    let high_power = proc.band_power(&freqs, &power, 30.0, 100.0);
    let total_power: f64 = power.iter().sum();

    if total_power < 1e-30 {
        return ArtifactType::Clean;
    }

    // Blink: high amplitude + mostly low frequency
    if pp > 100.0 && low_power / total_power > 0.6 {
        return ArtifactType::Blink;
    }

    // Muscle: moderate amplitude + mostly high frequency
    if pp > 50.0 && high_power / total_power > 0.4 {
        return ArtifactType::Muscle;
    }

    ArtifactType::Clean
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::f64::consts::PI;

    fn alpha_signal(n: usize, sr: f64) -> Vec<f64> {
        (0..n)
            .map(|i| (2.0 * PI * 10.0 * i as f64 / sr).sin())
            .collect()
    }

    /// Reject invalid plans before allocation and preserve small radix-two windows.
    #[test]
    fn checked_eeg_construction() {
        for rate in [0.0, -1.0, f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            assert!(EEGProcessor::try_new(rate, 256).is_err());
        }
        for size in [0, 3, 255, 1 << (usize::BITS - 2)] {
            assert!(EEGProcessor::try_new(256.0, size).is_err());
        }
        for size in [1, 2, 256] {
            let plan = EEGProcessor::try_new(32.0, size).unwrap();
            assert_eq!(plan.sample_rate(), 32.0);
            assert_eq!(plan.fft().window_size(), size);
        }
    }

    #[test]
    fn test_band_from_frequency() {
        assert_eq!(BrainwaveBand::from_frequency(2.0), BrainwaveBand::Delta);
        assert_eq!(BrainwaveBand::from_frequency(6.0), BrainwaveBand::Theta);
        assert_eq!(BrainwaveBand::from_frequency(10.0), BrainwaveBand::Alpha);
        assert_eq!(BrainwaveBand::from_frequency(13.5), BrainwaveBand::Smr);
        assert_eq!(BrainwaveBand::from_frequency(20.0), BrainwaveBand::Beta);
        assert_eq!(BrainwaveBand::from_frequency(40.0), BrainwaveBand::Gamma);
    }

    #[test]
    fn test_band_power_dominant() {
        let bp = BandPower {
            delta: 0.1,
            theta: 0.2,
            alpha: 0.5,
            beta: 0.15,
            gamma: 0.05,
            smr: 0.9,
        };
        assert_eq!(bp.dominant_band(), BrainwaveBand::Alpha);
    }

    #[test]
    fn test_band_power_relative_sums_to_one() {
        let bp = BandPower {
            delta: 1.0,
            theta: 2.0,
            alpha: 3.0,
            beta: 2.0,
            gamma: 1.0,
            smr: 1.5,
        };
        let rel = bp.relative();
        assert!((rel.total() - 1.0).abs() < 1e-10);
        assert!((rel.smr - 1.5 / 9.0).abs() < 1e-12);
        assert_eq!(bp.power_for_band(BrainwaveBand::Smr), 1.5);
    }

    #[test]
    fn test_primary_bands_count_every_bin_once() {
        // 256 Hz with 2048 samples puts bins on 4, 8, 13 and 30 Hz exactly.
        let proc = EEGProcessor::new(256.0, 2048);
        let freqs: Vec<f64> = (0..=1024).map(|i| i as f64 * 0.125).collect();
        let power = vec![1.0; freqs.len()];
        let bp = proc.band_powers_from_spectrum(&freqs, &power);
        let in_range = freqs.iter().filter(|f| **f >= 0.5 && **f <= 100.0).count();
        assert_eq!(bp.total(), in_range as f64);
        assert_eq!(bp.alpha, 40.0, "8.0 up to 12.875 Hz");
        assert_eq!(bp.beta, 136.0, "13.0 up to 29.875 Hz");
        assert_eq!(bp.gamma, 561.0, "30.0 through 100.0 Hz");
        assert_eq!(bp.smr, 25.0, "12.0 through 15.0 Hz");
    }

    #[test]
    fn test_smr_tone_is_beta_power_and_smr_power() {
        let signal: Vec<f64> = (0..2048)
            .map(|i| (2.0 * PI * 14.0 * i as f64 / 256.0).sin())
            .collect();
        let proc = EEGProcessor::new(256.0, 2048);
        let bp = proc.band_powers(&signal);
        assert_eq!(bp.dominant_band(), BrainwaveBand::Beta);
        assert!(bp.smr > 0.99 * bp.beta, "smr {} beta {}", bp.smr, bp.beta);
        assert!(bp.smr / bp.total() > 0.9);
    }

    #[test]
    fn test_alpha_signal_dominant_band() {
        let signal = alpha_signal(256, 256.0);
        let proc = EEGProcessor::new(256.0, 256);
        let bp = proc.band_powers(&signal);
        assert_eq!(bp.dominant_band(), BrainwaveBand::Alpha);
    }

    #[test]
    fn test_peak_in_alpha_band() {
        let signal = alpha_signal(256, 256.0);
        let proc = EEGProcessor::new(256.0, 256);
        let peak = proc.peak_in_band(&signal, BrainwaveBand::Alpha).unwrap();
        assert!((peak - 10.0).abs() < 1.5);
    }

    #[test]
    fn test_artifact_detection() {
        let proc = EEGProcessor::new(256.0, 256);
        let clean: Vec<f64> = vec![10.0; 256];
        assert!(!proc.has_artifact(&clean));
        let mut artifact = clean.clone();
        artifact[0] = -100.0;
        artifact[1] = 100.0;
        assert!(proc.has_artifact(&artifact));
        assert!(!proc.has_artifact_above(&artifact, 250.0));
        assert!(proc.has_artifact_above(&artifact, 199.0));
        assert!(!proc.has_artifact_above(&[], 0.0));
        // A NaN or infinite sample is an artifact at any threshold, even beside
        // values that would pass on their own.
        assert!(proc.has_artifact_above(&[1.0, f64::NAN, 2.0], 1e9));
        assert!(proc.has_artifact_above(&[f64::NAN], 1e9));
        assert!(proc.has_artifact_above(&[0.0, f64::INFINITY], 1e9));
        assert!(proc.has_artifact_above(&[f64::NEG_INFINITY, 0.0], 1e9));
    }

    #[test]
    fn test_gamma_signal() {
        let signal: Vec<f64> = (0..256)
            .map(|i| (2.0 * PI * 40.0 * i as f64 / 256.0).sin())
            .collect();
        let proc = EEGProcessor::new(256.0, 256);
        let bp = proc.band_powers(&signal);
        assert_eq!(bp.dominant_band(), BrainwaveBand::Gamma);
    }

    // --- Wave 2: Spectral entropy tests ---

    #[test]
    fn test_spectral_entropy_nonnegative() {
        let signal = alpha_signal(256, 256.0);
        let proc = EEGProcessor::new(256.0, 256);
        let se = proc.spectral_entropy(&signal);
        assert!(se >= 0.0, "spectral entropy must be non-negative: {se}");
    }

    #[test]
    fn test_spectral_entropy_pure_sine_lower() {
        // Pure sine = ordered → lower entropy than broadband
        let pure: Vec<f64> = (0..256)
            .map(|i| (2.0 * PI * 10.0 * i as f64 / 256.0).sin())
            .collect();
        let mixed: Vec<f64> = (0..256)
            .map(|i| {
                let t = i as f64 / 256.0;
                (2.0 * PI * 5.0 * t).sin()
                    + 0.8 * (2.0 * PI * 15.0 * t).sin()
                    + 0.6 * (2.0 * PI * 30.0 * t).sin()
            })
            .collect();
        let proc = EEGProcessor::new(256.0, 256);
        let se_pure = proc.spectral_entropy(&pure);
        let se_mixed = proc.spectral_entropy(&mixed);
        assert!(
            se_pure < se_mixed,
            "pure sine {se_pure} should have lower entropy than mixed {se_mixed}"
        );
    }

    #[test]
    fn test_spectral_slope_negative_for_pink() {
        // Pink noise approximation → slope should be ≈ -1
        let proc = EEGProcessor::new(256.0, 256);
        let signal: Vec<f64> = (0..256)
            .map(|i| {
                let t = i as f64 / 256.0;
                // Sum of 1/f weighted sines
                (2.0 * PI * 2.0 * t).sin() * 4.0
                    + (2.0 * PI * 5.0 * t).sin() * 2.0
                    + (2.0 * PI * 10.0 * t).sin() * 1.0
                    + (2.0 * PI * 20.0 * t).sin() * 0.5
            })
            .collect();
        let slope = proc.spectral_slope(&signal);
        assert!(
            slope < 0.0,
            "pink-like signal should have negative slope: {slope}"
        );
    }

    // --- Wave 2: Permutation entropy tests ---

    #[test]
    fn test_permutation_entropy_bounded() {
        let signal: Vec<f64> = (0..100).map(|i| (i as f64 * 0.3).sin()).collect();
        let pe = permutation_entropy(&signal, 3, 1);
        assert!(
            (0.0..=1.0).contains(&pe),
            "permutation entropy must be in [0,1]: {pe}"
        );
    }

    #[test]
    fn test_permutation_entropy_constant_is_zero() {
        let signal = vec![5.0; 50];
        let pe = permutation_entropy(&signal, 3, 1);
        assert!(
            pe < 0.01,
            "constant signal should have near-zero perm entropy: {pe}"
        );
    }

    #[test]
    fn test_permutation_entropy_monotonic_is_zero() {
        let signal: Vec<f64> = (0..50).map(|i| i as f64).collect();
        let pe = permutation_entropy(&signal, 3, 1);
        assert!(
            pe < 0.01,
            "monotonic signal should have near-zero perm entropy: {pe}"
        );
    }

    // --- Wave 2: Artifact classification tests ---

    #[test]
    fn test_artifact_clean() {
        // Low-amplitude 10 Hz sine — well within normal EEG range
        let signal: Vec<f64> = (0..256)
            .map(|i| 5.0 * (2.0 * PI * 10.0 * i as f64 / 256.0).sin())
            .collect();
        assert_eq!(classify_artifact(&signal, 256.0), ArtifactType::Clean);
    }

    #[test]
    fn test_artifact_blink() {
        // Large slow transient → blink
        let mut signal = vec![0.0f64; 256];
        for (i, val) in signal[50..80].iter_mut().enumerate() {
            *val = 120.0 * (PI * i as f64 / 30.0).sin();
        }
        let result = classify_artifact(&signal, 256.0);
        assert!(
            result == ArtifactType::Blink || result == ArtifactType::Movement,
            "expected Blink or Movement, got {result:?}"
        );
    }

    #[test]
    fn test_artifact_movement() {
        // Large sudden jump → movement
        let mut signal = vec![0.0f64; 64];
        signal[30] = 0.0;
        signal[31] = 300.0; // 300 µV in 1 sample = 76800 µV/s at 256 Hz
        let result = classify_artifact(&signal, 256.0);
        assert_eq!(result, ArtifactType::Movement);
    }

    // --- Extended Wave 2+3 coverage ---

    #[test]
    fn test_spectral_entropy_silent_signal() {
        let proc = EEGProcessor::new(256.0, 256);
        let signal = vec![0.0; 256];
        let se = proc.spectral_entropy(&signal);
        assert!(
            se >= 0.0,
            "silent signal entropy must be non-negative: {se}"
        );
    }

    #[test]
    fn test_spectral_entropy_varies_with_complexity() {
        let proc = EEGProcessor::new(256.0, 256);
        // Single tone
        let single: Vec<f64> = (0..256)
            .map(|i| (2.0 * PI * 10.0 * i as f64 / 256.0).sin())
            .collect();
        // Five simultaneous tones
        let multi: Vec<f64> = (0..256)
            .map(|i| {
                let t = i as f64 / 256.0;
                [3.0, 8.0, 15.0, 25.0, 40.0]
                    .iter()
                    .map(|f| (2.0 * PI * f * t).sin())
                    .sum::<f64>()
            })
            .collect();
        assert!(proc.spectral_entropy(&multi) > proc.spectral_entropy(&single));
    }

    #[test]
    fn test_spectral_slope_flat_spectrum() {
        let proc = EEGProcessor::new(256.0, 256);
        // Equal-amplitude sines across bands → slope near 0
        let signal: Vec<f64> = (0..256)
            .map(|i| {
                let t = i as f64 / 256.0;
                (2.0 * PI * 5.0 * t).sin()
                    + (2.0 * PI * 10.0 * t).sin()
                    + (2.0 * PI * 20.0 * t).sin()
                    + (2.0 * PI * 35.0 * t).sin()
            })
            .collect();
        let slope = proc.spectral_slope(&signal);
        assert!(slope.is_finite(), "slope must be finite: {slope}");
    }

    #[test]
    fn test_spectral_slope_returns_finite() {
        let proc = EEGProcessor::new(256.0, 256);
        let signal = vec![1.0; 256];
        let slope = proc.spectral_slope(&signal);
        assert!(slope.is_finite(), "slope must be finite: {slope}");
    }

    #[test]
    fn test_permutation_entropy_order_4() {
        let signal: Vec<f64> = (0..200).map(|i| (i as f64 * 0.37).sin()).collect();
        let pe3 = permutation_entropy(&signal, 3, 1);
        let pe4 = permutation_entropy(&signal, 4, 1);
        assert!((0.0..=1.0).contains(&pe3));
        assert!((0.0..=1.0).contains(&pe4));
    }

    #[test]
    fn test_permutation_entropy_delay_2() {
        let signal: Vec<f64> = (0..100).map(|i| (i as f64 * 0.2).sin()).collect();
        let pe_d1 = permutation_entropy(&signal, 3, 1);
        let pe_d2 = permutation_entropy(&signal, 3, 2);
        assert!((0.0..=1.0).contains(&pe_d1));
        assert!((0.0..=1.0).contains(&pe_d2));
    }

    #[test]
    fn test_permutation_entropy_insufficient_data() {
        let signal = vec![1.0, 2.0];
        let pe = permutation_entropy(&signal, 3, 1);
        assert_eq!(pe, 0.0, "insufficient data should return 0");
    }

    /// Deterministic 1/f-like background (three AR(1) processes) scaled to `rms` µV.
    fn background(n: usize, seed: u64, rms: f64) -> Vec<f64> {
        let mut state = seed | 1;
        let mut gauss = move || {
            let mut uniform = || {
                state ^= state << 13;
                state ^= state >> 7;
                state ^= state << 17;
                ((state >> 11) as f64 + 0.5) / (1_u64 << 53) as f64
            };
            let (u1, u2) = (uniform(), uniform());
            (-2.0 * u1.ln()).sqrt() * (2.0 * PI * u2).cos()
        };
        let mut a = [0.0_f64; 3];
        let raw: Vec<f64> = (0..n)
            .map(|_| {
                a[0] = 0.99 * a[0] + gauss();
                a[1] = 0.9 * a[1] + gauss();
                a[2] = 0.5 * a[2] + gauss();
                0.1 * a[0] + 0.3 * a[1] + 0.6 * a[2]
            })
            .collect();
        let r = (raw.iter().map(|v| v * v).sum::<f64>() / n as f64).sqrt();
        raw.iter().map(|v| v * rms / r).collect()
    }

    #[test]
    fn clean_rhythms_are_not_movement_at_any_amplitude_or_rate() {
        // The old 500 µV/s rule called every 10 Hz alpha of 8 µV or more a movement.
        for &sr in &[256.0_f64, 500.0, 1000.0] {
            for &(freq, amp) in &[
                (10.0_f64, 8.0_f64),
                (10.0, 50.0),
                (10.0, 100.0),
                (20.0, 30.0),
                (6.0, 80.0),
            ] {
                let signal: Vec<f64> = (0..2048)
                    .map(|i| amp * (2.0 * PI * freq * i as f64 / sr).sin())
                    .collect();
                let old_rule = signal.windows(2).any(|w| (w[1] - w[0]).abs() * sr > 500.0);
                assert!(
                    old_rule,
                    "the old rule fired on {freq} Hz at {amp} µV ({sr} Hz)"
                );
                assert_ne!(
                    classify_artifact(&signal, sr),
                    ArtifactType::Movement,
                    "{freq} Hz at {amp} µV sampled at {sr} Hz"
                );
                assert!(max_step_robust_z(&signal) < 2.0);
            }
        }
        for seed in 1..=20_u64 {
            let bg = background(2048, seed, 15.0);
            let with_alpha: Vec<f64> = bg
                .iter()
                .enumerate()
                .map(|(i, b)| b + 30.0 * (2.0 * PI * 10.0 * i as f64 / 256.0).sin())
                .collect();
            assert!(
                max_step_robust_z(&bg) < MOVEMENT_STEP_ROBUST_Z,
                "background seed {seed}"
            );
            assert!(
                max_step_robust_z(&with_alpha) < MOVEMENT_STEP_ROBUST_Z,
                "alpha seed {seed}"
            );
        }
    }

    #[test]
    fn classification_threshold_is_strict_at_exactly_the_robust_z_limit() {
        // Steps: one of k, nine of -1, eight of +1 and one 0 (19 steps). The median step is 0,
        // the median deviation is 1, so the score is k / 1.4826. With k = 8 × 1.4826 the score
        // is exactly 8.0 in floating point: the big step comes first from 0, and every later
        // value stays in [8, 16), where adding or removing 1 is exact.
        let k = MOVEMENT_STEP_ROBUST_Z * 1.4826;
        let mut signal = vec![0.0_f64, k];
        for i in 0_usize..17 {
            let last = *signal.last().unwrap();
            signal.push(if i.is_multiple_of(2) {
                last - 1.0
            } else {
                last + 1.0
            });
        }
        let last = *signal.last().unwrap();
        signal.push(last);
        assert_eq!(signal.len(), 20);
        assert_eq!(max_step_robust_z(&signal), MOVEMENT_STEP_ROBUST_Z);
        // Short input, small peak-to-peak: without a movement it is Clean.
        assert_eq!(classify_artifact(&signal, 256.0), ArtifactType::Clean);
        let mut shifted = vec![0.0_f64, k * (1.0 + 1e-9)];
        for i in 0_usize..17 {
            let last = *shifted.last().unwrap();
            shifted.push(if i.is_multiple_of(2) {
                last - 1.0
            } else {
                last + 1.0
            });
        }
        let last = *shifted.last().unwrap();
        shifted.push(last);
        assert!(max_step_robust_z(&shifted) > MOVEMENT_STEP_ROBUST_Z);
        assert_eq!(classify_artifact(&shifted, 256.0), ArtifactType::Movement);
    }

    #[test]
    fn rounding_and_quantisation_do_not_make_a_movement() {
        // Exact constant slopes at any offset: their steps differ only by rounding.
        for (offset, slope) in [(100.0_f64, 0.01_f64), (1000.0, 0.1), (-250.0, 0.03)] {
            let drift: Vec<f64> = (0..256).map(|i| offset + slope * f64::from(i)).collect();
            assert_eq!(max_step_robust_z(&drift), 0.0, "drift {offset} + {slope} i");
            assert_ne!(classify_artifact(&drift, 256.0), ArtifactType::Movement);
        }
        // An f32 stream widened to f64: most steps identical, the rest one f32 ulp apart.
        let ramp: Vec<f64> = (0..256_u16)
            .map(|i| f64::from(0.1_f32 * f32::from(i)))
            .collect();
        assert!(max_step_robust_z(&ramp) < MOVEMENT_STEP_ROBUST_Z);
        assert_ne!(classify_artifact(&ramp, 256.0), ArtifactType::Movement);
        // 12-bit-style quantisation (0.488 µV per step) of physiological alpha.
        let lsb = 0.488_281_25_f64;
        for amp in [5.0_f64, 20.0] {
            let alpha: Vec<f64> = (0..2048)
                .map(|i| (amp * (2.0 * PI * 10.0 * f64::from(i) / 256.0).sin() / lsb).round() * lsb)
                .collect();
            assert!(max_step_robust_z(&alpha) < 2.0, "quantised alpha {amp} µV");
        }
        // The score has no scale: a lone sample on an exactly flat window is a spike whatever its
        // size, so 1e-300 and 300 µV score the same (255 / (2 √(π/2)) for 256 samples). An exactly
        // flat window is not physiological EEG; real windows carry noise.
        let mut tiny = vec![0.0_f64; 256];
        tiny[128] = 1e-300;
        let mut large = vec![0.0_f64; 256];
        large[128] = 300.0;
        let expected = 255.0 / (2.0 * core::f64::consts::FRAC_PI_2.sqrt());
        assert!((max_step_robust_z(&tiny) - expected).abs() < 1e-9);
        assert!((max_step_robust_z(&large) - expected).abs() < 1e-9);
    }

    #[test]
    fn a_non_finite_sample_is_not_clean() {
        let mut signal: Vec<f64> = (0..256)
            .map(|i| 20.0 * (2.0 * PI * 10.0 * f64::from(i) / 256.0).sin())
            .collect();
        signal[100] = f64::NAN;
        assert_eq!(max_step_robust_z(&signal), f64::INFINITY);
        assert_eq!(classify_artifact(&signal, 256.0), ArtifactType::Movement);
        signal[100] = f64::INFINITY;
        assert_eq!(max_step_robust_z(&signal), f64::INFINITY);
    }

    #[test]
    fn steps_and_spikes_on_eeg_are_movement() {
        for seed in 1..=20_u64 {
            let bg = background(2048, seed, 15.0);
            let step: Vec<f64> = bg
                .iter()
                .enumerate()
                .map(|(i, b)| b + if i >= 1024 { 300.0 } else { 0.0 })
                .collect();
            assert_eq!(
                classify_artifact(&step, 256.0),
                ArtifactType::Movement,
                "step seed {seed}"
            );
            let mut spike = bg.clone();
            spike[700] += 300.0;
            assert_eq!(
                classify_artifact(&spike, 256.0),
                ArtifactType::Movement,
                "spike seed {seed}"
            );
        }
    }

    #[test]
    fn robust_step_z_matches_its_definition_and_threshold_is_strict() {
        // Nine steps of +1, nine of -1 and one of k (19 steps): the median step is +1, the
        // deviations are 0 (nine), 2 (nine) and k - 1, so their median is 2 and the score is
        // (k - 1) / (2 × 1.4826).
        let mut signal = vec![0.0_f64];
        for i in 0_usize..18 {
            let last = *signal.last().unwrap();
            signal.push(last + if i.is_multiple_of(2) { 1.0 } else { -1.0 });
        }
        let k = 1.0 + MOVEMENT_STEP_ROBUST_Z * 2.0 * 1.4826;
        let last = *signal.last().unwrap();
        signal.push(last + k);
        let z = max_step_robust_z(&signal);
        assert!((z - MOVEMENT_STEP_ROBUST_Z).abs() < 1e-9, "z = {z}");
        assert!(z <= MOVEMENT_STEP_ROBUST_Z + 1e-9);
        let mut bigger = signal.clone();
        *bigger.last_mut().unwrap() += 0.01;
        assert!(max_step_robust_z(&bigger) > MOVEMENT_STEP_ROBUST_Z);
        // Flat, single-step, too short.
        assert_eq!(max_step_robust_z(&[3.0; 64]), 0.0);
        let mut flat_jump = vec![0.0_f64; 64];
        flat_jump[40..].iter_mut().for_each(|v| *v = 1e-6);
        // Zero MAD: the spread falls back to √(π/2) × the mean absolute deviation, so a
        // single step on a flat window of n samples scores (n - 1) / √(π/2), whatever its size.
        let expected = 63.0 / core::f64::consts::FRAC_PI_2.sqrt();
        assert!((max_step_robust_z(&flat_jump) - expected).abs() < 1e-9);
        let mut big_jump = vec![0.0_f64; 64];
        big_jump[40..].iter_mut().for_each(|v| *v = 5e3);
        assert!((max_step_robust_z(&big_jump) - expected).abs() < 1e-9);
        assert_eq!(classify_artifact(&flat_jump, 256.0), ArtifactType::Movement);
        assert_eq!(max_step_robust_z(&[0.0, 5.0]), 0.0);
    }

    #[test]
    fn test_artifact_empty_signal() {
        assert_eq!(classify_artifact(&[], 256.0), ArtifactType::Clean);
    }

    #[test]
    fn test_artifact_short_signal() {
        let signal = vec![50.0, -50.0, 50.0];
        let result = classify_artifact(&signal, 256.0);
        // Short signal falls through to amplitude-only check
        assert!(result == ArtifactType::Clean || result == ArtifactType::Movement);
    }

    #[test]
    fn test_artifact_high_amplitude_detected() {
        // Very high amplitude → some artifact type detected
        let mut signal = vec![0.0f64; 256];
        for (i, s) in signal.iter_mut().enumerate() {
            *s = 200.0 * (2.0 * PI * 2.0 * i as f64 / 256.0).sin();
        }
        let result = classify_artifact(&signal, 256.0);
        assert_ne!(
            result,
            ArtifactType::Clean,
            "200µV signal should be flagged"
        );
    }

    #[test]
    fn test_excess_kurtosis_and_impulsive_transient_detection() {
        let proc = EEGProcessor::new(256.0, 256);

        // Degenerate / invalid inputs return None and are not flagged by kurtosis alone.
        assert_eq!(excess_kurtosis(&[1.0, 2.0, 3.0]), None);
        assert_eq!(excess_kurtosis(&[5.0; 64]), None);
        assert_eq!(excess_kurtosis(&[1.0, f64::NAN, 2.0, 3.0]), None);
        assert!(!proc.has_kurtosis_artifact(&[5.0; 64], DEFAULT_EXCESS_KURTOSIS_THRESHOLD));

        // Pure 10 Hz sine has theoretical excess kurtosis -1.5.
        let clean = alpha_signal(2048, 256.0);
        let k_clean = excess_kurtosis(&clean).expect("finite sine kurtosis");
        assert!(
            (k_clean + 1.5).abs() < 1e-6,
            "expected -1.5 for pure sine, got {k_clean}"
        );
        assert!(!proc.has_kurtosis_artifact(&clean, DEFAULT_EXCESS_KURTOSIS_THRESHOLD));

        // Sub-threshold brief blink (110 uV peak, 150 ms) in 20 uV alpha: p-p < 150 uV, kurtosis > 5.
        let mut blink: Vec<f64> = (0..2048)
            .map(|i| 20.0 * (2.0 * PI * 10.0 * i as f64 / 256.0).sin())
            .collect();
        for k in 0..38 {
            blink[900 + k] += 110.0 * (PI * k as f64 / 38.0).sin();
        }
        assert!(!proc.has_artifact(&blink));
        let k_blink = excess_kurtosis(&blink).expect("finite blink kurtosis");
        assert!(
            k_blink > DEFAULT_EXCESS_KURTOSIS_THRESHOLD,
            "expected excess kurtosis > 5.0 for brief blink, got {k_blink}"
        );
        assert!(proc.has_kurtosis_artifact(&blink, DEFAULT_EXCESS_KURTOSIS_THRESHOLD));
        // Strict `>` contract: exact equality with the measured kurtosis is NOT flagged,
        // while any threshold strictly below it is flagged.
        assert!(!proc.has_kurtosis_artifact(&blink, k_blink));
        assert!(proc.has_kurtosis_artifact(&blink, k_blink - 1.0e-9));
    }

    #[test]
    fn classify_artifact_detects_muscle_and_blink_on_non_power_of_two_windows() {
        // 500 samples = 2.0 s @ 250 Hz (non-power-of-two, realistic EEG epoch length).
        let muscle_500: Vec<f64> = (0..500)
            .map(|i| 45.0 * (2.0 * PI * 50.0 * i as f64 / 250.0).sin())
            .collect();
        assert_eq!(
            classify_artifact(&muscle_500, 250.0),
            ArtifactType::Muscle,
            "500-sample 50 Hz 90 uVpp muscle epoch must not bypass spectral classification"
        );

        let blink_500: Vec<f64> = (0..500)
            .map(|i| 65.0 * (2.0 * PI * 2.0 * i as f64 / 250.0).sin())
            .collect();
        assert_eq!(
            classify_artifact(&blink_500, 250.0),
            ArtifactType::Blink,
            "500-sample 2 Hz 130 uVpp blink epoch must be detected spectrally"
        );
    }
}
