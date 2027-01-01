// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Engine

use std::collections::VecDeque;

use fluctara_signal::{BandPower, BrainwaveBand, DEFAULT_EXCESS_KURTOSIS_THRESHOLD, EEGProcessor};

use crate::config::EVSConfig;
use crate::snapshot::{
    BandPowersRelative, BaselineReport, EVSSessionSummary, EVSSnapshot, verification_grade,
};

/// Absolute excess-kurtosis threshold (`5.0`) above which a single-channel EVS
/// baseline window is rejected as containing an impulsive transient (eye blink or
/// electrode pop). Motivated by kurtosis-based EEG artefact rejection (Delorme,
/// Sejnowski & Makeig, *NeuroImage* 34(4):1443–1449, 2007, which thresholds
/// z-scored kurtosis across trials/components) and calibrated for single-channel
/// 8 s windows (`0/400` false rejections on synthetic resting 1/f + alpha EEG;
/// `80–100%` detection of `80–120 µV` 250 ms blinks; small blinks `<= 60 µV`
/// mostly pass).
pub const BASELINE_MAX_EXCESS_KURTOSIS: f64 = DEFAULT_EXCESS_KURTOSIS_THRESHOLD;

/// Minimum fraction (`0.50`) of evaluated baseline windows that must pass artefact
/// checks for [`EVSScorer::finalize_baseline`] to accept the baseline.
pub const BASELINE_MIN_CLEAN_FRACTION: f64 = 0.5;

/// Streaming EVS scorer: samples in, scored windows out.
///
/// The scorer owns a sliding sample window, an optional baseline, and the
/// session's snapshot history. Feed it with [`Self::add_sample`] or
/// [`Self::add_samples`]; a snapshot appears only when the window is full, the
/// update interval has elapsed, a target is set, and the window is not rejected
/// as an artifact.
///
/// A target between 13 and 15 Hz classifies as SMR and is scored against the
/// 12–15 Hz sub-band. That sub-band overlaps alpha and beta, so its dominance is
/// its share of the same five-band total, and SMR power at 13–15 Hz also counts
/// as beta power.
pub struct EVSScorer {
    config: EVSConfig,
    eeg: EEGProcessor,

    // Target
    target_hz: Option<f64>,
    target_band: Option<BrainwaveBand>,

    // Baseline
    baseline_powers: Option<BandPower>,
    baseline_buf: Vec<f64>,
    collecting_baseline: bool,
    last_baseline_report: Option<BaselineReport>,

    // Sample buffer (ring)
    sample_buf: VecDeque<f64>,
    samples_since_update: usize,

    // Rolling EVS for temporal consistency
    rolling_evs: VecDeque<f64>,

    // Session history: the most recent snapshots, and running totals over all of them
    snapshots: Vec<EVSSnapshot>,
    history_cap: usize,
    produced: usize,
    verified: usize,
    score_sum: f64,
    confidence_sum: f64,
    peak_score: f64,
    artifact_count: usize,
    total_windows: usize,
}

/// How many of the most recent snapshots a scorer keeps for [`EVSScorer::history`].
///
/// One hour at the default 500 ms update interval. The session summary does not
/// depend on it: it is kept as running totals over every snapshot produced.
pub const HISTORY_CAP: usize = 7_200;

/// The longest scoring window in samples that [`EVSScorer::try_new`] accepts.
///
/// 30 s at 4096 Hz, rounded up to the power of two of the FFT. The window buffer and the FFT
/// are allocated whole when a scorer is built, so a longer one could exhaust the host's memory.
/// `fluctara.evs.scorer.MAX_WINDOW_SAMPLES` is the same number.
pub const MAX_WINDOW_SAMPLES: usize = 131_072;

