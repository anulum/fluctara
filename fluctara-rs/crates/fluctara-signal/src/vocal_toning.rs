// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Real-time vocal toning and Bhramari humming biofeedback tracker

//! Real-time streaming vocal toning and Bhramari humming biofeedback tracker.
//!
//! Built directly on [`crate::voice_analysis`]'s single-pass `55–600 Hz` YIN
//! fundamental-frequency estimator, Boersma (1993) autocorrelation HNR, and
//! cycle-locked local jitter/shimmer descriptors. Computes pitch lock against a
//! comfortable user-selected target resonance frequency, harmonic-overtone
//! stability, exhalation humming continuity, and a bounded `[0, 1]` resonance
//! coherence metric for local audio-visual feedback.
//!
//! All metrics are descriptive acoustic biofeedback signals; they carry no
//! clinical diagnostic, therapeutic, or dosing claims.

use crate::voice_analysis::{
    VOICE_F0_MAX_HZ, VOICE_F0_MIN_HZ, VOICE_HNR_FRAME_MS, VOICE_HNR_HOP_MS, analyze_voice,
};

/// Lower supported vocal fundamental frequency in hertz (`55 Hz`, low bass hum).
pub const VOCAL_TONING_MIN_HZ: f64 = VOICE_F0_MIN_HZ;

/// Upper supported vocal fundamental frequency in hertz (`600 Hz`, soprano voice).
pub const VOCAL_TONING_MAX_HZ: f64 = VOICE_F0_MAX_HZ;

/// Optional default reference pitch in hertz (`136.1 Hz`, cultural tradition reference).
pub const VOCAL_TONING_DEFAULT_TARGET_HZ: f64 = 136.1;

/// Minimum supported sampling rate in hertz for vocal biofeedback tracking.
pub const VOCAL_TONING_MIN_SAMPLE_RATE_HZ: f64 = 8_000.0;

/// Maximum supported sampling rate in hertz for vocal biofeedback tracking.
pub const VOCAL_TONING_MAX_SAMPLE_RATE_HZ: f64 = 192_000.0;

/// Fixed scalar telemetry vector length exposed by the real-time AudioWorklet ABI.
pub const VOCAL_TONING_TELEMETRY_LEN: usize = 12;

/// Maximum input samples accepted per call by the preallocated worklet staging slice.
pub const MAX_VOCAL_STAGING_SAMPLES: usize = 4_096;

/// Default pitch-lock half-window in cents (`±35 cents`, comfortable human humming band).
pub const DEFAULT_LOCK_TOLERANCE_CENTS: f64 = 35.0;

/// Default minimum RMS amplitude separating phonation from room noise floor.
pub const DEFAULT_MIN_RMS: f64 = 0.005;

/// Default minimum Boersma HNR in dB required for harmonic stability and pitch lock.
pub const DEFAULT_MIN_HNR_DB: f64 = 6.0;

/// Raw input absolute amplitude threshold marking microphone rail saturation or taps.
const CLIP_THRESHOLD: f64 = 0.985;

/// Maximum clipped sample fraction within an analysis frame before refusing lock.
const MAX_CLIP_FRACTION: f64 = 0.02;

/// Number of recent `20 ms` voiced hops smoothed by median to track vibrato centre pitch (`180 ms`).
const PITCH_HISTORY_LEN: usize = 9;

/// Maximum unvoiced micro-gap in seconds tolerated within one sustained exhalation hum.
const EXHALE_MICRO_GAP_TOLERANCE_S: f64 = 0.06;

/// Unvoiced gap duration in seconds that ends an exhalation humming stretch.
const EXHALE_RESET_GAP_S: f64 = 0.10;

/// Validated configuration for [`VocalToningTracker`] and [`analyze_vocal_toning_frame`].
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct VocalToningConfig {
    /// Input microphone sampling rate in hertz (`8,000..=192,000 Hz`).
    pub sample_rate_hz: f64,
    /// User-selected comfortable target resonance pitch in hertz (`55..=600 Hz`).
    pub target_hz: f64,
    /// Symmetric pitch-lock tolerance in cents (`1..=200 cents`).
    pub lock_tolerance_cents: f64,
    /// Minimum frame RMS amplitude required to consider phonation present.
    pub min_rms: f64,
    /// Minimum Boersma HNR in dB required to mark harmonic pitch lock.
    pub min_hnr_db: f64,
}

