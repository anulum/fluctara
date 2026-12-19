// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Environmental mixing, integrity and guard regression tests

//! Environmental mixing, integrity and guard regression tests.

mod granular;
mod guard;
mod intervals;

use super::*;
use std::collections::HashSet;

fn sine(frequency: f64, amplitude: f64, rate: u32, frames: usize, phase: f64) -> Vec<f32> {
    (0..frames)
        .map(|frame| {
            (amplitude * (TAU * frequency * frame as f64 / f64::from(rate) + phase).sin()) as f32
        })
        .collect()
}

fn binaural_config(frames: usize) -> EnvironmentalMixConfig {
    EnvironmentalMixConfig {
        schema_version: ENVIRONMENTAL_MIX_SCHEMA.into(),
        source: EnvironmentalSource {
            kind: EnvironmentalKind::Rain,
            source_id: "rain-default".into(),
            source_version: PROCEDURAL_SOURCE_VERSION.into(),
            seed: 42,
            granular: None,
        },
        sample_rate_hz: 48_000,
        start_frame: 0,
        frame_count: frames,
        carrier_gain_db: 0.0,
        bed_gain_db: -30.0,
        true_peak_ceiling_dbtp: -1.0,
        channel_map: vec!["left_ear".into(), "right_ear".into()],
        bed_routes: vec![
            BedRoute {
                source_channel: 0,
                output_channel: 0,
                gain_db: 0.0,
            },
            BedRoute {
                source_channel: 0,
                output_channel: 1,
                gain_db: 0.0,
            },
        ],
        probes: vec![IntegrityProbe {
            probe_id: "alpha-binaural".into(),
            kind: ProbeKind::Binaural,
            channels: vec![0, 1],
            carrier_hz: 400.0,
            secondary_carrier_hz: Some(410.0),
            modulation_hz: None,
            spectral_half_width_hz: 1.0,
            min_spectral_margin_db: 6.0,
            min_temporal_margin_db: None,
        }],
        crossfade: None,
        bed_to_carrier_ratio_db: None,
    }
}

#[test]
fn procedural_render_is_pause_seek_and_chunk_invariant() {
    let whole = render_environmental(EnvironmentalKind::Forest, 48_000, 0, 4096, 17);
    let mut chunked = render_environmental(EnvironmentalKind::Forest, 48_000, 0, 1537, 17);
    chunked.extend(render_environmental(
        EnvironmentalKind::Forest,
        48_000,
        1537,
        2559,
        17,
    ));
    assert_eq!(whole, chunked);
    assert_eq!(
        &whole[2048..],
        render_environmental(EnvironmentalKind::Forest, 48_000, 2048, 2048, 17)
    );
}

#[test]
fn all_approved_kinds_are_deterministic_and_distinct() {
    let kinds = [
        EnvironmentalKind::Rain,
        EnvironmentalKind::Forest,
        EnvironmentalKind::Stream,
        EnvironmentalKind::Ocean,
        EnvironmentalKind::Wind,
        EnvironmentalKind::Fire,
        EnvironmentalKind::Night,
    ];
    let hashes: HashSet<_> = kinds
        .iter()
        .map(|&kind| {
            let first = render_environmental(kind, 48_000, 123, 512, 99);
            let second = render_environmental(kind, 48_000, 123, 512, 99);
            assert_eq!(first, second);
            samples_sha256(&first)
        })
        .collect();
    assert_eq!(hashes.len(), kinds.len());
}

#[test]
fn binaural_mix_preserves_carrier_and_emits_replayable_receipt() {
    let frames = 48_000;
    let carrier = vec![
        sine(400.0, 0.25, 48_000, frames, 0.2),
        sine(410.0, 0.25, 48_000, frames, 0.2),
    ];
    let config = binaural_config(frames);
    let first = mix_environmental_soundscape(&carrier, &config).unwrap();
    let second = mix_environmental_soundscape(&carrier, &config).unwrap();
    assert!(first.receipt.passed, "{:?}", first.receipt.violations);
    assert!(verify_environmental_mix_receipt(&first.receipt));
    assert_eq!(first.output_channels, second.output_channels);
    assert_eq!(first.receipt, second.receipt);
    assert_eq!(first.receipt.probes[0].carrier_frequency_drift_hz, 0.0);
    assert!(first.receipt.probes[0].interaural_phase_drift_rad.unwrap() < 1.0e-6);
    assert_eq!(
        first.receipt.boundary,
        "not_audibility_efficacy_unchanged_impact_or_hardware_evidence"
    );
}

