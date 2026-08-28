// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Audio Mastering

//! Gain-only mastering decisions and application.

use super::contracts::{MasteringPlan, QualityReport};
use super::receipt::verify_quality_report;

/// Create a gain-only mastering decision. No limiter, remix, dither, spatial
/// transform, or hidden intervention mutation is performed.
pub fn plan_mastering_gain(
    report: &QualityReport,
    target_integrated_lufs: f64,
    true_peak_ceiling_dbtp: f64,
) -> Result<MasteringPlan, String> {
    if !verify_quality_report(report) {
        return Err("quality report receipt is invalid or has been modified".into());
    }
    if !target_integrated_lufs.is_finite() || !true_peak_ceiling_dbtp.is_finite() {
        return Err("mastering targets must be finite".into());
    }
    let integrated = report
        .integrated_lufs
        .ok_or_else(|| "integrated loudness is unavailable for this programme".to_string())?;
    let true_peak = report
        .true_peak_dbtp
        .ok_or_else(|| "true peak is unavailable for this programme".to_string())?;
    let loudness_gain = target_integrated_lufs - integrated;
    let peak_gain = true_peak_ceiling_dbtp - true_peak;
    let (gain_db, limiting_constraint) = if peak_gain < loudness_gain {
        (peak_gain, "true_peak_ceiling")
    } else {
        (loudness_gain, "integrated_loudness_target")
    };
    Ok(MasteringPlan {
        schema_version: "fluctara.audio-mastering-plan.v1".into(),
        target_integrated_lufs,
        true_peak_ceiling_dbtp,
        gain_db,
        gain_linear: 10.0_f64.powf(gain_db / 20.0),
        predicted_integrated_lufs: integrated + gain_db,
        predicted_true_peak_dbtp: true_peak + gain_db,
        limiting_constraint: limiting_constraint.into(),
        phase_and_channel_transform: "none; uniform gain only".into(),
    })
}

/// Apply an approved gain-only plan without clipping or changing channel shape.
pub fn apply_mastering_gain(
    channels: &[Vec<f32>],
    plan: &MasteringPlan,
) -> Result<Vec<Vec<f32>>, String> {
    let mut output = Vec::with_capacity(channels.len());
    for channel in channels {
        let mut mastered = Vec::with_capacity(channel.len());
        for &sample in channel {
            let value = f64::from(sample) * plan.gain_linear;
            if !value.is_finite() || value.abs() > 1.0 {
                return Err("mastering plan would create non-finite or full-scale samples".into());
            }
            mastered.push(value as f32);
        }
        output.push(mastered);
    }
    Ok(output)
}