impl VocalToningConfig {
    /// Construct a default configuration for the given `sample_rate_hz`.
    #[must_use]
    pub const fn default_for_rate(sample_rate_hz: f64) -> Self {
        Self {
            sample_rate_hz,
            target_hz: VOCAL_TONING_DEFAULT_TARGET_HZ,
            lock_tolerance_cents: DEFAULT_LOCK_TOLERANCE_CENTS,
            min_rms: DEFAULT_MIN_RMS,
            min_hnr_db: DEFAULT_MIN_HNR_DB,
        }
    }

    /// Validate all numeric bounds, returning an error string on any invalid parameter.
    pub fn validate(&self) -> Result<(), &'static str> {
        if !self.sample_rate_hz.is_finite()
            || !(VOCAL_TONING_MIN_SAMPLE_RATE_HZ..=VOCAL_TONING_MAX_SAMPLE_RATE_HZ)
                .contains(&self.sample_rate_hz)
        {
            return Err("sample_rate_hz must be finite and within [8000, 192000]");
        }
        if !self.target_hz.is_finite()
            || !(VOCAL_TONING_MIN_HZ..=VOCAL_TONING_MAX_HZ).contains(&self.target_hz)
        {
            return Err("target_hz must be finite and within [55, 600]");
        }
        if !self.lock_tolerance_cents.is_finite()
            || self.lock_tolerance_cents <= 0.0
            || self.lock_tolerance_cents > 200.0
        {
            return Err("lock_tolerance_cents must be finite and within (0, 200]");
        }
        if !self.min_rms.is_finite() || self.min_rms < 0.0 || self.min_rms >= 1.0 {
            return Err("min_rms must be finite and within [0, 1)");
        }
        if !self.min_hnr_db.is_finite() || self.min_hnr_db < 0.0 || self.min_hnr_db > 60.0 {
            return Err("min_hnr_db must be finite and within [0, 60]");
        }
        Ok(())
    }
}

/// Descriptive vocal toning and Bhramari humming telemetry snapshot.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct VocalToningSnapshot {
    /// Estimated fundamental frequency in hertz (`0.0` when unvoiced, silent, or clipped).
    pub f0_hz: f64,
    /// Whether voiced harmonic phonation was detected in `[55, 600] Hz`.
    pub voiced: bool,
    /// Active target resonance pitch in hertz.
    pub target_hz: f64,
    /// Signed pitch error (`f0_hz - target_hz`) in hertz (`0.0` when unvoiced).
    pub pitch_error_hz: f64,
    /// Signed pitch error in cents (`1200 * log2(f0_hz / target_hz)`, `0.0` when unvoiced).
    pub pitch_error_cents: f64,
    /// Whether voiced pitch sits within `±lock_tolerance_cents` with adequate HNR and no clipping.
    pub pitch_locked: bool,
    /// Boersma (1993) autocorrelation Harmonics-to-Noise Ratio in dB.
    pub hnr_db: f64,
    /// Cycle-locked local period jitter as a percentage (`jitter_relative * 100`).
    pub jitter_percent: f64,
    /// Cycle-locked local amplitude shimmer as a percentage (`shimmer_relative * 100`).
    pub shimmer_percent: f64,
    /// Composite harmonic-overtone stability score in `[0, 1]`.
    pub harmonic_stability: f64,
    /// Current continuous exhalation humming duration in seconds.
    pub exhale_hum_continuity_s: f64,
    /// Longest continuous exhalation humming duration observed since reset in seconds.
    pub longest_exhale_hum_s: f64,
    /// Bounded `[0, 1]` resonance coherence driving local isoluminant cymatic feedback.
    pub resonance_coherence: f64,
    /// Frame root-mean-square amplitude.
    pub rms: f64,
    /// Whether the frame exceeded the clipping fraction guard.
    pub clipped: bool,
    /// Cumulative count of `20 ms` analysis hops evaluated since creation or reset.
    pub frames_analyzed: u64,
}

