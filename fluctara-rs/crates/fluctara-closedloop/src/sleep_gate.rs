// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Unified Causal N2/N3 Sleep Authenticity & Micro-Arousal Veto Gate

//! Single shared causal N2/N3 sleep authenticity and micro-arousal veto gate.
//!
//! Consumed identically by Slow-Wave Sleep Phase-Locked Acoustic Stimulation
//! (`SwsPlas`), Targeted Memory Reactivation (TMR), Targeted Dream Incubation
//! (TDI), and environmental sleep-cue actuators so every overnight stimulus obeys
//! the exact same hysteresis and arousal-protection contract:
//!
//! 1. Requires sustained delta/total power ratio and slow-wave amplitude envelope
//!    for at least `min_sustained_n2_n3_seconds` (`60.0 s` default) before admitting cues.
//! 2. Enforces an immediate `arousal_cooldown_seconds` (`30.0 s` default) hard veto
//!    upon detecting an alpha (`8–13 Hz`) burst, high-beta (`18–30 Hz`) arousal,
//!    IMU movement above stillness, or any non-finite input sample.
//! 3. Uses pure-`libm` 4th-order Butterworth bandpass banks (cascaded 2nd-order HPF + LPF)
//!    with zero heap allocation per sample so execution is audio-thread safe and
//!    bit-reproducible across `x86_64` and `wasm32`.
//!
//! ### Scope Boundary
//!
//! Outputs are deterministic causal DSP gating signals for acoustic/sensory cue
//! safety and do not constitute clinical polysomnography or medical sleep staging.

#![deny(missing_docs)]

use core::f64::consts::{PI, SQRT_2};

/// Default sustained clean N2/N3 entry hysteresis in seconds (`60 s`).
pub const DEFAULT_MIN_SUSTAINED_N2_N3_SECONDS: f64 = 60.0;
/// Default immediate micro-arousal cooldown veto duration in seconds (`30 s`).
pub const DEFAULT_AROUSAL_COOLDOWN_SECONDS: f64 = 30.0;
/// Default minimum `0.5–4.0 Hz` delta fraction of `0.5–30.0 Hz` EEG power for N2/N3 admission.
pub const DEFAULT_MIN_DELTA_TOTAL_RATIO: f64 = 0.45;
/// Default minimum causal slow-wave RMS envelope in microvolts for N2/N3 admission.
pub const DEFAULT_MIN_SLOW_WAVE_RMS_UV: f64 = 18.0;
/// Default `8–13 Hz` alpha power ratio triggering immediate micro-arousal veto.
pub const DEFAULT_ALPHA_AROUSAL_RATIO: f64 = 0.25;
/// Default `18–30 Hz` high-beta power ratio triggering immediate micro-arousal veto.
pub const DEFAULT_HIGH_BETA_AROUSAL_RATIO: f64 = 0.18;
/// Default dynamic IMU acceleration magnitude (`g`) triggering immediate movement veto.
pub const DEFAULT_IMU_MOVEMENT_THRESHOLD_G: f64 = 0.15;

/// Causal non-clinical sleep-gate state estimate.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u8)]
pub enum SleepStageEstimate {
    /// Wakefulness or REM-like low-delta state (cues refused).
    Wake = 0,
    /// Light transitional N1-like state (cues refused).
    N1 = 1,
    /// Moderate slow-wave N2-like state (cues admitted once hysteresis completes).
    N2 = 2,
    /// Deep slow-wave N3-like state (cues admitted once hysteresis completes).
    N3 = 3,
    /// Active post-micro-arousal cooldown hold (all cues hard-vetoed).
    ArousalVeto = 4,
}

impl SleepStageEstimate {
    /// Convert numeric stage code to enum.
    #[must_use]
    pub const fn from_code(code: u8) -> Option<Self> {
        match code {
            0 => Some(Self::Wake),
            1 => Some(Self::N1),
            2 => Some(Self::N2),
            3 => Some(Self::N3),
            4 => Some(Self::ArousalVeto),
            _ => None,
        }
    }

    /// Return the stable snake_case label.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Wake => "wake",
            Self::N1 => "n1",
            Self::N2 => "n2",
            Self::N3 => "n3",
            Self::ArousalVeto => "arousal_veto",
        }
    }
}

/// Deterministic machine-readable reason why sleep cues are currently refused.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u8)]
pub enum SleepGateVetoReason {
    /// No veto active; cues are admitted.
    None = 0,
    /// Delta/envelope criteria met, waiting for sustained N2/N3 entry hysteresis.
    InsufficientN2N3Hysteresis = 1,
    /// Delta/total band power ratio is below the configured N2/N3 floor.
    DeltaRatioBelowThreshold = 2,
    /// Slow-wave RMS amplitude envelope is below the configured floor.
    SlowWaveEnvelopeLow = 3,
    /// Immediate cooldown triggered by an `8–13 Hz` alpha micro-arousal spike.
    AlphaMicroArousal = 4,
    /// Immediate cooldown triggered by an `18–30 Hz` high-beta micro-arousal spike.
    HighBetaMicroArousal = 5,
    /// Immediate cooldown triggered by IMU motion above stillness threshold.
    ImuMovementArousal = 6,
    /// Non-finite EEG or IMU input caused fail-closed arousal cooldown.
    NonFiniteSample = 7,
}

