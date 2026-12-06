// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Physiological safety supervisor

//! Comfort and signal-rail supervisor for the closed-loop runtime.
//!
//! This module does not classify seizures or make a medical diagnosis. A present
//! non-finite sample trips immediately. One missing sample is not a trip. Every
//! safety input missing for the signal-fault hold is. Optical output drops to 0
//! on the trip frame. Audio and haptic outputs
//! follow a 3 second half-cosine ramp and then stay at 0 until confirmation
//! arrives after that ramp, on a nondecreasing clock. The flight recorder keeps
//! 60 seconds at a 40 ms cadence by coalescing anything faster.

#[cfg(not(target_arch = "wasm32"))]
use std::collections::VecDeque;

mod flight;

pub use flight::SafetyFlightRecordEntry;
#[cfg(not(target_arch = "wasm32"))]
pub use flight::canonical_flight_entry_hash;

/// Schema name for a flight-recorder bundle.
pub const SAFETY_FLIGHT_RECORD_SCHEMA: &str = "fluctara.safety-flight-record.v1";

/// Upper heart-rate comfort ceiling in beats per minute.
pub const DEFAULT_HR_MAX_BPM: f64 = 115.0;
/// Lower heart-rate comfort floor in beats per minute.
pub const DEFAULT_HR_MIN_BPM: f64 = 42.0;
/// How long a heart-rate breach must last before it trips.
pub const DEFAULT_HR_BREACH_HOLD_SECONDS: f64 = 5.0;
/// Minimum RMSSD as a fraction of the personal baseline.
pub const DEFAULT_HRV_MIN_BASELINE_RATIO: f64 = 0.50;
/// Absolute RMSSD floor in milliseconds.
pub const DEFAULT_HRV_FLOOR_MS: f64 = 12.0;
/// How long an RMSSD drop must last before it trips.
pub const DEFAULT_HRV_DROP_HOLD_SECONDS: f64 = 10.0;
/// EEG magnitude that counts as a rail, in microvolts.
pub const DEFAULT_RAIL_UV_THRESHOLD: f64 = 250.0;
/// Minimum normalised signal quality.
pub const DEFAULT_MIN_SIGNAL_QUALITY: f64 = 0.20;
/// How long a rail, a quality fault, or a total loss of safety inputs must last before it trips.
pub const DEFAULT_SIGNAL_FAULT_HOLD_SECONDS: f64 = 3.0;
/// Total loss of every safety input uses the signal-fault hold and the same reason byte.
pub const DEFAULT_SENSOR_LOSS_HOLD_SECONDS: f64 = DEFAULT_SIGNAL_FAULT_HOLD_SECONDS;
/// Audio and haptic grounding ramp.
pub const DEFAULT_GROUNDING_RAMP_SECONDS: f64 = 3.0;
/// Flight-recorder window.
pub const DEFAULT_FLIGHT_WINDOW_SECONDS: f64 = 60.0;
/// Supported recorder cadence. The production worklet pump is 40 ms.
pub const SAFETY_RECORDER_CADENCE_MS: f64 = 40.0;
/// One entry per cadence step across the window: `60_000 / 40`.
pub const MAX_FLIGHT_RECORD_ENTRIES: usize = 1_500;

/// Caller-safe notice. The supervisor is not a diagnostic device.
pub const SAFETY_SUPERVISOR_NON_DIAGNOSTIC_NOTICE: &str = "Safety supervisor monitors comfort bounds and signal quality only; it is not a medical or diagnostic device.";

/// Operating state.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u8)]
pub enum SafetySupervisorState {
    /// Readings are inside the configured bounds.
    Monitoring = 0,
    /// Optical output is already 0. Audio and haptic are ramping to 0.
    GroundingRamp = 1,
    /// Ramp finished. Outputs stay at 0 until confirmation.
    LatchedIdle = 2,
}

impl SafetySupervisorState {
    /// Stable name.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Monitoring => "monitoring",
            Self::GroundingRamp => "grounding_ramp",
            Self::LatchedIdle => "latched_idle",
        }
    }
}

