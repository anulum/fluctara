// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Audio Quality Tests

//! Unit tests for the stable audio-quality facade.

use std::f64::consts::TAU;

use super::receipt::{quality_report_digest, quality_report_payload};
use super::*;

#[test]
fn seam_observation_matches_shared_synthetic_fixture() {
    let samples = [0.0, 0.1, 0.2, 0.8, 0.7, 0.6];
    let result = observe_seam(&samples, 3, 100, 20.0, 2_000.0);
    let Some(result) = result else {
        panic!("valid fixture boundary must produce an observation");
    };
    assert!((result.sample_jump - 0.6).abs() < 1.0e-6);
    assert!((result.slope_jump + 0.2).abs() < 1.0e-6);
    assert!(result.jump_over_derivative_rms > 1.0);
    assert!(result.edge_to_shoulder_rms.is_finite());
}

#[test]
fn channel_observation_reports_dc_peak_and_full_scale() {
    let result = observe_channel(&[-1.0, -0.5, 0.5, 1.0]);
    assert_eq!(result.dc_offset, 0.0);
    assert_eq!(result.sample_peak, 1.0);
    assert_eq!(result.full_scale_samples, 2);

    let empty = observe_channel(&[]);
    assert_eq!(empty.dc_offset, 0.0);
    assert_eq!(empty.rms, 0.0);
    assert_eq!(empty.sample_peak, 0.0);
}

#[test]
fn whole_cycle_control_is_exact_metadata_alignment() {
    assert_eq!(
        cycle_alignment_error(&[200.0, 210.0], 44_100, 44_100),
        Some(0.0)
    );
    let arbitrary = cycle_alignment_error(&[200.25], 44_100, 44_100);
    assert!(arbitrary.is_some_and(|error| (error - 0.25).abs() < f64::EPSILON));
}

#[test]
fn invalid_boundary_or_rate_fails_closed() {
    assert!(observe_seam(&[0.0; 4], 1, 44_100, 20.0, 2_000.0).is_none());
    assert_eq!(cycle_alignment_error(&[200.0], 10, 0), None);
}

fn stereo_sine(sample_rate: u32, seconds: f64, amplitude: f32) -> Vec<Vec<f32>> {
    let frames = (f64::from(sample_rate) * seconds).round() as usize;
    let left: Vec<f32> = (0..frames)
        .map(|frame| amplitude * (TAU * 997.0 * frame as f64 / f64::from(sample_rate)).sin() as f32)
        .collect();
    let right: Vec<f32> = (0..frames)
        .map(|frame| {
            amplitude * (TAU * 1_013.0 * frame as f64 / f64::from(sample_rate) + 0.4).sin() as f32
        })
        .collect();
    vec![left, right]
}

#[test]
fn quality_report_is_deterministic_hash_bound_and_unit_explicit() {
    let audio = stereo_sine(48_000, 1.0, 0.1);
    let config = QualityConfig {
        max_true_peak_dbtp: 0.0,
        ..QualityConfig::default()
    };
    let first = analyze_quality(&audio, &[24_000], &config).expect("valid fixture");
    let second = analyze_quality(&audio, &[24_000], &config).expect("valid fixture");
    assert_eq!(first, second);
    assert_eq!(first.schema_version, QUALITY_REPORT_SCHEMA);
    assert_eq!(first.audio_sha256.len(), 64);
    assert_eq!(first.configuration_sha256.len(), 64);
    assert_eq!(first.receipt_sha256.len(), 64);
    assert!(verify_quality_report(&first));
    let encoded = serde_json::to_string(&first).expect("report serializes");
    let decoded: QualityReport = serde_json::from_str(&encoded).expect("report round-trips");
    assert_eq!(
        quality_report_payload(&decoded),
        quality_report_payload(&first)
    );
    assert_eq!(
        quality_report_digest(&decoded),
        quality_report_digest(&first)
    );
    assert_eq!(decoded.receipt_sha256, first.receipt_sha256);
    assert!(verify_quality_report(&decoded));
    assert!(first.integrated_lufs.is_some_and(f64::is_finite));
    assert!(first.true_peak_dbtp.is_some_and(f64::is_finite));
    assert_eq!(first.spectral.window_frames, 2_048);
    assert_eq!(first.seams.len(), 1);
    let mut tampered = first.clone();
    tampered.sample_peak_linear = 0.0;
    assert!(!verify_quality_report(&tampered));
    assert!(plan_mastering_gain(&tampered, -14.0, -1.0).is_err());
}