impl VocalToningSnapshot {
    /// Construct an idle/unvoiced snapshot preserving `target_hz` and session statistics.
    #[must_use]
    pub const fn idle(
        target_hz: f64,
        longest_exhale_hum_s: f64,
        rms: f64,
        clipped: bool,
        frames_analyzed: u64,
    ) -> Self {
        Self {
            f0_hz: 0.0,
            voiced: false,
            target_hz,
            pitch_error_hz: 0.0,
            pitch_error_cents: 0.0,
            pitch_locked: false,
            hnr_db: 0.0,
            jitter_percent: 0.0,
            shimmer_percent: 0.0,
            harmonic_stability: 0.0,
            exhale_hum_continuity_s: 0.0,
            longest_exhale_hum_s,
            resonance_coherence: 0.0,
            rms,
            clipped,
            frames_analyzed,
        }
    }

    /// Pack the 12 real-time worklet scalar telemetry channels in canonical ABI order.
    #[must_use]
    pub const fn to_telemetry_array(&self) -> [f64; VOCAL_TONING_TELEMETRY_LEN] {
        [
            self.f0_hz,
            if self.voiced { 1.0 } else { 0.0 },
            self.target_hz,
            self.pitch_error_hz,
            self.pitch_error_cents,
            if self.pitch_locked { 1.0 } else { 0.0 },
            self.hnr_db,
            self.jitter_percent,
            self.harmonic_stability,
            self.exhale_hum_continuity_s,
            self.longest_exhale_hum_s,
            self.resonance_coherence,
        ]
    }
}

fn frame_rms_and_clip(samples: &[f64]) -> (f64, bool) {
    if samples.is_empty() {
        return (0.0, false);
    }
    let mut sum_sq = 0.0_f64;
    let mut clipped_count = 0_usize;
    for &s in samples {
        sum_sq += s * s;
        if s.abs() >= CLIP_THRESHOLD {
            clipped_count += 1;
        }
    }
    let n = samples.len() as f64;
    let rms = (sum_sq / n).sqrt();
    let clipped = (clipped_count as f64 / n) > MAX_CLIP_FRACTION;
    (rms, clipped)
}

fn compute_stability_and_coherence(
    pitch_error_cents: f64,
    hnr_db: f64,
    jitter_percent: f64,
    pitch_std_cents: f64,
    config: &VocalToningConfig,
    continuity_scale: f64,
) -> (f64, f64) {
    let hnr_score = ((hnr_db - config.min_hnr_db) / 18.0).clamp(0.0, 1.0);
    let jitter_score = (1.0 - jitter_percent / 3.0).clamp(0.0, 1.0);
    let pitch_stability = (1.0 - pitch_std_cents / 45.0).clamp(0.0, 1.0);
    let harmonic_stability =
        (0.45 * hnr_score + 0.30 * jitter_score + 0.25 * pitch_stability).clamp(0.0, 1.0);
    let pitch_closeness =
        (1.0 - pitch_error_cents.abs() / (config.lock_tolerance_cents * 2.0)).clamp(0.0, 1.0);
    let coherence =
        ((0.60 * pitch_closeness + 0.40 * harmonic_stability) * continuity_scale).clamp(0.0, 1.0);
    (harmonic_stability, coherence)
}

fn median_and_std_cents(values: &[f64]) -> Option<(f64, f64)> {
    if values.is_empty() {
        return None;
    }
    let mut sorted = [0.0_f64; PITCH_HISTORY_LEN];
    let len = values.len().min(PITCH_HISTORY_LEN);
    sorted[..len].copy_from_slice(&values[..len]);
    sorted[..len].sort_by(|a, b| a.total_cmp(b));
    let mid = len / 2;
    let med = if len.is_multiple_of(2) {
        0.5 * (sorted[mid - 1] + sorted[mid])
    } else {
        sorted[mid]
    };
    if len < 2 || med <= 0.0 {
        return Some((med, 0.0));
    }
    let mut sum_sq = 0.0_f64;
    for &hz in &values[..len] {
        let cents = 1200.0 * (hz / med).log2();
        sum_sq += cents * cents;
    }
    let std_cents = (sum_sq / len as f64).sqrt();
    Some((
        med,
        if std_cents.is_finite() {
            std_cents
        } else {
            0.0
        },
    ))
}