/// Why a stop is held.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u8)]
pub enum SafetyTriggerReason {
    /// No trigger.
    None = 0,
    /// Heart rate stayed above the ceiling.
    ElevatedHeartRate = 1,
    /// Heart rate stayed below the floor.
    LowHeartRate = 2,
    /// RMSSD stayed below the floor.
    SustainedHrvDrop = 3,
    /// Quality or EEG rail stayed out of range.
    SignalRailOrQualityFault = 4,
    /// A present sample was NaN or infinite.
    NonFiniteInput = 5,
    /// The person stopped the session.
    ManualEmergencyStop = 6,
}

impl SafetyTriggerReason {
    /// Stable name.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::None => "none",
            Self::ElevatedHeartRate => "elevated_heart_rate",
            Self::LowHeartRate => "low_heart_rate",
            Self::SustainedHrvDrop => "sustained_hrv_drop",
            Self::SignalRailOrQualityFault => "signal_rail_or_quality_fault",
            Self::NonFiniteInput => "non_finite_input",
            Self::ManualEmergencyStop => "manual_emergency_stop",
        }
    }
}

/// Comfort bounds. Missing sensor fields are not configured here.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SafetySupervisorConfig {
    /// Heart-rate ceiling in bpm.
    pub hr_max_bpm: f64,
    /// Heart-rate floor in bpm.
    pub hr_min_bpm: f64,
    /// Heart-rate breach hold in seconds.
    pub hr_breach_hold_s: f64,
    /// RMSSD fraction of baseline.
    pub hrv_min_baseline_ratio: f64,
    /// Absolute RMSSD floor in milliseconds.
    pub hrv_floor_ms: f64,
    /// RMSSD drop hold in seconds.
    pub hrv_drop_hold_s: f64,
    /// EEG rail in microvolts.
    pub rail_uv_threshold: f64,
    /// Minimum signal quality.
    pub min_signal_quality: f64,
    /// Rail or quality hold in seconds.
    pub signal_fault_hold_s: f64,
    /// Grounding ramp in seconds.
    pub grounding_ramp_s: f64,
    /// Flight window in seconds.
    pub flight_window_s: f64,
}

impl Default for SafetySupervisorConfig {
    fn default() -> Self {
        Self {
            hr_max_bpm: DEFAULT_HR_MAX_BPM,
            hr_min_bpm: DEFAULT_HR_MIN_BPM,
            hr_breach_hold_s: DEFAULT_HR_BREACH_HOLD_SECONDS,
            hrv_min_baseline_ratio: DEFAULT_HRV_MIN_BASELINE_RATIO,
            hrv_floor_ms: DEFAULT_HRV_FLOOR_MS,
            hrv_drop_hold_s: DEFAULT_HRV_DROP_HOLD_SECONDS,
            rail_uv_threshold: DEFAULT_RAIL_UV_THRESHOLD,
            min_signal_quality: DEFAULT_MIN_SIGNAL_QUALITY,
            signal_fault_hold_s: DEFAULT_SIGNAL_FAULT_HOLD_SECONDS,
            grounding_ramp_s: DEFAULT_GROUNDING_RAMP_SECONDS,
            flight_window_s: DEFAULT_FLIGHT_WINDOW_SECONDS,
        }
    }
}

