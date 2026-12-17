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

use core::f64::consts::{PI, SQRT_2, TAU};

use serde::{Deserialize, Serialize};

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
const SOURCE_WOOJER_STRAP_4: &str =
    "Woojer official technical specifications (woojer.com, Strap 4)";
const SOURCE_WOOJER_VEST_4: &str = "Woojer official technical specifications (woojer.com, Vest 4)";
const SOURCE_WOOJER_MAT: &str = "Woojer official technical specifications (woojer.com, Woojer Mat)";
const SOURCE_SUBPAC_X1: &str = "SUBPAC official technical specifications (subpac.com, X1)";
const SOURCE_DAYTON_BST1: &str =
    "Dayton Audio BST-1 official datasheet (daytonaudio.com, High Power Pro Tactile Bass Shaker)";
const SOURCE_DAYTON_TT25_8: &str = "Dayton Audio TT25-8 official datasheet (daytonaudio.com, Puck Tactile Transducer Mini Bass Shaker 8 Ohm)";
const SOURCE_DAYTON_TT25_16: &str = "Dayton Audio TT25-16 official datasheet (daytonaudio.com, Puck Tactile Transducer Mini Bass Shaker 16 Ohm)";
const SOURCE_CLARK_TST209: &str =
    "Clark Synthesis TST209 official specification sheet (clarksynthesis.com)";
const SOURCE_CLARK_TST239: &str =
    "Clark Synthesis TST239 Silver official specification sheet (clarksynthesis.com)";
const SOURCE_CLARK_TST429: &str =
    "Clark Synthesis TST429 Platinum official specification sheet (clarksynthesis.com)";
const SOURCE_BUTTKICKER_LFE: &str =
    "ButtKicker LFE official product manual and specifications (thebuttkicker.com)";
const SOURCE_BUTTKICKER_MINI_LFE: &str =
    "ButtKicker Mini LFE official technical specifications (thebuttkicker.com)";
const SOURCE_BUTTKICKER_GAMER_PLUS: &str =
    "ButtKicker Gamer PLUS official technical specifications (thebuttkicker.com)";
const SOURCE_SENSIKS_POD: &str = "Sensiks Sensory Reality Pod official documentation (sensiks.com; electroacoustic parameters unpublished)";
const SOURCE_RAZER_FREYJA: &str =
    "Razer Freyja HD Haptic Gaming Cushion official technical specifications (razer.com)";
const SOURCE_SHOKZ_OPENRUN_PRO_2: &str = "Shokz OpenRun Pro 2 official technical specifications (shokz.com, DualPitch bone + air conduction)";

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

/// Normative human-vibration frequency-weighting curve.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum VibrationWeighting {
    /// ISO 2631-1:1997 vertical whole-body weighting (`z`-axis seated/recumbent).
    #[serde(rename = "iso_2631_wk")]
    Iso2631Wk,
    /// ISO 2631-1:1997 horizontal whole-body weighting (`x`/`y`-axis seated/recumbent).
    #[serde(rename = "iso_2631_wd")]
    Iso2631Wd,
    /// ISO 5349-1:2001 hand-arm / localized peripheral vibration weighting.
    #[serde(rename = "iso_5349_wh")]
    Iso5349Wh,
}