impl SleepGateVetoReason {
    /// Return the stable snake_case identifier.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::None => "none",
            Self::InsufficientN2N3Hysteresis => "insufficient_n2_n3_hysteresis",
            Self::DeltaRatioBelowThreshold => "delta_ratio_below_threshold",
            Self::SlowWaveEnvelopeLow => "slow_wave_envelope_low",
            Self::AlphaMicroArousal => "alpha_micro_arousal",
            Self::HighBetaMicroArousal => "high_beta_micro_arousal",
            Self::ImuMovementArousal => "imu_movement_arousal",
            Self::NonFiniteSample => "non_finite_sample",
        }
    }
}

/// Configuration for [`SleepCueGate`].
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SleepCueGateConfig {
    /// EEG sample clock in hertz (`64.0..=2048.0`, default `256.0`).
    pub sample_rate_hz: f64,
    /// Required consecutive clean N2/N3 seconds before admitting cues (`1.0..=600.0`, default `60.0`).
    pub min_sustained_n2_n3_seconds: f64,
    /// Mandatory cooldown duration in seconds after any micro-arousal (`1.0..=300.0`, default `30.0`).
    pub arousal_cooldown_seconds: f64,
    /// Minimum `0.5–4.0 Hz` delta fraction of `0.5–30.0 Hz` power (`0.1..=0.95`, default `0.45`).
    pub min_delta_total_ratio: f64,
    /// Minimum causal slow-wave RMS envelope in microvolts (`>= 0.0`, default `18.0`).
    pub min_slow_wave_rms_uv: f64,
    /// Fast `8–13 Hz` alpha power ratio triggering immediate arousal veto (`0.05..=0.95`, default `0.25`).
    pub alpha_arousal_ratio_threshold: f64,
    /// Fast `18–30 Hz` high-beta power ratio triggering immediate arousal veto (`0.05..=0.95`, default `0.18`).
    pub high_beta_arousal_ratio_threshold: f64,
    /// Dynamic IMU acceleration magnitude (`g`) triggering immediate movement veto (`> 0.0`, default `0.15`).
    pub imu_movement_threshold_g: f64,
    /// Minimum RMS amplitude floor (`µV`) required for alpha/beta ratios to count as genuine arousal (`default 5.0`).
    pub min_arousal_rms_uv: f64,
}

impl SleepCueGateConfig {
    /// Construct canonical default thresholds (`60 s` N2/N3 hysteresis, `30 s` arousal cooldown)
    /// for `sample_rate_hz`.
    #[must_use]
    pub const fn default_for_rate(sample_rate_hz: f64) -> Self {
        Self {
            sample_rate_hz,
            min_sustained_n2_n3_seconds: DEFAULT_MIN_SUSTAINED_N2_N3_SECONDS,
            arousal_cooldown_seconds: DEFAULT_AROUSAL_COOLDOWN_SECONDS,
            min_delta_total_ratio: DEFAULT_MIN_DELTA_TOTAL_RATIO,
            min_slow_wave_rms_uv: DEFAULT_MIN_SLOW_WAVE_RMS_UV,
            alpha_arousal_ratio_threshold: DEFAULT_ALPHA_AROUSAL_RATIO,
            high_beta_arousal_ratio_threshold: DEFAULT_HIGH_BETA_AROUSAL_RATIO,
            imu_movement_threshold_g: DEFAULT_IMU_MOVEMENT_THRESHOLD_G,
            min_arousal_rms_uv: 5.0,
        }
    }

    /// Return whether the gate's filters can run at `sample_rate_hz` (`64.0..=2048.0`).
    #[must_use]
    pub fn accepts_rate(sample_rate_hz: f64) -> bool {
        (64.0..=2_048.0).contains(&sample_rate_hz)
    }

    /// Validate all configuration thresholds fail-closed.
    ///
    /// # Errors
    /// Rejects non-finite parameters, sample rates outside `64..=2048` Hz (must exceed `2 * 30 Hz`
    /// for high-beta detection), or out-of-range thresholds.
    pub fn validate(&self) -> Result<(), String> {
        if !Self::accepts_rate(self.sample_rate_hz) {
            return Err("sample_rate_hz must lie in 64.0..=2048.0".into());
        }
        if !self.min_sustained_n2_n3_seconds.is_finite()
            || !(1.0..=600.0).contains(&self.min_sustained_n2_n3_seconds)
        {
            return Err("min_sustained_n2_n3_seconds must lie in 1.0..=600.0".into());
        }
        if !self.arousal_cooldown_seconds.is_finite()
            || !(1.0..=300.0).contains(&self.arousal_cooldown_seconds)
        {
            return Err("arousal_cooldown_seconds must lie in 1.0..=300.0".into());
        }
        if !self.min_delta_total_ratio.is_finite()
            || !(0.1..=0.95).contains(&self.min_delta_total_ratio)
        {
            return Err("min_delta_total_ratio must lie in 0.1..=0.95".into());
        }
        if !self.min_slow_wave_rms_uv.is_finite() || self.min_slow_wave_rms_uv < 0.0 {
            return Err("min_slow_wave_rms_uv must be finite and >= 0.0".into());
        }
        if !self.alpha_arousal_ratio_threshold.is_finite()
            || !(0.05..=0.95).contains(&self.alpha_arousal_ratio_threshold)
        {
            return Err("alpha_arousal_ratio_threshold must lie in 0.05..=0.95".into());
        }
        if !self.high_beta_arousal_ratio_threshold.is_finite()
            || !(0.05..=0.95).contains(&self.high_beta_arousal_ratio_threshold)
        {
            return Err("high_beta_arousal_ratio_threshold must lie in 0.05..=0.95".into());
        }
        if !self.imu_movement_threshold_g.is_finite() || self.imu_movement_threshold_g <= 0.0 {
            return Err("imu_movement_threshold_g must be finite and > 0.0".into());
        }
        if !self.min_arousal_rms_uv.is_finite() || self.min_arousal_rms_uv < 0.0 {
            return Err("min_arousal_rms_uv must be finite and >= 0.0".into());
        }
        Ok(())
    }
}

