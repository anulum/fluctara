// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Transducer identifiers, provenance and bounded profile lookup

//! Transducer identifiers, provenance and bounded profile lookup.

use super::{
    RESONANCE_DAMPING_GAIN_DB, RESONANCE_DAMPING_Q, SOURCE_FLUCTARA_SAFETY, SOURCE_UNPUBLISHED,
    TACTILE_CEILING_DBFS, TACTILE_CEILING_GAIN, TACTILE_MAX_HZ, TACTILE_MIN_HZ, VibrationWeighting,
};
use serde::{Deserialize, Serialize};

mod specs;

/// Provenance classification for a transducer specification quantity.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ValueProvenance {
    /// Figure published in an official manufacturer specification or datasheet.
    ManufacturerPublished,
    /// Figure defined by an international normative standard (ISO / EU Directive).
    NormativeStandard,
    /// Figure defined by Fluctara's published tactile safety envelope.
    FluctaraSafetyEnvelope,
    /// Figure not published by the manufacturer; explicitly absent, never estimated.
    Unknown,
}

/// Physical specification scalar paired with explicit provenance and primary-source citation.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct ProvenanceScalar {
    /// Numeric figure when published, or `None` when unpublished by the manufacturer.
    pub value: Option<f64>,
    /// Canonical unit string (`Hz`, `ohm`, `W`, `dB`, `mm`, `m/s2/FS`, `ms`, `count`).
    pub unit: &'static str,
    /// Provenance classification (`Unknown` if and only if `value` is `None`).
    pub provenance: ValueProvenance,
    /// Primary-source citation string, or `"unpublished_by_manufacturer"` when unknown.
    pub source: &'static str,
}

impl ProvenanceScalar {
    /// Construct a manufacturer-published specification value with its primary source.
    pub const fn published(value: f64, unit: &'static str, source: &'static str) -> Self {
        Self {
            value: Some(value),
            unit,
            provenance: ValueProvenance::ManufacturerPublished,
            source,
        }
    }

    /// Construct a normative-standard constant with its standard citation.
    pub const fn normative(value: f64, unit: &'static str, source: &'static str) -> Self {
        Self {
            value: Some(value),
            unit,
            provenance: ValueProvenance::NormativeStandard,
            source,
        }
    }

    /// Construct a Fluctara safety-envelope bound with its citation.
    pub const fn safety_envelope(value: f64, unit: &'static str) -> Self {
        Self {
            value: Some(value),
            unit,
            provenance: ValueProvenance::FluctaraSafetyEnvelope,
            source: SOURCE_FLUCTARA_SAFETY,
        }
    }

    /// Construct an explicitly unknown (unpublished) vendor specification entry.
    pub const fn unknown(unit: &'static str) -> Self {
        Self {
            value: None,
            unit,
            provenance: ValueProvenance::Unknown,
            source: SOURCE_UNPUBLISHED,
        }
    }
}

/// Supported zero-SDK vibroacoustic transducer and bone-conduction profile identifiers.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum TactileTransducerId {
    /// Generic bounded `25–80 Hz` / `-12 dBFS` default profile.
    #[serde(rename = "generic_bounded_25_80hz")]
    GenericBounded25To80Hz,
    /// Woojer Strap 4 (`1 × Osci V2 TRX`, `1–250 Hz` published haptic band).
    #[serde(rename = "woojer_strap_4")]
    WoojerStrap4,
    /// Woojer Vest 4 (`6 × Osci V2 TRX`, `1–250 Hz` published haptic band).
    #[serde(rename = "woojer_vest_4")]
    WoojerVest4,
    /// Woojer Mat (`6 × Osci V2 TRX`, `1–250 Hz` published haptic band, `11 ohm`).
    #[serde(rename = "woojer_mat")]
    WoojerMat,
    /// SUBPAC X1 (`1–250 Hz` published tactile response).
    #[serde(rename = "subpac_x1")]
    SubpacX1,
    /// Dayton Audio BST-1 (`10–80 Hz`, `Fs = 30 Hz`, `4 ohm`, `50 W RMS`).
    #[serde(rename = "dayton_bst_1")]
    DaytonBst1,
    /// Dayton Audio TT25-8 Puck (`20–80 Hz`, `Fs = 40 Hz`, `8 ohm`, `15 W RMS`).
    #[serde(rename = "dayton_tt25_8")]
    DaytonTt25_8,
    /// Dayton Audio TT25-16 Puck (`20–80 Hz`, `Fs = 40 Hz`, `16 ohm`, `15 W RMS`).
    #[serde(rename = "dayton_tt25_16")]
    DaytonTt25_16,
    /// Clark Synthesis TST209 (`15–800 Hz` tactile, `4 ohm`, `100 W` continuous).
    #[serde(rename = "clark_tst209")]
    ClarkTst209,
    /// Clark Synthesis TST239 Silver (`15–17,000 Hz`, `4 ohm`, `100 W` continuous).
    #[serde(rename = "clark_tst239")]
    ClarkTst239,
    /// Clark Synthesis TST429 Platinum (`5–17,000 Hz`, `4 ohm`, `135 W` continuous).
    #[serde(rename = "clark_tst429")]
    ClarkTst429,
    /// ButtKicker LFE (`5–200 Hz`, `9 Hz` resonant frequency, `4 ohm`, `400 W` min).
    #[serde(rename = "buttkicker_lfe")]
    ButtKickerLfe,
    /// ButtKicker Mini LFE (`10–200 Hz`, `4 ohm`).
    #[serde(rename = "buttkicker_mini_lfe")]
    ButtKickerMiniLfe,
    /// ButtKicker Gamer PLUS (`5–200 Hz` transducer, `2 ohm`).
    #[serde(rename = "buttkicker_gamer_plus")]
    ButtKickerGamerPlus,
    /// Sensiks Sensory Reality Pod (seat tactile integration; electroacoustic specs unpublished).
    #[serde(rename = "sensiks_pod")]
    SensiksPod,
    /// Razer Freyja HD Haptic Gaming Cushion (`6` voice-coil actuators; response unpublished).
    #[serde(rename = "razer_freyja")]
    RazerFreyja,
    /// Shokz OpenRun Pro 2 (`20–20,000 Hz` DualPitch bone + air conduction).
    #[serde(rename = "shokz_openrun_pro_2")]
    ShokzOpenRunPro2,
}

