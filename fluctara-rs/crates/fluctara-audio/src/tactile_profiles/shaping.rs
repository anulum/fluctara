// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Somatic screening and single-path tactile shaping

//! Somatic screening and single-path tactile shaping.

use super::filter::Biquad64;
use super::{
    TACTILE_CEILING_GAIN, TactileTransducerId, TactileTransducerProfile, VibrationDoseConfig,
    VibrationDoseSnapshot, VibrationDoseTracker, apply_tactile_ceiling_f32, clamp_unit,
    tactile_transducer_profile, validate_sample_rate,
};
use core::f64::consts::SQRT_2;
use serde::{Deserialize, Serialize};

/// Four-item per-session somatic contraindication screen (never persisted).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
pub struct SomaticScreenConfirmation {
    /// Listener confirms absence of cardiac pacemaker, ICD, neurostimulator, or electronic implant.
    pub no_pacemaker_or_implant: bool,
    /// Listener confirms absence of acute venous thrombosis or thrombophlebitis.
    pub no_acute_thrombosis: bool,
    /// Listener confirms they are not pregnant when using a body-worn transducer.
    pub not_pregnant: bool,
    /// Listener confirms intact skin without open wounds, inflammation, or rash at the contact site.
    pub intact_contact_skin: bool,
}

impl SomaticScreenConfirmation {
    /// Return a confirmation with all four contraindication checks satisfied.
    pub const fn complete() -> Self {
        Self {
            no_pacemaker_or_implant: true,
            no_acute_thrombosis: true,
            not_pregnant: true,
            intact_contact_skin: true,
        }
    }

    /// Return `true` only when every one of the four contraindication checks is confirmed.
    pub const fn is_complete(self) -> bool {
        self.no_pacemaker_or_implant
            && self.no_acute_thrombosis
            && self.not_pregnant
            && self.intact_contact_skin
    }

    /// Validate that all four contraindication checks are confirmed, failing closed otherwise.
    pub fn require_complete(self) -> Result<(), String> {
        if self.is_complete() {
            Ok(())
        } else {
            Err(
                "all four somatic contraindication screening checks must be confirmed before tactile actuation"
                    .to_string(),
            )
        }
    }
}

/// Single-path deterministic tactile transducer shaper enforcing `[25, 80] Hz`,
/// passive in-band resonance damping, one physiological-safety scale point,
/// ISO vibration-dose tapering, and the hard `-12 dBFS` ceiling.
#[derive(Debug, Clone)]
pub struct TactileProfileShaper {
    sample_rate_hz: u32,
    profile: TactileTransducerProfile,
    highpass: Biquad64,
    lowpass_a: Biquad64,
    lowpass_b: Biquad64,
    resonance_notch: Biquad64,
    user_level: f64,
    safety_scale: f64,
    dose_tracker: VibrationDoseTracker,
}

impl TactileProfileShaper {
    /// Construct a somatic-screen-gated tactile shaper for `profile_id` at `sample_rate_hz`.
    ///
    /// Fails closed if any of the four [`SomaticScreenConfirmation`] items is false,
    /// `sample_rate_hz` is outside `[8000, 384000]`, or `dose_config` is invalid.
    pub fn try_new(
        profile_id: TactileTransducerId,
        sample_rate_hz: u32,
        screen: SomaticScreenConfirmation,
        dose_config: Option<VibrationDoseConfig>,
    ) -> Result<Self, String> {
        screen.require_complete()?;
        validate_sample_rate(sample_rate_hz)?;
        let profile = tactile_transducer_profile(profile_id);
        let sr = f64::from(sample_rate_hz);
        let q_bw = 1.0 / SQRT_2;
        let highpass = Biquad64::rbj_highpass(sr, profile.effective_min_hz, q_bw);
        let lowpass_a = Biquad64::rbj_lowpass(sr, profile.effective_max_hz, q_bw);
        let lowpass_b = Biquad64::rbj_lowpass(sr, profile.effective_max_hz, q_bw);
        let resonance_notch = match profile.resonance_notch_hz {
            Some(fs) => Biquad64::rbj_peaking_attenuating(
                sr,
                fs,
                profile.resonance_notch_q,
                profile.resonance_notch_gain_db,
            ),
            None => Biquad64::identity(),
        };
        let resolved_dose = dose_config
            .unwrap_or_else(|| VibrationDoseConfig::uncalibrated(profile.default_weighting));
        let dose_tracker = VibrationDoseTracker::try_new(sample_rate_hz, resolved_dose)?;
        Ok(Self {
            sample_rate_hz,
            profile,
            highpass,
            lowpass_a,
            lowpass_b,
            resonance_notch,
            user_level: 0.7,
            safety_scale: 1.0,
            dose_tracker,
        })
    }

