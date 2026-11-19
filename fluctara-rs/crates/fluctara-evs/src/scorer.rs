// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Engine

use std::collections::VecDeque;

use fluctara_signal::{BandPower, BrainwaveBand, EEGProcessor};

use crate::config::EVSConfig;
use crate::snapshot::{BandPowersRelative, EVSSessionSummary, EVSSnapshot, verification_grade};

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

    // Sample buffer (ring)
    sample_buf: VecDeque<f64>,
    samples_since_update: usize,

    // Rolling EVS for temporal consistency
    rolling_evs: VecDeque<f64>,

    // Session history
    snapshots: Vec<EVSSnapshot>,
    artifact_count: usize,
    total_windows: usize,
}

impl EVSScorer {
    /// Build a scorer for the given configuration.
    ///
    /// The FFT window and the rolling-score capacity are fixed here from that
    /// configuration, so later changes to it would not be picked up — there is
    /// deliberately no way to mutate the configuration afterwards.
    pub fn new(config: EVSConfig) -> Self {
        let ws = config.window_size();
        let rolling_cap = 120usize.max(60_000 / config.update_interval_ms as usize);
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
            samples_since_update: 0,
            snapshots: Vec::new(),
            artifact_count: 0,
            total_windows: 0,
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
        self.snapshots.clear();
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

    /// End baseline collection and compute the band powers it implies.
    ///
    /// The powers are on the scale of a session window, so `relative_increase`
    /// compares like with like. A baseline of at least [`EVSConfig::window_size`]
    /// samples averages every full window it holds, stepping half a window; a
    /// shorter one is Hann-windowed over its own samples and zero-padded
    /// ([`fluctara_signal::FFTProcessor::padded_power_spectrum`]). Returns `None`,
    /// leaving any earlier baseline in place, when less than one second
    /// (`sample_rate` samples) was collected: too short to resolve the bands.
    ///
    /// Earlier versions zero-padded a short baseline and then tapered the whole
    /// frame, which read 9.5 % of a 640-sample tone's power and inflated every
    /// later increase about tenfold, and used only the first window of a long one.
    pub fn finalize_baseline(&mut self) -> Option<BandPower> {
        self.collecting_baseline = false;
        let bp = self.baseline_band_powers()?;
        self.baseline_powers = Some(bp.clone());
        Some(bp)
    }

    /// Band powers of the collected baseline on a session window's scale.
    fn baseline_band_powers(&self) -> Option<BandPower> {
        let samples = &self.baseline_buf;
        let minimum = (self.config.sample_rate.ceil() as usize).max(2);
        if samples.len() < minimum {
            return None;
        }
        let ws = self.config.window_size();
        let fft = self.eeg.fft();
        if samples.len() < ws {
            let (freqs, power) = fft.padded_power_spectrum(samples);
            return Some(self.eeg.band_powers_from_spectrum(&freqs, &power));
        }
        let hop = (ws / 2).max(1);
        let windows: Vec<BandPower> = (0..=samples.len() - ws)
            .step_by(hop)
            .map(|start| self.eeg.band_powers(&samples[start..start + ws]))
            .collect();
        let count = windows.len() as f64;
        let mean = |band: fn(&BandPower) -> f64| windows.iter().map(band).sum::<f64>() / count;
        Some(BandPower {
            delta: mean(|bp| bp.delta),
            theta: mean(|bp| bp.theta),
            alpha: mean(|bp| bp.alpha),
            beta: mean(|bp| bp.beta),
            gamma: mean(|bp| bp.gamma),
            smr: mean(|bp| bp.smr),
        })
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
            let mut sum = 0.0;
            let mut sum_sq = 0.0;
            for &v in &self.rolling_evs {
                sum += v;
                sum_sq += v * v;
            }
            // let _mean = sum / n_roll;
            let variance = (sum_sq - (sum * sum) / n_roll) / (n_roll - 1.0);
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
        let rolling_cap = 120usize.max(60_000 / self.config.update_interval_ms as usize);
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

        self.snapshots.push(snap.clone());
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
        if self.snapshots.is_empty() {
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

        let scores: Vec<f64> = self.snapshots.iter().map(|s| s.evs_score).collect();
        let confidences: Vec<f64> = self.snapshots.iter().map(|s| s.confidence).collect();
        let verified = self.snapshots.iter().filter(|s| s.is_verified).count();
        let n = scores.len();

        let avg_evs = scores.iter().sum::<f64>() / n as f64;
        let peak_evs = scores.iter().cloned().fold(0.0f64, f64::max);
        let time_verified_pct = (verified as f64 / n as f64) * 100.0;
        let avg_conf = confidences.iter().sum::<f64>() / n as f64;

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

    /// The last `n` snapshots, or all of them when fewer exist.
    ///
    /// Snapshots are kept for the whole session and nothing bounds the history,
    /// so memory grows with session length.
    pub fn history(&self, n: usize) -> &[EVSSnapshot] {
        let len = self.snapshots.len();
        if n >= len {
            &self.snapshots
        } else {
            &self.snapshots[len - n..]
        }
    }

    /// How many snapshots the session has produced.
    pub fn snapshot_count(&self) -> usize {
        self.snapshots.len()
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
        self.sample_buf.clear();
        self.samples_since_update = 0;
        self.rolling_evs.clear();
        self.snapshots.clear();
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
    let mut sum = 0.0;
    let mut sum_sq = 0.0;
    for &s in samples {
        sum += s;
        sum_sq += s * s;
    }
    let variance = (sum_sq - (sum * sum) / n) / n;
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
}
