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
    /// Arithmetic sample mean in linear full-scale units; empty input reports zero.
    pub dc_offset: f64,
    /// Root mean square in linear full-scale units; empty input reports zero.
    pub rms: f64,
    /// Maximum absolute sample in linear full-scale units.
    pub sample_peak: f32,
    /// Number of samples with absolute magnitude at least 1.0.
    pub full_scale_samples: usize,
}

/// Facts local to one boundary in one channel.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SeamObservation {
    /// Index of the first sample after the declared boundary.
    pub boundary_frame: usize,
    /// Signed after-minus-before sample difference in linear full-scale units.
    pub sample_jump: f64,
    /// Following slope minus preceding slope in linear sample units per frame.
    pub slope_jump: f64,
    /// Absolute boundary jump divided by local derivative RMS floored at 1e-15.
    pub jump_over_derivative_rms: f64,
    /// Local Hann-window power fraction at or above the configured high-band frequency.
    pub high_band_fraction: f64,
    /// Linear RMS over the approximately ±5 ms boundary region.
    pub edge_rms: f64,
    /// Linear RMS of the two outer shoulder regions, with available samples only.
    pub shoulder_rms: f64,
    /// Edge RMS divided by shoulder RMS floored at 1e-15.
    pub edge_to_shoulder_rms: f64,
}