/// Point-in-time telemetry snapshot of [`SleepCueGate`].
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SleepCueGateSnapshot {
    /// Current causal non-clinical sleep-gate state.
    pub stage: SleepStageEstimate,
    /// Active refusal reason (`SleepGateVetoReason::None` when cues are admitted).
    pub veto_reason: SleepGateVetoReason,
    /// True strictly when N2/N3 entry hysteresis is complete and no arousal cooldown is active.
    pub cues_admitted: bool,
    /// Remaining mandatory micro-arousal veto cooldown in seconds (`0.0` when clear).
    pub cooldown_remaining_s: f64,
    /// Consecutive clean N2/N3 seconds accumulated since last interruption.
    pub sustained_n2_n3_s: f64,
    /// Causal staging `0.5–4.0 Hz` delta fraction of `0.5–30.0 Hz` power.
    pub delta_total_ratio: f64,
    /// Causal staging `0.5–4.0 Hz` slow-wave RMS envelope in microvolts.
    pub slow_wave_rms_uv: f64,
    /// Fast `8–13 Hz` alpha power ratio used for micro-arousal detection.
    pub alpha_fast_ratio: f64,
    /// Fast `18–30 Hz` high-beta power ratio used for micro-arousal detection.
    pub high_beta_fast_ratio: f64,
    /// Cumulative number of micro-arousal veto events triggered since construction/reset.
    pub arousal_veto_count: u64,
}

#[derive(Debug, Clone, Copy)]
struct BiquadCoeffs {
    b0: f64,
    b1: f64,
    b2: f64,
    a1: f64,
    a2: f64,
}

#[derive(Debug, Clone, Copy, Default)]
struct BiquadState {
    z1: f64,
    z2: f64,
}

impl BiquadState {
    #[inline]
    fn step(&mut self, c: &BiquadCoeffs, x: f64) -> f64 {
        let y = c.b0 * x + self.z1;
        self.z1 = c.b1 * x - c.a1 * y + self.z2;
        self.z2 = c.b2 * x - c.a2 * y;
        y
    }

    #[inline]
    fn reset(&mut self) {
        self.z1 = 0.0;
        self.z2 = 0.0;
    }
}

#[derive(Debug, Clone, Copy)]
struct BandpassBank {
    hp_c: BiquadCoeffs,
    lp_c: BiquadCoeffs,
    hp_s: BiquadState,
    lp_s: BiquadState,
}

impl BandpassBank {
    fn new(sr: f64, low_hz: f64, high_hz: f64) -> Self {
        Self {
            hp_c: butterworth_hpf2(sr, low_hz),
            lp_c: butterworth_lpf2(sr, high_hz),
            hp_s: BiquadState::default(),
            lp_s: BiquadState::default(),
        }
    }

    #[inline]
    fn step(&mut self, x: f64) -> f64 {
        let hp = self.hp_s.step(&self.hp_c, x);
        self.lp_s.step(&self.lp_c, hp)
    }

    #[inline]
    fn reset(&mut self) {
        self.hp_s.reset();
        self.lp_s.reset();
    }
}

fn butterworth_hpf2(sr: f64, cutoff_hz: f64) -> BiquadCoeffs {
    let k = libm::tan(PI * cutoff_hz / sr);
    let k2 = k * k;
    let norm = 1.0 / (1.0 + SQRT_2 * k + k2);
    BiquadCoeffs {
        b0: norm,
        b1: -2.0 * norm,
        b2: norm,
        a1: 2.0 * (k2 - 1.0) * norm,
        a2: (1.0 - SQRT_2 * k + k2) * norm,
    }
}

fn butterworth_lpf2(sr: f64, cutoff_hz: f64) -> BiquadCoeffs {
    let k = libm::tan(PI * cutoff_hz / sr);
    let k2 = k * k;
    let norm = 1.0 / (1.0 + SQRT_2 * k + k2);
    BiquadCoeffs {
        b0: k2 * norm,
        b1: 2.0 * k2 * norm,
        b2: k2 * norm,
        a1: 2.0 * (k2 - 1.0) * norm,
        a2: (1.0 - SQRT_2 * k + k2) * norm,
    }
}

/// Zero-allocation causal N2/N3 sleep authenticity and micro-arousal veto state machine.
#[derive(Debug, Clone)]
pub struct SleepCueGate {
    config: SleepCueGateConfig,
    dt: f64,
    alpha_fast_ewma: f64,
    alpha_stage_ewma: f64,
    delta_bp: BandpassBank,
    theta_bp: BandpassBank,
    alpha_bp: BandpassBank,
    sigma_bp: BandpassBank,
    beta_bp: BandpassBank,
    fast_pow: [f64; 5],
    stage_pow: [f64; 5],
    cooldown_remaining_s: f64,
    sustained_n2_n3_s: f64,
    stage: SleepStageEstimate,
    veto_reason: SleepGateVetoReason,
    last_arousal_reason: SleepGateVetoReason,
    cues_admitted: bool,
    arousal_veto_count: u64,
    // Tracks whether we were already inside an active arousal event to count distinct events.
    in_arousal_burst: bool,
}