#[test]
fn isochronic_modulation_survives_separate_bus_sum() {
    let rate = 48_000;
    let frames = rate as usize;
    let carrier: Vec<f32> = (0..frames)
        .map(|frame| {
            let t = frame as f64 / f64::from(rate);
            (0.22 * (TAU * 340.0 * t).sin() * (0.5 + 0.5 * (TAU * 10.0 * t).sin())) as f32
        })
        .collect();
    let mut config = binaural_config(frames);
    config.channel_map = vec!["mono".into()];
    config.bed_routes.truncate(1);
    config.probes = vec![IntegrityProbe {
        probe_id: "alpha-isochronic".into(),
        kind: ProbeKind::Isochronic,
        channels: vec![0],
        carrier_hz: 340.0,
        secondary_carrier_hz: None,
        modulation_hz: Some(10.0),
        spectral_half_width_hz: 1.0,
        min_spectral_margin_db: 6.0,
        min_temporal_margin_db: Some(6.0),
    }];
    let outcome = mix_environmental_soundscape(&[carrier], &config).unwrap();
    assert!(outcome.receipt.passed, "{:?}", outcome.receipt.probes);
    let observation = &outcome.receipt.probes[0];
    assert_eq!(observation.modulation_rate_drift_hz, Some(0.0));
    assert!(observation.modulation_depth_relative_error.unwrap() < 1.0e-5);
}

#[test]
fn peak_or_masking_failure_returns_no_composite() {
    let frames = 48_000;
    let carrier = vec![
        sine(400.0, 0.7, 48_000, frames, 0.0),
        sine(410.0, 0.7, 48_000, frames, 0.0),
    ];
    let mut config = binaural_config(frames);
    config.bed_gain_db = 0.0;
    config.true_peak_ceiling_dbtp = -6.0;
    let outcome = mix_environmental_soundscape(&carrier, &config).unwrap();
    assert!(!outcome.receipt.passed);
    assert!(outcome.output_channels.is_empty());
    assert!(outcome.environmental_channels.is_empty());
    assert!(!outcome.receipt.violations.is_empty());
    assert!(verify_environmental_mix_receipt(&outcome.receipt));
}

#[test]
fn explicit_multichannel_routes_do_not_change_unrouted_channels() {
    let frames = 4096;
    let carrier = vec![
        sine(220.0, 0.1, 48_000, frames, 0.0),
        sine(230.0, 0.1, 48_000, frames, 0.1),
        sine(240.0, 0.1, 48_000, frames, 0.2),
        sine(250.0, 0.1, 48_000, frames, 0.3),
    ];
    let mut config = binaural_config(frames);
    config.channel_map = vec![
        "fl".into(),
        "fr".into(),
        "body_left".into(),
        "body_right".into(),
    ];
    config.bed_routes = vec![BedRoute {
        source_channel: 0,
        output_channel: 2,
        gain_db: -12.0,
    }];
    config.probes = [220.0, 230.0, 240.0, 250.0]
        .into_iter()
        .enumerate()
        .map(|(channel, frequency)| IntegrityProbe {
            probe_id: format!("generic-channel-{channel}"),
            kind: ProbeKind::Generic,
            channels: vec![channel],
            carrier_hz: frequency,
            secondary_carrier_hz: None,
            modulation_hz: None,
            spectral_half_width_hz: 4.0,
            min_spectral_margin_db: 6.0,
            min_temporal_margin_db: None,
        })
        .collect();
    let outcome = mix_environmental_soundscape(&carrier, &config).unwrap();
    assert!(outcome.receipt.passed, "{:?}", outcome.receipt.violations);
    assert_eq!(outcome.output_channels[0], carrier[0]);
    assert_eq!(outcome.output_channels[1], carrier[1]);
    assert_eq!(outcome.output_channels[3], carrier[3]);
    assert!(
        outcome.environmental_channels[0]
            .iter()
            .all(|sample| *sample == 0.0)
    );
}

#[test]
fn crossfade_is_absolute_frame_deterministic() {
    let frames = 8192;
    let carrier = vec![sine(300.0, 0.1, 48_000, frames, 0.0)];
    let mut config = binaural_config(frames);
    config.channel_map = vec!["mono".into()];
    config.bed_routes.truncate(1);
    config.probes = vec![IntegrityProbe {
        probe_id: "generic".into(),
        kind: ProbeKind::Generic,
        channels: vec![0],
        carrier_hz: 300.0,
        secondary_carrier_hz: None,
        modulation_hz: None,
        spectral_half_width_hz: 4.0,
        min_spectral_margin_db: 0.0,
        min_temporal_margin_db: None,
    }];
    config.crossfade = Some(EnvironmentalCrossfade {
        previous_source: EnvironmentalSource {
            kind: EnvironmentalKind::Ocean,
            source_id: "ocean-default".into(),
            source_version: PROCEDURAL_SOURCE_VERSION.into(),
            seed: 3,
            granular: None,
        },
        start_frame: 1024,
        frame_count: 4096,
    });
    let first = mix_environmental_soundscape(&carrier, &config).unwrap();
    let second = mix_environmental_soundscape(&carrier, &config).unwrap();
    assert_eq!(first.environmental_channels, second.environmental_channels);
    assert_eq!(first.receipt.environmental, second.receipt.environmental);
    assert_ne!(
        first.receipt.current_source_sha256,
        first.receipt.previous_source_sha256.clone().unwrap()
    );

    let mut first_segment_config = config.clone();
    first_segment_config.frame_count = 4096;
    let first_segment =
        mix_environmental_soundscape(&[carrier[0][..4096].to_vec()], &first_segment_config)
            .unwrap();
    let mut resumed_config = config;
    resumed_config.start_frame = 4096;
    resumed_config.frame_count = 4096;
    let resumed =
        mix_environmental_soundscape(&[carrier[0][4096..].to_vec()], &resumed_config).unwrap();
    assert!(first_segment.receipt.passed && resumed.receipt.passed);
    let mut chunked_bed = first_segment.environmental_channels[0].clone();
    chunked_bed.extend(&resumed.environmental_channels[0]);
    assert_eq!(first.environmental_channels[0], chunked_bed);
}