impl TactileTransducerId {
    /// Ordered list of every transducer calibration profile in the catalogue.
    pub const ALL: [Self; 17] = [
        Self::GenericBounded25To80Hz,
        Self::WoojerStrap4,
        Self::WoojerVest4,
        Self::WoojerMat,
        Self::SubpacX1,
        Self::DaytonBst1,
        Self::DaytonTt25_8,
        Self::DaytonTt25_16,
        Self::ClarkTst209,
        Self::ClarkTst239,
        Self::ClarkTst429,
        Self::ButtKickerLfe,
        Self::ButtKickerMiniLfe,
        Self::ButtKickerGamerPlus,
        Self::SensiksPod,
        Self::RazerFreyja,
        Self::ShokzOpenRunPro2,
    ];

    /// Canonical stable string identifier matching Python and TypeScript registries.
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::GenericBounded25To80Hz => "generic_bounded_25_80hz",
            Self::WoojerStrap4 => "woojer_strap_4",
            Self::WoojerVest4 => "woojer_vest_4",
            Self::WoojerMat => "woojer_mat",
            Self::SubpacX1 => "subpac_x1",
            Self::DaytonBst1 => "dayton_bst_1",
            Self::DaytonTt25_8 => "dayton_tt25_8",
            Self::DaytonTt25_16 => "dayton_tt25_16",
            Self::ClarkTst209 => "clark_tst209",
            Self::ClarkTst239 => "clark_tst239",
            Self::ClarkTst429 => "clark_tst429",
            Self::ButtKickerLfe => "buttkicker_lfe",
            Self::ButtKickerMiniLfe => "buttkicker_mini_lfe",
            Self::ButtKickerGamerPlus => "buttkicker_gamer_plus",
            Self::SensiksPod => "sensiks_pod",
            Self::RazerFreyja => "razer_freyja",
            Self::ShokzOpenRunPro2 => "shokz_openrun_pro_2",
        }
    }

    /// Parse a canonical profile identifier string; unknown identifiers fail closed.
    pub fn parse(value: &str) -> Result<Self, String> {
        match value.trim().to_ascii_lowercase().as_str() {
            "generic_bounded_25_80hz" => Ok(Self::GenericBounded25To80Hz),
            "woojer_strap_4" => Ok(Self::WoojerStrap4),
            "woojer_vest_4" => Ok(Self::WoojerVest4),
            "woojer_mat" => Ok(Self::WoojerMat),
            "subpac_x1" => Ok(Self::SubpacX1),
            "dayton_bst_1" => Ok(Self::DaytonBst1),
            "dayton_tt25_8" => Ok(Self::DaytonTt25_8),
            "dayton_tt25_16" => Ok(Self::DaytonTt25_16),
            "clark_tst209" => Ok(Self::ClarkTst209),
            "clark_tst239" => Ok(Self::ClarkTst239),
            "clark_tst429" => Ok(Self::ClarkTst429),
            "buttkicker_lfe" => Ok(Self::ButtKickerLfe),
            "buttkicker_mini_lfe" => Ok(Self::ButtKickerMiniLfe),
            "buttkicker_gamer_plus" => Ok(Self::ButtKickerGamerPlus),
            "sensiks_pod" => Ok(Self::SensiksPod),
            "razer_freyja" => Ok(Self::RazerFreyja),
            "shokz_openrun_pro_2" => Ok(Self::ShokzOpenRunPro2),
            other => Err(format!("unknown tactile transducer profile '{other}'")),
        }
    }
}