impl SleepCueGate {
    /// Construct a causal [`SleepCueGate`] from `config`.
    ///
    /// # Errors
    /// Rejects invalid or non-finite thresholds or sample rates outside `64..=2048` Hz.
    pub fn new(config: SleepCueGateConfig) -> Result<Self, String> {
        config.validate()?;
        let sr = config.sample_rate_hz;
        let dt = 1.0 / sr;
        let alpha_fast_ewma = 1.0 - libm::exp(-dt / 1.0);
        let alpha_stage_ewma = 1.0 - libm::exp(-dt / 4.0);
        Ok(Self {
            config,
            dt,
            alpha_fast_ewma,
            alpha_stage_ewma,
            delta_bp: BandpassBank::new(sr, 0.5, 4.0),
            theta_bp: BandpassBank::new(sr, 4.0, 8.0),
            alpha_bp: BandpassBank::new(sr, 8.0, 13.0),
            sigma_bp: BandpassBank::new(sr, 13.0, 18.0),
            beta_bp: BandpassBank::new(sr, 18.0, 30.0),
            fast_pow: [0.0; 5],
            stage_pow: [0.0; 5],
            cooldown_remaining_s: 0.0,
            sustained_n2_n3_s: 0.0,
            stage: SleepStageEstimate::Wake,
            veto_reason: SleepGateVetoReason::DeltaRatioBelowThreshold,
            last_arousal_reason: SleepGateVetoReason::None,
            cues_admitted: false,
            arousal_veto_count: 0,
            in_arousal_burst: false,
        })
    }

    /// Return the active configuration.
    #[must_use]
    pub const fn config(&self) -> SleepCueGateConfig {
        self.config
    }

    /// Return whether sleep cues are currently admitted (`true` only after N2/N3 hysteresis
    /// completes with zero active arousal cooldown).
    #[must_use]
    pub const fn cues_admitted(&self) -> bool {
        self.cues_admitted
    }

    /// Reset all filter memory, band powers, hysteresis, and cooldown state.
    pub fn reset(&mut self) {
        self.delta_bp.reset();
        self.theta_bp.reset();
        self.alpha_bp.reset();
        self.sigma_bp.reset();
        self.beta_bp.reset();
        self.fast_pow = [0.0; 5];
        self.stage_pow = [0.0; 5];
        self.cooldown_remaining_s = 0.0;
        self.sustained_n2_n3_s = 0.0;
        self.stage = SleepStageEstimate::Wake;
        self.veto_reason = SleepGateVetoReason::DeltaRatioBelowThreshold;
        self.last_arousal_reason = SleepGateVetoReason::None;
        self.cues_admitted = false;
        self.arousal_veto_count = 0;
        self.in_arousal_burst = false;
    }

    /// Ingest one causal EEG sample (microvolts) and optional dynamic IMU magnitude (`g`, pass
    /// `0.0` when IMU is absent) with zero heap allocation, returning the updated gate snapshot.
    pub fn update_sample(&mut self, eeg_uv: f64, imu_delta_g: f64) -> SleepCueGateSnapshot {
        if !eeg_uv.is_finite() || !imu_delta_g.is_finite() {
            self.trigger_arousal_veto(SleepGateVetoReason::NonFiniteSample);
            return self.snapshot();
        }

        let d = self.delta_bp.step(eeg_uv);
        let th = self.theta_bp.step(eeg_uv);
        let al = self.alpha_bp.step(eeg_uv);
        let sg = self.sigma_bp.step(eeg_uv);
        let be = self.beta_bp.step(eeg_uv);

        let sq = [d * d, th * th, al * al, sg * sg, be * be];
        for (i, &p) in sq.iter().enumerate() {
            self.fast_pow[i] += self.alpha_fast_ewma * (p - self.fast_pow[i]);
            self.stage_pow[i] += self.alpha_stage_ewma * (p - self.stage_pow[i]);
        }

        let fast_total = self.fast_pow[0]
            + self.fast_pow[1]
            + self.fast_pow[2]
            + self.fast_pow[3]
            + self.fast_pow[4]
            + 1e-12;
        let alpha_fast_ratio = self.fast_pow[2] / fast_total;
        let beta_fast_ratio = self.fast_pow[4] / fast_total;
        let alpha_rms = libm::sqrt(self.fast_pow[2].max(0.0));
        let beta_rms = libm::sqrt(self.fast_pow[4].max(0.0));

        // 1. Immediate micro-arousal / IMU motion check.
        let mut arousal_trigger: Option<SleepGateVetoReason> = None;
        if imu_delta_g.abs() >= self.config.imu_movement_threshold_g {
            arousal_trigger = Some(SleepGateVetoReason::ImuMovementArousal);
        } else if alpha_rms >= self.config.min_arousal_rms_uv
            && alpha_fast_ratio >= self.config.alpha_arousal_ratio_threshold
        {
            arousal_trigger = Some(SleepGateVetoReason::AlphaMicroArousal);
        } else if beta_rms >= self.config.min_arousal_rms_uv
            && beta_fast_ratio >= self.config.high_beta_arousal_ratio_threshold
        {
            arousal_trigger = Some(SleepGateVetoReason::HighBetaMicroArousal);
        }

        if let Some(reason) = arousal_trigger {
            self.trigger_arousal_veto(reason);
            return self.snapshot();
        }
        self.in_arousal_burst = false;

        // 2. Active arousal cooldown hold.
        if self.cooldown_remaining_s > 0.0 {
            self.cooldown_remaining_s = (self.cooldown_remaining_s - self.dt).max(0.0);
            self.sustained_n2_n3_s = 0.0;
            self.cues_admitted = false;
            self.stage = SleepStageEstimate::ArousalVeto;
            self.veto_reason = self.last_arousal_reason;
            return self.snapshot();
        }

        // 3. Sustained N2/N3 authenticity check & entry hysteresis.
        let delta_ratio = self.delta_total_ratio();
        let slow_wave_rms = libm::sqrt(self.stage_pow[0].max(0.0));

        if delta_ratio >= self.config.min_delta_total_ratio
            && slow_wave_rms >= self.config.min_slow_wave_rms_uv
        {
            self.sustained_n2_n3_s += self.dt;
            self.stage = if delta_ratio >= 0.55 {
                SleepStageEstimate::N3
            } else {
                SleepStageEstimate::N2
            };
            if self.sustained_n2_n3_s >= self.config.min_sustained_n2_n3_seconds {
                self.cues_admitted = true;
                self.veto_reason = SleepGateVetoReason::None;
            } else {
                self.cues_admitted = false;
                self.veto_reason = SleepGateVetoReason::InsufficientN2N3Hysteresis;
            }
        } else {
            self.sustained_n2_n3_s = 0.0;
            self.cues_admitted = false;
            self.stage = if delta_ratio >= 0.25 {
                SleepStageEstimate::N1
            } else {
                SleepStageEstimate::Wake
            };
            self.veto_reason = if delta_ratio < self.config.min_delta_total_ratio {
                SleepGateVetoReason::DeltaRatioBelowThreshold
            } else {
                SleepGateVetoReason::SlowWaveEnvelopeLow
            };
        }

        self.snapshot()
    }

