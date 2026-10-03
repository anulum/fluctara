// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Audio Quality Analysis

//! Deterministic quality analysis orchestration.

use sha2::{Digest, Sha256};

use crate::ebu::{integrated_loudness, true_peak_linear};

use super::channel::{observe_channel, observe_seam};
use super::contracts::{
    QUALITY_ALGORITHM, QUALITY_REPORT_SCHEMA, QualityConfig, QualityReport, QualityViolation,
    SeamObservation,
};
use super::receipt::quality_report_digest;
use super::spectral::{channel_pair, fft_power};

fn db(value: f64) -> Option<f64> {
    (value > 0.0).then(|| 20.0 * value.log10())
}

fn audio_sha256(channels: &[Vec<f32>]) -> String {
    let frames = channels.first().map_or(0, Vec::len);
    let mut hasher = Sha256::new();
    for frame in 0..frames {
        for channel in channels {
            hasher.update(channel[frame].to_le_bytes());
        }
    }
    hex::encode(hasher.finalize())
}

fn configuration_sha256(config: &QualityConfig) -> String {
    let mut hasher = Sha256::new();
    hasher.update(QUALITY_ALGORITHM.as_bytes());
    hasher.update(config.sample_rate_hz.to_le_bytes());
    for value in [
        config.silence_threshold_linear,
        config.high_band_hz,
        config.max_sample_peak_linear,
        config.max_true_peak_dbtp,
        config.max_abs_dc_linear,
        config.max_silence_fraction,
        config.max_seam_jump_linear,
        config.max_seam_jump_over_derivative_rms,
        config.polarity_warning_correlation,
    ] {
        hasher.update(value.to_le_bytes());
    }
    hasher.update((config.spectral_window_frames as u64).to_le_bytes());
    for value in [config.min_integrated_lufs, config.max_integrated_lufs] {
        match value {
            Some(value) => {
                hasher.update([1]);
                hasher.update(value.to_le_bytes());
            }
            None => hasher.update([0]),
        }
    }
    hasher.update([u8::from(config.reject_polarity_warning)]);
    match config.expected_audio_sha256.as_ref() {
        Some(value) => {
            hasher.update([1]);
            hasher.update(value.as_bytes());
        }
        None => hasher.update([0]),
    }
    hex::encode(hasher.finalize())
}

fn violation(metric: &str, observed: impl ToString, limit: impl ToString) -> QualityViolation {
    QualityViolation {
        metric: metric.into(),
        observed: observed.to_string(),
        limit: limit.to_string(),
    }
}