impl VibrationWeighting {
    /// Stable string identifier for cross-runtime contracts.
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Iso2631Wk => "iso_2631_wk",
            Self::Iso2631Wd => "iso_2631_wd",
            Self::Iso5349Wh => "iso_5349_wh",
        }
    }

    /// Parse a weighting identifier string.
    pub fn parse(value: &str) -> Result<Self, String> {
        match value.trim().to_ascii_lowercase().as_str() {
            "iso_2631_wk" | "wk" => Ok(Self::Iso2631Wk),
            "iso_2631_wd" | "wd" => Ok(Self::Iso2631Wd),
            "iso_5349_wh" | "wh" => Ok(Self::Iso5349Wh),
            other => Err(format!("unknown vibration weighting '{other}'")),
        }
    }

    /// Normative daily exposure action value `A(8)` in `m/s²` (EU Directive 2002/44/EC).
    pub const fn eav_a8_m_s2(self) -> f64 {
        match self {
            Self::Iso2631Wk | Self::Iso2631Wd => ISO_2631_EAV_A8_M_S2,
            Self::Iso5349Wh => ISO_5349_EAV_A8_M_S2,
        }
    }

    /// Normative daily exposure limit value `A(8)` in `m/s²` (EU Directive 2002/44/EC).
    pub const fn elv_a8_m_s2(self) -> f64 {
        match self {
            Self::Iso2631Wk | Self::Iso2631Wd => ISO_2631_ELV_A8_M_S2,
            Self::Iso5349Wh => ISO_5349_ELV_A8_M_S2,
        }
    }

    /// Normative primary-source citation string for this weighting curve.
    pub const fn source(self) -> &'static str {
        match self {
            Self::Iso2631Wk | Self::Iso2631Wd => SOURCE_ISO_2631_1,
            Self::Iso5349Wh => SOURCE_ISO_5349_1,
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
    let (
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
    ) = match id {
        TactileTransducerId::GenericBounded25To80Hz => (
            "Generic",
            "Bounded 25–80 Hz Tactile Transducer",
            "tactile_local",
            VibrationWeighting::Iso2631Wk,
            false,
            ProvenanceScalar::safety_envelope(TACTILE_MIN_HZ, "Hz"),
            ProvenanceScalar::safety_envelope(TACTILE_MAX_HZ, "Hz"),
            ProvenanceScalar::unknown("Hz"),
            ProvenanceScalar::unknown("ohm"),
            ProvenanceScalar::unknown("W"),
            ProvenanceScalar::unknown("count"),
            ProvenanceScalar::unknown("dB"),
            ProvenanceScalar::unknown("dB"),
            SOURCE_FLUCTARA_SAFETY,
        ),
        TactileTransducerId::WoojerStrap4 => (
            "Woojer",
            "Strap 4",
            "tactile_local",
            VibrationWeighting::Iso2631Wk,
            false,
            ProvenanceScalar::published(1.0, "Hz", SOURCE_WOOJER_STRAP_4),
            ProvenanceScalar::published(250.0, "Hz", SOURCE_WOOJER_STRAP_4),
            ProvenanceScalar::unknown("Hz"),
            ProvenanceScalar::unknown("ohm"),
            ProvenanceScalar::unknown("W"),
            ProvenanceScalar::published(1.0, "count", SOURCE_WOOJER_STRAP_4),
            ProvenanceScalar::unknown("dB"),
            ProvenanceScalar::unknown("dB"),
            SOURCE_WOOJER_STRAP_4,
        ),
        TactileTransducerId::WoojerVest4 => (
            "Woojer",
            "Vest 4",
            "vibration_whole_body",
            VibrationWeighting::Iso2631Wk,
            false,
            ProvenanceScalar::published(1.0, "Hz", SOURCE_WOOJER_VEST_4),
            ProvenanceScalar::published(250.0, "Hz", SOURCE_WOOJER_VEST_4),
            ProvenanceScalar::unknown("Hz"),
            ProvenanceScalar::unknown("ohm"),
            ProvenanceScalar::unknown("W"),
            ProvenanceScalar::published(6.0, "count", SOURCE_WOOJER_VEST_4),
            ProvenanceScalar::unknown("dB"),
            ProvenanceScalar::unknown("dB"),
            SOURCE_WOOJER_VEST_4,
        ),
        TactileTransducerId::WoojerMat => (
            "Woojer",
            "Mat",
            "vibration_whole_body",
            VibrationWeighting::Iso2631Wk,
            false,
            ProvenanceScalar::published(1.0, "Hz", SOURCE_WOOJER_MAT),
            ProvenanceScalar::published(250.0, "Hz", SOURCE_WOOJER_MAT),
            ProvenanceScalar::unknown("Hz"),
            ProvenanceScalar::published(11.0, "ohm", SOURCE_WOOJER_MAT),
            ProvenanceScalar::unknown("W"),
            ProvenanceScalar::published(6.0, "count", SOURCE_WOOJER_MAT),
            ProvenanceScalar::unknown("dB"),
            ProvenanceScalar::unknown("dB"),
            SOURCE_WOOJER_MAT,
        ),
        TactileTransducerId::SubpacX1 => (
            "SUBPAC",
            "X1",
            "vibration_whole_body",
            VibrationWeighting::Iso2631Wk,
            false,
            ProvenanceScalar::published(1.0, "Hz", SOURCE_SUBPAC_X1),
            ProvenanceScalar::published(250.0, "Hz", SOURCE_SUBPAC_X1),
            ProvenanceScalar::unknown("Hz"),
            ProvenanceScalar::unknown("ohm"),
            ProvenanceScalar::unknown("W"),
            ProvenanceScalar::unknown("count"),
            ProvenanceScalar::unknown("dB"),
            ProvenanceScalar::unknown("dB"),
            SOURCE_SUBPAC_X1,
        ),
        TactileTransducerId::DaytonBst1 => (
            "Dayton Audio",
            "BST-1",
            "vibration_whole_body",
            VibrationWeighting::Iso2631Wk,
            false,
            ProvenanceScalar::published(10.0, "Hz", SOURCE_DAYTON_BST1),
            ProvenanceScalar::published(80.0, "Hz", SOURCE_DAYTON_BST1),
            ProvenanceScalar::published(30.0, "Hz", SOURCE_DAYTON_BST1),
            ProvenanceScalar::published(4.0, "ohm", SOURCE_DAYTON_BST1),
            ProvenanceScalar::published(50.0, "W", SOURCE_DAYTON_BST1),
            ProvenanceScalar::published(1.0, "count", SOURCE_DAYTON_BST1),
            ProvenanceScalar::unknown("dB"),
            ProvenanceScalar::unknown("dB"),
            SOURCE_DAYTON_BST1,
        ),
        TactileTransducerId::DaytonTt25_8 => (
            "Dayton Audio",
            "TT25-8 Puck",
            "vibration_whole_body",
            VibrationWeighting::Iso2631Wk,
            false,
            ProvenanceScalar::published(20.0, "Hz", SOURCE_DAYTON_TT25_8),
            ProvenanceScalar::published(80.0, "Hz", SOURCE_DAYTON_TT25_8),
            ProvenanceScalar::published(40.0, "Hz", SOURCE_DAYTON_TT25_8),
            ProvenanceScalar::published(8.0, "ohm", SOURCE_DAYTON_TT25_8),
            ProvenanceScalar::published(15.0, "W", SOURCE_DAYTON_TT25_8),
            ProvenanceScalar::published(1.0, "count", SOURCE_DAYTON_TT25_8),
            ProvenanceScalar::unknown("dB"),
            ProvenanceScalar::unknown("dB"),
            SOURCE_DAYTON_TT25_8,
        ),
        TactileTransducerId::DaytonTt25_16 => (
            "Dayton Audio",
            "TT25-16 Puck",
            "vibration_whole_body",
            VibrationWeighting::Iso2631Wk,
            false,
            ProvenanceScalar::published(20.0, "Hz", SOURCE_DAYTON_TT25_16),
            ProvenanceScalar::published(80.0, "Hz", SOURCE_DAYTON_TT25_16),
            ProvenanceScalar::published(40.0, "Hz", SOURCE_DAYTON_TT25_16),
            ProvenanceScalar::published(16.0, "ohm", SOURCE_DAYTON_TT25_16),
            ProvenanceScalar::published(15.0, "W", SOURCE_DAYTON_TT25_16),
            ProvenanceScalar::published(1.0, "count", SOURCE_DAYTON_TT25_16),
            ProvenanceScalar::unknown("dB"),
            ProvenanceScalar::unknown("dB"),
            SOURCE_DAYTON_TT25_16,
        ),
        TactileTransducerId::ClarkTst209 => (
            "Clark Synthesis",
            "TST209",
            "vibration_whole_body",
            VibrationWeighting::Iso2631Wk,
            false,
            ProvenanceScalar::published(15.0, "Hz", SOURCE_CLARK_TST209),
            ProvenanceScalar::published(800.0, "Hz", SOURCE_CLARK_TST209),
            ProvenanceScalar::unknown("Hz"),
            ProvenanceScalar::published(4.0, "ohm", SOURCE_CLARK_TST209),
            ProvenanceScalar::published(100.0, "W", SOURCE_CLARK_TST209),
            ProvenanceScalar::published(1.0, "count", SOURCE_CLARK_TST209),
            ProvenanceScalar::unknown("dB"),
            ProvenanceScalar::unknown("dB"),
            SOURCE_CLARK_TST209,
        ),
        TactileTransducerId::ClarkTst239 => (
            "Clark Synthesis",
            "TST239 Silver",
            "vibration_whole_body",
            VibrationWeighting::Iso2631Wk,
            false,
            ProvenanceScalar::published(15.0, "Hz", SOURCE_CLARK_TST239),
            ProvenanceScalar::published(17_000.0, "Hz", SOURCE_CLARK_TST239),
            ProvenanceScalar::unknown("Hz"),
            ProvenanceScalar::published(4.0, "ohm", SOURCE_CLARK_TST239),
            ProvenanceScalar::published(100.0, "W", SOURCE_CLARK_TST239),
            ProvenanceScalar::published(1.0, "count", SOURCE_CLARK_TST239),
            ProvenanceScalar::unknown("dB"),
            ProvenanceScalar::unknown("dB"),
            SOURCE_CLARK_TST239,
        ),
        TactileTransducerId::ClarkTst429 => (
            "Clark Synthesis",
            "TST429 Platinum",
            "vibration_whole_body",
            VibrationWeighting::Iso2631Wk,
            false,
            ProvenanceScalar::published(5.0, "Hz", SOURCE_CLARK_TST429),
            ProvenanceScalar::published(17_000.0, "Hz", SOURCE_CLARK_TST429),
            ProvenanceScalar::unknown("Hz"),
            ProvenanceScalar::published(4.0, "ohm", SOURCE_CLARK_TST429),
            ProvenanceScalar::published(135.0, "W", SOURCE_CLARK_TST429),
            ProvenanceScalar::published(1.0, "count", SOURCE_CLARK_TST429),
            ProvenanceScalar::unknown("dB"),
            ProvenanceScalar::unknown("dB"),
            SOURCE_CLARK_TST429,
        ),
        TactileTransducerId::ButtKickerLfe => (
            "ButtKicker",
            "LFE",
            "vibration_whole_body",
            VibrationWeighting::Iso2631Wk,
            false,
            ProvenanceScalar::published(5.0, "Hz", SOURCE_BUTTKICKER_LFE),
            ProvenanceScalar::published(200.0, "Hz", SOURCE_BUTTKICKER_LFE),
            ProvenanceScalar::published(9.0, "Hz", SOURCE_BUTTKICKER_LFE),
            ProvenanceScalar::published(4.0, "ohm", SOURCE_BUTTKICKER_LFE),
            ProvenanceScalar::published(400.0, "W", SOURCE_BUTTKICKER_LFE),
            ProvenanceScalar::published(1.0, "count", SOURCE_BUTTKICKER_LFE),
            ProvenanceScalar::unknown("dB"),
            ProvenanceScalar::unknown("dB"),
            SOURCE_BUTTKICKER_LFE,
        ),
        TactileTransducerId::ButtKickerMiniLfe => (
            "ButtKicker",
            "Mini LFE",
            "vibration_whole_body",
            VibrationWeighting::Iso2631Wk,
            false,
            ProvenanceScalar::published(10.0, "Hz", SOURCE_BUTTKICKER_MINI_LFE),
            ProvenanceScalar::published(200.0, "Hz", SOURCE_BUTTKICKER_MINI_LFE),
            ProvenanceScalar::unknown("Hz"),
            ProvenanceScalar::published(4.0, "ohm", SOURCE_BUTTKICKER_MINI_LFE),
            ProvenanceScalar::unknown("W"),
            ProvenanceScalar::published(1.0, "count", SOURCE_BUTTKICKER_MINI_LFE),
            ProvenanceScalar::unknown("dB"),
            ProvenanceScalar::unknown("dB"),
            SOURCE_BUTTKICKER_MINI_LFE,
        ),
        TactileTransducerId::ButtKickerGamerPlus => (
            "ButtKicker",
            "Gamer PLUS",
            "vibration_whole_body",
            VibrationWeighting::Iso2631Wk,
            false,
            ProvenanceScalar::published(5.0, "Hz", SOURCE_BUTTKICKER_GAMER_PLUS),
            ProvenanceScalar::published(200.0, "Hz", SOURCE_BUTTKICKER_GAMER_PLUS),
            ProvenanceScalar::unknown("Hz"),
            ProvenanceScalar::published(2.0, "ohm", SOURCE_BUTTKICKER_GAMER_PLUS),
            ProvenanceScalar::unknown("W"),
            ProvenanceScalar::published(1.0, "count", SOURCE_BUTTKICKER_GAMER_PLUS),
            ProvenanceScalar::unknown("dB"),
            ProvenanceScalar::unknown("dB"),
            SOURCE_BUTTKICKER_GAMER_PLUS,
        ),
        TactileTransducerId::SensiksPod => (
            "Sensiks",
            "Sensory Reality Pod",
            "vibration_whole_body",
            VibrationWeighting::Iso2631Wk,
            false,
            ProvenanceScalar::unknown("Hz"),
            ProvenanceScalar::unknown("Hz"),
            ProvenanceScalar::unknown("Hz"),
            ProvenanceScalar::unknown("ohm"),
            ProvenanceScalar::unknown("W"),
            ProvenanceScalar::unknown("count"),
            ProvenanceScalar::unknown("dB"),
            ProvenanceScalar::unknown("dB"),
            SOURCE_SENSIKS_POD,
        ),
        TactileTransducerId::RazerFreyja => (
            "Razer",
            "Freyja HD Haptic Gaming Cushion",
            "vibration_whole_body",
            VibrationWeighting::Iso2631Wk,
            false,
            ProvenanceScalar::unknown("Hz"),
            ProvenanceScalar::unknown("Hz"),
            ProvenanceScalar::unknown("Hz"),
            ProvenanceScalar::unknown("ohm"),
            ProvenanceScalar::unknown("W"),
            ProvenanceScalar::published(6.0, "count", SOURCE_RAZER_FREYJA),
            ProvenanceScalar::unknown("dB"),
            ProvenanceScalar::unknown("dB"),
            SOURCE_RAZER_FREYJA,
        ),
        TactileTransducerId::ShokzOpenRunPro2 => (
            "Shokz",
            "OpenRun Pro 2",
            "audio_bone",
            VibrationWeighting::Iso5349Wh,
            true,
            ProvenanceScalar::published(20.0, "Hz", SOURCE_SHOKZ_OPENRUN_PRO_2),
            ProvenanceScalar::published(20_000.0, "Hz", SOURCE_SHOKZ_OPENRUN_PRO_2),
            ProvenanceScalar::unknown("Hz"),
            ProvenanceScalar::unknown("ohm"),
            ProvenanceScalar::unknown("W"),
            ProvenanceScalar::unknown("count"),
            ProvenanceScalar::published(96.0, "dB", SOURCE_SHOKZ_OPENRUN_PRO_2),
            ProvenanceScalar::published(101.3, "dB", SOURCE_SHOKZ_OPENRUN_PRO_2),
            SOURCE_SHOKZ_OPENRUN_PRO_2,
        ),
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

/// Second-order Direct Form II Transposed biquad section with `libm` determinism.
#[derive(Debug, Clone, Copy, PartialEq)]
struct Biquad64 {
    b0: f64,
    b1: f64,
    b2: f64,
    a1: f64,
    a2: f64,
    z1: f64,
    z2: f64,
}

impl Biquad64 {
    const fn identity() -> Self {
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

    const fn from_coeffs(b0: f64, b1: f64, b2: f64, a1: f64, a2: f64) -> Self {
        Self {
            b0,
            b1,
            b2,
            a1,
            a2,
            z1: 0.0,
            z2: 0.0,
        }
    }

    fn rbj_highpass(sample_rate_hz: f64, cutoff_hz: f64, q: f64) -> Self {
        let w0 = TAU * cutoff_hz / sample_rate_hz;
        let cos_w0 = libm::cos(w0);
        let alpha = libm::sin(w0) / (2.0 * q);
        let a0 = 1.0 + alpha;
        let b0 = (1.0 + cos_w0) * 0.5 / a0;
        let b1 = -(1.0 + cos_w0) / a0;
        let b2 = b0;
        let a1 = (-2.0 * cos_w0) / a0;
        let a2 = (1.0 - alpha) / a0;
        Self::from_coeffs(b0, b1, b2, a1, a2)
    }

    fn rbj_lowpass(sample_rate_hz: f64, cutoff_hz: f64, q: f64) -> Self {
        let w0 = TAU * cutoff_hz / sample_rate_hz;
        let cos_w0 = libm::cos(w0);
        let alpha = libm::sin(w0) / (2.0 * q);
        let a0 = 1.0 + alpha;
        let b0 = (1.0 - cos_w0) * 0.5 / a0;
        let b1 = (1.0 - cos_w0) / a0;
        let b2 = b0;
        let a1 = (-2.0 * cos_w0) / a0;
        let a2 = (1.0 - alpha) / a0;
        Self::from_coeffs(b0, b1, b2, a1, a2)
    }

    fn rbj_peaking_attenuating(sample_rate_hz: f64, centre_hz: f64, q: f64, gain_db: f64) -> Self {
        let clamped_db = if gain_db > 0.0 { 0.0 } else { gain_db };
        if clamped_db == 0.0 {
            return Self::identity();
        }
        let a_lin = libm::pow(10.0, clamped_db / 40.0);
        let w0 = TAU * centre_hz / sample_rate_hz;
        let cos_w0 = libm::cos(w0);
        let alpha = libm::sin(w0) / (2.0 * q);
        let a0 = 1.0 + alpha / a_lin;
        let b0 = (1.0 + alpha * a_lin) / a0;
        let b1 = (-2.0 * cos_w0) / a0;
        let b2 = (1.0 - alpha * a_lin) / a0;
        let a1 = (-2.0 * cos_w0) / a0;
        let a2 = (1.0 - alpha / a_lin) / a0;
        Self::from_coeffs(b0, b1, b2, a1, a2)
    }

    /// Bilinear transform of `s^2 / (s^2 + (w1/Q1)*s + w1^2)`.
    fn iso_highpass(sample_rate_hz: f64, f1_hz: f64, q1: f64) -> Self {
        let c = 2.0 * sample_rate_hz;
        let c2 = c * c;
        let w1 = TAU * f1_hz;
        let w1_2 = w1 * w1;
        let w1_c_q = (w1 / q1) * c;
        let a0 = c2 + w1_c_q + w1_2;
        Self::from_coeffs(
            c2 / a0,
            (-2.0 * c2) / a0,
            c2 / a0,
            (2.0 * (w1_2 - c2)) / a0,
            (c2 - w1_c_q + w1_2) / a0,
        )
    }

    /// Bilinear transform of `w2^2 / (s^2 + (w2/Q2)*s + w2^2)`.
    fn iso_lowpass(sample_rate_hz: f64, f2_hz: f64, q2: f64) -> Self {
        let c = 2.0 * sample_rate_hz;
        let c2 = c * c;
        let w2 = TAU * f2_hz;
        let w2_2 = w2 * w2;
        let w2_c_q = (w2 / q2) * c;
        let a0 = c2 + w2_c_q + w2_2;
        Self::from_coeffs(
            w2_2 / a0,
            (2.0 * w2_2) / a0,
            w2_2 / a0,
            (2.0 * (w2_2 - c2)) / a0,
            (c2 - w2_c_q + w2_2) / a0,
        )
    }

    /// Bilinear transform of `(1 + s/w3) / (1 + s/(Q4*w4) + (s/w4)^2)`.
    fn iso_av_transition(sample_rate_hz: f64, f3_hz: f64, f4_hz: f64, q4: f64) -> Self {
        let c = 2.0 * sample_rate_hz;
        let c2 = c * c;
        let w3 = TAU * f3_hz;
        let w4 = TAU * f4_hz;
        let w4_2 = w4 * w4;
        let w4_c_q = (w4 / q4) * c;
        let k = (w4_2 / w3) * c;
        let a0 = c2 + w4_c_q + w4_2;
        Self::from_coeffs(
            (w4_2 + k) / a0,
            (2.0 * w4_2) / a0,
            (w4_2 - k) / a0,
            (2.0 * (w4_2 - c2)) / a0,
            (c2 - w4_c_q + w4_2) / a0,
        )
    }

    /// Bilinear transform of `(s^2 + (w5/Q5)*s + w5^2) / (s^2 + (w6/Q6)*s + w6^2)` (ISO 2631-1 `W_k` upward step).
    fn iso_upward_step(sample_rate_hz: f64, f5_hz: f64, q5: f64, f6_hz: f64, q6: f64) -> Self {
        let c = 2.0 * sample_rate_hz;
        let c2 = c * c;
        let w5 = TAU * f5_hz;
        let w5_2 = w5 * w5;
        let w5_c_q = (w5 / q5) * c;
        let w6 = TAU * f6_hz;
        let w6_2 = w6 * w6;
        let w6_c_q = (w6 / q6) * c;
        let a0 = c2 + w6_c_q + w6_2;
        Self::from_coeffs(
            (c2 + w5_c_q + w5_2) / a0,
            (2.0 * (w5_2 - c2)) / a0,
            (c2 - w5_c_q + w5_2) / a0,
            (2.0 * (w6_2 - c2)) / a0,
            (c2 - w6_c_q + w6_2) / a0,
        )
    }

    #[inline(always)]
    fn process(&mut self, x: f64) -> f64 {
        let y = self.b0 * x + self.z1;
        self.z1 = self.b1 * x - self.a1 * y + self.z2;
        self.z2 = self.b2 * x - self.a2 * y;
        y
    }

    fn magnitude_at(&self, freq_hz: f64, sample_rate_hz: f64) -> f64 {
        let w = TAU * freq_hz / sample_rate_hz;
        let c1 = libm::cos(w);
        let s1 = -libm::sin(w);
        let c2 = libm::cos(2.0 * w);
        let s2 = -libm::sin(2.0 * w);
        let nr = self.b0 + self.b1 * c1 + self.b2 * c2;
        let ni = self.b1 * s1 + self.b2 * s2;
        let dr = 1.0 + self.a1 * c1 + self.a2 * c2;
        let di = self.a1 * s1 + self.a2 * s2;
        libm::sqrt((nr * nr + ni * ni) / (dr * dr + di * di))
    }

    fn reset(&mut self) {
        self.z1 = 0.0;
        self.z2 = 0.0;
    }
}

/// Advisory exposure tier for cumulative vibration-dose tracking.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum VibrationDoseStatus {
    /// Below daily exposure action value (`EAV`); full unattenuated taper (`1.0`).
    Nominal,
    /// Between `EAV` and `ELV`; smooth monotonic cosine dose taper active in `(0, 1)`.
    Tapering,
    /// At or above daily exposure limit value (`ELV`); dose taper clamped to `0.0`.
    LimitReached,
}

/// Configuration for [`VibrationDoseTracker`].
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct VibrationDoseConfig {
    /// Normative ISO weighting curve (`W_k`, `W_d`, or `W_h`).
    pub weighting: VibrationWeighting,
    /// Externally measured transducer sensitivity in `m/s²` per full-scale digital unit (`None` when uncalibrated).
    pub calibration_m_s2_per_fs: Option<f64>,
    /// Uncalibrated digital proxy `A(8)` action threshold in full-scale RMS units (used only when uncalibrated).
    pub proxy_eav_a8_fs: f64,
    /// Uncalibrated digital proxy `A(8)` limit threshold in full-scale RMS units (used only when uncalibrated).
    pub proxy_elv_a8_fs: f64,
}

impl VibrationDoseConfig {
    /// Construct a default uncalibrated digital-proxy configuration for `weighting`.
    pub const fn uncalibrated(weighting: VibrationWeighting) -> Self {
        Self {
            weighting,
            calibration_m_s2_per_fs: None,
            proxy_eav_a8_fs: DEFAULT_UNCALIBRATED_PROXY_EAV_A8_FS,
            proxy_elv_a8_fs: DEFAULT_UNCALIBRATED_PROXY_ELV_A8_FS,
        }
    }

    /// Construct an accelerometer-calibrated dose configuration with `sensitivity_m_s2_per_fs > 0`.
    pub const fn calibrated(weighting: VibrationWeighting, sensitivity_m_s2_per_fs: f64) -> Self {
        Self {
            weighting,
            calibration_m_s2_per_fs: Some(sensitivity_m_s2_per_fs),
            proxy_eav_a8_fs: DEFAULT_UNCALIBRATED_PROXY_EAV_A8_FS,
            proxy_elv_a8_fs: DEFAULT_UNCALIBRATED_PROXY_ELV_A8_FS,
        }
    }

    /// Validate all finite positive thresholds fail-closed.
    pub fn validate(&self) -> Result<(), String> {
        if let Some(s) = self.calibration_m_s2_per_fs
            && (!s.is_finite() || s <= 0.0)
        {
            return Err("calibration_m_s2_per_fs must be finite and positive".to_string());
        }
        if !self.proxy_eav_a8_fs.is_finite()
            || !self.proxy_elv_a8_fs.is_finite()
            || self.proxy_eav_a8_fs <= 0.0
            || self.proxy_elv_a8_fs <= self.proxy_eav_a8_fs
        {
            return Err(
                "proxy_eav_a8_fs and proxy_elv_a8_fs must satisfy 0 < eav < elv".to_string(),
            );
        }
        Ok(())
    }
}

/// Cumulative ISO 2631-1 / ISO 5349-1 vibration-dose snapshot.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct VibrationDoseSnapshot {
    /// Sample clock in hertz.
    pub sample_rate_hz: u32,
    /// Active ISO frequency weighting (`iso_2631_wk`, `iso_2631_wd`, or `iso_5349_wh`).
    pub weighting: VibrationWeighting,
    /// Cumulative mono tactile frames observed.
    pub frames_processed: u64,
    /// Cumulative elapsed duration in seconds.
    pub elapsed_seconds: f64,
    /// Frequency-weighted digital RMS in full-scale units (`[0, 1]`).
    pub weighted_rms_fs: f64,
    /// Frequency-weighted 8-hour equivalent digital RMS (`weighted_rms_fs * sqrt(T / 28800)`).
    pub weighted_a8_fs: f64,
    /// Calibrated 8-hour equivalent acceleration `A(8)` in `m/s²`, or `None` when uncalibrated.
    pub estimated_a8_m_s2: Option<f64>,
    /// Calibrated fourth-power vibration dose value `VDV` in `m/s^1.75`, or `None` when uncalibrated.
    pub estimated_vdv_m_s175: Option<f64>,
    /// Normative daily exposure action value `A(8)` (`m/s²`).
    pub normative_eav_a8_m_s2: f64,
    /// Normative daily exposure limit value `A(8)` (`m/s²`).
    pub normative_elv_a8_m_s2: f64,
    /// Smooth monotonic dose-taper multiplier in `[0.0, 1.0]` (`1.0` at/below EAV, `0.0` at/above ELV).
    pub dose_taper_gain: f64,
    /// Exposure status tier.
    pub status: VibrationDoseStatus,
    /// Explicit authority boundary distinguishing uncalibrated digital proxy from measured vibrometry.
    pub authority: &'static str,
}

/// Causal ISO 2631-1 (`W_k`, `W_d`) and ISO 5349-1 (`W_h`) frequency-weighted vibration-dose tracker.
#[derive(Debug, Clone)]
pub struct VibrationDoseTracker {
    sample_rate_hz: u32,
    config: VibrationDoseConfig,
    hp: Biquad64,
    lp: Biquad64,
    av: Biquad64,
    step: Biquad64,
    frames_processed: u64,
    sum_sq: f64,
    sum_quad: f64,
}

impl VibrationDoseTracker {
    /// Construct a validated ISO vibration-dose tracker at `sample_rate_hz`.
    pub fn try_new(sample_rate_hz: u32, config: VibrationDoseConfig) -> Result<Self, String> {
        validate_sample_rate(sample_rate_hz)?;
        config.validate()?;
        let (hp, lp, av, step) =
            design_iso_weighting_sections(f64::from(sample_rate_hz), config.weighting);
        Ok(Self {
            sample_rate_hz,
            config,
            hp,
            lp,
            av,
            step,
            frames_processed: 0,
            sum_sq: 0.0,
            sum_quad: 0.0,
        })
    }

    /// Return the exact theoretical frequency-weighting magnitude `|W(f)|` of this digital filter at `freq_hz`.
    pub fn weighting_magnitude_at(&self, freq_hz: f64) -> f64 {
        let sr = f64::from(self.sample_rate_hz);
        self.hp.magnitude_at(freq_hz, sr)
            * self.lp.magnitude_at(freq_hz, sr)
            * self.av.magnitude_at(freq_hz, sr)
            * self.step.magnitude_at(freq_hz, sr)
    }

    /// Reset filter states and cumulative dose integrals to zero.
    pub fn reset(&mut self) {
        self.hp.reset();
        self.lp.reset();
        self.av.reset();
        self.step.reset();
        self.frames_processed = 0;
        self.sum_sq = 0.0;
        self.sum_quad = 0.0;
    }

    /// Ingest one post-limiter tactile output sample into the ISO weighting filter and dose integrator.
    #[inline]
    pub fn ingest_sample(&mut self, sample: f32) {
        let x = if sample.is_finite() {
            f64::from(sample)
        } else {
            0.0
        };
        let y1 = self.hp.process(x);
        let y2 = self.lp.process(y1);
        let y3 = self.av.process(y2);
        let y = self.step.process(y3);
        let y2_sq = y * y;
        self.sum_sq += y2_sq;
        self.sum_quad += y2_sq * y2_sq;
        self.frames_processed += 1;
    }

    /// Ingest a slice of post-limiter tactile output samples and return the updated snapshot.
    pub fn ingest_slice(&mut self, samples: &[f32]) -> VibrationDoseSnapshot {
        for &s in samples {
            self.ingest_sample(s);
        }
        self.snapshot()
    }

    /// Return the current monotonic dose taper gain in `[0.0, 1.0]` without allocating.
    #[inline]
    pub fn current_taper_gain(&self) -> f64 {
        let sr = f64::from(self.sample_rate_hz);
        let weighted_a8_fs = if self.frames_processed == 0 {
            0.0
        } else {
            libm::sqrt(self.sum_sq / (sr * EIGHT_HOUR_SECONDS))
        };
        let (metric, eav, elv) = match self.config.calibration_m_s2_per_fs {
            Some(sens) => (
                weighted_a8_fs * sens,
                self.config.weighting.eav_a8_m_s2(),
                self.config.weighting.elv_a8_m_s2(),
            ),
            None => (
                weighted_a8_fs,
                self.config.proxy_eav_a8_fs,
                self.config.proxy_elv_a8_fs,
            ),
        };
        compute_monotonic_dose_taper(metric, eav, elv)
    }

    /// Return the current cumulative ISO vibration-dose snapshot.
    pub fn snapshot(&self) -> VibrationDoseSnapshot {
        let sr = f64::from(self.sample_rate_hz);
        let elapsed_seconds = (self.frames_processed as f64) / sr;
        let weighted_rms_fs = if self.frames_processed == 0 {
            0.0
        } else {
            libm::sqrt(self.sum_sq / (self.frames_processed as f64))
        };
        let weighted_a8_fs = if self.frames_processed == 0 {
            0.0
        } else {
            libm::sqrt(self.sum_sq / (sr * EIGHT_HOUR_SECONDS))
        };
        let (estimated_a8_m_s2, estimated_vdv_m_s175, authority) =
            match self.config.calibration_m_s2_per_fs {
                Some(sens) => {
                    let a8 = weighted_a8_fs * sens;
                    let vdv = if self.frames_processed == 0 {
                        0.0
                    } else {
                        libm::pow(self.sum_quad / sr, 0.25) * sens
                    };
                    let auth = match self.config.weighting {
                        VibrationWeighting::Iso2631Wk | VibrationWeighting::Iso2631Wd => {
                            ISO_2631_CALIBRATED_AUTHORITY
                        }
                        VibrationWeighting::Iso5349Wh => ISO_5349_CALIBRATED_AUTHORITY,
                    };
                    (Some(a8), Some(vdv), auth)
                }
                None => {
                    let auth = match self.config.weighting {
                        VibrationWeighting::Iso2631Wk | VibrationWeighting::Iso2631Wd => {
                            ISO_2631_PROXY_AUTHORITY
                        }
                        VibrationWeighting::Iso5349Wh => ISO_5349_PROXY_AUTHORITY,
                    };
                    (None, None, auth)
                }
            };
        let dose_taper_gain = self.current_taper_gain();
        let status = if dose_taper_gain <= 0.0 {
            VibrationDoseStatus::LimitReached
        } else if dose_taper_gain < 1.0 {
            VibrationDoseStatus::Tapering
        } else {
            VibrationDoseStatus::Nominal
        };
        VibrationDoseSnapshot {
            sample_rate_hz: self.sample_rate_hz,
            weighting: self.config.weighting,
            frames_processed: self.frames_processed,
            elapsed_seconds,
            weighted_rms_fs,
            weighted_a8_fs,
            estimated_a8_m_s2,
            estimated_vdv_m_s175,
            normative_eav_a8_m_s2: self.config.weighting.eav_a8_m_s2(),
            normative_elv_a8_m_s2: self.config.weighting.elv_a8_m_s2(),
            dose_taper_gain,
            status,
            authority,
        }
    }
}

/// Smooth, strictly monotonic cosine dose taper in `[0.0, 1.0]`.
///
/// Returns `1.0` at or below `eav`, monotonically decreases across `(eav, elv)`,
/// and clamps to `0.0` at or above `elv`. Non-finite metrics fail closed to `0.0`.
pub fn compute_monotonic_dose_taper(metric: f64, eav: f64, elv: f64) -> f64 {
    if !metric.is_finite() || !eav.is_finite() || !elv.is_finite() || elv <= eav {
        return 0.0;
    }
    if metric <= eav {
        return 1.0;
    }
    if metric >= elv {
        return 0.0;
    }
    let progress = (metric - eav) / (elv - eav);
    let gain = 0.5 * (1.0 + libm::cos(PI * progress));
    gain.clamp(0.0, 1.0)
}

fn design_iso_weighting_sections(
    sample_rate_hz: f64,
    weighting: VibrationWeighting,
) -> (Biquad64, Biquad64, Biquad64, Biquad64) {
    let q_butterworth = 1.0 / SQRT_2;
    match weighting {
        // ISO 2631-1:1997 Annex A Table A.1 — W_k (vertical whole-body)
        VibrationWeighting::Iso2631Wk => (
            Biquad64::iso_highpass(sample_rate_hz, 0.4, q_butterworth),
            Biquad64::iso_lowpass(sample_rate_hz, 100.0, q_butterworth),
            Biquad64::iso_av_transition(sample_rate_hz, 12.5, 12.5, 0.63),
            Biquad64::iso_upward_step(sample_rate_hz, 2.37, 0.91, 3.35, 0.91),
        ),
        // ISO 2631-1:1997 Annex A Table A.1 — W_d (horizontal whole-body)
        VibrationWeighting::Iso2631Wd => (
            Biquad64::iso_highpass(sample_rate_hz, 0.4, q_butterworth),
            Biquad64::iso_lowpass(sample_rate_hz, 100.0, q_butterworth),
            Biquad64::iso_av_transition(sample_rate_hz, 2.0, 2.0, 0.63),
            Biquad64::identity(),
        ),
        // ISO 5349-1:2001 Annex A Table A.1 — W_h (hand-arm / localized peripheral)
        VibrationWeighting::Iso5349Wh => (
            Biquad64::iso_highpass(sample_rate_hz, 6.310, q_butterworth),
            Biquad64::iso_lowpass(sample_rate_hz, 1_258.9, q_butterworth),
            Biquad64::iso_av_transition(sample_rate_hz, 15.915, 15.915, 0.64),
            Biquad64::identity(),
        ),
    }
}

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

/// Configuration for [`ShokzBoneConductionRouter`] air+bone phase alignment.
///
/// Because Shokz does not publish an internal crossover or air-versus-bone group
/// delay for the OpenRun Pro 2, `bone_delay_ms` defaults to `0.0` (uncalibrated)
/// and must be set explicitly from local measurement if delay alignment is desired.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct BoneConductionRouteConfig {
    /// Explicit caller-supplied bone-stem delay compensation in `[0.0, 20.0] ms`.
    pub bone_delay_ms: f64,
    /// Passive bone-stem trim in `[-24.0, 0.0] dB` (strictly attenuating, never boosting).
    pub bone_trim_db: f64,
    /// Whether to invert polarity (`180°`) on the bone-conduction stem relative to air.
    pub invert_bone_polarity: bool,
}

