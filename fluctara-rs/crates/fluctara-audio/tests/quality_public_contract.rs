// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Audio Quality Public Contract Tests

//! Compile-time signatures and serialized-shape contract for the stable facade.

use std::collections::BTreeSet;

use fluctara_audio::quality::{
    ChannelObservation, CodecSurvivalObservation, MasteringPlan, QUALITY_ALGORITHM,
    QUALITY_REPORT_SCHEMA, QualityConfig, QualityReport, SeamObservation, analyze_quality,
    apply_mastering_gain, cycle_alignment_error, observe_channel, observe_codec_survival,
    observe_seam, plan_mastering_gain, verify_quality_report,
};

type AnalyzeQualityFn = fn(&[Vec<f32>], &[usize], &QualityConfig) -> Result<QualityReport, String>;
type ObserveCodecSurvivalFn =
    fn(&[Vec<f32>], &[Vec<f32>]) -> Result<CodecSurvivalObservation, String>;
type ApplyMasteringGainFn = fn(&[Vec<f32>], &MasteringPlan) -> Result<Vec<Vec<f32>>, String>;

fn keys(value: serde_json::Value) -> BTreeSet<String> {
    value
        .as_object()
        .expect("serialized contract must be an object")
        .keys()
        .cloned()
        .collect()
}

#[test]
fn stable_facade_exports_exact_function_signatures() {
    let _: fn(&[f32]) -> ChannelObservation = observe_channel;
    let _: fn(&[f32], usize, u32, f64, f64) -> Option<SeamObservation> = observe_seam;
    let _: fn(&[f64], usize, u32) -> Option<f64> = cycle_alignment_error;
    let _: AnalyzeQualityFn = analyze_quality;
    let _: fn(&QualityReport) -> bool = verify_quality_report;
    let _: ObserveCodecSurvivalFn = observe_codec_survival;
    let _: fn(&QualityReport, f64, f64) -> Result<MasteringPlan, String> = plan_mastering_gain;
    let _: ApplyMasteringGainFn = apply_mastering_gain;
    assert_eq!(QUALITY_REPORT_SCHEMA, "fluctara.audio-quality-report.v2");
    assert_eq!(QUALITY_ALGORITHM, "fluctara-aqk-bs1770-5-v2");
}

#[test]
fn serialized_contract_keeps_exact_field_sets() {
    let config = QualityConfig {
        max_true_peak_dbtp: 0.0,
        ..QualityConfig::default()
    };
    assert_eq!(
        keys(serde_json::to_value(&config).expect("config serializes")),
        BTreeSet::from([
            "expected_audio_sha256".into(),
            "high_band_hz".into(),
            "max_abs_dc_linear".into(),
            "max_integrated_lufs".into(),
            "max_sample_peak_linear".into(),
            "max_seam_jump_linear".into(),
            "max_seam_jump_over_derivative_rms".into(),
            "max_silence_fraction".into(),
            "max_true_peak_dbtp".into(),
            "min_integrated_lufs".into(),
            "polarity_warning_correlation".into(),
            "reject_polarity_warning".into(),
            "sample_rate_hz".into(),
            "silence_threshold_linear".into(),
            "spectral_window_frames".into(),
        ]),
    );

    let samples = vec![vec![0.0; 128], vec![0.0; 128]];
    let report = analyze_quality(&samples, &[], &config).expect("fixture is valid");
    assert_eq!(
        keys(serde_json::to_value(&report).expect("report serializes")),
        BTreeSet::from([
            "algorithm".into(),
            "audio_sha256".into(),
            "authority".into(),
            "channel_observations".into(),
            "channel_pair_observations".into(),
            "channels".into(),
            "configuration_sha256".into(),
            "duration_s".into(),
            "frames".into(),
            "integrated_lufs".into(),
            "loudness_method".into(),
            "passed".into(),
            "receipt_format".into(),
            "receipt_sha256".into(),
            "sample_peak_linear".into(),
            "sample_rate_hz".into(),
            "schema_version".into(),
            "seams".into(),
            "silence_fraction".into(),
            "spectral".into(),
            "standards_conformance".into(),
            "true_peak_dbtp".into(),
            "true_peak_method".into(),
            "violations".into(),
        ]),
    );
}
