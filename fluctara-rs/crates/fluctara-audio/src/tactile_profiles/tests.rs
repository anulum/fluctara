// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Catalogue, dose, shaping and routing contract tests

//! Catalogue, dose, shaping and routing contract tests.

use super::*;
use core::f64::consts::TAU;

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
        ShokzBoneConductionRouter::try_new(1_000, BoneConductionRouteConfig::default()).is_err()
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
        VibrationDoseTracker::try_new(48_000, VibrationDoseConfig::calibrated(wh, 3.0)).unwrap();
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
        ShokzBoneConductionRouter::try_new(48_000, BoneConductionRouteConfig::default()).unwrap();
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
