// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Source values for the tactile transducer catalogue

//! Source values for the tactile transducer catalogue.

use super::{
    ProvenanceScalar, SOURCE_FLUCTARA_SAFETY, TACTILE_MAX_HZ, TACTILE_MIN_HZ, VibrationWeighting,
};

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

/// Hardware data before applying the common band, notch and ceiling policy.
pub(super) struct Specification {
    pub(super) manufacturer: &'static str,
    pub(super) model: &'static str,
    pub(super) modality_id: &'static str,
    pub(super) default_weighting: VibrationWeighting,
    pub(super) supports_air_bone_routing: bool,
    pub(super) published_min_hz: ProvenanceScalar,
    pub(super) published_max_hz: ProvenanceScalar,
    pub(super) resonance_hz: ProvenanceScalar,
    pub(super) impedance_ohm: ProvenanceScalar,
    pub(super) continuous_power_w: ProvenanceScalar,
    pub(super) transducer_count: ProvenanceScalar,
    pub(super) air_sensitivity_db: ProvenanceScalar,
    pub(super) bone_sensitivity_db: ProvenanceScalar,
    pub(super) primary_source: &'static str,
}

pub(super) const GENERIC_BOUNDED_25_TO_80_HZ: Specification = Specification {
    manufacturer: "Generic",
    model: "Bounded 25–80 Hz Tactile Transducer",
    modality_id: "tactile_local",
    default_weighting: VibrationWeighting::Iso2631Wk,
    supports_air_bone_routing: false,
    published_min_hz: ProvenanceScalar::safety_envelope(TACTILE_MIN_HZ, "Hz"),
    published_max_hz: ProvenanceScalar::safety_envelope(TACTILE_MAX_HZ, "Hz"),
    resonance_hz: ProvenanceScalar::unknown("Hz"),
    impedance_ohm: ProvenanceScalar::unknown("ohm"),
    continuous_power_w: ProvenanceScalar::unknown("W"),
    transducer_count: ProvenanceScalar::unknown("count"),
    air_sensitivity_db: ProvenanceScalar::unknown("dB"),
    bone_sensitivity_db: ProvenanceScalar::unknown("dB"),
    primary_source: SOURCE_FLUCTARA_SAFETY,
};

pub(super) const WOOJER_STRAP_4: Specification = Specification {
    manufacturer: "Woojer",
    model: "Strap 4",
    modality_id: "tactile_local",
    default_weighting: VibrationWeighting::Iso2631Wk,
    supports_air_bone_routing: false,
    published_min_hz: ProvenanceScalar::published(1.0, "Hz", SOURCE_WOOJER_STRAP_4),
    published_max_hz: ProvenanceScalar::published(250.0, "Hz", SOURCE_WOOJER_STRAP_4),
    resonance_hz: ProvenanceScalar::unknown("Hz"),
    impedance_ohm: ProvenanceScalar::unknown("ohm"),
    continuous_power_w: ProvenanceScalar::unknown("W"),
    transducer_count: ProvenanceScalar::published(1.0, "count", SOURCE_WOOJER_STRAP_4),
    air_sensitivity_db: ProvenanceScalar::unknown("dB"),
    bone_sensitivity_db: ProvenanceScalar::unknown("dB"),
    primary_source: SOURCE_WOOJER_STRAP_4,
};

pub(super) const WOOJER_VEST_4: Specification = Specification {
    manufacturer: "Woojer",
    model: "Vest 4",
    modality_id: "vibration_whole_body",
    default_weighting: VibrationWeighting::Iso2631Wk,
    supports_air_bone_routing: false,
    published_min_hz: ProvenanceScalar::published(1.0, "Hz", SOURCE_WOOJER_VEST_4),
    published_max_hz: ProvenanceScalar::published(250.0, "Hz", SOURCE_WOOJER_VEST_4),
    resonance_hz: ProvenanceScalar::unknown("Hz"),
    impedance_ohm: ProvenanceScalar::unknown("ohm"),
    continuous_power_w: ProvenanceScalar::unknown("W"),
    transducer_count: ProvenanceScalar::published(6.0, "count", SOURCE_WOOJER_VEST_4),
    air_sensitivity_db: ProvenanceScalar::unknown("dB"),
    bone_sensitivity_db: ProvenanceScalar::unknown("dB"),
    primary_source: SOURCE_WOOJER_VEST_4,
};