    /// Ingest a slice of EEG samples with optional synchronised IMU magnitudes.
    ///
    /// # Errors
    /// Rejects non-empty `imu_delta_g` whose length differs from `eeg_uv`.
    pub fn update_block(
        &mut self,
        eeg_uv: &[f64],
        imu_delta_g: Option<&[f64]>,
    ) -> Result<SleepCueGateSnapshot, String> {
        if let Some(imu) = imu_delta_g {
            if imu.len() != eeg_uv.len() {
                return Err("eeg_uv and imu_delta_g slices must have equal length".into());
            }
            for (&e, &g) in eeg_uv.iter().zip(imu.iter()) {
                let _ = self.update_sample(e, g);
            }
        } else {
            for &e in eeg_uv {
                let _ = self.update_sample(e, 0.0);
            }
        }
        Ok(self.snapshot())
    }

    /// Observe an asynchronous dynamic IMU acceleration magnitude (`g`) without stepping the
    /// EEG biquad filter bank.
    ///
    /// Any non-finite value or magnitude `>= imu_movement_threshold_g` immediately triggers the
    /// mandatory arousal cooldown veto and zeroes N2/N3 hysteresis.
    pub fn observe_imu_motion(&mut self, imu_delta_g: f64) -> SleepCueGateSnapshot {
        if !imu_delta_g.is_finite() {
            self.trigger_arousal_veto(SleepGateVetoReason::NonFiniteSample);
        } else if imu_delta_g.abs() >= self.config.imu_movement_threshold_g {
            self.trigger_arousal_veto(SleepGateVetoReason::ImuMovementArousal);
        }
        self.snapshot()
    }

    /// Compute the slow-wave (`0.5-4 Hz`) fraction of total `0.5-30 Hz` EEG power
    /// across all five bands (`delta`, `theta`, `alpha`, `sigma 13-18 Hz`, `beta 18-30 Hz`).
    #[inline]
    #[must_use]
    fn delta_total_ratio(&self) -> f64 {
        let stage_total = self.stage_pow[0]
            + self.stage_pow[1]
            + self.stage_pow[2]
            + self.stage_pow[3]
            + self.stage_pow[4]
            + 1e-12;
        self.stage_pow[0] / stage_total
    }

    /// Return the current telemetry snapshot without advancing state.
    #[must_use]
    pub fn snapshot(&self) -> SleepCueGateSnapshot {
        let fast_total = self.fast_pow[0]
            + self.fast_pow[1]
            + self.fast_pow[2]
            + self.fast_pow[3]
            + self.fast_pow[4]
            + 1e-12;
        SleepCueGateSnapshot {
            stage: self.stage,
            veto_reason: self.veto_reason,
            cues_admitted: self.cues_admitted,
            cooldown_remaining_s: self.cooldown_remaining_s,
            sustained_n2_n3_s: self.sustained_n2_n3_s,
            delta_total_ratio: self.delta_total_ratio(),
            slow_wave_rms_uv: libm::sqrt(self.stage_pow[0].max(0.0)),
            alpha_fast_ratio: self.fast_pow[2] / fast_total,
            high_beta_fast_ratio: self.fast_pow[4] / fast_total,
            arousal_veto_count: self.arousal_veto_count,
        }
    }

