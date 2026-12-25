// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Browser bindings of the tactile catalogue and the bounded shaper

//! Browser bindings of the tactile catalogue and the bounded shaper.

use crate::{WasmTactileProfileShaper, wasm_tactile_profiles_json};
use fluctara_audio::{TACTILE_CEILING_GAIN, TactileTransducerId, all_tactile_transducer_profiles};

fn shaper(profile_id: &str) -> WasmTactileProfileShaper {
    WasmTactileProfileShaper::new(profile_id, 48_000, true, true, true, true)
        .expect("a confirmed screening opens the shaper")
}

#[test]
fn every_profile_of_the_catalogue_opens_a_shaper() {
    let json = wasm_tactile_profiles_json().expect("the catalogue serialises");
    let profiles = all_tactile_transducer_profiles();
    assert!(profiles.len() > 10);
    for profile in profiles {
        let id: TactileTransducerId = profile.id;
        assert!(
            json.contains(&format!("\"{}\"", id.as_str())),
            "{} is missing",
            id.as_str()
        );
        assert!(shaper(id.as_str()).effective_gain_linear() <= TACTILE_CEILING_GAIN);
    }
}

#[test]
fn level_and_safety_scale_multiply_below_the_ceiling_and_fail_closed() {
    let mut shaper = shaper("woojer_strap_4");
    let near = |value: f64, expected: f64| (value - expected).abs() < 1.0e-12;
    shaper.set_user_level(1.0);
    shaper.set_safety_scale(1.0);
    assert!(near(shaper.effective_gain_linear(), TACTILE_CEILING_GAIN));
    shaper.set_user_level(0.5);
    shaper.set_safety_scale(0.25);
    assert!(near(
        shaper.effective_gain_linear(),
        0.125 * TACTILE_CEILING_GAIN
    ));
    shaper.set_user_level(7.0);
    shaper.set_safety_scale(1.0);
    assert!(near(shaper.effective_gain_linear(), TACTILE_CEILING_GAIN));
    shaper.set_safety_scale(f64::NAN);
    assert_eq!(shaper.effective_gain_linear(), 0.0);
}

#[test]
fn the_dose_reports_an_acceleration_only_with_a_calibration() {
    let mut shaper = shaper("woojer_strap_4");
    let open = shaper.dose_snapshot_json().expect("the dose serialises");
    assert!(open.contains(r#""frames_processed":0"#), "{open}");
    assert!(open.contains(r#""estimated_a8_m_s2":null"#), "{open}");
    shaper
        .configure_dose(Some(12.5), None, None)
        .expect("a positive sensitivity is taken");
    let calibrated = shaper.dose_snapshot_json().expect("the dose serialises");
    assert!(
        calibrated.contains(r#""estimated_a8_m_s2":0.0"#),
        "{calibrated}"
    );
    shaper.reset();
    assert_eq!(
        shaper.dose_snapshot_json().expect("the dose serialises"),
        calibrated
    );
}