pub(super) const WOOJER_MAT: Specification = Specification {
    manufacturer: "Woojer",
    model: "Mat",
    modality_id: "vibration_whole_body",
    default_weighting: VibrationWeighting::Iso2631Wk,
    supports_air_bone_routing: false,
    published_min_hz: ProvenanceScalar::published(1.0, "Hz", SOURCE_WOOJER_MAT),
    published_max_hz: ProvenanceScalar::published(250.0, "Hz", SOURCE_WOOJER_MAT),
    resonance_hz: ProvenanceScalar::unknown("Hz"),
    impedance_ohm: ProvenanceScalar::published(11.0, "ohm", SOURCE_WOOJER_MAT),
    continuous_power_w: ProvenanceScalar::unknown("W"),
    transducer_count: ProvenanceScalar::published(6.0, "count", SOURCE_WOOJER_MAT),
    air_sensitivity_db: ProvenanceScalar::unknown("dB"),
    bone_sensitivity_db: ProvenanceScalar::unknown("dB"),
    primary_source: SOURCE_WOOJER_MAT,
};

pub(super) const SUBPAC_X1: Specification = Specification {
    manufacturer: "SUBPAC",
    model: "X1",
    modality_id: "vibration_whole_body",
    default_weighting: VibrationWeighting::Iso2631Wk,
    supports_air_bone_routing: false,
    published_min_hz: ProvenanceScalar::published(1.0, "Hz", SOURCE_SUBPAC_X1),
    published_max_hz: ProvenanceScalar::published(250.0, "Hz", SOURCE_SUBPAC_X1),
    resonance_hz: ProvenanceScalar::unknown("Hz"),
    impedance_ohm: ProvenanceScalar::unknown("ohm"),
    continuous_power_w: ProvenanceScalar::unknown("W"),
    transducer_count: ProvenanceScalar::unknown("count"),
    air_sensitivity_db: ProvenanceScalar::unknown("dB"),
    bone_sensitivity_db: ProvenanceScalar::unknown("dB"),
    primary_source: SOURCE_SUBPAC_X1,
};

pub(super) const DAYTON_BST1: Specification = Specification {
    manufacturer: "Dayton Audio",
    model: "BST-1",
    modality_id: "vibration_whole_body",
    default_weighting: VibrationWeighting::Iso2631Wk,
    supports_air_bone_routing: false,
    published_min_hz: ProvenanceScalar::published(10.0, "Hz", SOURCE_DAYTON_BST1),
    published_max_hz: ProvenanceScalar::published(80.0, "Hz", SOURCE_DAYTON_BST1),
    resonance_hz: ProvenanceScalar::published(30.0, "Hz", SOURCE_DAYTON_BST1),
    impedance_ohm: ProvenanceScalar::published(4.0, "ohm", SOURCE_DAYTON_BST1),
    continuous_power_w: ProvenanceScalar::published(50.0, "W", SOURCE_DAYTON_BST1),
    transducer_count: ProvenanceScalar::published(1.0, "count", SOURCE_DAYTON_BST1),
    air_sensitivity_db: ProvenanceScalar::unknown("dB"),
    bone_sensitivity_db: ProvenanceScalar::unknown("dB"),
    primary_source: SOURCE_DAYTON_BST1,
};

