// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Zero-SDK Vibroacoustic Transducer Calibration Profiles & Vibration-Dose Envelope

//! Primary-source vibroacoustic transducer calibration profiles, ISO 2631-1 /
//! ISO 5349-1 vibration-dose tracking, and bone-conduction air+bone phase
//! routing.
//!
//! Every profile shapes the tactile stem strictly inside Fluctara's published
//! `25–80 Hz` passband and hard `-12 dBFS` amplitude ceiling before a single
//! physiological-safety scale point (`safety_scale ∈ [0, 1]`). Profiles never
//! establish a second actuation path and never add vibration on stop or safety
//! reduction.
//!
//! Every hardware parameter carries explicit provenance and a primary-source
//! citation. Parameters not published by the manufacturer are represented
//! explicitly as [`ValueProvenance::Unknown`] with `value: None` and are never
//! estimated or fabricated.

mod catalogue;
mod dose;
mod filter;
mod routing;
mod shaping;

pub use catalogue::{
    ProvenanceScalar, TactileTransducerId, TactileTransducerProfile, ValueProvenance,
    all_tactile_transducer_profiles, all_tactile_transducer_profiles_json,
    tactile_transducer_profile, tactile_transducer_profile_json,
};
pub use dose::{
    VibrationDoseConfig, VibrationDoseSnapshot, VibrationDoseStatus, VibrationDoseTracker,
    VibrationWeighting, compute_monotonic_dose_taper,
};
pub use routing::{BoneConductionRouteConfig, FourChannelAirBoneOutput, ShokzBoneConductionRouter};
pub use shaping::{SomaticScreenConfirmation, TactileProfileShaper};

/// Lower cutoff of Fluctara's published tactile transducer passband in hertz.
pub const TACTILE_MIN_HZ: f64 = 25.0;

/// Upper cutoff of Fluctara's published 4th-order Linkwitz–Riley low-pass in hertz.
pub const TACTILE_MAX_HZ: f64 = 80.0;

/// Hard tactile amplitude ceiling in dBFS (`-12 dBFS`).
pub const TACTILE_CEILING_DBFS: f64 = -12.0;

/// Linear peak gain corresponding to [`TACTILE_CEILING_DBFS`] (`10^(-12/20)`).
pub const TACTILE_CEILING_GAIN: f64 = 0.251_188_643_150_958;

/// Passive resonance-damping attenuation depth in decibels for published in-band resonances.
pub const RESONANCE_DAMPING_GAIN_DB: f64 = -3.0;

/// Quality factor of the passive resonance-damping peaking filter.
pub const RESONANCE_DAMPING_Q: f64 = 2.0;

/// Eight-hour daily reference duration in seconds for `A(8)` exposure calculation.
pub const EIGHT_HOUR_SECONDS: f64 = 28_800.0;

/// ISO 2631-1:1997 / EU Directive 2002/44/EC whole-body daily exposure action value `A(8)` (`m/s²`).
pub const ISO_2631_EAV_A8_M_S2: f64 = 0.5;

/// ISO 2631-1:1997 / EU Directive 2002/44/EC whole-body daily exposure limit value `A(8)` (`m/s²`).
pub const ISO_2631_ELV_A8_M_S2: f64 = 1.15;

/// ISO 2631-1:1997 / EU Directive 2002/44/EC whole-body daily vibration dose value action threshold (`m/s^1.75`).
pub const ISO_2631_EAV_VDV_M_S175: f64 = 9.1;

/// ISO 2631-1:1997 / EU Directive 2002/44/EC whole-body daily vibration dose value limit threshold (`m/s^1.75`).
pub const ISO_2631_ELV_VDV_M_S175: f64 = 21.0;

/// ISO 5349-1:2001 / EU Directive 2002/44/EC hand-arm daily exposure action value `A(8)` (`m/s²`).
pub const ISO_5349_EAV_A8_M_S2: f64 = 2.5;

/// ISO 5349-1:2001 / EU Directive 2002/44/EC hand-arm daily exposure limit value `A(8)` (`m/s²`).
pub const ISO_5349_ELV_A8_M_S2: f64 = 5.0;