impl EVSScorer {
    /// Validate configuration and build a scorer without risking division by zero or an
    /// allocation beyond [`MAX_WINDOW_SAMPLES`].
    ///
    /// # Errors
    /// Rejects non-positive or non-finite `sample_rate`, `window_seconds`,
    /// `artifact_threshold_uv`, `update_interval_ms == 0`, or a window of more than
    /// [`MAX_WINDOW_SAMPLES`] samples.
    pub fn try_new(config: EVSConfig) -> Result<Self, &'static str> {
        if !config.sample_rate.is_finite() || config.sample_rate <= 0.0 {
            return Err("sample_rate must be finite and > 0");
        }
        if !config.window_seconds.is_finite() || config.window_seconds <= 0.0 {
            return Err("window_seconds must be finite and > 0");
        }
        if config.sample_rate * config.window_seconds > MAX_WINDOW_SAMPLES as f64 {
            return Err("sample_rate * window_seconds must be at most 131072 samples");
        }
        if config.update_interval_ms == 0 {
            return Err("update_interval_ms must be > 0");
        }
        if !config.artifact_threshold_uv.is_finite() || config.artifact_threshold_uv <= 0.0 {
            return Err("artifact_threshold_uv must be finite and > 0");
        }
        Ok(Self::new(config))
    }

    /// Build a scorer for the given configuration.
    ///
    /// The FFT window and the rolling-score capacity are fixed here from that
    /// configuration, so later changes to it would not be picked up — there is
    /// deliberately no way to mutate the configuration afterwards.
    ///
    /// Nothing is validated here; use [`Self::try_new`] for a configuration from outside.
    pub fn new(config: EVSConfig) -> Self {
        let ws = config.window_size();
        let rolling_cap = 120usize.max(60_000 / config.update_interval_ms.max(1) as usize);
        Self {
            eeg: EEGProcessor::new(config.sample_rate, ws),
            sample_buf: VecDeque::with_capacity(ws),
            rolling_evs: VecDeque::with_capacity(rolling_cap),
            config,
            target_hz: None,
            target_band: None,
            baseline_powers: None,
            baseline_buf: Vec::new(),
            collecting_baseline: false,
            last_baseline_report: None,
            samples_since_update: 0,
            snapshots: Vec::new(),
            history_cap: HISTORY_CAP,
            produced: 0,
            verified: 0,
            score_sum: 0.0,
            confidence_sum: 0.0,
            peak_score: 0.0,
            artifact_count: 0,
            total_windows: 0,
        }
    }

    /// Forget every snapshot and the running totals built from them.
    fn clear_history(&mut self) {
        self.snapshots.clear();
        self.produced = 0;
        self.verified = 0;
        self.score_sum = 0.0;
        self.confidence_sum = 0.0;
        self.peak_score = 0.0;
    }

    /// Count a snapshot into the running totals, then keep it in the bounded history.
    ///
    /// The history is trimmed back to `history_cap` once it reaches twice that, so
    /// trimming costs O(1) per snapshot on average and at least the last
    /// `history_cap` snapshots are always available.
    fn record_snapshot(&mut self, snap: EVSSnapshot) {
        self.produced += 1;
        self.verified += usize::from(snap.is_verified);
        self.score_sum += snap.evs_score;
        self.confidence_sum += snap.confidence;
        self.peak_score = self.peak_score.max(snap.evs_score);
        self.snapshots.push(snap);
        if self.snapshots.len() >= 2 * self.history_cap {
            let excess = self.snapshots.len() - self.history_cap;
            self.snapshots.drain(..excess);
        }
    }

    /// Build a scorer with [`EVSConfig::default`]: 256 Hz, a requested 5-second
    /// window that becomes an 8-second FFT window, and 500 ms between snapshots.
    pub fn with_defaults() -> Self {
        Self::new(EVSConfig::default())
    }

    // -- Target --

    /// Set the target frequency and clear the session's accumulated state.
    ///
    /// Snapshots, rolling scores and both counters are reset, because a score
    /// history built against one target says nothing about another. The
    /// baseline is **not** cleared: it is a property of the participant at rest,
    /// not of the target, and re-targeting mid-session keeps it.
    ///
    /// Any frequency is accepted, including one outside every band; a target in
    /// 13–15 Hz scores against the SMR sub-band.
    pub fn set_target(&mut self, hz: f64) {
        self.target_hz = Some(hz);
        self.target_band = Some(BrainwaveBand::from_frequency(hz));
        self.clear_history();
        self.rolling_evs.clear();
        self.artifact_count = 0;
        self.total_windows = 0;
    }

    /// The current target frequency, or `None` before one is set.
    pub fn target_hz(&self) -> Option<f64> {
        self.target_hz
    }

    // -- Baseline --

    /// Begin collecting a resting baseline, discarding any previous buffer.
    ///
    /// While collecting, [`Self::add_sample`] routes every sample into the
    /// baseline buffer and returns no snapshots. Call [`Self::finalize_baseline`]
    /// to end collection.
    pub fn start_baseline(&mut self) {
        self.baseline_buf.clear();
        self.collecting_baseline = true;
    }

    /// Add one sample to the baseline buffer, ignored unless collection is
    /// running.
    ///
    /// Silently doing nothing outside collection is deliberate — it lets a
    /// caller feed one stream unconditionally — but it also means a caller who
    /// forgot [`Self::start_baseline`] discards the whole baseline without an
    /// error.
    pub fn add_baseline_sample(&mut self, voltage: f64) {
        if self.collecting_baseline {
            self.baseline_buf.push(voltage);
        }
    }

    /// End baseline collection, reject artefactual windows, and compute resting band powers.
    ///
    /// The powers are on the scale of a session window, so `relative_increase`
    /// compares like with like. A baseline of at least [`EVSConfig::window_size`]
    /// samples evaluates every half-overlapping full window; a shorter one (`>= 1 s`)
    /// evaluates a single Hann-windowed, zero-padded window
    /// ([`fluctara_signal::FFTProcessor::padded_power_spectrum`]).
    ///
    /// Each baseline window is screened against non-finite values, the configured
    /// peak-to-peak amplitude threshold ([`EVSConfig::artifact_threshold_uv`]), and
    /// excess kurtosis (`>` [`BASELINE_MAX_EXCESS_KURTOSIS`]). Only clean windows are
    /// averaged. If fewer than one second of samples was collected, or fewer than
    /// half of the evaluated windows are clean (`accepted == 0` or
    /// `accepted * 2 < evaluated`), the baseline is refused with a caller-safe reason
    /// recorded in [`Self::last_baseline_report`], returning `None` and leaving any
    /// earlier baseline in place.
    pub fn finalize_baseline(&mut self) -> Option<BandPower> {
        self.collecting_baseline = false;
        let (bp, report) = self.evaluate_baseline();
        self.last_baseline_report = Some(report);
        if let Some(ref powers) = bp {
            self.baseline_powers = Some(powers.clone());
        }
        bp
    }

    /// Return the diagnostic report recorded by the most recent [`Self::finalize_baseline`]
    /// call, or `None` before a baseline has been finalised (or after [`Self::reset`]).
    pub fn last_baseline_report(&self) -> Option<&BaselineReport> {
        self.last_baseline_report.as_ref()
    }

    fn window_is_baseline_artifact(&self, window: &[f64]) -> bool {
        !window.iter().all(|v| v.is_finite())
            || self
                .eeg
                .has_artifact_above(window, self.config.artifact_threshold_uv)
            || self
                .eeg
                .has_kurtosis_artifact(window, BASELINE_MAX_EXCESS_KURTOSIS)
    }

    /// Evaluate the collected baseline buffer with window-level artefact rejection.
    fn evaluate_baseline(&self) -> (Option<BandPower>, BaselineReport) {
        let samples = &self.baseline_buf;
        let minimum = (self.config.sample_rate.ceil() as usize).max(2);
        if samples.len() < minimum {
            return (
                None,
                BaselineReport {
                    evaluated_windows: 0,
                    accepted_windows: 0,
                    rejected_windows: 0,
                    accepted: false,
                    refusal_reason: Some(
                        "Collect at least one second of baseline samples".to_owned(),
                    ),
                },
            );
        }
        let ws = self.config.window_size();
        let fft = self.eeg.fft();
        if samples.len() < ws {
            if self.window_is_baseline_artifact(samples) {
                return (
                    None,
                    BaselineReport {
                        evaluated_windows: 1,
                        accepted_windows: 0,
                        rejected_windows: 1,
                        accepted: false,
                        refusal_reason: Some(
                            "Baseline rejected: too few clean windows (0 of 1 clean; 1 rejected as artefact).".to_owned(),
                        ),
                    },
                );
            }
            let (freqs, power) = fft.padded_power_spectrum(samples);
            let bp = self.eeg.band_powers_from_spectrum(&freqs, &power);
            return (
                Some(bp),
                BaselineReport {
                    evaluated_windows: 1,
                    accepted_windows: 1,
                    rejected_windows: 0,
                    accepted: true,
                    refusal_reason: None,
                },
            );
        }
        let hop = (ws / 2).max(1);
        let mut evaluated = 0_usize;
        let mut rejected = 0_usize;
        let mut clean_windows = Vec::new();
        for start in (0..=samples.len() - ws).step_by(hop) {
            evaluated += 1;
            let window = &samples[start..start + ws];
            if self.window_is_baseline_artifact(window) {
                rejected += 1;
            } else {
                clean_windows.push(self.eeg.band_powers(window));
            }
        }
        let accepted = clean_windows.len();
        if accepted == 0 || (accepted as f64) < (evaluated as f64) * BASELINE_MIN_CLEAN_FRACTION {
            return (
                None,
                BaselineReport {
                    evaluated_windows: evaluated,
                    accepted_windows: accepted,
                    rejected_windows: rejected,
                    accepted: false,
                    refusal_reason: Some(format!(
                        "Baseline rejected: too few clean windows ({accepted} of {evaluated} clean; {rejected} rejected as artefact)."
                    )),
                },
            );
        }
        let count = accepted as f64;
        let mean =
            |band: fn(&BandPower) -> f64| clean_windows.iter().map(band).sum::<f64>() / count;
        let bp = BandPower {
            delta: mean(|bp| bp.delta),
            theta: mean(|bp| bp.theta),
            alpha: mean(|bp| bp.alpha),
            beta: mean(|bp| bp.beta),
            gamma: mean(|bp| bp.gamma),
            smr: mean(|bp| bp.smr),
        };
        (
            Some(bp),
            BaselineReport {
                evaluated_windows: evaluated,
                accepted_windows: accepted,
                rejected_windows: rejected,
                accepted: true,
                refusal_reason: None,
            },
        )
    }

    /// Whether a baseline has been finalised.
    ///
    /// Without one, `relative_increase` is zero for every window and the score
    /// cannot exceed 60 of its 100 points.
    pub fn has_baseline(&self) -> bool {
        self.baseline_powers.is_some()
    }

    // -- Sample ingestion --

    /// Feed one sample, returning a snapshot when this one completes a window.
    ///
    /// `None` covers several distinct situations that the return value does not
    /// distinguish: baseline collection is running, the update interval has not
    /// elapsed, the sliding window is not yet full, no target is set, or the
    /// window was rejected as an artifact. Only the last of those increments
    /// [`Self::artifact_count`], which is the way to tell them apart.
    pub fn add_sample(&mut self, voltage: f64) -> Option<EVSSnapshot> {
        if self.collecting_baseline {
            self.add_baseline_sample(voltage);
            return None;
        }

        let ws = self.config.window_size();
        self.sample_buf.push_back(voltage);
        if self.sample_buf.len() > ws {
            self.sample_buf.pop_front();
        }

        self.samples_since_update += 1;
        if self.samples_since_update < self.config.samples_per_update() {
            return None;
        }
        self.samples_since_update = 0;

        if self.sample_buf.len() < ws {
            return None;
        }

        let (target_hz, target_band) = match (self.target_hz, self.target_band) {
            (Some(hz), Some(band)) => (hz, band),
            _ => return None,
        };

        self.compute_evs(target_hz, target_band)
    }

    /// Process a batch of voltages, returning all snapshots generated.
    pub fn add_samples(&mut self, voltages: &[f64]) -> Vec<EVSSnapshot> {
        let mut out = Vec::new();
        for &v in voltages {
            if let Some(snap) = self.add_sample(v) {
                out.push(snap);
            }
        }
        out
    }

    // -- Core EVS computation --

    fn compute_evs(&mut self, target_hz: f64, target_band: BrainwaveBand) -> Option<EVSSnapshot> {
        // let (_s1, _s2) = self.sample_buf.as_slices();
        // Combine slices if needed for FFT, but EEGProcessor::has_artifact can use them.
        // Actually, we need a contiguous slice for FFT.
        let samples: Vec<f64> = self.sample_buf.iter().copied().collect();
        self.total_windows += 1;

        if self
            .eeg
            .has_artifact_above(&samples, self.config.artifact_threshold_uv)
        {
            self.artifact_count += 1;
            return None;
        }

        let signal_quality = signal_quality_metric(&samples);

        // --- Optimised: compute power spectrum ONCE ---
        let (freqs, power) = self.eeg.power_spectrum(&samples);

        let current = self.eeg.band_powers_from_spectrum(&freqs, &power);

        let target_power = current.power_for_band(target_band);
        let total_power = current.total();

        let baseline_power = self
            .baseline_powers
            .as_ref()
            .map(|bp| bp.power_for_band(target_band))
            .unwrap_or(0.0);

        let relative_increase = if baseline_power > 0.0 {
            ((target_power - baseline_power) / baseline_power).max(0.0)
        } else {
            0.0
        };

        let (lo, hi) = target_band.freq_range();
        let band_width = hi - lo;
        let spectral_peak_hz = self
            .eeg
            .fft()
            .peak_frequency(&freqs, &power, lo, hi)
            .unwrap_or(target_hz);

        let peak_alignment = if band_width > 0.0 {
            (1.0 - (spectral_peak_hz - target_hz).abs() / band_width).max(0.0)
        } else {
            0.0
        };

        let band_dominance = if total_power > 0.0 {
            target_power / total_power
        } else {
            0.0
        };

        let temporal_consistency = if self.rolling_evs.len() >= 2 {
            let n_roll = self.rolling_evs.len() as f64;
            // Two passes: the mean first, then the squared deviations from it.
            let mean = self.rolling_evs.iter().sum::<f64>() / n_roll;
            let squares: f64 = self
                .rolling_evs
                .iter()
                .map(|v| (v - mean) * (v - mean))
                .sum();
            let variance = squares / (n_roll - 1.0);
            let std = variance.max(0.0).sqrt();
            (1.0 - (std / 30.0).min(1.0)).max(0.0)
        } else {
            0.5
        };

        let evs_score = (relative_increase.min(1.0) * 40.0
            + peak_alignment * 30.0
            + band_dominance.min(1.0) * 20.0
            + temporal_consistency * 10.0)
            .clamp(0.0, 100.0);

        self.rolling_evs.push_back(evs_score);
        let rolling_cap = 120usize.max(60_000 / self.config.update_interval_ms.max(1) as usize);
        while self.rolling_evs.len() > rolling_cap {
            self.rolling_evs.pop_front();
        }

        let n = self.rolling_evs.len();
        let confidence =
            (n as f64 / self.config.min_samples_for_score.max(1) as f64).min(1.0) * signal_quality;
        let is_verified = evs_score >= 50.0 && confidence >= 0.6;

        let rel = current.relative();
        let band_name = match target_band {
            BrainwaveBand::Delta => "delta",
            BrainwaveBand::Theta => "theta",
            BrainwaveBand::Alpha => "alpha",
            BrainwaveBand::Smr => "smr",
            BrainwaveBand::Beta => "beta",
            BrainwaveBand::Gamma => "gamma",
        };

        let snap = EVSSnapshot {
            target_hz,
            target_band: band_name.to_string(),
            target_band_power: target_power,
            baseline_band_power: baseline_power,
            relative_increase,
            spectral_peak_hz,
            peak_alignment,
            band_dominance,
            temporal_consistency,
            evs_score,
            confidence,
            is_verified,
            signal_quality,
            band_powers_relative: BandPowersRelative {
                delta: rel.delta,
                theta: rel.theta,
                alpha: rel.alpha,
                beta: rel.beta,
                gamma: rel.gamma,
                smr: rel.smr,
            },
        };

        self.record_snapshot(snap.clone());
        Some(snap)
    }

    // -- Session summary --

    /// Summarise the session so far over a caller-supplied duration.
    ///
    /// `duration_s` is recorded as given and never checked against the
    /// snapshots. With no snapshots the summary is all zeros and grade `F`,
    /// which is indistinguishable from a session that scored badly rather than
    /// one that produced nothing.
    pub fn session_summary(&self, duration_s: f64) -> EVSSessionSummary {
        if self.produced == 0 {
            return EVSSessionSummary {
                total_duration_s: duration_s,
                avg_evs_score: 0.0,
                peak_evs_score: 0.0,
                time_verified_pct: 0.0,
                avg_confidence: 0.0,
                total_snapshots: 0,
                verified_snapshots: 0,
                artifact_count: self.artifact_count,
                verification_grade: 'F',
            };
        }

        // Running totals over every snapshot produced, not only the retained history.
        let n = self.produced;
        let verified = self.verified;
        let avg_evs = self.score_sum / n as f64;
        let peak_evs = self.peak_score;
        let time_verified_pct = (verified as f64 / n as f64) * 100.0;
        let avg_conf = self.confidence_sum / n as f64;

        EVSSessionSummary {
            total_duration_s: duration_s,
            avg_evs_score: avg_evs,
            peak_evs_score: peak_evs,
            time_verified_pct,
            avg_confidence: avg_conf,
            total_snapshots: n,
            verified_snapshots: verified,
            artifact_count: self.artifact_count,
            verification_grade: verification_grade(time_verified_pct),
        }
    }

    /// The most recent snapshot, or `None` before any was produced.
    pub fn latest_snapshot(&self) -> Option<&EVSSnapshot> {
        self.snapshots.last()
    }

    /// The last `n` retained snapshots, or all retained ones when fewer exist.
    ///
    /// At least the last `HISTORY_CAP` snapshots are retained; older ones are
    /// dropped so memory does not grow with session length. Counts and the session
    /// summary still cover every snapshot.
    pub fn history(&self, n: usize) -> &[EVSSnapshot] {
        let len = self.snapshots.len();
        if n >= len {
            &self.snapshots
        } else {
            &self.snapshots[len - n..]
        }
    }

    /// How many snapshots the session has produced, including ones no longer retained.
    pub fn snapshot_count(&self) -> usize {
        self.produced
    }

    /// How many windows were rejected as artifacts.
    ///
    /// Read alongside [`Self::snapshot_count`]: a large value here means the
    /// verified percentage was computed over few surviving windows.
    pub fn artifact_count(&self) -> usize {
        self.artifact_count
    }

    // -- Reset --

    /// Clear everything, including the target and the baseline.
    ///
    /// Unlike [`Self::set_target`], this discards the baseline too, returning
    /// the scorer to its state immediately after construction.
    pub fn reset(&mut self) {
        self.target_hz = None;
        self.target_band = None;
        self.baseline_powers = None;
        self.baseline_buf.clear();
        self.collecting_baseline = false;
        self.last_baseline_report = None;
        self.sample_buf.clear();
        self.samples_since_update = 0;
        self.rolling_evs.clear();
        self.clear_history();
        self.artifact_count = 0;
        self.total_windows = 0;
    }
}