pub(super) const DAYTON_TT25_8: Specification = Specification {
    manufacturer: "Dayton Audio",
    model: "TT25-8 Puck",
    modality_id: "vibration_whole_body",
    default_weighting: VibrationWeighting::Iso2631Wk,
    supports_air_bone_routing: false,
    published_min_hz: ProvenanceScalar::published(20.0, "Hz", SOURCE_DAYTON_TT25_8),
    published_max_hz: ProvenanceScalar::published(80.0, "Hz", SOURCE_DAYTON_TT25_8),
    resonance_hz: ProvenanceScalar::published(40.0, "Hz", SOURCE_DAYTON_TT25_8),
    impedance_ohm: ProvenanceScalar::published(8.0, "ohm", SOURCE_DAYTON_TT25_8),
    continuous_power_w: ProvenanceScalar::published(15.0, "W", SOURCE_DAYTON_TT25_8),
    transducer_count: ProvenanceScalar::published(1.0, "count", SOURCE_DAYTON_TT25_8),
    air_sensitivity_db: ProvenanceScalar::unknown("dB"),
    bone_sensitivity_db: ProvenanceScalar::unknown("dB"),
    primary_source: SOURCE_DAYTON_TT25_8,
};

pub(super) const DAYTON_TT25_16: Specification = Specification {
    manufacturer: "Dayton Audio",
    model: "TT25-16 Puck",
    modality_id: "vibration_whole_body",
    default_weighting: VibrationWeighting::Iso2631Wk,
    supports_air_bone_routing: false,
    published_min_hz: ProvenanceScalar::published(20.0, "Hz", SOURCE_DAYTON_TT25_16),
    published_max_hz: ProvenanceScalar::published(80.0, "Hz", SOURCE_DAYTON_TT25_16),
    resonance_hz: ProvenanceScalar::published(40.0, "Hz", SOURCE_DAYTON_TT25_16),
    impedance_ohm: ProvenanceScalar::published(16.0, "ohm", SOURCE_DAYTON_TT25_16),
    continuous_power_w: ProvenanceScalar::published(15.0, "W", SOURCE_DAYTON_TT25_16),
    transducer_count: ProvenanceScalar::published(1.0, "count", SOURCE_DAYTON_TT25_16),
    air_sensitivity_db: ProvenanceScalar::unknown("dB"),
    bone_sensitivity_db: ProvenanceScalar::unknown("dB"),
    primary_source: SOURCE_DAYTON_TT25_16,
};

pub(super) const CLARK_TST209: Specification = Specification {
    manufacturer: "Clark Synthesis",
    model: "TST209",
    modality_id: "vibration_whole_body",
    default_weighting: VibrationWeighting::Iso2631Wk,
    supports_air_bone_routing: false,
    published_min_hz: ProvenanceScalar::published(15.0, "Hz", SOURCE_CLARK_TST209),
    published_max_hz: ProvenanceScalar::published(800.0, "Hz", SOURCE_CLARK_TST209),
    resonance_hz: ProvenanceScalar::unknown("Hz"),
    impedance_ohm: ProvenanceScalar::published(4.0, "ohm", SOURCE_CLARK_TST209),
    continuous_power_w: ProvenanceScalar::published(100.0, "W", SOURCE_CLARK_TST209),
    transducer_count: ProvenanceScalar::published(1.0, "count", SOURCE_CLARK_TST209),
    air_sensitivity_db: ProvenanceScalar::unknown("dB"),
    bone_sensitivity_db: ProvenanceScalar::unknown("dB"),
    primary_source: SOURCE_CLARK_TST209,
};

pub(super) const CLARK_TST239: Specification = Specification {
    manufacturer: "Clark Synthesis",
    model: "TST239 Silver",
    modality_id: "vibration_whole_body",
    default_weighting: VibrationWeighting::Iso2631Wk,
    supports_air_bone_routing: false,
    published_min_hz: ProvenanceScalar::published(15.0, "Hz", SOURCE_CLARK_TST239),
    published_max_hz: ProvenanceScalar::published(17_000.0, "Hz", SOURCE_CLARK_TST239),
    resonance_hz: ProvenanceScalar::unknown("Hz"),
    impedance_ohm: ProvenanceScalar::published(4.0, "ohm", SOURCE_CLARK_TST239),
    continuous_power_w: ProvenanceScalar::published(100.0, "W", SOURCE_CLARK_TST239),
    transducer_count: ProvenanceScalar::published(1.0, "count", SOURCE_CLARK_TST239),
    air_sensitivity_db: ProvenanceScalar::unknown("dB"),
    bone_sensitivity_db: ProvenanceScalar::unknown("dB"),
    primary_source: SOURCE_CLARK_TST239,
};