impl SafetySupervisorConfig {
    /// Reject a non-finite or incoherent bound.
    pub fn validate(&self) -> Result<(), &'static str> {
        let finite = self.hr_max_bpm.is_finite()
            && self.hr_min_bpm.is_finite()
            && self.hr_breach_hold_s.is_finite()
            && self.hrv_min_baseline_ratio.is_finite()
            && self.hrv_floor_ms.is_finite()
            && self.hrv_drop_hold_s.is_finite()
            && self.rail_uv_threshold.is_finite()
            && self.min_signal_quality.is_finite()
            && self.signal_fault_hold_s.is_finite()
            && self.grounding_ramp_s.is_finite()
            && self.flight_window_s.is_finite();
        if !finite {
            return Err("safety config is not finite");
        }
        if self.hr_min_bpm < 30.0 || self.hr_max_bpm > 220.0 || self.hr_min_bpm >= self.hr_max_bpm {
            return Err("heart-rate bounds are incoherent");
        }
        if self.hr_breach_hold_s <= 0.0
            || self.hrv_drop_hold_s <= 0.0
            || self.signal_fault_hold_s <= 0.0
            || self.grounding_ramp_s <= 0.0
            || self.flight_window_s <= 0.0
        {
            return Err("safety durations must be positive");
        }
        if !(0.0..=1.0).contains(&self.min_signal_quality) {
            return Err("signal quality bound is outside 0 to 1");
        }
        Ok(())
    }
}

/// One sensor tick. `None` is missing. `Some` of a non-finite value is present and invalid.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SafetyObservation {
    /// Heart rate in beats per minute.
    pub hr_bpm: Option<f64>,
    /// RMSSD in milliseconds.
    pub rmssd_ms: Option<f64>,
    /// Personal RMSSD baseline in milliseconds. Missing skips the ratio check.
    pub rmssd_baseline_ms: Option<f64>,
    /// Peak EEG magnitude in microvolts.
    pub eeg_peak_uv: Option<f64>,
    /// Normalised signal quality.
    pub signal_quality: Option<f64>,
}

impl SafetyObservation {
    /// An observation with every field missing.
    #[must_use]
    pub const fn missing() -> Self {
        Self {
            hr_bpm: None,
            rmssd_ms: None,
            rmssd_baseline_ms: None,
            eeg_peak_uv: None,
            signal_quality: None,
        }
    }
}

/// Scales after a decision. Optical is 0 for the whole stop. Audio and haptic share the ramp.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SafetyActuatorScales {
    /// Visual intensity. `0` on the trip frame.
    pub optical: f64,
    /// Audio amplitude.
    pub audio: f64,
    /// Haptic amplitude.
    pub haptic: f64,
}

/// Result of confirmation.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SafetyResumeDecision {
    /// Confirmation was accepted.
    pub resumed: bool,
    /// Scales after the call. An early confirmation leaves the ramp in place.
    pub scales: SafetyActuatorScales,
    /// State after the call.
    pub state: SafetySupervisorState,
}

/// Comfort supervisor and the flight ring it writes.
#[derive(Debug, Clone)]
pub struct PhysiologicalSafetySupervisor {
    config: SafetySupervisorConfig,
    state: SafetySupervisorState,
    reason: SafetyTriggerReason,
    grounding_started_ms: f64,
    last_ts_ms: Option<f64>,
    hr_breach_since_ms: Option<f64>,
    hr_breach_reason: SafetyTriggerReason,
    hrv_breach_since_ms: Option<f64>,
    signal_breach_since_ms: Option<f64>,
    /// Start of the post-resume optical rise. `None` means monitoring is already at full optical scale.
    optical_rise_started_ms: Option<f64>,
    /// The browser worklet keeps this series itself. The native supervisor keeps it here.
    #[cfg(not(target_arch = "wasm32"))]
    recorder: flight::SafetyFlightRing,
}

impl Default for PhysiologicalSafetySupervisor {
    fn default() -> Self {
        Self::new(SafetySupervisorConfig::default())
    }
}

impl PhysiologicalSafetySupervisor {
    /// A supervisor in monitoring, with an empty recorder.
    #[must_use]
    pub fn new(config: SafetySupervisorConfig) -> Self {
        Self {
            config,
            state: SafetySupervisorState::Monitoring,
            reason: SafetyTriggerReason::None,
            grounding_started_ms: 0.0,
            last_ts_ms: None,
            hr_breach_since_ms: None,
            hr_breach_reason: SafetyTriggerReason::None,
            hrv_breach_since_ms: None,
            signal_breach_since_ms: None,
            optical_rise_started_ms: None,
            #[cfg(not(target_arch = "wasm32"))]
            recorder: flight::SafetyFlightRing::new(),
        }
    }