impl Default for BoneConductionRouteConfig {
    fn default() -> Self {
        Self {
            bone_delay_ms: 0.0,
            bone_trim_db: 0.0,
            invert_bone_polarity: false,
        }
    }
}

impl BoneConductionRouteConfig {
    /// Validate delay and passive trim bounds fail-closed.
    pub fn validate(&self) -> Result<(), String> {
        if !self.bone_delay_ms.is_finite()
            || self.bone_delay_ms < 0.0
            || self.bone_delay_ms > MAX_BONE_CONDUCTION_DELAY_MS
        {
            return Err(format!(
                "bone_delay_ms must be finite in [0.0, {MAX_BONE_CONDUCTION_DELAY_MS}]"
            ));
        }
        if !self.bone_trim_db.is_finite()
            || self.bone_trim_db > 0.0
            || self.bone_trim_db < MIN_BONE_CONDUCTION_TRIM_DB
        {
            return Err(format!(
                "bone_trim_db must be finite in [{MIN_BONE_CONDUCTION_TRIM_DB}, 0.0]"
            ));
        }
        Ok(())
    }
}

/// Planar 4-channel air+bone output buffers produced by [`ShokzBoneConductionRouter`].
#[derive(Debug, Clone, PartialEq)]
pub struct FourChannelAirBoneOutput {
    /// Left air-conduction headphone channel (`Ch 1`, bit-exact passthrough, zero bone bleed).
    pub air_left: Vec<f32>,
    /// Right air-conduction headphone channel (`Ch 2`, bit-exact passthrough, zero bone bleed).
    pub air_right: Vec<f32>,
    /// Left bone-conduction channel (`Ch 3`, delayed, passively trimmed, safety-scaled, `<= -12 dBFS`).
    pub bone_left: Vec<f32>,
    /// Right bone-conduction channel (`Ch 4`, delayed, passively trimmed, safety-scaled, `<= -12 dBFS`).
    pub bone_right: Vec<f32>,
}