pub(super) const CLARK_TST429: Specification = Specification {
    manufacturer: "Clark Synthesis",
    model: "TST429 Platinum",
    modality_id: "vibration_whole_body",
    default_weighting: VibrationWeighting::Iso2631Wk,
    supports_air_bone_routing: false,
    published_min_hz: ProvenanceScalar::published(5.0, "Hz", SOURCE_CLARK_TST429),
    published_max_hz: ProvenanceScalar::published(17_000.0, "Hz", SOURCE_CLARK_TST429),
    resonance_hz: ProvenanceScalar::unknown("Hz"),
    impedance_ohm: ProvenanceScalar::published(4.0, "ohm", SOURCE_CLARK_TST429),
    continuous_power_w: ProvenanceScalar::published(135.0, "W", SOURCE_CLARK_TST429),
    transducer_count: ProvenanceScalar::published(1.0, "count", SOURCE_CLARK_TST429),
    air_sensitivity_db: ProvenanceScalar::unknown("dB"),
    bone_sensitivity_db: ProvenanceScalar::unknown("dB"),
    primary_source: SOURCE_CLARK_TST429,
};

pub(super) const BUTTKICKER_LFE: Specification = Specification {
    manufacturer: "ButtKicker",
    model: "LFE",
    modality_id: "vibration_whole_body",
    default_weighting: VibrationWeighting::Iso2631Wk,
    supports_air_bone_routing: false,
    published_min_hz: ProvenanceScalar::published(5.0, "Hz", SOURCE_BUTTKICKER_LFE),
    published_max_hz: ProvenanceScalar::published(200.0, "Hz", SOURCE_BUTTKICKER_LFE),
    resonance_hz: ProvenanceScalar::published(9.0, "Hz", SOURCE_BUTTKICKER_LFE),
    impedance_ohm: ProvenanceScalar::published(4.0, "ohm", SOURCE_BUTTKICKER_LFE),
    continuous_power_w: ProvenanceScalar::published(400.0, "W", SOURCE_BUTTKICKER_LFE),
    transducer_count: ProvenanceScalar::published(1.0, "count", SOURCE_BUTTKICKER_LFE),
    air_sensitivity_db: ProvenanceScalar::unknown("dB"),
    bone_sensitivity_db: ProvenanceScalar::unknown("dB"),
    primary_source: SOURCE_BUTTKICKER_LFE,
};

pub(super) const BUTTKICKER_MINI_LFE: Specification = Specification {
    manufacturer: "ButtKicker",
    model: "Mini LFE",
    modality_id: "vibration_whole_body",
    default_weighting: VibrationWeighting::Iso2631Wk,
    supports_air_bone_routing: false,
    published_min_hz: ProvenanceScalar::published(10.0, "Hz", SOURCE_BUTTKICKER_MINI_LFE),
    published_max_hz: ProvenanceScalar::published(200.0, "Hz", SOURCE_BUTTKICKER_MINI_LFE),
    resonance_hz: ProvenanceScalar::unknown("Hz"),
    impedance_ohm: ProvenanceScalar::published(4.0, "ohm", SOURCE_BUTTKICKER_MINI_LFE),
    continuous_power_w: ProvenanceScalar::unknown("W"),
    transducer_count: ProvenanceScalar::published(1.0, "count", SOURCE_BUTTKICKER_MINI_LFE),
    air_sensitivity_db: ProvenanceScalar::unknown("dB"),
    bone_sensitivity_db: ProvenanceScalar::unknown("dB"),
    primary_source: SOURCE_BUTTKICKER_MINI_LFE,
};