/// Complete primary-source calibration specification for one vibroacoustic transducer.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct TactileTransducerProfile {
    /// Canonical stable identifier.
    pub id: TactileTransducerId,
    /// Stable wire string matching `id.as_str()`.
    pub profile_id: &'static str,
    /// Manufacturer name.
    pub manufacturer: &'static str,
    /// Commercial model name.
    pub model: &'static str,
    /// Actuation modality identifier from Fluctara's v1 actuation contract vocabulary.
    pub modality_id: &'static str,
    /// Primary normative vibration weighting curve (`W_k`, `W_d`, or `W_h`).
    pub default_weighting: VibrationWeighting,
    /// Whether this device combines air and bone conduction pathways.
    pub supports_air_bone_routing: bool,
    /// Manufacturer-published lower frequency bound in hertz (or `Unknown`).
    pub published_min_hz: ProvenanceScalar,
    /// Manufacturer-published upper frequency bound in hertz (or `Unknown`).
    pub published_max_hz: ProvenanceScalar,
    /// Manufacturer-published transducer resonance frequency `Fs` in hertz (or `Unknown`).
    pub resonance_hz: ProvenanceScalar,
    /// Manufacturer-published resonance quality factor `Q` (or `Unknown`).
    pub resonance_q: ProvenanceScalar,
    /// Manufacturer-published nominal electrical impedance in ohms (or `Unknown`).
    pub impedance_ohm: ProvenanceScalar,
    /// Manufacturer-published continuous/RMS power rating in watts (or `Unknown`).
    pub continuous_power_w: ProvenanceScalar,
    /// Manufacturer-published actuator/transducer element count (or `Unknown`).
    pub transducer_count: ProvenanceScalar,
    /// Manufacturer-published mechanical excursion limit in millimetres (or `Unknown`).
    pub excursion_limit_mm: ProvenanceScalar,
    /// Calibrated mechanical acceleration sensitivity in `m/s²` per full-scale digital unit (`Unknown` until externally measured).
    pub sensitivity_m_s2_per_fs: ProvenanceScalar,
    /// Published air-conduction acoustic sensitivity in dB (Shokz DualPitch only; `Unknown` otherwise).
    pub air_sensitivity_db: ProvenanceScalar,
    /// Published bone-conduction sensitivity in dB (Shokz DualPitch only; `Unknown` otherwise).
    pub bone_sensitivity_db: ProvenanceScalar,
    /// Published air-versus-bone group delay delta in milliseconds (`Unknown` when unpublished).
    pub air_bone_delay_delta_ms: ProvenanceScalar,
    /// Effective lower crossover cutoff in hertz (`max(25 Hz, published_min_hz)` clamped to `[25, 80] Hz`).
    pub effective_min_hz: f64,
    /// Effective upper LR4 crossover cutoff in hertz (`min(80 Hz, published_max_hz)` clamped to `[25, 80] Hz`).
    pub effective_max_hz: f64,
    /// Passive resonance-damping notch centre frequency in hertz when `resonance_hz` is published in-band, else `None`.
    pub resonance_notch_hz: Option<f64>,
    /// Passive resonance-damping notch gain in decibels (`-3.0 dB` when active, `0.0 dB` otherwise; never positive).
    pub resonance_notch_gain_db: f64,
    /// Passive resonance-damping notch quality factor (`2.0` when active).
    pub resonance_notch_q: f64,
    /// Hard output amplitude ceiling in dBFS (always `<= -12.0 dBFS`).
    pub ceiling_dbfs: f64,
    /// Hard linear amplitude ceiling (`10^(ceiling_dbfs / 20)`).
    pub ceiling_gain: f64,
    /// Primary-source citation for this hardware entry.
    pub primary_source: &'static str,
}

impl TactileTransducerProfile {
    /// Compute the bounded effective `[min_hz, max_hz]` crossover strictly within `[25, 80] Hz`.
    const fn bounded_band(pub_min: Option<f64>, pub_max: Option<f64>) -> (f64, f64) {
        let min_hz = match pub_min {
            Some(v) if v > TACTILE_MIN_HZ && v < TACTILE_MAX_HZ => v,
            _ => TACTILE_MIN_HZ,
        };
        let max_hz = match pub_max {
            Some(v) if v < TACTILE_MAX_HZ && v > min_hz => v,
            _ => TACTILE_MAX_HZ,
        };
        (min_hz, max_hz)
    }