/// Analyze planar PCM and issue a deterministic, hash-bound, fail-closed report.
///
/// Channels must have equal non-empty shapes and finite samples. `boundaries`
/// contains indexes of first samples after seams, in the desired report order.
/// Threshold failures return `Ok` with violations and `passed == false`.
/// Loudness can be absent for short/silent material or undeclared channel layouts;
/// configured loudness bounds then produce violations. Spectral observations use
/// the arithmetic mono average, so opposite-polarity channels can cancel.
///
/// # Errors
/// Rejects invalid configuration, empty/unequal channels, non-finite samples or
/// boundaries without two previous samples and one following sample. Canonical
/// receipt serialization errors are propagated. No hardware or listening test
/// is performed, and no maximum allocation bound is imposed here.
pub fn analyze_quality(
    channels: &[Vec<f32>],
    boundaries: &[usize],
    config: &QualityConfig,
) -> Result<QualityReport, String> {
    config.validate()?;
    if channels.is_empty() || channels.iter().any(Vec::is_empty) {
        return Err("at least one non-empty channel is required".into());
    }
    let frames = channels[0].len();
    if channels.iter().any(|channel| channel.len() != frames) {
        return Err("all channels must have the same frame count".into());
    }
    if channels.iter().flatten().any(|sample| !sample.is_finite()) {
        return Err("all samples must be finite".into());
    }
    if boundaries
        .iter()
        .any(|&boundary| boundary < 2 || boundary >= frames.saturating_sub(1))
    {
        return Err("every boundary must leave two prior and one following sample".into());
    }

    let channel_observations: Vec<_> = channels
        .iter()
        .map(|channel| observe_channel(channel))
        .collect();
    let sample_peak_linear = channel_observations
        .iter()
        .map(|observation| f64::from(observation.sample_peak))
        .fold(0.0, f64::max);
    let true_peak_linear = channels
        .iter()
        .map(|channel| true_peak_linear(channel))
        .fold(0.0, f64::max);
    let true_peak_dbtp = db(true_peak_linear);
    let silent = channels
        .iter()
        .flatten()
        .filter(|sample| f64::from(sample.abs()) <= config.silence_threshold_linear)
        .count();
    let silence_fraction = silent as f64 / (frames * channels.len()) as f64;
    let integrated_lufs = integrated_loudness(channels, config.sample_rate_hz);
    let mono_mix: Vec<f32> = (0..frames)
        .map(|frame| {
            channels.iter().map(|channel| channel[frame]).sum::<f32>() / channels.len() as f32
        })
        .collect();
    let spectral = fft_power(
        &mono_mix,
        config.spectral_window_frames,
        config.sample_rate_hz,
        config.high_band_hz,
    );
    let mut channel_pair_observations = Vec::new();
    for left_index in 0..channels.len() {
        for right_index in left_index + 1..channels.len() {
            channel_pair_observations.push(channel_pair(
                &channels[left_index],
                &channels[right_index],
                left_index,
                right_index,
                config.polarity_warning_correlation,
            ));
        }
    }
    let seams: Vec<Vec<SeamObservation>> = boundaries
        .iter()
        .map(|&boundary| {
            channels
                .iter()
                .filter_map(|channel| {
                    observe_seam(
                        channel,
                        boundary,
                        config.sample_rate_hz,
                        20.0,
                        config.high_band_hz,
                    )
                })
                .collect()
        })
        .collect();
    let audio_sha256 = audio_sha256(channels);
    let configuration_sha256 = configuration_sha256(config);
    let mut violations = Vec::new();
    if sample_peak_linear > config.max_sample_peak_linear {
        violations.push(violation(
            "sample_peak_linear",
            sample_peak_linear,
            config.max_sample_peak_linear,
        ));
    }
    match true_peak_dbtp {
        Some(value) if value > config.max_true_peak_dbtp => {
            violations.push(violation(
                "true_peak_dbtp",
                value,
                config.max_true_peak_dbtp,
            ));
        }
        _ => {}
    }
    for (index, observation) in channel_observations.iter().enumerate() {
        if observation.dc_offset.abs() > config.max_abs_dc_linear {
            violations.push(violation(
                &format!("channel_{index}.abs_dc_linear"),
                observation.dc_offset.abs(),
                config.max_abs_dc_linear,
            ));
        }
    }
    if silence_fraction > config.max_silence_fraction {
        violations.push(violation(
            "silence_fraction",
            silence_fraction,
            config.max_silence_fraction,
        ));
    }
    for (boundary_index, boundary) in seams.iter().enumerate() {
        for (channel_index, observation) in boundary.iter().enumerate() {
            if observation.sample_jump.abs() > config.max_seam_jump_linear {
                violations.push(violation(
                    &format!("seam_{boundary_index}.channel_{channel_index}.sample_jump_linear"),
                    observation.sample_jump.abs(),
                    config.max_seam_jump_linear,
                ));
            }
            if observation.jump_over_derivative_rms > config.max_seam_jump_over_derivative_rms {
                violations.push(violation(
                    &format!(
                        "seam_{boundary_index}.channel_{channel_index}.jump_over_derivative_rms"
                    ),
                    observation.jump_over_derivative_rms,
                    config.max_seam_jump_over_derivative_rms,
                ));
            }
        }
    }
    if let Some(minimum) = config.min_integrated_lufs {
        match integrated_lufs {
            Some(value) if value < minimum => {
                violations.push(violation("integrated_lufs.minimum", value, minimum))
            }
            None => violations.push(violation("integrated_lufs.minimum", "unavailable", minimum)),
            _ => {}
        }
    }
    if let Some(maximum) = config.max_integrated_lufs {
        match integrated_lufs {
            Some(value) if value > maximum => {
                violations.push(violation("integrated_lufs.maximum", value, maximum))
            }
            None => violations.push(violation("integrated_lufs.maximum", "unavailable", maximum)),
            _ => {}
        }
    }
    for pair in channel_pair_observations
        .iter()
        .filter(|pair| config.reject_polarity_warning && pair.polarity_warning)
    {
        violations.push(violation(
            &format!(
                "channel_pair_{}_{}.polarity_correlation",
                pair.left_index, pair.right_index
            ),
            pair.correlation,
            config.polarity_warning_correlation,
        ));
    }
    if config
        .expected_audio_sha256
        .as_ref()
        .is_some_and(|expected| expected != &audio_sha256)
    {
        violations.push(violation(
            "audio_sha256",
            &audio_sha256,
            config.expected_audio_sha256.as_deref().unwrap_or_default(),
        ));
    }
    let passed = violations.is_empty();
    let mut report = QualityReport {
        schema_version: QUALITY_REPORT_SCHEMA.into(),
        algorithm: QUALITY_ALGORITHM.into(),
        authority: "objective signal-quality evidence; not audibility, therapeutic efficacy, or unchanged-impact evidence".into(),
        standards_conformance: "applicable EBU Loudness Test Set v5.0 file-based minimum-requirement vectors passed at 48 kHz; bounded implementation evidence, not certification or accuracy beyond the tested surface".into(),
        loudness_method: "BS.1770-5 K-weighted 400 ms absolute/relative gate with declared mono, stereo, 5.0, or 5.1 channel roles; unavailable for undeclared layouts".into(),
        true_peak_method: if config.sample_rate_hz == 48_000 {
            "ITU-R BS.1770-5 Annex 2 four-phase FIR at 192 kHz"
        } else {
            "four-phase FIR estimate; Annex 2 formal reference is 48 kHz"
        }
        .into(),
        receipt_format: "sha256-canonical-json-rust-f64-9-v1".into(),
        sample_rate_hz: config.sample_rate_hz,
        channels: channels.len(),
        frames,
        duration_s: frames as f64 / f64::from(config.sample_rate_hz),
        integrated_lufs,
        sample_peak_linear,
        true_peak_dbtp,
        silence_fraction,
        channel_observations,
        channel_pair_observations,
        spectral,
        seams,
        audio_sha256,
        configuration_sha256,
        receipt_sha256: String::new(),
        violations,
        passed,
    };
    report.receipt_sha256 = quality_report_digest(&report)?;
    Ok(report)
}