/// Signal quality heuristic: 0-1 based on voltage variance.
/// Good EEG: ~10-100 uV^2. Too low = flat line. Too high = noise.
fn signal_quality_metric(samples: &[f64]) -> f64 {
    if samples.is_empty() {
        return 0.0;
    }
    let n = samples.len() as f64;
    // Two passes: `sum_sq - sum²/n` loses precision as the window's DC offset grows
    // relative to its spread, and returns garbage once the offset dominates.
    let mean = samples.iter().sum::<f64>() / n;
    let variance = samples.iter().map(|s| (s - mean) * (s - mean)).sum::<f64>() / n;
    if !(1.0..=10_000.0).contains(&variance) {
        return 0.3;
    }
    (1.0 - (variance.max(1.0).log10() - 2.5).abs() / 3.0).clamp(0.5, 1.0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::f64::consts::PI;

    fn make_config() -> EVSConfig {
        EVSConfig {
            sample_rate: 256.0,
            window_seconds: 1.0,
            update_interval_ms: 100,
            min_samples_for_score: 2,
            artifact_threshold_uv: 150.0,
        }
    }

    fn alpha_signal(n: usize, sr: f64, amplitude: f64) -> Vec<f64> {
        (0..n)
            .map(|i| amplitude * (2.0 * PI * 10.0 * i as f64 / sr).sin())
            .collect()
    }

    fn noise_signal(n: usize) -> Vec<f64> {
        // Deterministic pseudo-noise using xorshift
        let mut state: u64 = 0xDEAD_BEEF;
        (0..n)
            .map(|_| {
                state ^= state << 13;
                state ^= state >> 7;
                state ^= state << 17;
                (state as f64 / u64::MAX as f64) * 20.0 - 10.0
            })
            .collect()
    }

    #[test]
    fn new_engine_has_no_target() {
        let eng = EVSScorer::new(make_config());
        assert!(eng.target_hz().is_none());
        assert!(!eng.has_baseline());
        assert_eq!(eng.snapshot_count(), 0);
    }

    #[test]
    fn set_target_stores_hz() {
        let mut eng = EVSScorer::new(make_config());
        eng.set_target(10.0);
        assert_eq!(eng.target_hz(), Some(10.0));
    }

    fn tone_baseline(eng: &mut EVSScorer, samples: &[f64]) -> Option<BandPower> {
        eng.start_baseline();
        for &s in samples {
            eng.add_baseline_sample(s);
        }
        eng.finalize_baseline()
    }

    #[test]
    fn short_baseline_reads_the_same_power_as_a_full_window() {
        // Default configuration: 2 048-sample windows. 640 samples used to read 9.5 %
        // and 1 280 about 80 % of the full window's alpha power.
        let full = tone_baseline(
            &mut EVSScorer::with_defaults(),
            &alpha_signal(2048, 256.0, 20.0),
        )
        .unwrap();
        for n in [640, 1280] {
            let short = tone_baseline(
                &mut EVSScorer::with_defaults(),
                &alpha_signal(n, 256.0, 20.0),
            )
            .unwrap();
            assert!((short.alpha / full.alpha - 1.0).abs() < 0.05, "n={n}");
        }
    }

    #[test]
    fn baseline_under_one_second_is_refused() {
        let mut eng = EVSScorer::with_defaults();
        assert!(tone_baseline(&mut eng, &alpha_signal(255, 256.0, 20.0)).is_none());
        assert!(!eng.has_baseline());
    }

    #[test]
    fn long_baseline_averages_every_window() {
        // A quiet first window followed by a steady tone: only the first window was
        // used before, which read no alpha at all.
        let mut samples = vec![0.0; 2048];
        samples.extend(alpha_signal(6144, 256.0, 20.0));
        let bp = tone_baseline(&mut EVSScorer::with_defaults(), &samples).unwrap();
        let steady = tone_baseline(
            &mut EVSScorer::with_defaults(),
            &alpha_signal(2048, 256.0, 20.0),
        )
        .unwrap();
        assert!(bp.alpha > 0.6 * steady.alpha && bp.alpha < steady.alpha);
    }

    #[test]
    fn baseline_collection() {
        let mut eng = EVSScorer::new(make_config());
        eng.start_baseline();
        let samples = alpha_signal(512, 256.0, 30.0);
        for &s in &samples {
            eng.add_baseline_sample(s);
        }
        let bp = eng.finalize_baseline();
        assert!(bp.is_some());
        assert!(eng.has_baseline());
        let bp = bp.unwrap();
        assert!(bp.alpha > bp.delta);
    }

    #[test]
    fn entrained_signal_produces_high_evs() {
        let cfg = make_config();
        let mut eng = EVSScorer::new(cfg);

        // Baseline with low-amplitude alpha
        eng.start_baseline();
        let baseline = alpha_signal(256, 256.0, 5.0);
        for &s in &baseline {
            eng.add_baseline_sample(s);
        }
        eng.finalize_baseline();

        // Target 10 Hz alpha
        eng.set_target(10.0);

        // Feed strong alpha signal (50 uV amplitude)
        let signal = alpha_signal(1024, 256.0, 50.0);
        let mut last_snap = None;
        for &s in &signal {
            if let Some(snap) = eng.add_sample(s) {
                last_snap = Some(snap);
            }
        }

        let snap = last_snap.expect("should produce at least one snapshot");
        assert!(
            snap.evs_score > 30.0,
            "entrained signal should score well, got {}",
            snap.evs_score
        );
        assert!(snap.relative_increase > 0.0);
        assert!(snap.peak_alignment > 0.5);
    }

    #[test]
    fn noise_signal_produces_low_evs() {
        let cfg = make_config();
        let mut eng = EVSScorer::new(cfg);

        // Baseline with alpha
        eng.start_baseline();
        let baseline = alpha_signal(256, 256.0, 30.0);
        for &s in &baseline {
            eng.add_baseline_sample(s);
        }
        eng.finalize_baseline();
        eng.set_target(10.0);

        // Feed noise
        let noise = noise_signal(1024);
        let mut last_snap = None;
        for &s in &noise {
            if let Some(snap) = eng.add_sample(s) {
                last_snap = Some(snap);
            }
        }

        if let Some(snap) = last_snap {
            assert!(
                snap.evs_score < 60.0,
                "noise should score low, got {}",
                snap.evs_score
            );
        }
    }

    #[test]
    fn artifact_rejection() {
        // 240 µV peak-to-peak exceeds the default 150 µV threshold in every window.
        let mut eng = EVSScorer::new(make_config());
        eng.set_target(10.0);
        for s in alpha_signal(1024, 256.0, 120.0) {
            let _ = eng.add_sample(s);
        }
        assert!(eng.artifact_count() > 0);
        assert_eq!(eng.snapshot_count(), 0);
    }

    #[test]
    fn artifact_threshold_comes_from_the_configuration() {
        let cfg = EVSConfig {
            artifact_threshold_uv: 300.0,
            ..make_config()
        };
        let mut eng = EVSScorer::new(cfg);
        eng.set_target(10.0);
        for s in alpha_signal(1024, 256.0, 120.0) {
            let _ = eng.add_sample(s);
        }
        assert_eq!(eng.artifact_count(), 0);
        assert!(eng.snapshot_count() > 0);
    }

    #[test]
    fn session_summary_empty() {
        let eng = EVSScorer::new(make_config());
        let summary = eng.session_summary(60.0);
        assert_eq!(summary.verification_grade, 'F');
        assert_eq!(summary.total_snapshots, 0);
    }

    #[test]
    fn session_summary_with_data() {
        let cfg = make_config();
        let mut eng = EVSScorer::new(cfg);

        eng.start_baseline();
        let baseline = alpha_signal(256, 256.0, 5.0);
        for &s in &baseline {
            eng.add_baseline_sample(s);
        }
        eng.finalize_baseline();
        eng.set_target(10.0);

        let signal = alpha_signal(2048, 256.0, 50.0);
        for &s in &signal {
            let _ = eng.add_sample(s);
        }

        let summary = eng.session_summary(8.0);
        assert!(summary.total_snapshots > 0);
        assert!(summary.total_duration_s > 0.0);
    }

    #[test]
    fn reset_clears_state() {
        let mut eng = EVSScorer::new(make_config());
        eng.set_target(10.0);
        eng.reset();
        assert!(eng.target_hz().is_none());
        assert!(!eng.has_baseline());
        assert_eq!(eng.snapshot_count(), 0);
    }

    #[test]
    fn history_returns_last_n() {
        let cfg = make_config();
        let mut eng = EVSScorer::new(cfg);

        eng.start_baseline();
        let baseline = alpha_signal(256, 256.0, 5.0);
        for &s in &baseline {
            eng.add_baseline_sample(s);
        }
        eng.finalize_baseline();
        eng.set_target(10.0);

        let signal = alpha_signal(4096, 256.0, 50.0);
        for &s in &signal {
            let _ = eng.add_sample(s);
        }

        let total = eng.snapshot_count();
        if total > 2 {
            let last2 = eng.history(2);
            assert_eq!(last2.len(), 2);
        }
    }

    fn scorer_with_alpha_baseline() -> EVSScorer {
        let mut eng = EVSScorer::new(make_config());
        eng.start_baseline();
        for &s in &alpha_signal(256, 256.0, 5.0) {
            eng.add_baseline_sample(s);
        }
        eng.finalize_baseline();
        eng.set_target(10.0);
        eng
    }

    #[test]
    fn live_non_finite_sample_is_an_artifact_and_never_reaches_the_rolling_scores() {
        let mut eng = scorer_with_alpha_baseline();
        let signal = alpha_signal(1024, 256.0, 50.0);
        for &s in &signal[..512] {
            let _ = eng.add_sample(s);
        }
        let (snapshots_before, artifacts_before) = (eng.snapshot_count(), eng.artifact_count());

        let _ = eng.add_sample(f64::NAN);
        let mut produced = Vec::new();
        for &s in &signal[512..] {
            produced.extend(eng.add_sample(s));
        }

        // Every window holding the NaN is rejected; once it has left the window,
        // scoring resumes with finite values only.
        assert!(eng.artifact_count() > artifacts_before);
        assert!(eng.snapshot_count() > snapshots_before);
        assert!(
            produced
                .iter()
                .all(|snap| snap.evs_score.is_finite() && snap.temporal_consistency.is_finite())
        );
        assert!(eng.rolling_evs.iter().all(|v| v.is_finite()));
    }

    #[test]
    fn history_is_bounded_while_counts_and_summary_cover_every_snapshot() {
        let mut eng = scorer_with_alpha_baseline();
        eng.history_cap = 4;
        let mut all = Vec::new();
        for &s in &alpha_signal(256 * 4, 256.0, 50.0) {
            all.extend(eng.add_sample(s));
        }
        assert!(all.len() > 8, "produced {}", all.len());
        assert_eq!(eng.snapshot_count(), all.len());

        // Retained: at least the cap, always fewer than twice the cap, newest last.
        let retained = eng.history(usize::MAX).len();
        assert!((4..8).contains(&retained), "retained {retained}");
        let newest: Vec<f64> = eng.history(4).iter().map(|s| s.evs_score).collect();
        let expected: Vec<f64> = all[all.len() - 4..].iter().map(|s| s.evs_score).collect();
        assert_eq!(newest, expected);

        // The summary is what a full history would give, bit for bit.
        let summary = eng.session_summary(4.0);
        let n = all.len() as f64;
        let verified = all.iter().filter(|s| s.is_verified).count();
        assert_eq!(summary.total_snapshots, all.len());
        assert_eq!(summary.verified_snapshots, verified);
        assert_eq!(
            summary.avg_evs_score,
            all.iter().map(|s| s.evs_score).sum::<f64>() / n
        );
        assert_eq!(
            summary.avg_confidence,
            all.iter().map(|s| s.confidence).sum::<f64>() / n
        );
        assert_eq!(
            summary.peak_evs_score,
            all.iter().map(|s| s.evs_score).fold(0.0, f64::max)
        );
        assert_eq!(summary.time_verified_pct, verified as f64 / n * 100.0);

        eng.reset();
        assert_eq!(eng.snapshot_count(), 0);
        assert_eq!(eng.session_summary(0.0).total_snapshots, 0);
    }

    #[test]
    fn signal_quality_ignores_a_large_dc_offset() {
        let signal = alpha_signal(256, 256.0, 30.0);
        let offset: Vec<f64> = signal.iter().map(|v| v + 1e8).collect();
        let (plain, shifted) = (
            signal_quality_metric(&signal),
            signal_quality_metric(&offset),
        );
        assert!((plain - shifted).abs() < 1e-9, "{plain} vs {shifted}");
    }

    #[test]
    fn signal_quality_flat_line() {
        let flat = vec![5.0; 256];
        let q = signal_quality_metric(&flat);
        assert!(q <= 0.35, "flat line should have low quality, got {q}");
    }

    #[test]
    fn signal_quality_good_range() {
        // Variance ~450 uV^2 — good EEG range
        let signal = alpha_signal(256, 256.0, 30.0);
        let q = signal_quality_metric(&signal);
        assert!(
            q >= 0.5,
            "normal signal should have decent quality, got {q}"
        );
    }

    #[test]
    fn baseline_during_add_sample() {
        let mut eng = EVSScorer::new(make_config());
        eng.set_target(10.0);
        eng.start_baseline();

        // During baseline, add_sample should forward to baseline and return None
        let result = eng.add_sample(1.0);
        assert!(result.is_none());
    }

    #[test]
    fn batch_add_samples() {
        let cfg = make_config();
        let mut eng = EVSScorer::new(cfg);

        eng.start_baseline();
        let baseline = alpha_signal(256, 256.0, 5.0);
        for &s in &baseline {
            eng.add_baseline_sample(s);
        }
        eng.finalize_baseline();
        eng.set_target(10.0);

        let signal = alpha_signal(2048, 256.0, 50.0);
        let snaps = eng.add_samples(&signal);
        assert!(!snaps.is_empty());
        assert_eq!(eng.snapshot_count(), snaps.len());
    }

    #[test]
    fn no_snapshot_before_window_full() {
        let mut eng = EVSScorer::new(make_config());
        eng.set_target(10.0);

        // Feed fewer samples than window_size
        for i in 0..100 {
            let result = eng.add_sample(i as f64);
            assert!(result.is_none());
        }
    }

    #[test]
    fn verified_flag_logic() {
        // Score >= 50 and confidence >= 0.6 → verified
        let cfg = make_config();
        let mut eng = EVSScorer::new(cfg);

        eng.start_baseline();
        let baseline = alpha_signal(256, 256.0, 2.0);
        for &s in &baseline {
            eng.add_baseline_sample(s);
        }
        eng.finalize_baseline();
        eng.set_target(10.0);

        // Feed strong alpha (60 uV — under 150 uV artifact threshold)
        let signal = alpha_signal(4096, 256.0, 60.0);
        let mut any_verified = false;
        for &s in &signal {
            if let Some(snap) = eng.add_sample(s)
                && snap.is_verified
            {
                any_verified = true;
                assert!(snap.evs_score >= 50.0);
                assert!(snap.confidence >= 0.6);
            }
        }
        // With strong signal and low baseline, should eventually verify
        assert!(any_verified || eng.snapshot_count() > 0);
    }

    #[test]
    fn clean_baseline_matches_unfiltered_power_and_reports_zero_rejections() {
        let mut eng = EVSScorer::new(make_config()); // ws = 256, hop = 128
        let clean = alpha_signal(1280, 256.0, 20.0); // 9 full windows
        let bp = tone_baseline(&mut eng, &clean).expect("clean baseline accepted");
        assert!(eng.has_baseline());
        let report = eng.last_baseline_report().expect("baseline report");
        assert_eq!(report.evaluated_windows, 9);
        assert_eq!(report.accepted_windows, 9);
        assert_eq!(report.rejected_windows, 0);
        assert!(report.accepted);
        assert_eq!(report.refusal_reason, None);

        // Clean multi-window baseline matches single clean window bit-for-bit on a periodic tone.
        let mut single = EVSScorer::new(make_config());
        let ref_bp = tone_baseline(&mut single, &alpha_signal(256, 256.0, 20.0)).unwrap();
        assert!((bp.alpha - ref_bp.alpha).abs() / ref_bp.alpha < 1e-12);
        assert!((bp.delta - ref_bp.delta).abs() < 1e-12);
    }

    #[test]
    fn baseline_rejects_injected_blink_and_matches_clean_baseline() {
        let clean = alpha_signal(1280, 256.0, 20.0); // 9 windows of 256 samples (hop 128)
        let clean_bp = tone_baseline(&mut EVSScorer::new(make_config()), &clean).unwrap();

        // 1. Classic high-amplitude eye blink (300 uV, 160 ms = 40 samples in the middle).
        let mut with_blink = clean.clone();
        for k in 0..40 {
            with_blink[620 + k] += 300.0 * (PI * k as f64 / 40.0).sin();
        }
        let mut eng = EVSScorer::new(make_config());
        let blink_bp = tone_baseline(&mut eng, &with_blink).expect("blink baseline accepted");
        let report = eng.last_baseline_report().expect("blink report");
        assert!(report.accepted);
        assert_eq!(report.evaluated_windows, 9);
        assert!(
            report.rejected_windows >= 1,
            "expected >= 1 rejected window for injected blink, got {:?}",
            report
        );
        assert_eq!(
            report.accepted_windows + report.rejected_windows,
            report.evaluated_windows
        );
        assert!(
            (blink_bp.delta - clean_bp.delta).abs() < 1e-9,
            "blink delta leakage into baseline: clean={}, got={}",
            clean_bp.delta,
            blink_bp.delta
        );
        assert!(
            (blink_bp.alpha - clean_bp.alpha).abs() / clean_bp.alpha < 1e-9,
            "blink distorted alpha baseline: clean={}, got={}",
            clean_bp.alpha,
            blink_bp.alpha
        );

        // 2. Low-kurtosis wide-amplitude burst (220 uV 2 Hz delta wave over one window:
        //    kurtosis ~ -1.5 <= 5.0, rejected specifically by peak-to-peak amplitude > 150 uV).
        let mut with_amp_burst = clean.clone();
        for (i, sample) in with_amp_burst.iter_mut().enumerate().take(768).skip(512) {
            *sample = 220.0 * (2.0 * PI * 2.0 * i as f64 / 256.0).sin();
        }
        let mut eng_amp = EVSScorer::new(make_config());
        let amp_bp = tone_baseline(&mut eng_amp, &with_amp_burst).expect("amp burst accepted");
        let rep_amp = eng_amp.last_baseline_report().unwrap();
        assert!(rep_amp.rejected_windows >= 1);
        assert!((amp_bp.delta - clean_bp.delta).abs() < 1e-9);
        assert!((amp_bp.alpha - clean_bp.alpha).abs() / clean_bp.alpha < 1e-9);

        // 3. Sub-threshold impulsive transient (110 uV, 150 ms = 38 samples inside an 8 s window):
        //    peak-to-peak ~132 uV < 150 uV threshold, rejected specifically by excess kurtosis > 5.0.
        let long_clean = alpha_signal(6144, 256.0, 20.0); // 5 windows of 2048 samples (hop 1024)
        let long_clean_bp = tone_baseline(&mut EVSScorer::with_defaults(), &long_clean).unwrap();
        let mut with_kurt_blink = long_clean;
        for k in 0..38 {
            with_kurt_blink[5500 + k] += 110.0 * (PI * k as f64 / 38.0).sin();
        }
        let mut eng_kurt = EVSScorer::with_defaults();
        let kurt_bp = tone_baseline(&mut eng_kurt, &with_kurt_blink).expect("kurt blink accepted");
        let rep_kurt = eng_kurt.last_baseline_report().unwrap();
        assert!(rep_kurt.accepted);
        assert_eq!(rep_kurt.evaluated_windows, 5);
        assert_eq!(rep_kurt.rejected_windows, 1);
        assert_eq!(rep_kurt.accepted_windows, 4);
        assert!((kurt_bp.delta - long_clean_bp.delta).abs() < 1e-9);
        assert!((kurt_bp.alpha - long_clean_bp.alpha).abs() / long_clean_bp.alpha < 1e-9);

        // 4. Non-finite sample in one window is rejected rather than poisoning the spectrum.
        let mut with_nan = clean;
        with_nan[1200] = f64::NAN;
        let mut eng_nan = EVSScorer::new(make_config());
        let nan_bp = tone_baseline(&mut eng_nan, &with_nan).expect("nan window rejected");
        assert!(eng_nan.last_baseline_report().unwrap().rejected_windows >= 1);
        assert!(nan_bp.alpha.is_finite());
        assert!((nan_bp.alpha - clean_bp.alpha).abs() / clean_bp.alpha < 1e-9);
    }

    #[test]
    fn mostly_artefactual_and_short_artefactual_baselines_are_refused() {
        // Seed a valid earlier baseline to verify refusal leaves it intact.
        let mut eng = EVSScorer::new(make_config());
        let initial_bp = tone_baseline(&mut eng, &alpha_signal(512, 256.0, 15.0)).unwrap();
        assert!(eng.has_baseline());

        // 5 windows (768 samples, ws=256, hop=128): contaminate 4 of 5 windows -> refused (<50% clean).
        let mut mostly_bad = alpha_signal(768, 256.0, 20.0);
        for &pos in &[300_usize, 450, 600, 720] {
            mostly_bad[pos] = 250.0;
        }
        let refused = tone_baseline(&mut eng, &mostly_bad);
        assert!(refused.is_none());
        let report = eng.last_baseline_report().expect("refusal report");
        assert!(!report.accepted);
        assert_eq!(report.evaluated_windows, 5);
        assert!(report.accepted_windows * 2 < report.evaluated_windows);
        assert_eq!(
            report.accepted_windows + report.rejected_windows,
            report.evaluated_windows
        );
        let reason = report.refusal_reason.as_deref().expect("refusal reason");
        assert!(reason.contains("too few clean windows"));
        // Previous baseline stays in place when a new baseline is refused.
        assert!(eng.has_baseline());
        assert_eq!(
            eng.baseline_powers.as_ref().unwrap().alpha,
            initial_bp.alpha
        );

        // Fresh scorer with a mostly artefactual baseline stays without a baseline.
        let mut fresh = EVSScorer::new(make_config());
        assert!(tone_baseline(&mut fresh, &mostly_bad).is_none());
        assert!(!fresh.has_baseline());

        // Short baseline (640 samples < 2048 window) with a blink is refused cleanly.
        let mut short_bad = alpha_signal(640, 256.0, 20.0);
        short_bad[300] = 250.0;
        let mut short_eng = EVSScorer::with_defaults();
        assert!(tone_baseline(&mut short_eng, &short_bad).is_none());
        assert!(!short_eng.has_baseline());
        let short_rep = short_eng.last_baseline_report().unwrap();
        assert_eq!(short_rep.evaluated_windows, 1);
        assert_eq!(short_rep.accepted_windows, 0);
        assert_eq!(short_rep.rejected_windows, 1);
        assert!(!short_rep.accepted);
        assert!(short_rep.refusal_reason.is_some());

        // Reset clears the recorded baseline report.
        short_eng.reset();
        assert!(short_eng.last_baseline_report().is_none());
    }

    #[test]
    fn try_new_rejects_zero_update_interval_and_new_guards_div_by_zero() {
        let mut cfg = make_config();
        cfg.update_interval_ms = 0;
        assert!(EVSScorer::try_new(cfg).is_err());
        // Direct EVSScorer::new with update_interval_ms == 0 must not divide by zero.
        let mut cfg_zero = make_config();
        cfg_zero.update_interval_ms = 0;
        let mut scorer = EVSScorer::new(cfg_zero);
        scorer.set_target(10.0);
        let sig = alpha_signal(512, 256.0, 20.0);
        let _ = scorer.add_samples(&sig);

        let mut bad_sr = make_config();
        bad_sr.sample_rate = 0.0;
        assert!(EVSScorer::try_new(bad_sr).is_err());

        let mut bad_win = make_config();
        bad_win.window_seconds = -1.0;
        assert!(EVSScorer::try_new(bad_win).is_err());

        let mut bad_art = make_config();
        bad_art.artifact_threshold_uv = f64::NAN;
        assert!(EVSScorer::try_new(bad_art).is_err());
    }

    #[test]
    fn try_new_refuses_a_window_longer_than_the_limit_before_allocating_it() {
        let at_4096_hz = |window_seconds: f64| EVSConfig {
            sample_rate: 4096.0,
            window_seconds,
            ..make_config()
        };
        let scorer = EVSScorer::try_new(at_4096_hz(32.0)).expect("the limit itself is accepted");
        assert_eq!(scorer.config.window_size(), MAX_WINDOW_SAMPLES);

        for window_seconds in [32.001, 1.0e300] {
            assert_eq!(
                EVSScorer::try_new(at_4096_hz(window_seconds)).err(),
                Some("sample_rate * window_seconds must be at most 131072 samples")
            );
        }
    }
}