#[test]
fn thresholds_fail_closed_and_expected_fingerprint_is_enforced() {
    let audio = stereo_sine(48_000, 0.5, 0.8);
    let config = QualityConfig {
        max_sample_peak_linear: 0.5,
        max_true_peak_dbtp: -6.0,
        expected_audio_sha256: Some("00".repeat(32)),
        ..QualityConfig::default()
    };
    let report = analyze_quality(&audio, &[], &config).expect("valid fixture");
    assert!(!report.passed);
    assert!(
        report
            .violations
            .iter()
            .any(|item| item.metric == "sample_peak_linear")
    );
    assert!(
        report
            .violations
            .iter()
            .any(|item| item.metric == "true_peak_dbtp")
    );
    assert!(
        report
            .violations
            .iter()
            .any(|item| item.metric == "audio_sha256")
    );
}

#[test]
fn codec_survival_detects_channel_swap() {
    let reference = stereo_sine(48_000, 0.1, 0.2);
    let decoded = vec![reference[1].clone(), reference[0].clone()];
    let result = observe_codec_survival(&reference, &decoded).expect("equal shape");
    assert!(result.suspected_channel_swap);
    assert_eq!(result.frames_compared, 4_800);
}

#[test]
fn mastering_plan_is_uniform_gain_and_peak_limited() {
    let audio = stereo_sine(48_000, 1.0, 0.5);
    let config = QualityConfig {
        max_true_peak_dbtp: 0.0,
        ..QualityConfig::default()
    };
    let report = analyze_quality(&audio, &[], &config).expect("valid fixture");
    let plan = plan_mastering_gain(&report, -5.0, -3.0).expect("long enough");
    assert_eq!(plan.phase_and_channel_transform, "none; uniform gain only");
    assert!(plan.predicted_true_peak_dbtp <= -3.0 + 1.0e-12);
    let mastered = apply_mastering_gain(&audio, &plan).expect("gain remains bounded");
    assert_eq!(mastered.len(), 2);
    assert_eq!(mastered[0].len(), 48_000);
}

#[test]
fn invalid_shapes_rates_and_non_finite_samples_are_rejected() {
    let config = QualityConfig::default();
    assert!(analyze_quality(&[], &[], &config).is_err());
    assert!(analyze_quality(&[vec![0.0], vec![0.0, 1.0]], &[], &config).is_err());
    assert!(analyze_quality(&[vec![f32::NAN; 8]], &[], &config).is_err());
    assert_eq!(
        analyze_quality(&[vec![0.0; 8]], &[1], &config).unwrap_err(),
        "every boundary must leave two prior and one following sample"
    );
    assert!(observe_codec_survival(&[vec![0.0]], &[vec![0.0, 1.0]]).is_err());
}

#[test]
fn every_quality_configuration_family_fails_closed() {
    let audio = [vec![0.0; 128]];
    let cases = [
        (
            QualityConfig {
                sample_rate_hz: 0,
                ..QualityConfig::default()
            },
            "sample_rate_hz must be in 8000..=384000",
        ),
        (
            QualityConfig {
                silence_threshold_linear: 1.0,
                ..QualityConfig::default()
            },
            "silence_threshold_linear must be in [0, 1)",
        ),
        (
            QualityConfig {
                high_band_hz: 24_000.0,
                ..QualityConfig::default()
            },
            "high_band_hz must be positive and below Nyquist",
        ),
        (
            QualityConfig {
                spectral_window_frames: 63,
                ..QualityConfig::default()
            },
            "invalid quality threshold or spectral window",
        ),
        (
            QualityConfig {
                min_integrated_lufs: Some(f64::NAN),
                ..QualityConfig::default()
            },
            "integrated loudness thresholds must be finite",
        ),
        (
            QualityConfig {
                min_integrated_lufs: Some(-10.0),
                max_integrated_lufs: Some(-20.0),
                ..QualityConfig::default()
            },
            "min_integrated_lufs cannot exceed max_integrated_lufs",
        ),
        (
            QualityConfig {
                expected_audio_sha256: Some("not-a-sha256".into()),
                ..QualityConfig::default()
            },
            "expected_audio_sha256 must be 64 hexadecimal characters",
        ),
    ];

    for (config, expected) in cases {
        assert_eq!(analyze_quality(&audio, &[], &config).unwrap_err(), expected);
    }
}

