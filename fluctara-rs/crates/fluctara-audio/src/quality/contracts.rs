// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Audio Quality Contracts

//! Configuration and serializable report contracts.

use serde::{Deserialize, Serialize};

/// Versioned contract emitted by the deterministic quality kernel.
pub const QUALITY_REPORT_SCHEMA: &str = "fluctara.audio-quality-report.v2";
/// Algorithm bundle identifier. Changing a filter, window, unit, or threshold
/// interpretation requires a new identifier even when the JSON shape is stable.
pub const QUALITY_ALGORITHM: &str = "fluctara-aqk-bs1770-5-v2";

/// Whole-channel sample-domain facts.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ChannelObservation {
    pub dc_offset: f64,
    pub rms: f64,
    pub sample_peak: f32,
    pub full_scale_samples: usize,
}

/// Facts local to one boundary in one channel.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SeamObservation {
    pub boundary_frame: usize,
    pub sample_jump: f64,
    pub slope_jump: f64,
    pub jump_over_derivative_rms: f64,
    pub high_band_fraction: f64,
    pub edge_rms: f64,
    pub shoulder_rms: f64,
    pub edge_to_shoulder_rms: f64,
}

/// Explicit-unit configuration for one deterministic quality decision.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct QualityConfig {
    pub sample_rate_hz: u32,
    pub silence_threshold_linear: f64,
    pub high_band_hz: f64,
    pub spectral_window_frames: usize,
    pub max_sample_peak_linear: f64,
    pub max_true_peak_dbtp: f64,
    pub max_abs_dc_linear: f64,
    pub max_silence_fraction: f64,
    pub max_seam_jump_linear: f64,
    pub max_seam_jump_over_derivative_rms: f64,
    pub min_integrated_lufs: Option<f64>,
    pub max_integrated_lufs: Option<f64>,
    pub polarity_warning_correlation: f64,
    pub reject_polarity_warning: bool,
    pub expected_audio_sha256: Option<String>,
}

impl Default for QualityConfig {
    fn default() -> Self {
        Self {
            sample_rate_hz: 48_000,
            silence_threshold_linear: 1.0e-8,
            high_band_hz: 16_000.0,
            spectral_window_frames: 2_048,
            max_sample_peak_linear: 1.0,
            max_true_peak_dbtp: -1.0,
            max_abs_dc_linear: 0.01,
            max_silence_fraction: 0.98,
            max_seam_jump_linear: 0.05,
            max_seam_jump_over_derivative_rms: 8.0,
            min_integrated_lufs: None,
            max_integrated_lufs: None,
            polarity_warning_correlation: -0.98,
            reject_polarity_warning: true,
            expected_audio_sha256: None,
        }
    }
}

impl QualityConfig {
    pub(super) fn validate(&self) -> Result<(), String> {
        if self.sample_rate_hz < 8_000 || self.sample_rate_hz > 384_000 {
            return Err("sample_rate_hz must be in 8000..=384000".into());
        }
        if !(0.0..1.0).contains(&self.silence_threshold_linear) {
            return Err("silence_threshold_linear must be in [0, 1)".into());
        }
        let nyquist = f64::from(self.sample_rate_hz) / 2.0;
        if !(0.0..nyquist).contains(&self.high_band_hz) {
            return Err("high_band_hz must be positive and below Nyquist".into());
        }
        if self.spectral_window_frames < 64
            || !self.spectral_window_frames.is_power_of_two()
            || [
                self.max_sample_peak_linear,
                self.max_true_peak_dbtp,
                self.max_abs_dc_linear,
                self.max_silence_fraction,
                self.max_seam_jump_linear,
                self.max_seam_jump_over_derivative_rms,
                self.polarity_warning_correlation,
            ]
            .iter()
            .any(|value| !value.is_finite())
            || self.max_sample_peak_linear <= 0.0
            || self.max_abs_dc_linear < 0.0
            || !(0.0..=1.0).contains(&self.max_silence_fraction)
            || self.max_seam_jump_linear < 0.0
            || self.max_seam_jump_over_derivative_rms < 0.0
            || !(-1.0..=0.0).contains(&self.polarity_warning_correlation)
        {
            return Err("invalid quality threshold or spectral window".into());
        }
        if [self.min_integrated_lufs, self.max_integrated_lufs]
            .iter()
            .flatten()
            .any(|value| !value.is_finite())
        {
            return Err("integrated loudness thresholds must be finite".into());
        }
        if self
            .min_integrated_lufs
            .zip(self.max_integrated_lufs)
            .is_some_and(|(minimum, maximum)| minimum > maximum)
        {
            return Err("min_integrated_lufs cannot exceed max_integrated_lufs".into());
        }
        if self.expected_audio_sha256.as_ref().is_some_and(|digest| {
            digest.len() != 64
                || !digest
                    .bytes()
                    .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
        }) {
            return Err("expected_audio_sha256 must be 64 hexadecimal characters".into());
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
/// Frequency-domain measurements for one analyzed signal.
pub struct SpectralObservation {
    pub centroid_hz: f64,
    pub high_band_fraction: f64,
    pub window_frames: usize,
    pub windows_observed: usize,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
/// Cross-channel phase and correlation measurements.
pub struct ChannelPairObservation {
    pub left_index: usize,
    pub right_index: usize,
    pub correlation: f64,
    pub mid_to_side_power_ratio: f64,
    pub polarity_warning: bool,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
/// One failed audio-quality invariant with measured evidence.
pub struct QualityViolation {
    pub metric: String,
    pub observed: String,
    pub limit: String,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
/// Complete objective quality assessment for a rendered audio asset.
pub struct QualityReport {
    pub schema_version: String,
    pub algorithm: String,
    pub authority: String,
    pub standards_conformance: String,
    pub loudness_method: String,
    pub true_peak_method: String,
    pub receipt_format: String,
    pub sample_rate_hz: u32,
    pub channels: usize,
    pub frames: usize,
    pub duration_s: f64,
    pub integrated_lufs: Option<f64>,
    pub sample_peak_linear: f64,
    pub true_peak_dbtp: Option<f64>,
    pub silence_fraction: f64,
    pub channel_observations: Vec<ChannelObservation>,
    pub channel_pair_observations: Vec<ChannelPairObservation>,
    pub spectral: SpectralObservation,
    pub seams: Vec<Vec<SeamObservation>>,
    pub audio_sha256: String,
    pub configuration_sha256: String,
    pub receipt_sha256: String,
    pub violations: Vec<QualityViolation>,
    pub passed: bool,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
/// Quality measurements captured after a codec round trip.
pub struct CodecSurvivalObservation {
    pub channels: usize,
    pub frames_compared: usize,
    pub correlation_by_channel: Vec<f64>,
    pub snr_db: Option<f64>,
    pub max_absolute_error_linear: f64,
    pub suspected_channel_swap: bool,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
/// Deterministic mastering actions derived from a quality report.
pub struct MasteringPlan {
    pub schema_version: String,
    pub target_integrated_lufs: f64,
    pub true_peak_ceiling_dbtp: f64,
    pub gain_db: f64,
    pub gain_linear: f64,
    pub predicted_integrated_lufs: f64,
    pub predicted_true_peak_dbtp: f64,
    pub limiting_constraint: String,
    pub phase_and_channel_transform: String,
}