    fn trigger_arousal_veto(&mut self, reason: SleepGateVetoReason) {
        self.cooldown_remaining_s = self.config.arousal_cooldown_seconds;
        self.sustained_n2_n3_s = 0.0;
        self.cues_admitted = false;
        self.stage = SleepStageEstimate::ArousalVeto;
        self.veto_reason = reason;
        self.last_arousal_reason = reason;
        if !self.in_arousal_burst {
            self.arousal_veto_count = self.arousal_veto_count.saturating_add(1);
            self.in_arousal_burst = true;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use core::f64::consts::TAU;

    #[test]
    fn wake_n2_n3_micro_arousal_n3_sequence_enforces_60s_hysteresis_and_30s_veto() {
        let sr = 256.0_f64;
        let sr_u = sr as usize;
        let cfg = SleepCueGateConfig::default_for_rate(sr);
        let mut gate = SleepCueGate::new(cfg).expect("gate");

        // 1. 20 s of Wakefulness (10 Hz alpha + 22 Hz beta, weak delta) -> 0 cues admitted.
        for i in 0..(20 * sr_u) {
            let t = i as f64 / sr;
            let eeg = 25.0 * libm::sin(TAU * 10.0 * t) + 12.0 * libm::sin(TAU * 22.0 * t);
            let snap = gate.update_sample(eeg, 0.0);
            assert!(
                !snap.cues_admitted,
                "cues must never fire during wakefulness"
            );
        }

        // 2. Transition into clean N3 slow-wave sleep (1.0 Hz, 55 uV) for 100 s:
        //    First ~30 s is still post-wake cooldown, then 60 s hysteresis => must refuse
        //    during initial 85 s and admit cleanly by 100 s!
        let mut first_admit_sec: Option<f64> = None;
        for i in 0..(110 * sr_u) {
            let t = (20 * sr_u + i) as f64 / sr;
            let eeg = 55.0 * libm::sin(TAU * 1.0 * t) + 5.0 * libm::sin(TAU * 5.5 * t);
            let snap = gate.update_sample(eeg, 0.0);
            if snap.cues_admitted && first_admit_sec.is_none() {
                first_admit_sec = Some(i as f64 / sr);
            }
        }
        let admit_at =
            first_admit_sec.expect("clean N3 must admit cues after cooldown + 60s hysteresis");
        assert!(
            admit_at >= 88.0,
            "N3 admitted prematurely at {admit_at:.2} s (expected >= 30s cooldown + 60s hysteresis)"
        );
        assert_eq!(gate.snapshot().stage, SleepStageEstimate::N3);
        assert!(gate.cues_admitted());

        // 3. Inject 2 s alpha micro-arousal burst (10 Hz, 45 uV) -> must veto immediately!
        let mut veto_fired = false;
        for i in 0..(2 * sr_u) {
            let t = i as f64 / sr;
            let eeg = 45.0 * libm::sin(TAU * 10.0 * t) + 10.0 * libm::sin(TAU * 1.0 * t);
            let snap = gate.update_sample(eeg, 0.0);
            if snap.veto_reason == SleepGateVetoReason::AlphaMicroArousal {
                veto_fired = true;
            }
        }
        assert!(
            veto_fired,
            "alpha micro-arousal burst must trigger AlphaMicroArousal veto"
        );
        assert!(!gate.cues_admitted());
        assert!(gate.snapshot().cooldown_remaining_s >= 29.0);

        // 4. Return immediately to clean N3 slow waves -> ZERO cues allowed during full 30 s cooldown!
        for i in 0..(30 * sr_u) {
            let t = i as f64 / sr;
            let eeg = 55.0 * libm::sin(TAU * 1.0 * t);
            let snap = gate.update_sample(eeg, 0.0);
            assert!(
                !snap.cues_admitted,
                "cue fired at {:.2} s inside mandatory 30 s micro-arousal cooldown!",
                i as f64 / sr
            );
        }

        // 5. Continue clean N3 for 65 more seconds -> cues cleanly re-admitted!
        for i in 0..(65 * sr_u) {
            let t = (30 * sr_u + i) as f64 / sr;
            let eeg = 55.0 * libm::sin(TAU * 1.0 * t);
            let _ = gate.update_sample(eeg, 0.0);
        }
        assert!(gate.cues_admitted());
        assert_eq!(gate.snapshot().veto_reason, SleepGateVetoReason::None);
    }

    #[test]
    fn imu_movement_triggers_immediate_30s_veto() {
        let sr = 256.0_f64;
        let mut cfg = SleepCueGateConfig::default_for_rate(sr);
        cfg.min_sustained_n2_n3_seconds = 5.0;
        let mut gate = SleepCueGate::new(cfg).expect("gate");

        for i in 0..(10 * 256) {
            let t = i as f64 / sr;
            let _ = gate.update_sample(55.0 * libm::sin(TAU * 1.0 * t), 0.0);
        }
        assert!(gate.cues_admitted());

        let snap = gate.update_sample(55.0, 0.25);
        assert!(!snap.cues_admitted);
        assert_eq!(snap.veto_reason, SleepGateVetoReason::ImuMovementArousal);
        assert!((snap.cooldown_remaining_s - 30.0).abs() < 1e-6);
    }

    #[test]
    fn rem_like_theta_state_refuses_all_cues() {
        let sr = 256.0_f64;
        let mut cfg = SleepCueGateConfig::default_for_rate(sr);
        cfg.min_sustained_n2_n3_seconds = 5.0;
        let mut gate = SleepCueGate::new(cfg).expect("gate");

        // 20 s of 6 Hz theta-dominant REM-like activity with weak delta -> zero cues admitted.
        for i in 0..(20 * 256) {
            let t = i as f64 / sr;
            let eeg = 35.0 * libm::sin(TAU * 6.0 * t) + 6.0 * libm::sin(TAU * 1.2 * t);
            let snap = gate.update_sample(eeg, 0.0);
            assert!(
                !snap.cues_admitted,
                "REM-like theta-dominant state must never admit SWS/TMR cues"
            );
        }
        assert_eq!(
            gate.snapshot().veto_reason,
            SleepGateVetoReason::DeltaRatioBelowThreshold
        );
    }

    #[test]
    fn high_beta_arousal_and_non_finite_sample_fail_closed_into_30s_cooldown() {
        let sr = 256.0_f64;
        let mut cfg = SleepCueGateConfig::default_for_rate(sr);
        cfg.min_sustained_n2_n3_seconds = 5.0;
        let mut gate = SleepCueGate::new(cfg).expect("gate");

        for i in 0..(10 * 256) {
            let t = i as f64 / sr;
            let _ = gate.update_sample(55.0 * libm::sin(TAU * 1.0 * t), 0.0);
        }
        assert!(gate.cues_admitted());

        // 1.5 s of 22 Hz high-beta arousal burst -> immediate HighBetaMicroArousal veto.
        let mut beta_vetoed = false;
        for i in 0..384 {
            let t = i as f64 / sr;
            let eeg = 35.0 * libm::sin(TAU * 22.0 * t) + 10.0 * libm::sin(TAU * 1.0 * t);
            let snap = gate.update_sample(eeg, 0.0);
            if snap.veto_reason == SleepGateVetoReason::HighBetaMicroArousal {
                beta_vetoed = true;
            }
        }
        assert!(beta_vetoed);
        assert!(!gate.cues_admitted());
        assert!(gate.snapshot().cooldown_remaining_s >= 29.5);

        // Non-finite sample fails closed into NonFiniteSample veto.
        let nan_snap = gate.update_sample(f64::NAN, 0.0);
        assert!(!nan_snap.cues_admitted);
        assert_eq!(nan_snap.veto_reason, SleepGateVetoReason::NonFiniteSample);
        assert!((nan_snap.cooldown_remaining_s - 30.0).abs() < 1e-6);

        // Async IMU observation without stepping EEG filters also vetoes cleanly.
        gate.reset();
        for i in 0..(10 * 256) {
            let t = i as f64 / sr;
            let _ = gate.update_sample(55.0 * libm::sin(TAU * 1.0 * t), 0.0);
        }
        assert!(gate.cues_admitted());
        let imu_snap = gate.observe_imu_motion(0.22);
        assert!(!imu_snap.cues_admitted);
        assert_eq!(
            imu_snap.veto_reason,
            SleepGateVetoReason::ImuMovementArousal
        );
    }

    #[test]
    fn n2_sleep_spindle_15hz_does_not_false_trigger_arousal_veto() {
        let sr = 256.0_f64;
        let mut cfg = SleepCueGateConfig::default_for_rate(sr);
        cfg.min_sustained_n2_n3_seconds = 5.0;
        let mut gate = SleepCueGate::new(cfg).expect("gate");

        // Enter clean N2/N3.
        for i in 0..(10 * 256) {
            let t = i as f64 / sr;
            let _ = gate.update_sample(50.0 * libm::sin(TAU * 1.0 * t), 0.0);
        }
        assert!(gate.cues_admitted());

        // Inject a physiological 0.8 s 15 Hz sigma sleep spindle riding on N2 slow waves.
        for i in 0..205 {
            let t = i as f64 / sr;
            let eeg = 50.0 * libm::sin(TAU * 1.0 * t) + 18.0 * libm::sin(TAU * 15.0 * t);
            let snap = gate.update_sample(eeg, 0.0);
            assert!(
                snap.cues_admitted,
                "physiological 15 Hz N2 spindle must not false-trigger alpha/beta arousal veto (reason={:?})",
                snap.veto_reason
            );
        }
    }

    #[test]
    fn low_amplitude_pure_delta_is_refused_by_slow_wave_rms_envelope() {
        let mut gate = SleepCueGate::new(SleepCueGateConfig {
            sample_rate_hz: 256.0,
            min_sustained_n2_n3_seconds: 5.0,
            ..SleepCueGateConfig::default_for_rate(256.0)
        })
        .expect("gate");
        let n = 20 * 256;
        let mut last = gate.snapshot();
        for i in 0..n {
            let t = i as f64 / 256.0;
            last = gate.update_sample(10.0 * libm::sin(TAU * 1.0 * t), 0.0);
        }
        assert!(
            last.delta_total_ratio > 0.90,
            "ratio={}",
            last.delta_total_ratio
        );
        assert!(
            last.slow_wave_rms_uv < 12.0,
            "rms={}",
            last.slow_wave_rms_uv
        );
        assert!(
            !last.cues_admitted,
            "low-amplitude delta must not admit cues"
        );
        assert_eq!(last.veto_reason, SleepGateVetoReason::SlowWaveEnvelopeLow);
    }

    #[test]
    fn sigma_band_power_decides_admission_and_holds_cues_closed_when_ratio_drops() {
        let sr = 256.0;
        let mut cfg = SleepCueGateConfig::default_for_rate(sr);
        cfg.min_sustained_n2_n3_seconds = 3.0;
        let mut gate = SleepCueGate::new(cfg).expect("valid gate");
        // Warm up 1 Hz slow-wave delta (50 uV) so the fast arousal filter never sees a cold-start
        // step transient, then introduce 5.5 Hz theta (40 uV) + 15.5 Hz sleep-spindle sigma (46 uV).
        // Without sigma in the 0.5-30 Hz admission denominator, delta/(delta+theta) ~= 0.61 >= 0.45
        // would admit cues; with sigma counted in the denominator, delta_total_ratio drops below
        // 0.45 so cues MUST close with DeltaRatioBelowThreshold and zero arousal vetoes.
        for i in 0..(4 * 256) {
            let t = i as f64 / sr;
            let _ = gate.update_sample(50.0 * libm::sin(TAU * 1.0 * t), 0.0);
        }
        let mut snap = gate.snapshot();
        for i in 0..(16 * 256) {
            let t = (4 * 256 + i) as f64 / sr;
            let ramp = (i as f64 / (2.0 * sr)).min(1.0);
            let v = 50.0 * libm::sin(TAU * 1.0 * t)
                + ramp * (40.0 * libm::sin(TAU * 5.5 * t) + 46.0 * libm::sin(TAU * 15.5 * t));
            snap = gate.update_sample(v, 0.0);
        }
        assert_eq!(
            snap.arousal_veto_count, 0,
            "15.5 Hz sigma + 5.5 Hz theta must not trigger alpha/beta arousal (reason={:?}, alpha={:.3}, beta={:.3})",
            snap.veto_reason, snap.alpha_fast_ratio, snap.high_beta_fast_ratio
        );
        assert!(
            !snap.cues_admitted,
            "sigma power pushing delta_total_ratio below 0.45 must hold cues closed, got ratio={:.4}",
            snap.delta_total_ratio
        );
        assert_eq!(
            snap.veto_reason,
            SleepGateVetoReason::DeltaRatioBelowThreshold
        );
        assert_eq!(snap.cooldown_remaining_s, 0.0);
        assert!(
            snap.delta_total_ratio < 0.45,
            "got {:.4}",
            snap.delta_total_ratio
        );
    }

    #[test]
    fn sigma_band_power_counts_in_total_spectrum_without_triggering_arousal() {
        let sr = 256.0;
        let mut gate = SleepCueGate::new(SleepCueGateConfig {
            sample_rate_hz: sr,
            min_sustained_n2_n3_seconds: 5.0,
            ..SleepCueGateConfig::default_for_rate(sr)
        })
        .expect("gate");
        // Establish clean N2/N3 delta first, then superpose steady 15.5 Hz sigma activity.
        for i in 0..(10 * 256) {
            let t = i as f64 / sr;
            let _ = gate.update_sample(50.0 * libm::sin(TAU * 1.0 * t), 0.0);
        }
        let mut snap = gate.snapshot();
        for i in 0..(16 * 256) {
            let t = (10 * 256 + i) as f64 / sr;
            let v = 50.0 * libm::sin(TAU * 1.0 * t) + 25.0 * libm::sin(TAU * 15.5 * t);
            snap = gate.update_sample(v, 0.0);
        }
        assert_eq!(
            snap.arousal_veto_count, 0,
            "15.5 Hz sigma must not trigger arousal"
        );
        assert!(
            snap.delta_total_ratio < 0.80,
            "13-18 Hz sigma must enter total 0.5-30 Hz denominator, got delta_ratio={:.3}",
            snap.delta_total_ratio
        );
        assert!(
            snap.cues_admitted,
            "physiological N2 delta + sigma must remain admitted"
        );
    }

    #[test]
    fn twelve_hz_spindle_near_min_slow_wave_rms_behaves_deterministically() {
        let sr = 256.0;
        let mut gate = SleepCueGate::new(SleepCueGateConfig {
            sample_rate_hz: sr,
            min_sustained_n2_n3_seconds: 5.0,
            ..SleepCueGateConfig::default_for_rate(sr)
        })
        .expect("gate");
        for i in 0..(12 * 256) {
            let t = i as f64 / sr;
            let _ = gate.update_sample(36.0 * libm::sin(TAU * 1.0 * t), 0.0);
        }
        assert!(gate.cues_admitted());
        let mut snap = gate.snapshot();
        for i in 0..(2 * 256) {
            let t = (12 * 256 + i) as f64 / sr;
            snap = gate.update_sample(
                36.0 * libm::sin(TAU * 1.0 * t) + 18.0 * libm::sin(TAU * 12.0 * t),
                0.0,
            );
        }
        // With 13-18 Hz sigma in the total-spectrum denominator, a 12 Hz 18 uV slow spindle
        // near min_slow_wave_rms_uv (~24 uV RMS) stays safely below the 0.25 alpha arousal ratio.
        assert!(
            snap.slow_wave_rms_uv >= 18.0,
            "rms={}",
            snap.slow_wave_rms_uv
        );
        assert!(
            snap.alpha_fast_ratio < 0.25 && snap.cues_admitted,
            "12 Hz spindle should stay admitted (alpha_ratio={:.3}, admitted={})",
            snap.alpha_fast_ratio,
            snap.cues_admitted
        );
    }
}