/// Conservative uncalibrated digital-domain `A(8)` proxy action threshold in full-scale RMS units.
///
/// Used only when transducer acceleration sensitivity (`m/s²/FS`) is unpublished and
/// no external accelerometer calibration has been provided.
pub const DEFAULT_UNCALIBRATED_PROXY_EAV_A8_FS: f64 = 0.05;

/// Conservative uncalibrated digital-domain `A(8)` proxy limit threshold in full-scale RMS units.
///
/// Preserves the `2.3x` ELV/EAV ratio of EU Directive 2002/44/EC whole-body limits.
pub const DEFAULT_UNCALIBRATED_PROXY_ELV_A8_FS: f64 = 0.115;

/// Maximum permitted caller-calibrated bone-conduction delay compensation in milliseconds.
pub const MAX_BONE_CONDUCTION_DELAY_MS: f64 = 20.0;

/// Minimum permitted passive bone-conduction trim attenuation in decibels.
pub const MIN_BONE_CONDUCTION_TRIM_DB: f64 = -24.0;

/// Minimum supported sample rate in hertz for tactile profile DSP.
pub const MIN_TACTILE_SAMPLE_RATE_HZ: u32 = 8_000;

/// Maximum supported sample rate in hertz for tactile profile DSP.
pub const MAX_TACTILE_SAMPLE_RATE_HZ: u32 = 384_000;

/// Explicit authority label for uncalibrated ISO 2631-1 digital vibration-dose proxies.
pub const ISO_2631_PROXY_AUTHORITY: &str =
    "digital_iso2631_weighted_proxy_not_calibrated_vibrometer";

/// Explicit authority label for uncalibrated ISO 5349-1 digital vibration-dose proxies.
pub const ISO_5349_PROXY_AUTHORITY: &str =
    "digital_iso5349_weighted_proxy_not_calibrated_vibrometer";

/// Explicit authority label for accelerometer-calibrated ISO 2631-1 dose estimates.
pub const ISO_2631_CALIBRATED_AUTHORITY: &str = "calibrated_transducer_iso2631_dose";

/// Explicit authority label for accelerometer-calibrated ISO 5349-1 dose estimates.
pub const ISO_5349_CALIBRATED_AUTHORITY: &str = "calibrated_transducer_iso5349_dose";

const SOURCE_UNPUBLISHED: &str = "unpublished_by_manufacturer";
const SOURCE_FLUCTARA_SAFETY: &str =
    "Fluctara published safety envelope (25–80 Hz passband, -12 dBFS hard ceiling)";
const SOURCE_ISO_2631_1: &str =
    "ISO 2631-1:1997 Annex A Table A.1 & EU Directive 2002/44/EC Art. 3";
const SOURCE_ISO_5349_1: &str =
    "ISO 5349-1:2001 Annex A Table A.1 & EU Directive 2002/44/EC Art. 3";
fn validate_sample_rate(sample_rate_hz: u32) -> Result<(), String> {
    if !(MIN_TACTILE_SAMPLE_RATE_HZ..=MAX_TACTILE_SAMPLE_RATE_HZ).contains(&sample_rate_hz) {
        return Err(format!(
            "sample_rate_hz must be in [{MIN_TACTILE_SAMPLE_RATE_HZ}, {MAX_TACTILE_SAMPLE_RATE_HZ}], got {sample_rate_hz}"
        ));
    }
    Ok(())
}

#[inline(always)]
fn clamp_unit(value: f64) -> f64 {
    if !value.is_finite() {
        0.0
    } else {
        value.clamp(0.0, 1.0)
    }
}

/// Apply the hard `-12 dBFS` symmetric excursion ceiling matching `buildTactileCeilingCurve`.
#[inline(always)]
pub fn apply_tactile_ceiling_f32(sample: f64) -> f32 {
    if !sample.is_finite() {
        return 0.0;
    }
    let ceiling = TACTILE_CEILING_GAIN as f32;
    let s = sample as f32;
    if s <= -ceiling {
        -ceiling
    } else if s >= ceiling {
        ceiling
    } else {
        s
    }
}

#[cfg(test)]
mod tests;