#[test]
fn signal_thresholds_report_dc_seams_and_reversed_polarity() {
    let mut left = vec![0.1; 4_096];
    left[2_048..].fill(-0.2);
    let right: Vec<f32> = left.iter().map(|sample| -*sample).collect();
    let config = QualityConfig {
        max_true_peak_dbtp: 0.0,
        max_abs_dc_linear: 0.0,
        max_seam_jump_linear: 0.0,
        max_seam_jump_over_derivative_rms: 0.0,
        ..QualityConfig::default()
    };
    let report = analyze_quality(&[left, right], &[2_048], &config).expect("valid signal");
    for metric_fragment in [
        "abs_dc_linear",
        "sample_jump_linear",
        "jump_over_derivative_rms",
        "polarity_correlation",
    ] {
        assert!(
            report
                .violations
                .iter()
                .any(|violation| violation.metric.contains(metric_fragment)),
            "missing violation family {metric_fragment}"
        );
    }
}

#[test]
fn loudness_bounds_cover_measured_and_unsupported_layouts() {
    let audio = stereo_sine(48_000, 1.0, 0.1);
    let within_bounds = analyze_quality(
        &audio,
        &[],
        &QualityConfig {
            max_true_peak_dbtp: 0.0,
            min_integrated_lufs: Some(-100.0),
            max_integrated_lufs: Some(0.0),
            ..QualityConfig::default()
        },
    )
    .expect("valid bounded fixture");
    assert!(within_bounds.passed);

    let minimum = analyze_quality(
        &audio,
        &[],
        &QualityConfig {
            max_true_peak_dbtp: 0.0,
            min_integrated_lufs: Some(0.0),
            ..QualityConfig::default()
        },
    )
    .expect("valid minimum-bound fixture");
    assert!(
        minimum
            .violations
            .iter()
            .any(|violation| violation.metric == "integrated_lufs.minimum")
    );

    let maximum = analyze_quality(
        &audio,
        &[],
        &QualityConfig {
            max_true_peak_dbtp: 0.0,
            max_integrated_lufs: Some(-100.0),
            ..QualityConfig::default()
        },
    )
    .expect("valid maximum-bound fixture");
    assert!(
        maximum
            .violations
            .iter()
            .any(|violation| violation.metric == "integrated_lufs.maximum")
    );

    let mut unsupported = audio;
    unsupported.push(unsupported[0].clone());
    unsupported.push(unsupported[1].clone());
    let unavailable = analyze_quality(
        &unsupported,
        &[],
        &QualityConfig {
            max_true_peak_dbtp: 0.0,
            min_integrated_lufs: Some(-100.0),
            max_integrated_lufs: Some(0.0),
            reject_polarity_warning: false,
            ..QualityConfig::default()
        },
    )
    .expect("valid unsupported-layout fixture");
    assert_eq!(unavailable.integrated_lufs, None);
    assert_eq!(
        unavailable
            .violations
            .iter()
            .filter(|violation| violation.observed == "unavailable")
            .count(),
        2
    );
}

#[test]
fn mono_codec_and_mastering_error_paths_remain_explicit() {
    let mono = vec![vec![0.1, -0.1, 0.2, -0.2]];
    let survival = observe_codec_survival(&mono, &mono).expect("equal mono shape");
    assert!(!survival.suspected_channel_swap);

    let audio = stereo_sine(48_000, 1.0, 0.1);
    let report = analyze_quality(
        &audio,
        &[],
        &QualityConfig {
            max_true_peak_dbtp: 0.0,
            ..QualityConfig::default()
        },
    )
    .expect("valid mastering report");
    assert_eq!(
        plan_mastering_gain(&report, f64::NAN, -1.0).unwrap_err(),
        "mastering targets must be finite"
    );
    let integrated = report.integrated_lufs.expect("measured loudness");
    let true_peak = report.true_peak_dbtp.expect("measured true peak");
    let mut plan = plan_mastering_gain(&report, integrated + 10.0, true_peak - 1.0)
        .expect("finite explicit targets");
    assert_eq!(plan.limiting_constraint, "true_peak_ceiling");
    plan.gain_linear = 100.0;
    assert_eq!(
        apply_mastering_gain(&[vec![0.5]], &plan).unwrap_err(),
        "mastering plan would create non-finite or full-scale samples"
    );
}

