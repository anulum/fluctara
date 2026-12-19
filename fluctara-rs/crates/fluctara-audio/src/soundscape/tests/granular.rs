// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Granular rendering, crossfades and gain balance

//! Granular rendering, crossfades and gain balance.

use super::*;
fn test_grain_library(seed_offset: u64, sample_rate_hz: u32) -> GrainLibrary {
    let len_a = 6_400_usize;
    let len_b = 4_800_usize;
    let make_clip = |len: usize, lane: u64| -> Vec<f32> {
        let raw: Vec<f64> = (0..len)
            .map(|idx| hash_noise(0xBEEF + seed_offset, idx as u64, lane))
            .collect();
        let rms = (raw.iter().map(|v| v * v).sum::<f64>() / len as f64).sqrt();
        raw.into_iter().map(|v| (v * (0.02 / rms)) as f32).collect()
    };
    let mut samples = make_clip(len_a, 11);
    samples.extend(make_clip(len_b, 17));
    let payload: Vec<u8> = samples.iter().flat_map(|s| s.to_le_bytes()).collect();
    let mut hasher = Sha256::new();
    hasher.update(&payload);
    let digest = hex::encode(hasher.finalize());
    let peak_of =
        |slice: &[f32]| -> f64 { f64::from(slice.iter().fold(0.0_f32, |acc, s| acc.max(s.abs()))) };
    let manifest = crate::grain_library::GrainLibraryManifest {
        library_id: format!("test-rain-{seed_offset}"),
        library_version: "2026.12.03".into(),
        sample_rate_hz,
        target_clip_rms: crate::grain_library::TARGET_CLIP_RMS,
        samples_sha256: digest,
        total_frames: samples.len(),
        clips: vec![
            crate::grain_library::GrainClipRecord {
                clip_id: "000".into(),
                source_name: "clip-a.wav".into(),
                extent: crate::granular::GrainClipExtent {
                    start_frame: 0,
                    frame_count: len_a,
                },
                peak: peak_of(&samples[..len_a]),
            },
            crate::grain_library::GrainClipRecord {
                clip_id: "001".into(),
                source_name: "clip-b.wav".into(),
                extent: crate::granular::GrainClipExtent {
                    start_frame: len_a,
                    frame_count: len_b,
                },
                peak: peak_of(&samples[len_a..]),
            },
        ],
    };
    let lib = GrainLibrary { manifest, samples };
    lib.verify().expect("valid test grain library");
    lib
}