#[test]
fn malformed_or_non_finite_requests_fail_before_output() {
    let mut config = binaural_config(128);
    config.channel_map[1] = "left_ear".into();
    let error =
        mix_environmental_soundscape(&[vec![0.0; 128], vec![0.0; 128]], &config).unwrap_err();
    assert_eq!(error, "duplicate_channel_label");

    let mut config = binaural_config(128);
    let mut carrier = vec![vec![0.0; 128], vec![0.0; 128]];
    carrier[0][4] = f32::NAN;
    let error = mix_environmental_soundscape(&carrier, &config).unwrap_err();
    assert_eq!(error, "carrier_contains_non_finite_sample");

    config.source.source_version = "unknown".into();
    let error =
        mix_environmental_soundscape(&[vec![0.0; 128], vec![0.0; 128]], &config).unwrap_err();
    assert!(error.starts_with("unsupported_source_version:"));

    let mut config = binaural_config(128);
    config.carrier_gain_db = -3.0;
    let error =
        mix_environmental_soundscape(&[vec![0.1; 128], vec![0.1; 128]], &config).unwrap_err();
    assert_eq!(error, "carrier_gain_db_must_be_zero_in_v1");
}

#[test]
fn compatibility_preview_has_no_hidden_peak_normalisation() {
    let (quiet, quiet_rms) = generate_soundscape(SoundscapeType::Rain, 48_000, 0.25, 0.2, 42);
    let (loud, loud_rms) = generate_soundscape(SoundscapeType::Rain, 48_000, 0.25, 0.4, 42);
    assert_eq!(quiet.len(), 12_000);
    assert!(loud_rms > quiet_rms * 1.99);
    for (&quiet_sample, &loud_sample) in quiet.iter().zip(&loud) {
        assert!((f64::from(loud_sample) - 2.0 * f64::from(quiet_sample)).abs() < 1.0e-7);
    }
}

#[test]
fn matrix_of_rates_kinds_seeds_and_levels_preserves_declared_carriers() {
    for rate in [8_000_u32, 44_100, 48_000, 96_000] {
        let frames = (rate / 4) as usize;
        let carrier = vec![
            sine(400.0, 0.15, rate, frames, 0.4),
            sine(410.0, 0.15, rate, frames, 0.4),
        ];
        for (kind, seed, bed_gain_db) in [
            (EnvironmentalKind::Rain, 0, -42.0),
            (EnvironmentalKind::Stream, 42, -36.0),
            (EnvironmentalKind::Night, u64::MAX, -30.0),
        ] {
            let mut config = binaural_config(frames);
            config.sample_rate_hz = rate;
            config.source.kind = kind;
            config.source.seed = seed;
            config.bed_gain_db = bed_gain_db;
            config.probes[0].spectral_half_width_hz = 4.0;
            let outcome = mix_environmental_soundscape(&carrier, &config).unwrap();
            assert!(
                outcome.receipt.passed,
                "rate={rate} kind={kind:?} seed={seed} violations={:?}",
                outcome.receipt.violations
            );
            assert!(verify_environmental_mix_receipt(&outcome.receipt));
        }
    }
}

#[test]
fn invalid_requests_keep_the_first_refusal_before_mixing() {
    let carrier = [vec![0.1; 128], vec![0.1; 128]];
    let mut config = binaural_config(128);
    config.start_frame = u64::MAX;
    config.probes[0].secondary_carrier_hz = None;
    config.probes[0].carrier_hz = f64::NAN;
    config.bed_routes.clear();
    let refuse =
        |c: &EnvironmentalMixConfig| mix_environmental_soundscape(&carrier, c).unwrap_err();
    assert_eq!(refuse(&config), "bed_route_count_out_of_range");
    config.bed_routes = binaural_config(128).bed_routes;
    assert_eq!(
        refuse(&config),
        format!(
            "invalid_probe_frequency_or_margin:{}",
            config.probes[0].probe_id
        )
    );
    config.probes[0].carrier_hz = 400.0;
    assert_eq!(
        refuse(&config),
        format!("invalid_binaural_probe:{}", config.probes[0].probe_id)
    );
    config.probes[0].secondary_carrier_hz = Some(410.0);
    assert_eq!(refuse(&config), "render_frame_interval_overflow");
}
