// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Browser bindings of sensor projection and artefact cleaning

//! Browser bindings of sensor projection and artefact cleaning.

use crate::{WasmArtifactPipeline, WasmSensorProjector};
use core::f64::consts::TAU;
use fluctara_dsp_core::pcg::ScalarNormalStream;

const RATE_HZ: f64 = 256.0;
const BLOCK: usize = 128;

/// Channel-major block of `channels` equal rows built from the sample time in seconds.
fn rows(channels: usize, start: usize, value: impl Fn(usize, f64) -> f64) -> Vec<f64> {
    (0..channels)
        .flat_map(|channel| {
            let value = &value;
            (start..start + BLOCK).map(move |t| value(channel, t as f64 / RATE_HZ))
        })
        .collect()
}

fn motion(axis: usize, s: f64) -> f64 {
    match axis {
        0 => 1.2 * (TAU * 2.0 * s).sin(),
        1 => 0.8 * (TAU * 1.3 * s + 0.4).sin(),
        _ => 0.6 * (TAU * 2.9 * s).sin(),
    }
}

fn rms_error(a: &[f64], b: &[f64]) -> f64 {
    (a.iter().zip(b).map(|(x, y)| (x - y).powi(2)).sum::<f64>() / a.len() as f64).sqrt()
}

#[test]
fn a_configured_projector_has_no_active_stream_before_the_first_frame() {
    let mut projector = WasmSensorProjector::default();
    assert_eq!(projector.active_stream_count(), 0);
    projector
        .configure_channel(
            "muse",
            0,
            r#"{"mode":"auto","center_hz":10.0,"transport_latency_s":0.02,
                "transport_jitter_s":0.001,"kuramoto_obs_idx":3}"#,
        )
        .expect("a valid channel configuration is taken");
    assert_eq!(projector.active_stream_count(), 0);
    projector.reset();
    assert_eq!(projector.active_stream_count(), 0);
}

#[test]
fn both_motion_cancellers_reduce_the_error_of_a_four_channel_recording() {
    for (imu_mode, least_gain) in [(0_u8, 3.0), (1, 1.5)] {
        let mut pipeline =
            WasmArtifactPipeline::new(RATE_HZ, 4, 3, imu_mode, 1).expect("valid pipeline");
        assert_eq!(pipeline.active_mode(), "channel_micro_veto_fallback");
        assert!(!pipeline.is_asr_calibrated());
        let (mut before, mut after, mut cancelled) = (0.0_f64, 0.0_f64, 0.0_f64);
        for block in 0..16 {
            let start = block * BLOCK;
            let clean = rows(4, start, |_, s| 10.0 * (TAU * 10.0 * s).sin());
            let dirty = rows(4, start, |_, s| {
                10.0 * (TAU * 10.0 * s).sin() + 22.0 * motion(0, s) - 14.0 * motion(1, s)
                    + 8.0 * motion(2, s)
            });
            let output = pipeline
                .process_block_flat(&dirty, BLOCK, Some(rows(3, start, motion)))
                .expect("a complete block is processed");
            assert_eq!(output.len(), dirty.len());
            assert_eq!(pipeline.last_mode(), "channel_micro_veto_fallback");
            assert_eq!(pipeline.last_asr_rejected_components(), 0);
            cancelled = cancelled.max(pipeline.last_imu_cancelled_rms());
            if block >= 8 {
                before += rms_error(&clean, &dirty);
                after += rms_error(&clean, &output);
            }
        }
        assert!(
            cancelled > 5.0,
            "mode {imu_mode} cancelled only {cancelled}"
        );
        assert!(
            before > least_gain * after,
            "mode {imu_mode}: error {before} before and {after} after"
        );
    }
}

#[test]
fn a_block_without_motion_axes_ignores_the_reference_and_names_the_vetoed_channel() {
    let mut pipeline = WasmArtifactPipeline::new(RATE_HZ, 4, 0, 0, 1).expect("valid pipeline");
    let quiet = rows(4, 0, |_, s| 8.0 * (TAU * 10.0 * s).sin());
    let output = pipeline
        .process_block_flat(&quiet, BLOCK, Some(vec![1.0; 5]))
        .expect("a reference without axes is not read");
    assert_eq!(output.len(), quiet.len());
    assert!(!pipeline.last_block_vetoed());
    assert_eq!(pipeline.last_micro_veto_mask(), 0);
    assert_eq!(pipeline.last_imu_cancelled_rms(), 0.0);

    // A jaw clench (36 and 40 Hz) on the third channel only.
    let clenched = rows(4, BLOCK, |channel, s| {
        let burst = 18.0 * ((TAU * 36.0 * s).sin() + (TAU * 40.0 * s).sin());
        8.0 * (TAU * 10.0 * s).sin() + if channel == 2 { burst } else { 0.0 }
    });
    pipeline
        .process_block_flat(&clenched, BLOCK, None)
        .expect("the burst is processed");
    assert!(pipeline.last_block_vetoed());
    assert_eq!(pipeline.last_micro_veto_mask(), 0b100);
}

#[test]
fn eight_channels_calibrate_lock_the_mains_and_keep_the_calibration_over_a_reset() {
    let mut pipeline = WasmArtifactPipeline::default_for(RATE_HZ, 8, 0).expect("valid pipeline");
    let mut noise = ScalarNormalStream::new(0xBEEF_CAFE);
    let baseline: Vec<f64> = (0..8 * 1024).map(|_| 5.0 * noise.next_normal()).collect();
    pipeline
        .calibrate_asr_flat(&baseline, 1024)
        .expect("a quiet baseline calibrates");
    assert!(pipeline.is_asr_calibrated());
    assert_eq!(pipeline.active_mode(), "online_asr");

    for mains in [60.0, 50.0] {
        assert!(pipeline.active_mains_hz().is_nan());
        let hum = rows(8, 0, |_, s| 20.0 * (TAU * mains * s).sin());
        pipeline
            .process_block_flat(&hum, BLOCK, None)
            .expect("the hum is processed");
        assert_eq!(pipeline.last_active_mains_hz(), mains);
        assert_eq!(pipeline.active_mains_hz(), mains);
        assert_eq!(pipeline.last_mode(), "online_asr");
        pipeline.reset();
        assert!(pipeline.is_asr_calibrated());
    }
}

#[test]
fn the_mains_code_selects_the_notch() {
    let tone = |mains: f64| rows(1, 0, move |_, s| 20.0 * (TAU * mains * s).sin());
    for (code, expected) in [(1_u8, None), (2, Some(50.0)), (3, Some(60.0))] {
        let mut pipeline =
            WasmArtifactPipeline::new(RATE_HZ, 1, 0, 0, code).expect("valid pipeline");
        pipeline
            .process_block_flat(&tone(60.0), BLOCK, None)
            .expect("the tone is processed");
        let locked = pipeline.last_active_mains_hz();
        assert_eq!(
            (!locked.is_nan()).then_some(locked),
            expected,
            "code {code}"
        );
    }
}