#[test]
fn granular_mixer_path_preserves_carrier_publishes_crest_and_supports_crossfade_and_guard() {
    let rate = 48_000_u32;
    let frames = 24_000_usize;
    let lib_a = test_grain_library(1, rate);
    let lib_b = test_grain_library(2, rate);
    let carrier = vec![
        sine(400.0, 0.35, rate, frames, 0.0),
        sine(410.0, 0.35, rate, frames, 0.0),
    ];

    let mut config = binaural_config(frames);
    config.source = EnvironmentalSource {
        kind: EnvironmentalKind::Rain,
        source_id: "granular-gentle-rain".into(),
        source_version: GRANULAR_SOURCE_VERSION.into(),
        seed: 2026_0907,
        granular: Some(GranularSourceSpec {
            library_id: lib_a.manifest.library_id.clone(),
            library_version: lib_a.manifest.library_version.clone(),
            library_samples_sha256: lib_a.manifest.samples_sha256.clone(),
            grain_frames: 1_600,
            overlap: 16,
        }),
    };
    config.bed_gain_db = -18.0;

    // Without material, granular request fails closed.
    assert_eq!(
        mix_environmental_soundscape(&carrier, &config).unwrap_err(),
        "granular_material_required"
    );

    let mat = GranularMixMaterial {
        current: &lib_a,
        previous: None,
    };
    let first = mix_environmental_soundscape_with_material(&carrier, &config, Some(&mat), false)
        .expect("granular mix");
    let second = mix_environmental_soundscape_with_material(&carrier, &config, Some(&mat), false)
        .expect("replay");
    assert!(first.receipt.passed);
    assert!(verify_environmental_mix_receipt(&first.receipt));
    assert_eq!(first, second);
    let crest = first
        .receipt
        .source_crest
        .as_ref()
        .expect("source crest published on granular mix");
    assert_eq!(crest.authority, SOURCE_CREST_AUTHORITY);
    assert!(crest.rms_linear > 0.0 && crest.crest_factor_db.unwrap() > 0.0);

    // Guarded granular mix suppresses > 17.5 kHz below -60 dB.
    let guarded = mix_environmental_soundscape_with_material(&carrier, &config, Some(&mat), true)
        .expect("guarded granular mix");
    assert!(guarded.receipt.passed);
    assert!(verify_environmental_mix_receipt(&guarded.receipt));
    let qcfg = QualityConfig {
        sample_rate_hz: rate,
        high_band_hz: ULTRASONIC_BED_GUARD_STOPBAND_HZ,
        max_true_peak_dbtp: 0.0,
        ..QualityConfig::default()
    };
    let bed_q = analyze_quality(&guarded.environmental_channels, &[], &qcfg).unwrap();
    assert!(bed_q.spectral.max_channel_high_band_fraction.unwrap() < 1.0e-6);

    // Granular-to-granular crossfade with distinct libraries works deterministically.
    let mut xfade_cfg = config.clone();
    xfade_cfg.crossfade = Some(EnvironmentalCrossfade {
        previous_source: EnvironmentalSource {
            kind: EnvironmentalKind::Stream,
            source_id: "granular-gentle-stream".into(),
            source_version: GRANULAR_SOURCE_VERSION.into(),
            seed: 2026_0908,
            granular: Some(GranularSourceSpec {
                library_id: lib_b.manifest.library_id.clone(),
                library_version: lib_b.manifest.library_version.clone(),
                library_samples_sha256: lib_b.manifest.samples_sha256.clone(),
                grain_frames: 1_600,
                overlap: 16,
            }),
        },
        start_frame: 4_000,
        frame_count: 8_000,
    });
    let mat_xfade = GranularMixMaterial {
        current: &lib_a,
        previous: Some(&lib_b),
    };
    let xfade_out =
        mix_environmental_soundscape_with_material(&carrier, &xfade_cfg, Some(&mat_xfade), false)
            .expect("granular crossfade");
    assert!(xfade_out.receipt.passed);
    assert!(xfade_out.receipt.previous_source_sha256.is_some());
    assert!(verify_environmental_mix_receipt(&xfade_out.receipt));

    // Identity mismatch (wrong library_id AND digest-only mismatch with matching
    // library_id/library_version) and sample-rate mismatch fail closed.
    let wrong_mat = GranularMixMaterial {
        current: &lib_b,
        previous: None,
    };
    assert_eq!(
        mix_environmental_soundscape_with_material(&carrier, &config, Some(&wrong_mat), false)
            .unwrap_err(),
        "granular_material_identity_mismatch"
    );
    let mut wrong_digest_cfg = config.clone();
    let flipped_digest = format!(
        "{}{}",
        if lib_a.manifest.samples_sha256.starts_with('0') {
            '1'
        } else {
            '0'
        },
        &lib_a.manifest.samples_sha256[1..]
    );
    wrong_digest_cfg
        .source
        .granular
        .as_mut()
        .unwrap()
        .library_samples_sha256 = flipped_digest;
    assert_eq!(
        mix_environmental_soundscape_with_material(&carrier, &wrong_digest_cfg, Some(&mat), false)
            .unwrap_err(),
        "granular_material_identity_mismatch"
    );
    let rate_44k_lib = test_grain_library(1, 44_100);
    let mut bad_rate_cfg = config.clone();
    bad_rate_cfg
        .source
        .granular
        .as_mut()
        .unwrap()
        .library_samples_sha256 = rate_44k_lib.manifest.samples_sha256.clone();
    let bad_rate_mat = GranularMixMaterial {
        current: &rate_44k_lib,
        previous: None,
    };
    assert_eq!(
        mix_environmental_soundscape_with_material(
            &carrier,
            &bad_rate_cfg,
            Some(&bad_rate_mat),
            false
        )
        .unwrap_err(),
        "granular_material_sample_rate_mismatch"
    );
}