/// Analyse a complete mono PCM buffer as one vocal toning / Bhramari biofeedback frame.
///
/// Uses [`crate::voice_analysis::analyze_voice`] (`55–600 Hz` YIN + Boersma HNR +
/// cycle-locked jitter/shimmer) identically on native `x86_64`, PyO3, and `wasm32`.
///
/// ```
/// use fluctara_signal::vocal_toning::{VocalToningConfig, analyze_vocal_toning_frame};
/// let sr = 48_000.0;
/// let samples: Vec<f64> = (0..9600)
///     .map(|i| {
///         let t = i as f64 / sr;
///         0.35 * (std::f64::consts::TAU * 130.0 * t).sin()
///             + 0.12 * (std::f64::consts::TAU * 260.0 * t).sin()
///     })
///     .collect();
/// let cfg = VocalToningConfig { target_hz: 130.0, ..VocalToningConfig::default_for_rate(sr) };
/// let snap = analyze_vocal_toning_frame(&samples, &cfg).unwrap();
/// assert!(snap.pitch_locked);
/// assert!((snap.f0_hz - 130.0).abs() < 1.0);
/// ```
pub fn analyze_vocal_toning_frame(
    samples: &[f64],
    config: &VocalToningConfig,
) -> Result<VocalToningSnapshot, &'static str> {
    config.validate()?;
    if samples.is_empty() {
        return Err("samples must be non-empty");
    }
    if !samples.iter().all(|s| s.is_finite()) {
        return Err("samples must contain only finite values");
    }
    let (rms, clipped) = frame_rms_and_clip(samples);
    if clipped || rms < config.min_rms {
        return Ok(VocalToningSnapshot::idle(
            config.target_hz,
            0.0,
            rms,
            clipped,
            1,
        ));
    }

    let bio = analyze_voice(samples, config.sample_rate_hz);
    let Some(f0_hz) = bio.pitch_hz else {
        return Ok(VocalToningSnapshot::idle(
            config.target_hz,
            0.0,
            rms,
            false,
            1,
        ));
    };
    if !f0_hz.is_finite() || !(VOCAL_TONING_MIN_HZ..=VOCAL_TONING_MAX_HZ).contains(&f0_hz) {
        return Ok(VocalToningSnapshot::idle(
            config.target_hz,
            0.0,
            rms,
            false,
            1,
        ));
    }

    let pitch_error_hz = f0_hz - config.target_hz;
    let pitch_error_cents = 1200.0 * (f0_hz / config.target_hz).log2();
    let jitter_percent = bio.jitter_relative * 100.0;
    let shimmer_percent = bio.shimmer_relative * 100.0;
    let pitch_std_cents = if bio.pitch_std_hz > 0.0 && f0_hz > 0.0 {
        1200.0 * ((f0_hz + bio.pitch_std_hz) / f0_hz).log2()
    } else {
        0.0
    };
    let pitch_locked =
        pitch_error_cents.abs() <= config.lock_tolerance_cents && bio.hnr_db >= config.min_hnr_db;
    let (harmonic_stability, resonance_coherence) = compute_stability_and_coherence(
        pitch_error_cents,
        bio.hnr_db,
        jitter_percent,
        pitch_std_cents,
        config,
        1.0,
    );
    let dur_s = samples.len() as f64 / config.sample_rate_hz;

    Ok(VocalToningSnapshot {
        f0_hz,
        voiced: true,
        target_hz: config.target_hz,
        pitch_error_hz,
        pitch_error_cents,
        pitch_locked,
        hnr_db: bio.hnr_db,
        jitter_percent,
        shimmer_percent,
        harmonic_stability,
        exhale_hum_continuity_s: dur_s,
        longest_exhale_hum_s: dur_s,
        resonance_coherence,
        rms,
        clipped: false,
        frames_analyzed: 1,
    })
}

/// Stateful streaming vocal toning and Bhramari humming biofeedback tracker.
///
/// Accumulates microphone samples into a preallocated `80 ms` circular ring buffer
/// and evaluates one single-pass `55–600 Hz` YIN + Boersma HNR + cycle-locked jitter
/// frame every `20 ms` hop, smoothing vibrato centre pitch over a `180 ms` sliding
/// median window and tracking continuous exhalation humming duration.
#[derive(Debug, Clone)]
pub struct VocalToningTracker {
    config: VocalToningConfig,
    frame_len: usize,
    hop_len: usize,
    hop_s: f64,
    ring: Vec<f64>,
    ring_write: usize,
    ring_filled: usize,
    linear_window: Vec<f64>,
    samples_since_hop: usize,
    pitch_history: [f64; PITCH_HISTORY_LEN],
    pitch_history_len: usize,
    pitch_history_pos: usize,
    exhale_hum_continuity_s: f64,
    unvoiced_gap_s: f64,
    longest_exhale_hum_s: f64,
    frames_analyzed: u64,
    snapshot: VocalToningSnapshot,
    telemetry: [f64; VOCAL_TONING_TELEMETRY_LEN],
}