/// Deterministic air+bone phase-alignment router for hybrid bone-conduction headsets
/// (such as Shokz OpenRun Pro 2) over disjoint air (`Ch 1–2`) and bone (`Ch 3–4`) pairs.
///
/// Air channels pass through bit-for-bit unmodified (zero bleed from the bone stem).
/// The bone stem passes through an explicit fractional delay line, passive trim,
/// optional polarity inversion, the single physiological-safety scale point, and
/// the hard `-12 dBFS` tactile ceiling.
#[derive(Debug, Clone)]
pub struct ShokzBoneConductionRouter {
    sample_rate_hz: u32,
    config: BoneConductionRouteConfig,
    bone_trim_linear: f64,
    delay_samples: f64,
    safety_scale: f64,
    ring_l: Vec<f64>,
    ring_r: Vec<f64>,
    write_pos: usize,
}

impl ShokzBoneConductionRouter {
    /// Construct a validated air+bone phase router at `sample_rate_hz`.
    pub fn try_new(sample_rate_hz: u32, config: BoneConductionRouteConfig) -> Result<Self, String> {
        validate_sample_rate(sample_rate_hz)?;
        config.validate()?;
        let max_delay_samples =
            libm::ceil(MAX_BONE_CONDUCTION_DELAY_MS * 0.001 * f64::from(sample_rate_hz)) as usize
                + 4;
        let delay_samples = config.bone_delay_ms * 0.001 * f64::from(sample_rate_hz);
        let bone_trim_linear = libm::pow(10.0, config.bone_trim_db / 20.0);
        Ok(Self {
            sample_rate_hz,
            config,
            bone_trim_linear,
            delay_samples,
            safety_scale: 1.0,
            ring_l: vec![0.0; max_delay_samples],
            ring_r: vec![0.0; max_delay_samples],
            write_pos: 0,
        })
    }