    /// Replace comfort bounds. The running latch is left as it is.
    pub fn set_config(&mut self, config: SafetySupervisorConfig) -> Result<(), &'static str> {
        config.validate()?;
        self.config = config;
        Ok(())
    }

    /// Replace the heart-rate comfort floor and ceiling. Other bounds stay.
    pub fn set_hr_bounds(&mut self, hr_min_bpm: f64, hr_max_bpm: f64) -> Result<(), &'static str> {
        let mut config = self.config;
        config.hr_min_bpm = hr_min_bpm;
        config.hr_max_bpm = hr_max_bpm;
        self.set_config(config)
    }

    /// Current bounds.
    #[must_use]
    pub fn config(&self) -> SafetySupervisorConfig {
        self.config
    }

    /// Current state.
    #[must_use]
    pub fn state(&self) -> SafetySupervisorState {
        self.state
    }

    /// Current reason.
    #[must_use]
    pub fn reason(&self) -> SafetyTriggerReason {
        self.reason
    }

    /// Optical, audio, and haptic scales at the last accepted timestamp.
    #[must_use]
    pub fn scales(&self) -> SafetyActuatorScales {
        self.scales_at(self.last_ts_ms.unwrap_or(0.0))
    }

    /// Hash of the newest retained entry.
    #[cfg(not(target_arch = "wasm32"))]
    #[must_use]
    pub fn head_hash(&self) -> &[u8; 32] {
        self.recorder.head_hash()
    }

    /// Hash of the oldest retained entry.
    #[cfg(not(target_arch = "wasm32"))]
    #[must_use]
    pub fn window_anchor_hash(&self) -> [u8; 32] {
        self.recorder.window_anchor_hash()
    }

    /// Retained entries, oldest first.
    #[cfg(not(target_arch = "wasm32"))]
    #[must_use]
    pub fn flight_records(&self) -> &VecDeque<SafetyFlightRecordEntry> {
        self.recorder.records()
    }

    /// Milliseconds from the oldest retained timestamp to the newest.
    #[cfg(not(target_arch = "wasm32"))]
    #[must_use]
    pub fn flight_span_ms(&self) -> f64 {
        self.recorder.span_ms()
    }

    /// Drop the ring the runtime wrote. Outputs are unchanged.
    ///
    /// On the worklet target the series lives beside the engine, so this is a no-op.
    pub fn erase_flight_records(&mut self) {
        #[cfg(not(target_arch = "wasm32"))]
        {
            self.recorder.erase();
        }
    }

    /// Move the ramp to `ts_ms` without recording. Render calls this.
    pub fn advance(&mut self, ts_ms: f64) -> Result<SafetyActuatorScales, &'static str> {
        self.accept_clock(ts_ms)?;
        if self.state == SafetySupervisorState::GroundingRamp {
            let ramp_ms = self.config.grounding_ramp_s * 1_000.0;
            if ts_ms - self.grounding_started_ms >= ramp_ms {
                self.state = SafetySupervisorState::LatchedIdle;
            }
        }
        Ok(self.scales())
    }

    /// Apply one observation. A present non-finite value trips on this call.
    pub fn evaluate(
        &mut self,
        ts_ms: f64,
        observation: SafetyObservation,
    ) -> Result<SafetyActuatorScales, &'static str> {
        self.advance(ts_ms)?;
        if self.state == SafetySupervisorState::Monitoring {
            if let Some(reason) = non_finite_reason(&observation) {
                self.trip(ts_ms, reason);
            } else {
                self.consider_bounds(ts_ms, observation);
            }
        }
        self.record(ts_ms);
        Ok(self.scales())
    }

    /// Immediate stop. Optical scale is 0 on this timestamp.
    pub fn manual_stop(&mut self, ts_ms: f64) -> Result<SafetyActuatorScales, &'static str> {
        self.advance(ts_ms)?;
        if self.state == SafetySupervisorState::Monitoring {
            self.trip(ts_ms, SafetyTriggerReason::ManualEmergencyStop);
        }
        self.record(ts_ms);
        Ok(self.scales())
    }

    /// Resume only after the ramp has finished and `confirmed` is true.
    ///
    /// An earlier confirmation returns `resumed: false` and leaves the ramp scales.
    pub fn confirm_resume(
        &mut self,
        confirmed: bool,
        ts_ms: f64,
    ) -> Result<SafetyResumeDecision, &'static str> {
        self.advance(ts_ms)?;
        let ramp_done = self.state == SafetySupervisorState::LatchedIdle;
        let resumed = confirmed && ramp_done;
        if resumed {
            self.state = SafetySupervisorState::Monitoring;
            self.reason = SafetyTriggerReason::None;
            self.hr_breach_since_ms = None;
            self.hrv_breach_since_ms = None;
            self.signal_breach_since_ms = None;
            // Optical output starts at 0 and rises. A jump to 1 would flash a photosensitive user.
            self.optical_rise_started_ms = Some(ts_ms);
        }
        self.record(ts_ms);
        Ok(SafetyResumeDecision {
            resumed,
            scales: self.scales(),
            state: self.state,
        })
    }

    fn accept_clock(&mut self, ts_ms: f64) -> Result<(), &'static str> {
        if !ts_ms.is_finite() {
            return Err("safety clock is not finite");
        }
        if let Some(previous) = self.last_ts_ms
            && ts_ms < previous
        {
            return Err("safety clock moved backwards");
        }
        self.last_ts_ms = Some(ts_ms);
        Ok(())
    }

    fn trip(&mut self, ts_ms: f64, reason: SafetyTriggerReason) {
        self.state = SafetySupervisorState::GroundingRamp;
        self.reason = reason;
        self.grounding_started_ms = ts_ms;
        self.optical_rise_started_ms = None;
    }

    fn consider_bounds(&mut self, ts_ms: f64, observation: SafetyObservation) {
        match observation.hr_bpm {
            Some(hr) if hr > self.config.hr_max_bpm => {
                self.hold_hr(ts_ms, SafetyTriggerReason::ElevatedHeartRate);
            }
            Some(hr) if hr < self.config.hr_min_bpm => {
                self.hold_hr(ts_ms, SafetyTriggerReason::LowHeartRate);
            }
            Some(_) => self.hr_breach_since_ms = None,
            None => {}
        }
        if self.state != SafetySupervisorState::Monitoring {
            return;
        }
        let hrv_limit = observation
            .rmssd_baseline_ms
            .map(|baseline| {
                (baseline * self.config.hrv_min_baseline_ratio).max(self.config.hrv_floor_ms)
            })
            .unwrap_or(self.config.hrv_floor_ms);
        match observation.rmssd_ms {
            Some(rmssd) if rmssd < hrv_limit => self.hold_hrv(ts_ms),
            Some(_) => self.hrv_breach_since_ms = None,
            None => {}
        }
        if self.state != SafetySupervisorState::Monitoring {
            return;
        }
        let rail = observation
            .eeg_peak_uv
            .is_some_and(|peak| peak.abs() >= self.config.rail_uv_threshold);
        let poor = observation
            .signal_quality
            .is_some_and(|quality| quality < self.config.min_signal_quality);
        let any_input = observation.hr_bpm.is_some()
            || observation.rmssd_ms.is_some()
            || observation.eeg_peak_uv.is_some()
            || observation.signal_quality.is_some();
        // One missing field stays in monitoring. Losing every safety input for the
        // signal-fault hold trips. A present healthy input clears that hold.
        if !any_input || rail || poor {
            self.hold_signal(ts_ms);
        } else {
            self.signal_breach_since_ms = None;
        }
    }

    fn hold_hr(&mut self, ts_ms: f64, reason: SafetyTriggerReason) {
        if self.hr_breach_reason != reason {
            self.hr_breach_since_ms = None;
            self.hr_breach_reason = reason;
        }
        let since = *self.hr_breach_since_ms.get_or_insert(ts_ms);
        if ts_ms - since >= self.config.hr_breach_hold_s * 1_000.0 {
            self.trip(ts_ms, reason);
        }
    }

    fn hold_hrv(&mut self, ts_ms: f64) {
        let since = *self.hrv_breach_since_ms.get_or_insert(ts_ms);
        if ts_ms - since >= self.config.hrv_drop_hold_s * 1_000.0 {
            self.trip(ts_ms, SafetyTriggerReason::SustainedHrvDrop);
        }
    }

    fn hold_signal(&mut self, ts_ms: f64) {
        let since = *self.signal_breach_since_ms.get_or_insert(ts_ms);
        if ts_ms - since >= self.config.signal_fault_hold_s * 1_000.0 {
            self.trip(ts_ms, SafetyTriggerReason::SignalRailOrQualityFault);
        }
    }

    /// Half-cosine rise shared with the first positive audio decision. Elapsed 0 is scale 0.
    fn optical_rise(&self, ts_ms: f64) -> f64 {
        let Some(started) = self.optical_rise_started_ms else {
            return 1.0;
        };
        let ramp_ms = self.config.grounding_ramp_s * 1_000.0;
        let mut elapsed = ts_ms - started;
        if elapsed < 0.0 {
            elapsed = 0.0;
        }
        if elapsed >= ramp_ms {
            return 1.0;
        }
        0.5 * (1.0 - libm::cos(core::f64::consts::PI * elapsed / ramp_ms))
    }

    fn scales_at(&self, ts_ms: f64) -> SafetyActuatorScales {
        match self.state {
            SafetySupervisorState::Monitoring => SafetyActuatorScales {
                optical: self.optical_rise(ts_ms),
                audio: 1.0,
                haptic: 1.0,
            },
            SafetySupervisorState::LatchedIdle => SafetyActuatorScales {
                optical: 0.0,
                audio: 0.0,
                haptic: 0.0,
            },
            SafetySupervisorState::GroundingRamp => {
                let ramp_ms = self.config.grounding_ramp_s * 1_000.0;
                let mut elapsed = ts_ms - self.grounding_started_ms;
                if elapsed < 0.0 {
                    elapsed = 0.0;
                }
                if elapsed > ramp_ms {
                    elapsed = ramp_ms;
                }
                let audio = 0.5 * (1.0 + libm::cos(core::f64::consts::PI * elapsed / ramp_ms));
                SafetyActuatorScales {
                    optical: 0.0,
                    audio,
                    haptic: audio,
                }
            }
        }
    }

    #[cfg(target_arch = "wasm32")]
    fn record(&mut self, _ts_ms: f64) {}

    #[cfg(not(target_arch = "wasm32"))]
    fn record(&mut self, ts_ms: f64) {
        let scales = self.scales();
        self.recorder.record(flight::SafetyFlightSample {
            ts_ms,
            state: self.state,
            reason: self.reason,
            scales,
            window_ms: self.config.flight_window_s * 1_000.0,
            cadence_ms: SAFETY_RECORDER_CADENCE_MS,
        });
    }
}