    /// Return the active transducer calibration profile.
    pub fn profile(&self) -> &TactileTransducerProfile {
        &self.profile
    }

    /// Return the configured sample rate in hertz.
    pub const fn sample_rate_hz(&self) -> u32 {
        self.sample_rate_hz
    }

    /// Set the listener's relative tactile level in `[0.0, 1.0]` (non-finite maps to `0.0`).
    pub fn set_user_level(&mut self, level: f64) {
        self.user_level = clamp_unit(level);
    }

    /// Return the active user level in `[0.0, 1.0]`.
    pub const fn user_level(&self) -> f64 {
        self.user_level
    }

    /// Set the single physiological-safety supervisor scale factor in `[0.0, 1.0]`.
    ///
    /// Monotonically scales output downward; `0.0` (stop) strictly silences output
    /// and never adds vibration. Non-finite inputs fail closed to `0.0`.
    pub fn set_safety_scale(&mut self, scale: f64) {
        self.safety_scale = clamp_unit(scale);
    }

    /// Return the active physiological-safety scale factor in `[0.0, 1.0]`.
    pub const fn safety_scale(&self) -> f64 {
        self.safety_scale
    }

    /// Return the current effective pre-ceiling linear scale (`<= TACTILE_CEILING_GAIN`).
    pub fn effective_gain_linear(&self) -> f64 {
        self.user_level
            * self.safety_scale
            * self.dose_tracker.current_taper_gain()
            * TACTILE_CEILING_GAIN
    }

    /// Return the current cumulative ISO vibration-dose snapshot.
    pub fn dose_snapshot(&self) -> VibrationDoseSnapshot {
        self.dose_tracker.snapshot()
    }

    /// Serialise the current cumulative ISO vibration-dose snapshot to JSON.
    pub fn dose_snapshot_json(&self) -> Result<String, String> {
        serde_json::to_string(&self.dose_tracker.snapshot()).map_err(|e| e.to_string())
    }

    /// Replace the vibration-dose configuration (resets cumulative dose accumulators).
    pub fn set_dose_config(&mut self, dose_config: VibrationDoseConfig) -> Result<(), String> {
        self.dose_tracker = VibrationDoseTracker::try_new(self.sample_rate_hz, dose_config)?;
        Ok(())
    }

    /// Reset all biquad filter histories and cumulative vibration-dose state.
    pub fn reset(&mut self) {
        self.highpass.reset();
        self.lowpass_a.reset();
        self.lowpass_b.reset();
        self.resonance_notch.reset();
        self.dose_tracker.reset();
    }

    /// Process one mono sample through crossover -> passive notch -> single safety scale point -> `-12 dBFS` ceiling.
    #[inline]
    pub fn process_sample(&mut self, input: f32) -> f32 {
        let x = if input.is_finite() {
            f64::from(input)
        } else {
            0.0
        };
        let hp = self.highpass.process(x);
        let lp1 = self.lowpass_a.process(hp);
        let lp2 = self.lowpass_b.process(lp1);
        let shaped = self.resonance_notch.process(lp2);
        let scale = self.effective_gain_linear();
        let bounded = apply_tactile_ceiling_f32(shaped * scale);
        self.dose_tracker.ingest_sample(bounded);
        bounded
    }

    /// Process a mono buffer deterministically and return the bounded tactile stem samples.
    pub fn process_block(&mut self, input: &[f32]) -> Vec<f32> {
        let mut out = Vec::with_capacity(input.len());
        for &s in input {
            out.push(self.process_sample(s));
        }
        out
    }
}