    /// Return the configured sample rate in hertz.
    pub const fn sample_rate_hz(&self) -> u32 {
        self.sample_rate_hz
    }

    /// Return the active air+bone configuration.
    pub const fn config(&self) -> BoneConductionRouteConfig {
        self.config
    }

    /// Set the single physiological-safety scale factor in `[0.0, 1.0]` for the bone stem.
    pub fn set_safety_scale(&mut self, scale: f64) {
        self.safety_scale = clamp_unit(scale);
    }

    /// Return the active physiological-safety scale factor in `[0.0, 1.0]`.
    pub const fn safety_scale(&self) -> f64 {
        self.safety_scale
    }

    /// Reset delay-line histories to zero.
    pub fn reset(&mut self) {
        self.ring_l.fill(0.0);
        self.ring_r.fill(0.0);
        self.write_pos = 0;
    }

    /// Route stereo air (`air_l`, `air_r`) and stereo bone (`bone_l`, `bone_r`) inputs
    /// into disjoint 4-channel outputs `(out_air_l, out_air_r, out_bone_l, out_bone_r)`.
    ///
    /// Air channels are copied bit-for-bit without bleed from the bone stem.
    /// Bone channels are delayed, passively trimmed, optionally polarity-inverted,
    /// scaled by `safety_scale`, and bounded by the hard `-12 dBFS` ceiling.
    pub fn process_four_channel(
        &mut self,
        air_l: &[f32],
        air_r: &[f32],
        bone_l: &[f32],
        bone_r: &[f32],
    ) -> Result<FourChannelAirBoneOutput, String> {
        let n = air_l.len();
        if air_r.len() != n || bone_l.len() != n || bone_r.len() != n {
            return Err("all four air+bone channel buffers must have identical length".to_string());
        }
        let ring_len = self.ring_l.len();
        let delay_int = libm::floor(self.delay_samples) as usize;
        let frac = self.delay_samples - (delay_int as f64);
        let polarity = if self.config.invert_bone_polarity {
            -1.0
        } else {
            1.0
        };
        let gain = polarity * self.bone_trim_linear * self.safety_scale;

        let out_air_l = air_l.to_vec();
        let out_air_r = air_r.to_vec();
        let mut out_bone_l = Vec::with_capacity(n);
        let mut out_bone_r = Vec::with_capacity(n);

        for i in 0..n {
            let bl = if bone_l[i].is_finite() {
                f64::from(bone_l[i])
            } else {
                0.0
            };
            let br = if bone_r[i].is_finite() {
                f64::from(bone_r[i])
            } else {
                0.0
            };
            self.ring_l[self.write_pos] = bl;
            self.ring_r[self.write_pos] = br;

            let idx0 = (self.write_pos + ring_len - delay_int) % ring_len;
            let idx1 = (idx0 + ring_len - 1) % ring_len;
            let delayed_l = self.ring_l[idx0] * (1.0 - frac) + self.ring_l[idx1] * frac;
            let delayed_r = self.ring_r[idx0] * (1.0 - frac) + self.ring_r[idx1] * frac;

            out_bone_l.push(apply_tactile_ceiling_f32(delayed_l * gain));
            out_bone_r.push(apply_tactile_ceiling_f32(delayed_r * gain));

            self.write_pos = (self.write_pos + 1) % ring_len;
        }
        Ok(FourChannelAirBoneOutput {
            air_left: out_air_l,
            air_right: out_air_r,
            bone_left: out_bone_l,
            bone_right: out_bone_r,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sine_wave(sr: u32, freq_hz: f64, amp: f32, frames: usize) -> Vec<f32> {
        (0..frames)
            .map(|i| {
                let t = (i as f64) / f64::from(sr);
                (f64::from(amp) * libm::sin(TAU * freq_hz * t)) as f32
            })
            .collect()
    }

    fn rms(samples: &[f32]) -> f64 {
        let sum_sq: f64 = samples.iter().map(|&s| f64::from(s) * f64::from(s)).sum();
        libm::sqrt(sum_sq / (samples.len() as f64))
    }

    #[test]
    fn every_catalogue_profile_enforces_provenance_and_published_safety_envelope() {
        let profiles = all_tactile_transducer_profiles();
        assert_eq!(profiles.len(), 17);
        for p in &profiles {
            assert_eq!(p.profile_id, p.id.as_str());
            assert_eq!(
                serde_json::to_string(&p.id).unwrap(),
                format!("\"{}\"", p.id.as_str())
            );
            assert_eq!(
                serde_json::to_string(&p.default_weighting).unwrap(),
                format!("\"{}\"", p.default_weighting.as_str())
            );
            assert_eq!(TactileTransducerId::parse(p.profile_id).unwrap(), p.id);
            assert!(p.effective_min_hz >= 25.0);
            assert!(p.effective_max_hz <= 80.0);
            assert!(p.effective_min_hz < p.effective_max_hz);
            assert!(p.ceiling_dbfs <= -12.0);
            assert!((p.ceiling_gain - libm::pow(10.0, -12.0 / 20.0)).abs() < 1e-12);
            assert!(p.resonance_notch_gain_db <= 0.0);
            assert!(!p.primary_source.is_empty());

            for scalar in [
                p.published_min_hz,
                p.published_max_hz,
                p.resonance_hz,
                p.resonance_q,
                p.impedance_ohm,
                p.continuous_power_w,
                p.transducer_count,
                p.excursion_limit_mm,
                p.sensitivity_m_s2_per_fs,
                p.air_sensitivity_db,
                p.bone_sensitivity_db,
                p.air_bone_delay_delta_ms,
            ] {
                if scalar.provenance == ValueProvenance::Unknown {
                    assert!(scalar.value.is_none());
                    assert_eq!(scalar.source, SOURCE_UNPUBLISHED);
                } else {
                    assert!(scalar.value.is_some());
                    assert!(!scalar.source.is_empty());
                    assert_ne!(scalar.source, SOURCE_UNPUBLISHED);
                }
            }
        }

        // Verify explicitly unpublished vendors keep unknown specs and safe [25, 80] Hz clamping.
        let sensiks = tactile_transducer_profile(TactileTransducerId::SensiksPod);
        assert_eq!(
            sensiks.published_min_hz.provenance,
            ValueProvenance::Unknown
        );
        assert_eq!(
            sensiks.published_max_hz.provenance,
            ValueProvenance::Unknown
        );
        assert_eq!(sensiks.effective_min_hz, 25.0);
        assert_eq!(sensiks.effective_max_hz, 80.0);

        let freyja = tactile_transducer_profile(TactileTransducerId::RazerFreyja);
        assert_eq!(freyja.transducer_count.value, Some(6.0));
        assert_eq!(freyja.published_min_hz.provenance, ValueProvenance::Unknown);
        assert_eq!(freyja.resonance_hz.provenance, ValueProvenance::Unknown);
        assert_eq!(freyja.effective_min_hz, 25.0);
        assert_eq!(freyja.effective_max_hz, 80.0);

        // Verify Dayton published in-band resonances get passive notches, while ButtKicker LFE 9 Hz is below 25 Hz.
        let bst1 = tactile_transducer_profile(TactileTransducerId::DaytonBst1);
        assert_eq!(bst1.resonance_notch_hz, Some(30.0));
        assert_eq!(bst1.resonance_notch_gain_db, -3.0);

        let tt25 = tactile_transducer_profile(TactileTransducerId::DaytonTt25_8);
        assert_eq!(tt25.resonance_notch_hz, Some(40.0));
        assert_eq!(tt25.resonance_notch_gain_db, -3.0);

        let lfe = tactile_transducer_profile(TactileTransducerId::ButtKickerLfe);
        assert_eq!(lfe.resonance_hz.value, Some(9.0));
        assert_eq!(lfe.resonance_notch_hz, None);
        assert_eq!(lfe.resonance_notch_gain_db, 0.0);

        let shokz = tactile_transducer_profile(TactileTransducerId::ShokzOpenRunPro2);
        assert!(shokz.supports_air_bone_routing);
        assert_eq!(shokz.air_sensitivity_db.value, Some(96.0));
        assert_eq!(shokz.bone_sensitivity_db.value, Some(101.3));
        assert_eq!(
            shokz.air_bone_delay_delta_ms.provenance,
            ValueProvenance::Unknown
        );
    }

    #[test]
    fn iso_2631_and_iso_5349_weighting_curves_match_normative_reference_tables() {
        let sr = 48_000_u32;
        let wk = VibrationDoseTracker::try_new(
            sr,
            VibrationDoseConfig::uncalibrated(VibrationWeighting::Iso2631Wk),
        )
        .unwrap();
        // ISO 2631-1:1997 Table 3 reference values for W_k at 1/3-octave nominal bands.
        for (freq_hz, expected) in [
            (1.0, 0.482),
            (5.0, 1.039),
            (8.0, 1.036),
            (25.0, 0.513),
            (40.0, 0.314),
            (80.0, 0.132),
        ] {
            let got = wk.weighting_magnitude_at(freq_hz);
            let rel_err = (got - expected).abs() / expected;
            assert!(
                rel_err < 0.025,
                "W_k({freq_hz} Hz) = {got:.4}, expected {expected:.4} (rel err {rel_err:.4})"
            );
        }

        let wd = VibrationDoseTracker::try_new(
            sr,
            VibrationDoseConfig::uncalibrated(VibrationWeighting::Iso2631Wd),
        )
        .unwrap();
        // ISO 2631-1:1997 Table 3 reference values for W_d.
        for (freq_hz, expected) in [(1.0, 1.011), (2.0, 0.890), (8.0, 0.253), (40.0, 0.049)] {
            let got = wd.weighting_magnitude_at(freq_hz);
            let rel_err = (got - expected).abs() / expected;
            assert!(
                rel_err < 0.03,
                "W_d({freq_hz} Hz) = {got:.4}, expected {expected:.4} (rel err {rel_err:.4})"
            );
        }

        let wh = VibrationDoseTracker::try_new(
            sr,
            VibrationDoseConfig::uncalibrated(VibrationWeighting::Iso5349Wh),
        )
        .unwrap();
        // ISO 5349-1:2001 Table A.2 reference values for W_h at exact 1/3-octave centre frequencies (10^(n/10)).
        for (freq_hz, expected) in [
            (12.589, 0.958),
            (15.849, 0.896),
            (39.811, 0.411),
            (79.433, 0.202),
        ] {
            let got = wh.weighting_magnitude_at(freq_hz);
            let rel_err = (got - expected).abs() / expected;
            assert!(
                rel_err < 0.025,
                "W_h({freq_hz} Hz) = {got:.4}, expected {expected:.4} (rel err {rel_err:.4})"
            );
        }
    }

    #[test]
    fn shaper_enforces_somatic_screen_25_80hz_passband_notch_ceiling_and_monotonic_safety_scale() {
        let sr = 48_000_u32;
        // Incomplete somatic screen fails closed.
        assert!(
            TactileProfileShaper::try_new(
                TactileTransducerId::DaytonBst1,
                sr,
                SomaticScreenConfirmation::default(),
                None
            )
            .is_err()
        );

        // Out-of-band 10 Hz (infrasonic) and 240 Hz (audible) are heavily attenuated vs 50 Hz in-band.
        let mut s_low = TactileProfileShaper::try_new(
            TactileTransducerId::WoojerVest4,
            sr,
            SomaticScreenConfirmation::complete(),
            None,
        )
        .unwrap();
        s_low.set_user_level(1.0);
        let out_10 = s_low.process_block(&sine_wave(sr, 10.0, 1.0, sr as usize));

        let mut s_mid = TactileProfileShaper::try_new(
            TactileTransducerId::WoojerVest4,
            sr,
            SomaticScreenConfirmation::complete(),
            None,
        )
        .unwrap();
        s_mid.set_user_level(1.0);
        let out_50 = s_mid.process_block(&sine_wave(sr, 50.0, 1.0, sr as usize));

        let mut s_hi = TactileProfileShaper::try_new(
            TactileTransducerId::WoojerVest4,
            sr,
            SomaticScreenConfirmation::complete(),
            None,
        )
        .unwrap();
        s_hi.set_user_level(1.0);
        let out_240 = s_hi.process_block(&sine_wave(sr, 240.0, 1.0, sr as usize));

        let r10 = rms(&out_10[sr as usize / 2..]);
        let r50 = rms(&out_50[sr as usize / 2..]);
        let r240 = rms(&out_240[sr as usize / 2..]);
        assert!(r50 > 0.12);
        assert!(
            r10 < r50 * 0.25,
            "10 Hz rms {r10} not attenuated vs 50 Hz {r50}"
        );
        assert!(
            r240 < r50 * 0.05,
            "240 Hz rms {r240} not attenuated vs 50 Hz {r50}"
        );

        // Hard -12 dBFS ceiling holds even under +12 dBFS overdrive.
        let hot = sine_wave(sr, 50.0, 4.0, sr as usize / 2);
        let mut s_hot = TactileProfileShaper::try_new(
            TactileTransducerId::ButtKickerLfe,
            sr,
            SomaticScreenConfirmation::complete(),
            None,
        )
        .unwrap();
        s_hot.set_user_level(1.0);
        let out_hot = s_hot.process_block(&hot);
        let peak = out_hot.iter().fold(0.0_f32, |m, &x| m.max(x.abs()));
        assert!(
            f64::from(peak) <= libm::pow(10.0, -12.0 / 20.0) + 1e-6,
            "hard -12 dBFS ceiling exceeded: peak={peak}"
        );

        // Dayton BST-1 passive 30 Hz notch attenuates 30 Hz relative to GenericBounded25To80Hz by ~3 dB.
        let wave_30 = sine_wave(sr, 30.0, 0.8, sr as usize);
        let mut s_gen = TactileProfileShaper::try_new(
            TactileTransducerId::GenericBounded25To80Hz,
            sr,
            SomaticScreenConfirmation::complete(),
            None,
        )
        .unwrap();
        let mut s_bst = TactileProfileShaper::try_new(
            TactileTransducerId::DaytonBst1,
            sr,
            SomaticScreenConfirmation::complete(),
            None,
        )
        .unwrap();
        let r_gen = rms(&s_gen.process_block(&wave_30)[sr as usize / 2..]);
        let r_bst = rms(&s_bst.process_block(&wave_30)[sr as usize / 2..]);
        let ratio_db = 20.0 * libm::log10(r_bst / r_gen);
        assert!(
            (-3.4..=-2.6).contains(&ratio_db),
            "BST-1 30 Hz notch depth was {ratio_db:.2} dB, expected ~-3.0 dB"
        );

        // Single physiological-safety scale point: strictly monotonic downward, 0 -> exact silence.
        let wave_40 = sine_wave(sr, 40.0, 0.8, sr as usize / 2);
        let mut prev_rms = f64::INFINITY;
        for scale in [1.0, 0.6, 0.25, 0.0, f64::NAN] {
            let mut shaper = TactileProfileShaper::try_new(
                TactileTransducerId::SubpacX1,
                sr,
                SomaticScreenConfirmation::complete(),
                None,
            )
            .unwrap();
            shaper.set_user_level(0.9);
            shaper.set_safety_scale(scale);
            let out = shaper.process_block(&wave_40);
            let cur_rms = rms(&out[sr as usize / 4..]);
            assert!(cur_rms <= prev_rms + 1e-12);
            if scale == 0.0 || !scale.is_finite() {
                assert_eq!(cur_rms, 0.0);
            }
            prev_rms = cur_rms;
        }
    }

    #[test]
    fn vibration_dose_taper_is_monotonically_decreasing_and_honest_about_calibration() {
        let sr = 48_000_u32;
        // Uncalibrated mode MUST leave estimated_a8_m_s2 and estimated_vdv_m_s175 as None.
        let mut uncal = TactileProfileShaper::try_new(
            TactileTransducerId::WoojerMat,
            sr,
            SomaticScreenConfirmation::complete(),
            Some(VibrationDoseConfig {
                weighting: VibrationWeighting::Iso2631Wk,
                calibration_m_s2_per_fs: None,
                proxy_eav_a8_fs: 0.0002,
                proxy_elv_a8_fs: 0.0005,
            }),
        )
        .unwrap();
        uncal.set_user_level(1.0);
        let block = sine_wave(sr, 40.0, 1.0, sr as usize / 4);
        let mut prev_taper = 1.0_f64;
        for _ in 0..8 {
            let _ = uncal.process_block(&block);
            let snap = uncal.dose_snapshot();
            assert_eq!(snap.estimated_a8_m_s2, None);
            assert_eq!(snap.estimated_vdv_m_s175, None);
            assert_eq!(snap.authority, ISO_2631_PROXY_AUTHORITY);
            assert!(snap.dose_taper_gain <= prev_taper + 1e-12);
            prev_taper = snap.dose_taper_gain;
        }
        assert!(
            prev_taper < 1.0,
            "dose taper should have engaged under accelerated proxy thresholds"
        );

        // Calibrated mode reports physical A(8) and VDV and tapers smoothly toward 0 at ELV.
        let mut cal = TactileProfileShaper::try_new(
            TactileTransducerId::DaytonTt25_8,
            sr,
            SomaticScreenConfirmation::complete(),
            Some(VibrationDoseConfig::calibrated(
                VibrationWeighting::Iso2631Wk,
                2_500.0,
            )),
        )
        .unwrap();
        cal.set_user_level(1.0);
        for _ in 0..10 {
            let _ = cal.process_block(&block);
        }
        let cal_snap = cal.dose_snapshot();
        assert!(cal_snap.estimated_a8_m_s2.unwrap() > ISO_2631_EAV_A8_M_S2);
        assert!(cal_snap.estimated_vdv_m_s175.unwrap() > 0.0);
        assert_eq!(cal_snap.authority, ISO_2631_CALIBRATED_AUTHORITY);
        assert!(cal_snap.dose_taper_gain < 1.0);
    }

    #[test]
    fn shokz_bone_conduction_router_preserves_bit_exact_air_and_applies_delay_trim_and_ceiling() {
        let sr = 48_000_u32;
        assert!(
            ShokzBoneConductionRouter::try_new(
                sr,
                BoneConductionRouteConfig {
                    bone_delay_ms: -1.0,
                    ..Default::default()
                }
            )
            .is_err()
        );
        assert!(
            ShokzBoneConductionRouter::try_new(
                sr,
                BoneConductionRouteConfig {
                    bone_trim_db: 1.0,
                    ..Default::default()
                }
            )
            .is_err()
        );

        let mut router = ShokzBoneConductionRouter::try_new(
            sr,
            BoneConductionRouteConfig {
                bone_delay_ms: 1.0, // exact 48 samples at 48 kHz
                bone_trim_db: -6.0,
                invert_bone_polarity: true,
            },
        )
        .unwrap();
        let air_l = sine_wave(sr, 200.0, 0.4, 256);
        let air_r = sine_wave(sr, 210.0, 0.4, 256);
        let mut bone = vec![0.0_f32; 256];
        bone[10] = 0.2;
        let out = router
            .process_four_channel(&air_l, &air_r, &bone, &bone)
            .unwrap();
        // Bit-exact zero bleed into air channels.
        assert_eq!(out.air_left, air_l);
        assert_eq!(out.air_right, air_r);
        // Bone impulse appears at 10 + 48 = 58, polarity-inverted and trimmed by -6 dB.
        assert_eq!(out.bone_left[10], 0.0);
        let expected = -(0.2 * libm::pow(10.0, -6.0 / 20.0)) as f32;
        assert!((out.bone_left[58] - expected).abs() < 1e-6);
        assert_eq!(out.bone_left, out.bone_right);

        // Safety scale 0 silences bone while keeping air bit-exact.
        router.reset();
        router.set_safety_scale(0.0);
        let out2 = router
            .process_four_channel(&air_l, &air_r, &bone, &bone)
            .unwrap();
        assert_eq!(out2.air_left, air_l);
        assert_eq!(out2.air_right, air_r);
        assert!(out2.bone_left.iter().all(|&s| s == 0.0));
        assert!(out2.bone_right.iter().all(|&s| s == 0.0));
    }

    #[test]
    fn identifiers_parse_their_aliases_and_refuse_unknown_names() {
        for (text, weighting, source) in [
            (
                "iso_2631_wk",
                VibrationWeighting::Iso2631Wk,
                SOURCE_ISO_2631_1,
            ),
            (" WK ", VibrationWeighting::Iso2631Wk, SOURCE_ISO_2631_1),
            (
                "iso_2631_wd",
                VibrationWeighting::Iso2631Wd,
                SOURCE_ISO_2631_1,
            ),
            ("wd", VibrationWeighting::Iso2631Wd, SOURCE_ISO_2631_1),
            (
                "iso_5349_wh",
                VibrationWeighting::Iso5349Wh,
                SOURCE_ISO_5349_1,
            ),
            ("Wh", VibrationWeighting::Iso5349Wh, SOURCE_ISO_5349_1),
        ] {
            let parsed = VibrationWeighting::parse(text).unwrap();
            assert_eq!(parsed, weighting);
            assert_eq!(
                VibrationWeighting::parse(parsed.as_str()).unwrap(),
                weighting
            );
            assert_eq!(parsed.source(), source);
        }
        assert!(
            VibrationWeighting::parse("w_x")
                .unwrap_err()
                .contains("'w_x'")
        );
        for profile in all_tactile_transducer_profiles() {
            assert_eq!(
                TactileTransducerId::parse(profile.profile_id).unwrap(),
                profile.id
            );
            assert_eq!(
                TactileTransducerId::parse(profile.id.as_str()).unwrap(),
                profile.id
            );
        }
        assert!(
            TactileTransducerId::parse("acme_shaker")
                .unwrap_err()
                .contains("'acme_shaker'")
        );
        let normative = ProvenanceScalar::normative(0.5, "m/s2", SOURCE_ISO_2631_1);
        assert_eq!(normative.value, Some(0.5));
        assert_eq!(normative.provenance, ValueProvenance::NormativeStandard);
        assert_eq!(normative.source, SOURCE_ISO_2631_1);
    }

    #[test]
    fn the_catalogue_serialises_whole_and_by_profile() {
        let all: serde_json::Value =
            serde_json::from_str(&all_tactile_transducer_profiles_json().unwrap()).unwrap();
        assert_eq!(all.as_array().map(Vec::len), Some(17));
        let one: serde_json::Value = serde_json::from_str(
            &tactile_transducer_profile_json(TactileTransducerId::ShokzOpenRunPro2).unwrap(),
        )
        .unwrap();
        assert_eq!(one["profile_id"], "shokz_openrun_pro_2");
    }

    #[test]
    fn every_missing_screen_item_and_invalid_setting_is_refused() {
        let complete = SomaticScreenConfirmation::complete();
        for screen in [
            SomaticScreenConfirmation {
                no_pacemaker_or_implant: false,
                ..complete
            },
            SomaticScreenConfirmation {
                no_acute_thrombosis: false,
                ..complete
            },
            SomaticScreenConfirmation {
                not_pregnant: false,
                ..complete
            },
            SomaticScreenConfirmation {
                intact_contact_skin: false,
                ..complete
            },
        ] {
            assert!(screen.require_complete().is_err());
            assert!(
                TactileProfileShaper::try_new(TactileTransducerId::WoojerMat, 48_000, screen, None)
                    .is_err()
            );
        }
        let id = TactileTransducerId::WoojerMat;
        assert!(TactileProfileShaper::try_new(id, 1_000, complete, None).is_err());
        let bad_dose = VibrationDoseConfig::calibrated(VibrationWeighting::Iso2631Wk, -1.0);
        assert!(TactileProfileShaper::try_new(id, 48_000, complete, Some(bad_dose)).is_err());
        let wk = VibrationWeighting::Iso2631Wk;
        for config in [
            VibrationDoseConfig::calibrated(wk, f64::NAN),
            VibrationDoseConfig::calibrated(wk, 0.0),
            VibrationDoseConfig {
                proxy_eav_a8_fs: f64::INFINITY,
                ..VibrationDoseConfig::uncalibrated(wk)
            },
            VibrationDoseConfig {
                proxy_elv_a8_fs: f64::NAN,
                ..VibrationDoseConfig::uncalibrated(wk)
            },
            VibrationDoseConfig {
                proxy_eav_a8_fs: 0.0,
                ..VibrationDoseConfig::uncalibrated(wk)
            },
            VibrationDoseConfig {
                proxy_elv_a8_fs: 0.01,
                ..VibrationDoseConfig::uncalibrated(wk)
            },
        ] {
            assert!(config.validate().is_err(), "{config:?}");
        }
        for config in [
            BoneConductionRouteConfig {
                bone_delay_ms: f64::NAN,
                ..BoneConductionRouteConfig::default()
            },
            BoneConductionRouteConfig {
                bone_delay_ms: -1.0,
                ..BoneConductionRouteConfig::default()
            },
            BoneConductionRouteConfig {
                bone_delay_ms: 21.0,
                ..BoneConductionRouteConfig::default()
            },
            BoneConductionRouteConfig {
                bone_trim_db: f64::NAN,
                ..BoneConductionRouteConfig::default()
            },
            BoneConductionRouteConfig {
                bone_trim_db: 1.0,
                ..BoneConductionRouteConfig::default()
            },
            BoneConductionRouteConfig {
                bone_trim_db: -25.0,
                ..BoneConductionRouteConfig::default()
            },
        ] {
            assert!(config.validate().is_err(), "{config:?}");
            assert!(ShokzBoneConductionRouter::try_new(48_000, config).is_err());
        }
        assert!(
            ShokzBoneConductionRouter::try_new(1_000, BoneConductionRouteConfig::default())
                .is_err()
        );
    }

    #[test]
    fn the_shaper_reports_its_state_resets_and_silences_non_finite_input() {
        let id = TactileTransducerId::DaytonBst1;
        let mut shaper =
            TactileProfileShaper::try_new(id, 48_000, SomaticScreenConfirmation::complete(), None)
                .unwrap();
        assert_eq!(shaper.profile().id, id);
        assert_eq!(shaper.sample_rate_hz(), 48_000);
        shaper.set_user_level(0.5);
        shaper.set_safety_scale(0.25);
        assert_eq!(shaper.user_level(), 0.5);
        assert_eq!(shaper.safety_scale(), 0.25);
        assert_eq!(shaper.process_sample(f32::NAN), 0.0);
        let out = shaper.process_block(&sine_wave(48_000, 40.0, 0.25, 4_800));
        assert!(out.iter().any(|&s| s != 0.0));
        let snapshot: serde_json::Value =
            serde_json::from_str(&shaper.dose_snapshot_json().unwrap()).unwrap();
        assert_eq!(snapshot["frames_processed"], 4_801);
        let calibrated = VibrationDoseConfig::calibrated(VibrationWeighting::Iso5349Wh, 3.0);
        shaper.set_dose_config(calibrated).unwrap();
        assert_eq!(shaper.dose_snapshot().frames_processed, 0);
        assert!(
            shaper
                .set_dose_config(VibrationDoseConfig::calibrated(
                    VibrationWeighting::Iso5349Wh,
                    -3.0
                ))
                .is_err()
        );
        shaper.process_block(&sine_wave(48_000, 40.0, 0.25, 480));
        shaper.reset();
        assert_eq!(shaper.dose_snapshot().frames_processed, 0);
        assert_eq!(shaper.process_sample(0.0), 0.0);
    }

    #[test]
    fn the_dose_tracker_covers_empty_calibrated_reset_and_limit_states() {
        let wh = VibrationWeighting::Iso5349Wh;
        let mut tracker =
            VibrationDoseTracker::try_new(48_000, VibrationDoseConfig::calibrated(wh, 3.0))
                .unwrap();
        let empty = tracker.snapshot();
        assert_eq!((empty.weighted_rms_fs, empty.weighted_a8_fs), (0.0, 0.0));
        assert_eq!(empty.estimated_vdv_m_s175, Some(0.0));
        assert_eq!(empty.authority, ISO_5349_CALIBRATED_AUTHORITY);
        assert_eq!(empty.status, VibrationDoseStatus::Nominal);
        tracker.ingest_sample(f32::NAN);
        let after = tracker.ingest_slice(&sine_wave(48_000, 40.0, 0.25, 480));
        assert_eq!(after.frames_processed, 481);
        tracker.reset();
        assert_eq!(tracker.snapshot().frames_processed, 0);
        let strict = VibrationDoseConfig {
            proxy_eav_a8_fs: 1e-6,
            proxy_elv_a8_fs: 2e-6,
            ..VibrationDoseConfig::uncalibrated(VibrationWeighting::Iso2631Wd)
        };
        let mut limited = VibrationDoseTracker::try_new(48_000, strict).unwrap();
        let snapshot = limited.ingest_slice(&sine_wave(48_000, 40.0, 0.25, 48_000));
        assert_eq!(snapshot.status, VibrationDoseStatus::LimitReached);
        assert_eq!(snapshot.dose_taper_gain, 0.0);
        assert_eq!(compute_monotonic_dose_taper(f64::NAN, 0.5, 1.15), 0.0);
        assert_eq!(compute_monotonic_dose_taper(0.6, f64::INFINITY, 1.15), 0.0);
        assert_eq!(compute_monotonic_dose_taper(0.6, 0.5, f64::NAN), 0.0);
        assert_eq!(compute_monotonic_dose_taper(0.6, 1.15, 0.5), 0.0);
        assert_eq!(compute_monotonic_dose_taper(2.0, 0.5, 1.15), 0.0);
        assert_eq!(apply_tactile_ceiling_f32(f64::NAN), 0.0);
    }

    #[test]
    fn the_router_reports_state_refuses_ragged_buffers_and_keeps_bone_polarity() {
        let mut router =
            ShokzBoneConductionRouter::try_new(48_000, BoneConductionRouteConfig::default())
                .unwrap();
        assert_eq!(router.sample_rate_hz(), 48_000);
        assert_eq!(router.config(), BoneConductionRouteConfig::default());
        router.set_safety_scale(0.5);
        assert_eq!(router.safety_scale(), 0.5);
        let four = [0.1_f32; 4];
        let three = [0.1_f32; 3];
        for (air_r, bone_l, bone_r) in [
            (&three[..], &four[..], &four[..]),
            (&four[..], &three[..], &four[..]),
            (&four[..], &four[..], &three[..]),
        ] {
            assert!(
                router
                    .process_four_channel(&four, air_r, bone_l, bone_r)
                    .is_err()
            );
        }
        let bone = [0.2_f32, f32::NAN, f32::INFINITY, 0.2];
        let out = router
            .process_four_channel(&four, &four, &bone, &bone)
            .unwrap();
        assert_eq!(out.bone_left[0], 0.1);
        assert_eq!((out.bone_left[1], out.bone_right[2]), (0.0, 0.0));
        assert_eq!(out.air_left, four.to_vec());
        router.reset();
        let again = router
            .process_four_channel(&four, &four, &bone, &bone)
            .unwrap();
        assert_eq!(again.bone_right, out.bone_right);
    }
}