#[test]
fn multichannel_quality_keeps_every_route_and_pair_visible() {
    let mut audio = stereo_sine(48_000, 0.1, 0.1);
    audio.push(audio[0].iter().map(|sample| sample * 0.5).collect());
    audio.push(audio[1].iter().map(|sample| sample * -0.5).collect());
    let config = QualityConfig {
        max_true_peak_dbtp: 0.0,
        reject_polarity_warning: false,
        ..QualityConfig::default()
    };
    let report = analyze_quality(&audio, &[], &config).expect("valid multichannel fixture");
    assert_eq!(report.channels, 4);
    assert_eq!(report.channel_observations.len(), 4);
    assert_eq!(report.channel_pair_observations.len(), 6);
    assert_eq!(report.integrated_lufs, None);
    assert!(
        report
            .loudness_method
            .contains("unavailable for undeclared layouts")
    );
    assert!(
        report
            .channel_pair_observations
            .iter()
            .any(|pair| pair.polarity_warning)
    );
    assert!(report.passed);
}

#[test]
fn stereo_per_channel_and_mid_side_spectra_expose_out_of_phase_ultrasonic_subcarrier() {
    let sample_rate = 48_000_u32;
    let frames = 24_000_usize;
    // Out-of-phase 19 kHz tone: L = +sin, R = -sin -> mono sum is identically zero.
    let left: Vec<f32> = (0..frames)
        .map(|i| (0.2 * (TAU * 19_000.0 * i as f64 / f64::from(sample_rate)).sin()) as f32)
        .collect();
    let right: Vec<f32> = left.iter().map(|&s| -s).collect();
    let config = QualityConfig {
        sample_rate_hz: sample_rate,
        high_band_hz: 17_500.0,
        max_true_peak_dbtp: 0.0,
        reject_polarity_warning: false,
        ..QualityConfig::default()
    };
    let report = analyze_quality(&[left, right], &[], &config).expect("valid stereo fixture");
    assert!(verify_quality_report(&report));
    // Mono average cancels opposite-polarity 19 kHz completely.
    assert!(report.spectral.high_band_fraction < 1.0e-6);
    // Per-channel and side spectra preserve the 19 kHz subcarrier clearly.
    let channels = report
        .spectral
        .channels
        .as_ref()
        .expect("stereo report must expose per-channel spectra");
    assert_eq!(channels.len(), 2);
    assert!(channels[0].high_band_fraction > 0.99);
    assert!(channels[1].high_band_fraction > 0.99);
    assert!((channels[0].centroid_hz - 19_000.0).abs() < 25.0);
    assert!(report.spectral.max_channel_high_band_fraction.unwrap() > 0.99);
    let mid_side = report
        .spectral
        .mid_side
        .as_ref()
        .expect("stereo report must expose mid/side spectra");
    assert!(mid_side.mid_high_band_fraction < 1.0e-6);
    assert!(mid_side.side_high_band_fraction > 0.99);
    assert!((mid_side.side_centroid_hz - 19_000.0).abs() < 25.0);

    // Mono reports keep optional multi-channel spectral fields absent for v2 receipt stability.
    let mono = vec![
        (0..4_096)
            .map(|i| (0.1 * (TAU * 1_000.0 * i as f64 / 48_000.0).sin()) as f32)
            .collect::<Vec<_>>(),
    ];
    let mono_report = analyze_quality(&mono, &[], &config).expect("valid mono fixture");
    assert!(mono_report.spectral.channels.is_none());
    assert!(mono_report.spectral.mid_side.is_none());
    assert!(
        mono_report
            .spectral
            .max_channel_high_band_fraction
            .is_none()
    );
}
