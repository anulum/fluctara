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
/// Targets are LUFS and dBTP. The uniform gain is the smaller of the requested
/// loudness increase and remaining true-peak headroom. A verified receipt with
/// existing quality violations is still accepted; approval is external to this API.
///
/// # Errors
/// Rejects inconsistent report receipts, non-finite targets or absent loudness
/// or true-peak observations. Predicted values require remeasurement after render.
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

/// Apply uniform linear gain while refusing non-finite or over-full-scale output.
/// Uses only `plan.gain_linear`; it does not verify plan approval, its other
/// fields, rectangular channel shape or the input's identity against a report.
/// Empty/ragged inputs retain their shapes; exact full-scale samples are allowed.
///
/// # Errors
/// Rejects a multiplied sample when non-finite or outside `[-1, 1]`.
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