impl VocalToningTracker {
    /// Construct a validated streaming tracker, preallocating its analysis buffers once.
    pub fn try_new(config: VocalToningConfig) -> Result<Self, &'static str> {
        config.validate()?;
        let frame_len =
            ((config.sample_rate_hz * VOICE_HNR_FRAME_MS / 1000.0).round() as usize).max(8);
        let hop_len = ((config.sample_rate_hz * VOICE_HNR_HOP_MS / 1000.0).round() as usize).max(1);
        let hop_s = hop_len as f64 / config.sample_rate_hz;
        let snapshot = VocalToningSnapshot::idle(config.target_hz, 0.0, 0.0, false, 0);
        let telemetry = snapshot.to_telemetry_array();
        Ok(Self {
            config,
            frame_len,
            hop_len,
            hop_s,
            ring: vec![0.0; frame_len],
            ring_write: 0,
            ring_filled: 0,
            linear_window: vec![0.0; frame_len],
            samples_since_hop: 0,
            pitch_history: [0.0; PITCH_HISTORY_LEN],
            pitch_history_len: 0,
            pitch_history_pos: 0,
            exhale_hum_continuity_s: 0.0,
            unvoiced_gap_s: 0.0,
            longest_exhale_hum_s: 0.0,
            frames_analyzed: 0,
            snapshot,
            telemetry,
        })
    }

    /// Borrow the active validated configuration.
    #[must_use]
    pub const fn config(&self) -> VocalToningConfig {
        self.config
    }

    /// Update the user-selected target resonance frequency in hertz (`55..=600 Hz`) without
    /// discarding the active PCM ring buffer or humming continuity state.
    pub fn set_target_hz(&mut self, target_hz: f64) -> Result<(), &'static str> {
        let mut next = self.config;
        next.target_hz = target_hz;
        next.validate()?;
        self.config = next;
        self.snapshot.target_hz = target_hz;
        if self.snapshot.voiced && self.snapshot.f0_hz > 0.0 {
            self.snapshot.pitch_error_hz = self.snapshot.f0_hz - target_hz;
            self.snapshot.pitch_error_cents = 1200.0 * (self.snapshot.f0_hz / target_hz).log2();
            self.snapshot.pitch_locked = self.snapshot.pitch_error_cents.abs()
                <= self.config.lock_tolerance_cents
                && self.snapshot.hnr_db >= self.config.min_hnr_db
                && !self.snapshot.clipped;
        }
        self.telemetry = self.snapshot.to_telemetry_array();
        Ok(())
    }

    /// Reset all ring buffers, humming history, and telemetry strictly in place with zero
    /// heap allocations.
    pub fn reset(&mut self) {
        self.ring.fill(0.0);
        self.linear_window.fill(0.0);
        self.ring_write = 0;
        self.ring_filled = 0;
        self.samples_since_hop = 0;
        self.pitch_history.fill(0.0);
        self.pitch_history_len = 0;
        self.pitch_history_pos = 0;
        self.exhale_hum_continuity_s = 0.0;
        self.unvoiced_gap_s = 0.0;
        self.longest_exhale_hum_s = 0.0;
        self.frames_analyzed = 0;
        self.snapshot = VocalToningSnapshot::idle(self.config.target_hz, 0.0, 0.0, false, 0);
        self.telemetry = self.snapshot.to_telemetry_array();
    }

    /// Push a chunk of mono microphone samples, running analysis on every completed `20 ms` hop.
    ///
    /// Returns `true` when at least one new analysis hop updated the telemetry snapshot.
    pub fn push_samples(&mut self, samples: &[f64]) -> bool {
        let mut updated = false;
        for &raw in samples {
            let s = if raw.is_finite() { raw } else { 0.0 };
            self.ring[self.ring_write] = s;
            self.ring_write += 1;
            if self.ring_write == self.frame_len {
                self.ring_write = 0;
            }
            if self.ring_filled < self.frame_len {
                self.ring_filled += 1;
            }
            self.samples_since_hop += 1;
            if self.ring_filled == self.frame_len && self.samples_since_hop >= self.hop_len {
                self.samples_since_hop = 0;
                self.evaluate_hop();
                updated = true;
            }
        }
        updated
    }

    /// Return the latest descriptive vocal toning snapshot.
    #[must_use]
    pub const fn snapshot(&self) -> VocalToningSnapshot {
        self.snapshot
    }

    /// Borrow the pre-packed 12-channel real-time telemetry slice for zero-copy WASM reads.
    #[must_use]
    pub const fn telemetry(&self) -> &[f64; VOCAL_TONING_TELEMETRY_LEN] {
        &self.telemetry
    }

    fn copy_ring_to_linear(&mut self) {
        let split = self.frame_len - self.ring_write;
        self.linear_window[..split].copy_from_slice(&self.ring[self.ring_write..]);
        self.linear_window[split..].copy_from_slice(&self.ring[..self.ring_write]);
    }

    fn evaluate_hop(&mut self) {
        self.frames_analyzed += 1;
        self.copy_ring_to_linear();
        let (rms, clipped) = frame_rms_and_clip(&self.linear_window);

        if clipped || rms < self.config.min_rms {
            self.record_unvoiced_hop(rms, clipped);
            return;
        }

        let bio = analyze_voice(&self.linear_window, self.config.sample_rate_hz);
        let Some(raw_f0_hz) = bio.pitch_hz else {
            self.record_unvoiced_hop(rms, false);
            return;
        };
        if !raw_f0_hz.is_finite()
            || !(VOCAL_TONING_MIN_HZ..=VOCAL_TONING_MAX_HZ).contains(&raw_f0_hz)
        {
            self.record_unvoiced_hop(rms, false);
            return;
        }

        // Track continuous humming across exhalation, tolerating short micro-dips.
        if self.exhale_hum_continuity_s > 0.0 && self.unvoiced_gap_s <= EXHALE_MICRO_GAP_TOLERANCE_S
        {
            self.exhale_hum_continuity_s += self.unvoiced_gap_s + self.hop_s;
        } else {
            self.exhale_hum_continuity_s = self.hop_s;
            self.pitch_history_len = 0;
            self.pitch_history_pos = 0;
        }
        self.unvoiced_gap_s = 0.0;
        if self.exhale_hum_continuity_s > self.longest_exhale_hum_s {
            self.longest_exhale_hum_s = self.exhale_hum_continuity_s;
        }

        self.pitch_history[self.pitch_history_pos] = raw_f0_hz;
        self.pitch_history_pos = (self.pitch_history_pos + 1) % PITCH_HISTORY_LEN;
        if self.pitch_history_len < PITCH_HISTORY_LEN {
            self.pitch_history_len += 1;
        }

        let (f0_hz, pitch_std_cents) =
            median_and_std_cents(&self.pitch_history[..self.pitch_history_len])
                .unwrap_or((raw_f0_hz, 0.0));
        let pitch_error_hz = f0_hz - self.config.target_hz;
        let pitch_error_cents = 1200.0 * (f0_hz / self.config.target_hz).log2();
        let jitter_percent = bio.jitter_relative * 100.0;
        let shimmer_percent = bio.shimmer_relative * 100.0;
        let pitch_locked = pitch_error_cents.abs() <= self.config.lock_tolerance_cents
            && bio.hnr_db >= self.config.min_hnr_db;
        let continuity_scale = (self.exhale_hum_continuity_s / 0.25).clamp(0.25, 1.0);
        let (harmonic_stability, resonance_coherence) = compute_stability_and_coherence(
            pitch_error_cents,
            bio.hnr_db,
            jitter_percent,
            pitch_std_cents,
            &self.config,
            continuity_scale,
        );

        self.snapshot = VocalToningSnapshot {
            f0_hz,
            voiced: true,
            target_hz: self.config.target_hz,
            pitch_error_hz,
            pitch_error_cents,
            pitch_locked,
            hnr_db: bio.hnr_db,
            jitter_percent,
            shimmer_percent,
            harmonic_stability,
            exhale_hum_continuity_s: self.exhale_hum_continuity_s,
            longest_exhale_hum_s: self.longest_exhale_hum_s,
            resonance_coherence,
            rms,
            clipped: false,
            frames_analyzed: self.frames_analyzed,
        };
        self.telemetry = self.snapshot.to_telemetry_array();
    }

    fn record_unvoiced_hop(&mut self, rms: f64, clipped: bool) {
        self.unvoiced_gap_s += self.hop_s;
        if clipped || self.unvoiced_gap_s > EXHALE_RESET_GAP_S {
            self.exhale_hum_continuity_s = 0.0;
            self.pitch_history_len = 0;
            self.pitch_history_pos = 0;
        }
        self.snapshot = VocalToningSnapshot::idle(
            self.config.target_hz,
            self.longest_exhale_hum_s,
            rms,
            clipped,
            self.frames_analyzed,
        );
        self.snapshot.exhale_hum_continuity_s = self.exhale_hum_continuity_s;
        self.telemetry = self.snapshot.to_telemetry_array();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::voice_analysis::detect_pitch;
    use std::f64::consts::TAU;

    fn synth_harmonic_voice(
        sr: f64,
        duration_s: f64,
        base_hz: f64,
        vibrato_cents: f64,
        vibrato_rate_hz: f64,
    ) -> Vec<f64> {
        let n = (sr * duration_s).round() as usize;
        let mut out = Vec::with_capacity(n);
        let mut phase = 0.0_f64;
        for i in 0..n {
            let t = i as f64 / sr;
            let inst_hz = if vibrato_cents > 0.0 {
                let cents = vibrato_cents * (TAU * vibrato_rate_hz * t).sin();
                base_hz * 2.0_f64.powf(cents / 1200.0)
            } else {
                base_hz
            };
            phase += TAU * inst_hz / sr;
            let sample = 0.36 * phase.sin()
                + 0.16 * (2.0 * phase).sin()
                + 0.08 * (3.0 * phase).sin()
                + 0.04 * (4.0 * phase).sin();
            out.push(sample);
        }
        out
    }

    #[test]
    fn tracker_locks_full_vocal_range_including_65hz_bass_hum_and_vibrato() {
        let sr = 48_000.0;
        for &(freq_hz, vibrato_cents) in &[
            (65.0, 0.0),
            (130.0, 0.0),
            (136.1, 18.0),
            (260.0, 0.0),
            (440.0, 20.0),
        ] {
            let pcm = synth_harmonic_voice(sr, 0.60, freq_hz, vibrato_cents, 5.5);
            let cfg = VocalToningConfig {
                target_hz: freq_hz,
                ..VocalToningConfig::default_for_rate(sr)
            };
            let mut tracker = VocalToningTracker::try_new(cfg).expect("valid config");
            let mut updated = false;
            for chunk in pcm.chunks(128) {
                if tracker.push_samples(chunk) {
                    updated = true;
                }
            }
            assert!(updated, "tracker must emit hop updates for {freq_hz} Hz");
            let snap = tracker.snapshot();
            assert!(snap.voiced, "expected voiced detection at {freq_hz} Hz");
            assert!(
                snap.pitch_locked,
                "expected pitch lock at {freq_hz} Hz (err={:.3} Hz, hnr={:.2} dB)",
                snap.pitch_error_hz, snap.hnr_db
            );
            assert!(
                (snap.f0_hz - freq_hz).abs() < 1.0,
                "pitch error >= 1.0 Hz for {freq_hz} Hz (got {:.3} Hz)",
                snap.f0_hz
            );
            assert!(snap.hnr_db > 12.0, "expected clean HNR at {freq_hz} Hz");
            assert!(snap.harmonic_stability > 0.65);
            assert!(snap.resonance_coherence > 0.70);
            assert!(snap.exhale_hum_continuity_s >= 0.45);
            assert_eq!(tracker.telemetry()[0], snap.f0_hz);
            assert_eq!(tracker.telemetry()[5], 1.0);
        }
    }

    #[test]
    fn legacy_95hz_floor_negative_control_fails_to_lock_65hz_bass_hum() {
        let sr = 48_000.0;
        let pcm = synth_harmonic_voice(sr, 0.25, 65.0, 0.0, 0.0);
        let cfg = VocalToningConfig {
            target_hz: 65.0,
            ..VocalToningConfig::default_for_rate(sr)
        };
        let modern = analyze_vocal_toning_frame(&pcm, &cfg).expect("valid 65 Hz frame");
        assert!(modern.pitch_locked);
        assert!((modern.f0_hz - 65.0).abs() < 0.5);

        // Legacy >95 Hz floor cannot lock 65 Hz (returns None or octave-aliased >= 95 Hz).
        let legacy = detect_pitch(&pcm[..3840], sr, 95.0, 600.0);
        let legacy_err = legacy.map_or(f64::INFINITY, |hz| (hz - 65.0).abs());
        assert!(
            legacy_err > 20.0,
            "legacy 95 Hz floor unexpectedly locked 65 Hz (got {legacy:?})"
        );
    }

    #[test]
    fn tracker_rejects_silence_clipping_and_resets_continuity_on_breath_gap() {
        let sr = 48_000.0;
        let cfg = VocalToningConfig {
            target_hz: 136.1,
            ..VocalToningConfig::default_for_rate(sr)
        };
        let mut tracker = VocalToningTracker::try_new(cfg).expect("valid config");

        // Silence stays unvoiced.
        let silence = vec![0.0; 9_600];
        assert!(tracker.push_samples(&silence));
        assert!(!tracker.snapshot().voiced);
        assert_eq!(tracker.snapshot().resonance_coherence, 0.0);

        // Clipped signal refuses lock.
        let clipped = vec![0.995; 9_600];
        assert!(tracker.push_samples(&clipped));
        assert!(tracker.snapshot().clipped);
        assert!(!tracker.snapshot().pitch_locked);

        // Sustained 0.4 s hum, then 0.25 s inhalation silence, then new hum.
        let hum = synth_harmonic_voice(sr, 0.40, 136.1, 0.0, 0.0);
        tracker.push_samples(&hum);
        let peak_first = tracker.snapshot().longest_exhale_hum_s;
        assert!(peak_first >= 0.30);

        let gap = vec![0.0; 12_000];
        tracker.push_samples(&gap);
        assert_eq!(tracker.snapshot().exhale_hum_continuity_s, 0.0);
        assert!(tracker.snapshot().longest_exhale_hum_s >= peak_first);
        assert!(tracker.snapshot().longest_exhale_hum_s <= 0.44);

        // Target update and zero-allocation reset preserve heap allocation identity.
        tracker.set_target_hz(196.0).expect("valid target");
        assert_eq!(tracker.config().target_hz, 196.0);
        assert!(tracker.set_target_hz(40.0).is_err());

        let ring_ptr = tracker.ring.as_ptr();
        let win_ptr = tracker.linear_window.as_ptr();
        tracker.reset();
        assert_eq!(tracker.ring.as_ptr(), ring_ptr);
        assert_eq!(tracker.linear_window.as_ptr(), win_ptr);
        assert_eq!(tracker.snapshot().frames_analyzed, 0);
        assert_eq!(tracker.snapshot().longest_exhale_hum_s, 0.0);
    }

    #[test]
    fn validation_refuses_invalid_configs_and_inputs() {
        let base = VocalToningConfig::default_for_rate(48_000.0);
        assert!(base.validate().is_ok());
        assert!(
            VocalToningConfig {
                sample_rate_hz: 0.0,
                ..base
            }
            .validate()
            .is_err()
        );
        assert!(
            VocalToningConfig {
                sample_rate_hz: f64::NAN,
                ..base
            }
            .validate()
            .is_err()
        );
        assert!(
            VocalToningConfig {
                target_hz: 50.0,
                ..base
            }
            .validate()
            .is_err()
        );
        assert!(
            VocalToningConfig {
                target_hz: 650.0,
                ..base
            }
            .validate()
            .is_err()
        );
        assert!(
            VocalToningConfig {
                lock_tolerance_cents: 0.0,
                ..base
            }
            .validate()
            .is_err()
        );
        assert!(
            VocalToningConfig {
                min_rms: -0.1,
                ..base
            }
            .validate()
            .is_err()
        );
        assert!(
            VocalToningConfig {
                min_hnr_db: -1.0,
                ..base
            }
            .validate()
            .is_err()
        );
        assert!(analyze_vocal_toning_frame(&[], &base).is_err());
        assert!(analyze_vocal_toning_frame(&[0.1, f64::NAN], &base).is_err());
    }
}