pub(super) const BUTTKICKER_GAMER_PLUS: Specification = Specification {
    manufacturer: "ButtKicker",
    model: "Gamer PLUS",
    modality_id: "vibration_whole_body",
    default_weighting: VibrationWeighting::Iso2631Wk,
    supports_air_bone_routing: false,
    published_min_hz: ProvenanceScalar::published(5.0, "Hz", SOURCE_BUTTKICKER_GAMER_PLUS),
    published_max_hz: ProvenanceScalar::published(200.0, "Hz", SOURCE_BUTTKICKER_GAMER_PLUS),
    resonance_hz: ProvenanceScalar::unknown("Hz"),
    impedance_ohm: ProvenanceScalar::published(2.0, "ohm", SOURCE_BUTTKICKER_GAMER_PLUS),
    continuous_power_w: ProvenanceScalar::unknown("W"),
    transducer_count: ProvenanceScalar::published(1.0, "count", SOURCE_BUTTKICKER_GAMER_PLUS),
    air_sensitivity_db: ProvenanceScalar::unknown("dB"),
    bone_sensitivity_db: ProvenanceScalar::unknown("dB"),
    primary_source: SOURCE_BUTTKICKER_GAMER_PLUS,
};

pub(super) const SENSIKS_POD: Specification = Specification {
    manufacturer: "Sensiks",
    model: "Sensory Reality Pod",
    modality_id: "vibration_whole_body",
    default_weighting: VibrationWeighting::Iso2631Wk,
    supports_air_bone_routing: false,
    published_min_hz: ProvenanceScalar::unknown("Hz"),
    published_max_hz: ProvenanceScalar::unknown("Hz"),
    resonance_hz: ProvenanceScalar::unknown("Hz"),
    impedance_ohm: ProvenanceScalar::unknown("ohm"),
    continuous_power_w: ProvenanceScalar::unknown("W"),
    transducer_count: ProvenanceScalar::unknown("count"),
    air_sensitivity_db: ProvenanceScalar::unknown("dB"),
    bone_sensitivity_db: ProvenanceScalar::unknown("dB"),
    primary_source: SOURCE_SENSIKS_POD,
};

pub(super) const RAZER_FREYJA: Specification = Specification {
    manufacturer: "Razer",
    model: "Freyja HD Haptic Gaming Cushion",
    modality_id: "vibration_whole_body",
    default_weighting: VibrationWeighting::Iso2631Wk,
    supports_air_bone_routing: false,
    published_min_hz: ProvenanceScalar::unknown("Hz"),
    published_max_hz: ProvenanceScalar::unknown("Hz"),
    resonance_hz: ProvenanceScalar::unknown("Hz"),
    impedance_ohm: ProvenanceScalar::unknown("ohm"),
    continuous_power_w: ProvenanceScalar::unknown("W"),
    transducer_count: ProvenanceScalar::published(6.0, "count", SOURCE_RAZER_FREYJA),
    air_sensitivity_db: ProvenanceScalar::unknown("dB"),
    bone_sensitivity_db: ProvenanceScalar::unknown("dB"),
    primary_source: SOURCE_RAZER_FREYJA,
};

pub(super) const SHOKZ_OPENRUN_PRO_2: Specification = Specification {
    manufacturer: "Shokz",
    model: "OpenRun Pro 2",
    modality_id: "audio_bone",
    default_weighting: VibrationWeighting::Iso5349Wh,
    supports_air_bone_routing: true,
    published_min_hz: ProvenanceScalar::published(20.0, "Hz", SOURCE_SHOKZ_OPENRUN_PRO_2),
    published_max_hz: ProvenanceScalar::published(20_000.0, "Hz", SOURCE_SHOKZ_OPENRUN_PRO_2),
    resonance_hz: ProvenanceScalar::unknown("Hz"),
    impedance_ohm: ProvenanceScalar::unknown("ohm"),
    continuous_power_w: ProvenanceScalar::unknown("W"),
    transducer_count: ProvenanceScalar::unknown("count"),
    air_sensitivity_db: ProvenanceScalar::published(96.0, "dB", SOURCE_SHOKZ_OPENRUN_PRO_2),
    bone_sensitivity_db: ProvenanceScalar::published(101.3, "dB", SOURCE_SHOKZ_OPENRUN_PRO_2),
    primary_source: SOURCE_SHOKZ_OPENRUN_PRO_2,
};