/// Explicit-unit configuration for one deterministic quality decision.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct QualityConfig {
    /// PCM clock in frames per second, admitted in 8,000..=384,000.
    pub sample_rate_hz: u32,
    /// Absolute sample threshold in [0, 1); equality counts as silent.
    pub silence_threshold_linear: f64,
    /// Lower edge of high-band observations in hertz, admitted from zero below Nyquist.
    pub high_band_hz: f64,
    /// Power-of-two Hann FFT length of at least 64 frames; default 2,048.
    pub spectral_window_frames: usize,
    /// Positive finite maximum absolute sample level in linear full-scale units.
    pub max_sample_peak_linear: f64,
    /// Finite upper true-peak estimate threshold in dBTP; default −1.
    pub max_true_peak_dbtp: f64,
    /// Nonnegative maximum absolute per-channel mean in linear full-scale units.
    pub max_abs_dc_linear: f64,
    /// Largest allowed silent sample fraction across all channel/frame pairs, in [0, 1].
    pub max_silence_fraction: f64,
    /// Nonnegative absolute sample-jump threshold in linear full-scale units.
    pub max_seam_jump_linear: f64,
    /// Nonnegative upper threshold for the dimensionless seam jump/RMS ratio.
    pub max_seam_jump_over_derivative_rms: f64,
    /// Optional lower loudness bound in LUFS; an unavailable measurement fails this bound.
    pub min_integrated_lufs: Option<f64>,
    /// Optional upper loudness bound in LUFS; an unavailable measurement fails this bound.
    pub max_integrated_lufs: Option<f64>,
    /// Correlation at or below this finite value in [−1, 0] raises a polarity warning.
    pub polarity_warning_correlation: f64,
    /// Whether observed polarity warnings become report violations; default true.
    pub reject_polarity_warning: bool,
    /// Optional lowercase 64-hex digest of frame-interleaved little-endian f32 samples.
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
/// Per-channel frequency-domain measurements preventing mono downmix cancellation.
pub struct ChannelSpectralObservation {
    /// Zero-based channel index in input order.
    pub channel_index: usize,
    /// Power-weighted frequency of this channel, in hertz; zero for no power.
    pub centroid_hz: f64,
    /// Hann FFT power fraction at or above the configured high-band frequency.
    pub high_band_fraction: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
/// Mid `(L + R) / 2` and side `(L - R) / 2` stereo spectral decomposition.
pub struct MidSideSpectralObservation {
    /// Power-weighted frequency of the mid sum `(L + R) / 2`, in hertz.
    pub mid_centroid_hz: f64,
    /// High-band power fraction of the mid sum `(L + R) / 2`.
    pub mid_high_band_fraction: f64,
    /// Power-weighted frequency of the side difference `(L - R) / 2`, in hertz.
    pub side_centroid_hz: f64,
    /// High-band power fraction of the side difference `(L - R) / 2`.
    pub side_high_band_fraction: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
/// Frequency-domain measurements for one analyzed signal.
pub struct SpectralObservation {
    /// Power-weighted frequency of the averaged mono mix, in hertz; zero for no power.
    pub centroid_hz: f64,
    /// Hann FFT power fraction at or above the configured high-band frequency.
    pub high_band_fraction: f64,
    /// FFT window length in frames, including zero padding for a short input.
    pub window_frames: usize,
    /// Number of 50%-overlapping windows accumulated; a short input contributes one.
    pub windows_observed: usize,
    /// Per-channel spectral observations for multi-channel signals (`>= 2` channels).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub channels: Option<Vec<ChannelSpectralObservation>>,
    /// Mid/side spectral observations for stereo and multi-channel signals (`>= 2` channels).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub mid_side: Option<MidSideSpectralObservation>,
    /// Maximum high-band power fraction across individual channels (`>= 2` channels).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub max_channel_high_band_fraction: Option<f64>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
/// Cross-channel phase and correlation measurements.
pub struct ChannelPairObservation {
    /// Zero-based index of the first input channel in this pair.
    pub left_index: usize,
    /// Zero-based index of the second input channel in this pair.
    pub right_index: usize,
    /// Mean-centred sample correlation; zero when either channel has no variance.
    pub correlation: f64,
    /// Uncentred mid power divided by side power floored at 1e-30.
    pub mid_to_side_power_ratio: f64,
    /// Whether correlation is at or below the configured warning threshold.
    pub polarity_warning: bool,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
/// One failed audio-quality invariant with measured evidence.
pub struct QualityViolation {
    /// Stable metric label, including channel or seam indexes when applicable.
    pub metric: String,
    /// String representation of the measured value or the word unavailable.
    pub observed: String,
    /// String representation of the configured threshold or expected digest.
    pub limit: String,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
/// Complete objective quality assessment for a rendered audio asset.
pub struct QualityReport {
    /// Versioned report shape identifier from [`QUALITY_REPORT_SCHEMA`].
    pub schema_version: String,
    /// Versioned kernel identifier from [`QUALITY_ALGORITHM`].
    pub algorithm: String,
    /// Statement limiting this receipt to objective signal-quality evidence.
    pub authority: String,
    /// Kernel-carried bounded validation description; not a new certification receipt.
    pub standards_conformance: String,
    /// Declared weighting/gating/layout method and unsupported-layout limitation.
    pub loudness_method: String,
    /// Declared FIR estimate method, distinguishing the 48 kHz reference clock.
    pub true_peak_method: String,
    /// Canonical serialization identifier: Rust f64 values formatted to nine decimals.
    pub receipt_format: String,
    /// PCM clock used by this analysis, in frames per second.
    pub sample_rate_hz: u32,
    /// Number of planar channels included in observations and the sample digest.
    pub channels: usize,
    /// Equal per-channel frame count, excluding any spectral zero padding.
    pub frames: usize,
    /// Frame count divided by sample rate, in seconds.
    pub duration_s: f64,
    /// Gated loudness in LUFS; absent for unsupported layouts or no admitted blocks.
    pub integrated_lufs: Option<f64>,
    /// Largest absolute sample across channels in linear full-scale units.
    pub sample_peak_linear: f64,
    /// Largest FIR channel-peak estimate in dBTP; absent for all-zero input.
    pub true_peak_dbtp: Option<f64>,
    /// Fraction of all channel/frame samples at or below the configured silence threshold.
    pub silence_fraction: f64,
    /// Whole-channel observations in planar input order.
    pub channel_observations: Vec<ChannelObservation>,
    /// One observation for each distinct unordered channel pair.
    pub channel_pair_observations: Vec<ChannelPairObservation>,
    /// Hann FFT observations over the arithmetic mono average of input channels.
    pub spectral: SpectralObservation,
    /// Outer order follows supplied boundaries; inner order follows input channels.
    pub seams: Vec<Vec<SeamObservation>>,
    /// Lowercase SHA-256 of frame-interleaved little-endian f32 sample bytes.
    pub audio_sha256: String,
    /// Lowercase SHA-256 binding algorithm and exact binary configuration values.
    pub configuration_sha256: String,
    /// Lowercase SHA-256 of canonical report fields excluding this field itself.
    pub receipt_sha256: String,
    /// Every threshold or expected-sample-digest failure found by the analysis.
    pub violations: Vec<QualityViolation>,
    /// True exactly when violations is empty; no clinical or perceptual meaning.
    pub passed: bool,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
/// Quality measurements captured after a codec round trip.
pub struct CodecSurvivalObservation {
    /// Number of aligned planar channel pairs compared.
    pub channels: usize,
    /// Equal number of frames compared per channel.
    pub frames_compared: usize,
    /// Mean-centred direct-channel correlations in input order; zero for no variance.
    pub correlation_by_channel: Vec<f64>,
    /// Total signal/error power ratio in dB; absent when either power is zero.
    pub snr_db: Option<f64>,
    /// Largest absolute decoded-minus-reference sample difference across channels.
    pub max_absolute_error_linear: f64,
    /// Stereo heuristic: swapped mean correlation exceeds direct correlation by over 0.05.
    pub suspected_channel_swap: bool,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
/// Deterministic mastering actions derived from a quality report.
pub struct MasteringPlan {
    /// Versioned gain-only plan shape identifier.
    pub schema_version: String,
    /// Requested programme loudness target in LUFS.
    pub target_integrated_lufs: f64,
    /// Requested true-peak estimate ceiling in dBTP.
    pub true_peak_ceiling_dbtp: f64,
    /// Uniform gain in dB, limited by the stricter loudness or peak constraint.
    pub gain_db: f64,
    /// Uniform sample multiplier equal to 10^(gain_db / 20).
    pub gain_linear: f64,
    /// Original measured LUFS plus the planned gain in dB.
    pub predicted_integrated_lufs: f64,
    /// Original measured dBTP plus the planned gain in dB.
    pub predicted_true_peak_dbtp: f64,
    /// Either true_peak_ceiling or integrated_loudness_target.
    pub limiting_constraint: String,
    /// Declared no phase/channel transform: uniform gain only.
    pub phase_and_channel_transform: String,
}