fn non_finite_reason(observation: &SafetyObservation) -> Option<SafetyTriggerReason> {
    let present = [
        observation.hr_bpm,
        observation.rmssd_ms,
        observation.rmssd_baseline_ms,
        observation.eeg_peak_uv,
        observation.signal_quality,
    ];
    if present
        .into_iter()
        .flatten()
        .any(|value| !value.is_finite())
    {
        Some(SafetyTriggerReason::NonFiniteInput)
    } else {
        None
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn supervisor() -> PhysiologicalSafetySupervisor {
        PhysiologicalSafetySupervisor::default()
    }

    #[test]
    fn present_nan_trips_and_missing_does_not() {
        let mut calm = supervisor();
        let scales = calm
            .evaluate(1_000.0, SafetyObservation::missing())
            .expect("clock");
        assert_eq!(calm.state(), SafetySupervisorState::Monitoring);
        assert_eq!(scales.optical, 1.0);

        let mut tripped = supervisor();
        let mut observation = SafetyObservation::missing();
        observation.hr_bpm = Some(f64::NAN);
        let scales = tripped.evaluate(1_000.0, observation).expect("clock");
        assert_eq!(tripped.reason(), SafetyTriggerReason::NonFiniteInput);
        assert_eq!(scales.optical, 0.0);
        assert_eq!(scales.audio, 1.0);
        assert_eq!(scales.haptic, 1.0);
    }

    #[test]
    fn early_confirmation_does_not_leave_the_ramp() {
        let mut supervisor = supervisor();
        let stopped = supervisor.manual_stop(7_000.0).expect("stop");
        assert_eq!(stopped.optical, 0.0);
        assert_eq!(stopped.audio, 1.0);

        let early = supervisor.confirm_resume(true, 7_100.0).expect("early");
        assert!(!early.resumed);
        assert_eq!(early.state, SafetySupervisorState::GroundingRamp);
        assert_eq!(early.scales.optical, 0.0);
        assert!(early.scales.audio < 1.0);
        assert!(early.scales.audio > 0.99);
        assert_eq!(early.scales.haptic, early.scales.audio);

        let still = supervisor
            .confirm_resume(true, 9_999.0)
            .expect("still early");
        assert!(!still.resumed);
        assert_eq!(still.state, SafetySupervisorState::GroundingRamp);

        let done = supervisor.confirm_resume(true, 10_000.0).expect("done");
        assert!(done.resumed);
        assert_eq!(done.state, SafetySupervisorState::Monitoring);
        assert_eq!(done.scales.optical, 0.0);
        assert_eq!(done.scales.audio, 1.0);
        let mid = supervisor.advance(11_500.0).expect("optical mid");
        assert!((mid.optical - 0.5).abs() < 1.0e-12);
        assert_eq!(mid.audio, 1.0);
        let full = supervisor.advance(13_000.0).expect("optical end");
        assert_eq!(full.optical, 1.0);
    }

    #[test]
    fn decreasing_clock_is_rejected_and_outputs_stay() {
        let mut supervisor = supervisor();
        supervisor.manual_stop(1_000.0).expect("stop");
        let error = supervisor.confirm_resume(true, 999.0).expect_err("clock");
        assert_eq!(error, "safety clock moved backwards");
        assert_eq!(supervisor.state(), SafetySupervisorState::GroundingRamp);
        assert_eq!(supervisor.scales().optical, 0.0);
    }

    #[test]
    fn recorder_keeps_sixty_seconds_at_and_above_the_cadence() {
        let mut at_cadence = supervisor();
        for step in 0..=1_500 {
            let ts = step as f64 * SAFETY_RECORDER_CADENCE_MS;
            at_cadence
                .evaluate(ts, SafetyObservation::missing())
                .expect("tick");
        }
        assert!(at_cadence.flight_span_ms() >= 60_000.0 - SAFETY_RECORDER_CADENCE_MS);
        assert!(at_cadence.flight_records().len() <= MAX_FLIGHT_RECORD_ENTRIES);
        assert_eq!(at_cadence.flight_records().len(), MAX_FLIGHT_RECORD_ENTRIES);

        let mut fast = supervisor();
        for step in 0..=15_000 {
            fast.evaluate(step as f64 * 4.0, SafetyObservation::missing())
                .expect("fast");
        }
        assert!(fast.flight_span_ms() >= 60_000.0 - SAFETY_RECORDER_CADENCE_MS);
        assert!(fast.flight_records().len() <= MAX_FLIGHT_RECORD_ENTRIES);

        let written = fast.flight_records().len();
        fast.erase_flight_records();
        assert_eq!(fast.flight_records().len(), 0);
        assert_ne!(written, 0);
        assert_eq!(fast.head_hash(), &[0; 32]);
    }

    #[test]
    fn flight_chain_links_each_entry_to_the_previous_hash() {
        let mut supervisor = supervisor();
        supervisor.manual_stop(0.0).expect("stop");
        supervisor.advance(40.0).expect("advance");
        supervisor.confirm_resume(false, 80.0).expect("hold");
        let records: Vec<_> = supervisor.flight_records().iter().copied().collect();
        assert!(records.len() >= 2);
        assert_eq!(records[0].prev_hash, [0; 32]);
        for pair in records.windows(2) {
            assert_eq!(pair[1].prev_hash, pair[0].entry_hash);
            let recomputed = canonical_flight_entry_hash(
                pair[1].ts_ms,
                pair[1].state,
                pair[1].reason,
                pair[1].optical_scale,
                pair[1].audio_scale,
                pair[1].haptic_scale,
                &pair[1].prev_hash,
            );
            assert_eq!(recomputed, pair[1].entry_hash);
        }
        assert_eq!(
            supervisor.head_hash(),
            &records.last().expect("head").entry_hash
        );
        assert_eq!(
            supervisor.window_anchor_hash(),
            records.first().expect("anchor").entry_hash
        );
    }

    #[test]
    fn one_present_field_does_not_trip_and_total_loss_does() {
        let mut held = supervisor();
        let mut heart = SafetyObservation::missing();
        heart.hr_bpm = Some(70.0);
        held.evaluate(0.0, heart).expect("present");
        held.evaluate(10_000.0, heart).expect("still present");
        assert_eq!(held.state(), SafetySupervisorState::Monitoring);

        let mut lost = supervisor();
        lost.evaluate(0.0, SafetyObservation::missing())
            .expect("loss starts");
        assert_eq!(lost.state(), SafetySupervisorState::Monitoring);
        let hold_ms = DEFAULT_SENSOR_LOSS_HOLD_SECONDS * 1_000.0;
        lost.evaluate(hold_ms - 1.0, SafetyObservation::missing())
            .expect("inside the hold");
        assert_eq!(lost.state(), SafetySupervisorState::Monitoring);
        let scales = lost
            .evaluate(hold_ms, SafetyObservation::missing())
            .expect("hold elapsed");
        assert_eq!(lost.reason(), SafetyTriggerReason::SignalRailOrQualityFault);
        assert_eq!(scales.optical, 0.0);
        assert_eq!(scales.audio, 1.0);
    }

    #[test]
    fn a_low_rmssd_against_its_baseline_trips_after_the_hold() {
        let mut calm = supervisor();
        let mut healthy = SafetyObservation::missing();
        healthy.hr_bpm = Some(70.0);
        healthy.rmssd_ms = Some(40.0);
        healthy.rmssd_baseline_ms = Some(40.0);
        healthy.signal_quality = Some(1.0);
        calm.evaluate(0.0, healthy).expect("healthy");
        calm.evaluate(20_000.0, healthy).expect("stays healthy");
        assert_eq!(calm.state(), SafetySupervisorState::Monitoring);

        let mut dropped = supervisor();
        let mut low = SafetyObservation::missing();
        low.hr_bpm = Some(70.0);
        low.rmssd_ms = Some(10.0);
        low.rmssd_baseline_ms = Some(40.0);
        low.signal_quality = Some(1.0);
        dropped.evaluate(0.0, low).expect("drop starts");
        assert_eq!(dropped.state(), SafetySupervisorState::Monitoring);
        let hold_ms = DEFAULT_HRV_DROP_HOLD_SECONDS * 1_000.0;
        dropped
            .evaluate(hold_ms - 1.0, low)
            .expect("inside the hrv hold");
        assert_eq!(dropped.state(), SafetySupervisorState::Monitoring);
        let scales = dropped.evaluate(hold_ms, low).expect("hrv hold elapsed");
        assert_eq!(dropped.reason(), SafetyTriggerReason::SustainedHrvDrop);
        assert_eq!(scales.optical, 0.0);
    }
}