#[test]
fn ratio_balance_contract_matches_reference_tables_and_drives_granular_mix() {
    // Pure sine crest is sqrt(2) -> 3.0103 dB.
    let tone = sine(400.0, 0.5, 48_000, 48_000, 0.0);
    let tone_crest = observe_source_crest(&tone);
    assert!((tone_crest.crest_factor_db.unwrap() - 3.0103).abs() < 1.0e-3);
    assert!(observe_source_crest(&[]).crest_factor_db.is_none());
    assert!(observe_source_crest(&[0.0; 64]).crest_factor_db.is_none());

    // Reference balance numbers for rain-window (crest 16.0 dB) and stream (22.6 dB) at -13 dB.
    let rain = solve_bed_carrier_balance(
        0.7,
        2.0_f64.sqrt(),
        0.0201,
        16.0,
        REFERENCE_BED_TO_CARRIER_RATIO_DB,
        0.86,
        CarrierBalancePolicy::DeriveCarrierScale,
    )
    .expect("rain balance");
    assert!(!rain.clamped);
    assert!((rain.scaled_carrier_peak_linear - 0.430).abs() < 0.002);
    assert!((rain.bed_gain_db - 10.6).abs() < 0.1);
    assert!((rain.resulting_bed_rms_dbfs - (-23.3)).abs() < 0.1);
    assert!((rain.predicted_peak_sum_linear - 0.86).abs() < 1.0e-9);

    let stream = solve_bed_carrier_balance(
        0.7,
        2.0_f64.sqrt(),
        0.0201,
        22.6,
        REFERENCE_BED_TO_CARRIER_RATIO_DB,
        0.86,
        CarrierBalancePolicy::DeriveCarrierScale,
    )
    .expect("stream balance");
    assert!((stream.scaled_carrier_peak_linear - 0.274).abs() < 0.002);
    assert!(stream.bed_gain_db > 0.0);

    // FixedCarrier policy keeps carrier at 0 dB and clamps ratio to -24.3 dB (rain) / -30.8 dB (stream).
    let ceiling_1db = db_to_linear(-1.0);
    let rain_fixed = solve_bed_carrier_balance(
        0.7,
        2.0_f64.sqrt(),
        0.0201,
        16.0,
        REFERENCE_BED_TO_CARRIER_RATIO_DB,
        ceiling_1db,
        CarrierBalancePolicy::FixedCarrier,
    )
    .expect("rain fixed");
    assert!(rain_fixed.clamped);
    assert_eq!(rain_fixed.carrier_gain_db, 0.0);
    assert!((rain_fixed.achieved_ratio_db - (-24.3)).abs() < 0.15);

    let stream_fixed = solve_bed_carrier_balance(
        0.7,
        2.0_f64.sqrt(),
        0.0201,
        22.6,
        REFERENCE_BED_TO_CARRIER_RATIO_DB,
        ceiling_1db,
        CarrierBalancePolicy::FixedCarrier,
    )
    .expect("stream fixed");
    assert!(stream_fixed.clamped);
    assert!((stream_fixed.achieved_ratio_db - (-30.8)).abs() < 0.15);

    // End-to-end granular mix at -13 dB bed-to-carrier ratio with positive derived bed gain.
    let rate = 48_000_u32;
    let frames = 48_000_usize;
    let lib = test_grain_library(9, rate);
    let carrier = vec![
        sine(200.0, 0.7, rate, frames, 0.0),
        sine(210.0, 0.7, rate, frames, 0.0),
    ];
    // Render-level crest (Gaussian CLT over 16 uniform grains sits near ~12 dB, above raw 4.8 dB uniform).
    let rendered_preview = render_grains(
        &lib.samples,
        &lib.extents(),
        &GrainSchedule::new(1_600, 16).unwrap(),
        2026_0907,
        0,
        frames,
    )
    .unwrap();
    let preview_crest = observe_source_crest(&rendered_preview);
    let solved = solve_bed_carrier_balance(
        0.7,
        2.0_f64.sqrt(),
        preview_crest.rms_linear,
        preview_crest.crest_factor_db.unwrap(),
        REFERENCE_BED_TO_CARRIER_RATIO_DB,
        0.80,
        CarrierBalancePolicy::DeriveCarrierScale,
    )
    .expect("solve");
    let mut config = binaural_config(frames);
    config.probes[0].carrier_hz = 200.0;
    config.probes[0].secondary_carrier_hz = Some(210.0);
    config.source = EnvironmentalSource {
        kind: EnvironmentalKind::Rain,
        source_id: "granular-gentle-rain".into(),
        source_version: GRANULAR_SOURCE_VERSION.into(),
        seed: 2026_0907,
        granular: Some(GranularSourceSpec {
            library_id: lib.manifest.library_id.clone(),
            library_version: lib.manifest.library_version.clone(),
            library_samples_sha256: lib.manifest.samples_sha256.clone(),
            grain_frames: 1_600,
            overlap: 16,
        }),
    };
    config.carrier_gain_db = solved.carrier_gain_db;
    config.bed_to_carrier_ratio_db = Some(REFERENCE_BED_TO_CARRIER_RATIO_DB);
    let mat = GranularMixMaterial {
        current: &lib,
        previous: None,
    };
    let outcome = mix_environmental_soundscape_with_material(&carrier, &config, Some(&mat), false)
        .expect("ratio granular mix");
    assert!(
        outcome.receipt.passed,
        "violations: {:?}",
        outcome.receipt.violations
    );
    assert!(verify_environmental_mix_receipt(&outcome.receipt));
    assert!(outcome.receipt.derived_bed_gain_db.unwrap() > 0.0);
    assert!(
        (outcome.receipt.observed_bed_to_carrier_ratio_db.unwrap()
            - REFERENCE_BED_TO_CARRIER_RATIO_DB)
            .abs()
            < 0.05
    );

    // An under-stated crest that pushes the composite past -1 dBTP still fails closed and withholds PCM.
    let optimistic = solve_bed_carrier_balance(
        0.7,
        2.0_f64.sqrt(),
        lib.crest().measured_rms_linear,
        lib.crest().measured_crest_factor_db,
        REFERENCE_BED_TO_CARRIER_RATIO_DB,
        0.86,
        CarrierBalancePolicy::DeriveCarrierScale,
    )
    .expect("optimistic solve");
    let mut over_cfg = config.clone();
    over_cfg.carrier_gain_db = optimistic.carrier_gain_db;
    let refused =
        mix_environmental_soundscape_with_material(&carrier, &over_cfg, Some(&mat), false)
            .expect("fail-closed refusal");
    assert!(!refused.receipt.passed);
    assert!(refused.output_channels.is_empty());
    assert!(refused.environmental_channels.is_empty());
    assert!(
        refused
            .receipt
            .violations
            .iter()
            .any(|v| v == "quality_failed:true_peak_dbtp")
    );
    assert!(verify_environmental_mix_receipt(&refused.receipt));
}