    /// Derive an optional passive resonance notch strictly from a manufacturer-published in-band `Fs`.
    const fn in_band_notch(
        resonance: ProvenanceScalar,
        eff_min: f64,
        eff_max: f64,
    ) -> (Option<f64>, f64) {
        match (resonance.provenance, resonance.value) {
            (ValueProvenance::ManufacturerPublished, Some(fs))
                if fs >= eff_min && fs <= eff_max =>
            {
                (Some(fs), RESONANCE_DAMPING_GAIN_DB)
            }
            _ => (None, 0.0),
        }
    }
}

/// Look up the primary-source calibration profile for a [`TactileTransducerId`].
pub fn tactile_transducer_profile(id: TactileTransducerId) -> TactileTransducerProfile {
    let specs::Specification {
        manufacturer,
        model,
        modality_id,
        default_weighting,
        supports_air_bone_routing,
        published_min_hz,
        published_max_hz,
        resonance_hz,
        impedance_ohm,
        continuous_power_w,
        transducer_count,
        air_sensitivity_db,
        bone_sensitivity_db,
        primary_source,
    } = match id {
        TactileTransducerId::GenericBounded25To80Hz => specs::GENERIC_BOUNDED_25_TO_80_HZ,
        TactileTransducerId::WoojerStrap4 => specs::WOOJER_STRAP_4,
        TactileTransducerId::WoojerVest4 => specs::WOOJER_VEST_4,
        TactileTransducerId::WoojerMat => specs::WOOJER_MAT,
        TactileTransducerId::SubpacX1 => specs::SUBPAC_X1,
        TactileTransducerId::DaytonBst1 => specs::DAYTON_BST1,
        TactileTransducerId::DaytonTt25_8 => specs::DAYTON_TT25_8,
        TactileTransducerId::DaytonTt25_16 => specs::DAYTON_TT25_16,
        TactileTransducerId::ClarkTst209 => specs::CLARK_TST209,
        TactileTransducerId::ClarkTst239 => specs::CLARK_TST239,
        TactileTransducerId::ClarkTst429 => specs::CLARK_TST429,
        TactileTransducerId::ButtKickerLfe => specs::BUTTKICKER_LFE,
        TactileTransducerId::ButtKickerMiniLfe => specs::BUTTKICKER_MINI_LFE,
        TactileTransducerId::ButtKickerGamerPlus => specs::BUTTKICKER_GAMER_PLUS,
        TactileTransducerId::SensiksPod => specs::SENSIKS_POD,
        TactileTransducerId::RazerFreyja => specs::RAZER_FREYJA,
        TactileTransducerId::ShokzOpenRunPro2 => specs::SHOKZ_OPENRUN_PRO_2,
    };

    let (effective_min_hz, effective_max_hz) =
        TactileTransducerProfile::bounded_band(published_min_hz.value, published_max_hz.value);
    let (resonance_notch_hz, resonance_notch_gain_db) =
        TactileTransducerProfile::in_band_notch(resonance_hz, effective_min_hz, effective_max_hz);

    TactileTransducerProfile {
        id,
        profile_id: id.as_str(),
        manufacturer,
        model,
        modality_id,
        default_weighting,
        supports_air_bone_routing,
        published_min_hz,
        published_max_hz,
        resonance_hz,
        resonance_q: ProvenanceScalar::unknown("ratio"),
        impedance_ohm,
        continuous_power_w,
        transducer_count,
        excursion_limit_mm: ProvenanceScalar::unknown("mm"),
        sensitivity_m_s2_per_fs: ProvenanceScalar::unknown("m/s2/FS"),
        air_sensitivity_db,
        bone_sensitivity_db,
        air_bone_delay_delta_ms: ProvenanceScalar::unknown("ms"),
        effective_min_hz,
        effective_max_hz,
        resonance_notch_hz,
        resonance_notch_gain_db,
        resonance_notch_q: RESONANCE_DAMPING_Q,
        ceiling_dbfs: TACTILE_CEILING_DBFS,
        ceiling_gain: TACTILE_CEILING_GAIN,
        primary_source,
    }
}

/// Return all transducer calibration profiles in canonical order.
pub fn all_tactile_transducer_profiles() -> Vec<TactileTransducerProfile> {
    TactileTransducerId::ALL
        .iter()
        .copied()
        .map(tactile_transducer_profile)
        .collect()
}

/// Serialise all transducer calibration profiles to canonical JSON.
pub fn all_tactile_transducer_profiles_json() -> Result<String, String> {
    serde_json::to_string(&all_tactile_transducer_profiles()).map_err(|e| e.to_string())
}

/// Serialise one transducer calibration profile to canonical JSON.
pub fn tactile_transducer_profile_json(id: TactileTransducerId) -> Result<String, String> {
    serde_json::to_string(&tactile_transducer_profile(id)).map_err(|e| e.to_string())
}
