// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Vibration weighting, cumulative dose and monotonic taper

//! Vibration weighting, cumulative dose and monotonic taper.

use super::filter::{Biquad64, design_iso_weighting_sections};
use super::{
    DEFAULT_UNCALIBRATED_PROXY_EAV_A8_FS, DEFAULT_UNCALIBRATED_PROXY_ELV_A8_FS, EIGHT_HOUR_SECONDS,
    ISO_2631_CALIBRATED_AUTHORITY, ISO_2631_EAV_A8_M_S2, ISO_2631_ELV_A8_M_S2,
    ISO_2631_PROXY_AUTHORITY, ISO_5349_CALIBRATED_AUTHORITY, ISO_5349_EAV_A8_M_S2,
    ISO_5349_ELV_A8_M_S2, ISO_5349_PROXY_AUTHORITY, SOURCE_ISO_2631_1, SOURCE_ISO_5349_1,
    validate_sample_rate,
};
use core::f64::consts::PI;
use serde::{Deserialize, Serialize};

/// Normative human-vibration frequency-weighting curve.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum VibrationWeighting {
    /// ISO 2631-1:1997 vertical whole-body weighting (`z`-axis seated/recumbent).
    #[serde(rename = "iso_2631_wk")]
    Iso2631Wk,
    /// ISO 2631-1:1997 horizontal whole-body weighting (`x`/`y`-axis seated/recumbent).
    #[serde(rename = "iso_2631_wd")]
    Iso2631Wd,
    /// ISO 5349-1:2001 hand-arm / localized peripheral vibration weighting.
    #[serde(rename = "iso_5349_wh")]
    Iso5349Wh,
}

impl VibrationWeighting {
    /// Stable string identifier for cross-runtime contracts.
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Iso2631Wk => "iso_2631_wk",
            Self::Iso2631Wd => "iso_2631_wd",
            Self::Iso5349Wh => "iso_5349_wh",
        }
    }

    /// Parse a weighting identifier string.
    pub fn parse(value: &str) -> Result<Self, String> {
        match value.trim().to_ascii_lowercase().as_str() {
            "iso_2631_wk" | "wk" => Ok(Self::Iso2631Wk),
            "iso_2631_wd" | "wd" => Ok(Self::Iso2631Wd),
            "iso_5349_wh" | "wh" => Ok(Self::Iso5349Wh),
            other => Err(format!("unknown vibration weighting '{other}'")),
        }
    }

    /// Normative daily exposure action value `A(8)` in `m/s²` (EU Directive 2002/44/EC).
    pub const fn eav_a8_m_s2(self) -> f64 {
        match self {
            Self::Iso2631Wk | Self::Iso2631Wd => ISO_2631_EAV_A8_M_S2,
            Self::Iso5349Wh => ISO_5349_EAV_A8_M_S2,
        }
    }

    /// Normative daily exposure limit value `A(8)` in `m/s²` (EU Directive 2002/44/EC).
    pub const fn elv_a8_m_s2(self) -> f64 {
        match self {
            Self::Iso2631Wk | Self::Iso2631Wd => ISO_2631_ELV_A8_M_S2,
            Self::Iso5349Wh => ISO_5349_ELV_A8_M_S2,
        }
    }

    /// Normative primary-source citation string for this weighting curve.
    pub const fn source(self) -> &'static str {
        match self {
            Self::Iso2631Wk | Self::Iso2631Wd => SOURCE_ISO_2631_1,
            Self::Iso5349Wh => SOURCE_ISO_5349_1,
        }
    }
}

/// Advisory exposure tier for cumulative vibration-dose tracking.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum VibrationDoseStatus {
    /// Below daily exposure action value (`EAV`); full unattenuated taper (`1.0`).
    Nominal,
    /// Between `EAV` and `ELV`; smooth monotonic cosine dose taper active in `(0, 1)`.
    Tapering,
    /// At or above daily exposure limit value (`ELV`); dose taper clamped to `0.0`.
    LimitReached,
}

/// Configuration for [`VibrationDoseTracker`].
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct VibrationDoseConfig {
    /// Normative ISO weighting curve (`W_k`, `W_d`, or `W_h`).
    pub weighting: VibrationWeighting,
    /// Externally measured transducer sensitivity in `m/s²` per full-scale digital unit (`None` when uncalibrated).
    pub calibration_m_s2_per_fs: Option<f64>,
    /// Uncalibrated digital proxy `A(8)` action threshold in full-scale RMS units (used only when uncalibrated).
    pub proxy_eav_a8_fs: f64,
    /// Uncalibrated digital proxy `A(8)` limit threshold in full-scale RMS units (used only when uncalibrated).
    pub proxy_elv_a8_fs: f64,
}

impl VibrationDoseConfig {
    /// Construct a default uncalibrated digital-proxy configuration for `weighting`.
    pub const fn uncalibrated(weighting: VibrationWeighting) -> Self {
        Self {
            weighting,
            calibration_m_s2_per_fs: None,
            proxy_eav_a8_fs: DEFAULT_UNCALIBRATED_PROXY_EAV_A8_FS,
            proxy_elv_a8_fs: DEFAULT_UNCALIBRATED_PROXY_ELV_A8_FS,
        }
    }

    /// Construct an accelerometer-calibrated dose configuration with `sensitivity_m_s2_per_fs > 0`.
    pub const fn calibrated(weighting: VibrationWeighting, sensitivity_m_s2_per_fs: f64) -> Self {
        Self {
            weighting,
            calibration_m_s2_per_fs: Some(sensitivity_m_s2_per_fs),
            proxy_eav_a8_fs: DEFAULT_UNCALIBRATED_PROXY_EAV_A8_FS,
            proxy_elv_a8_fs: DEFAULT_UNCALIBRATED_PROXY_ELV_A8_FS,
        }
    }

    /// Validate all finite positive thresholds fail-closed.
    pub fn validate(&self) -> Result<(), String> {
        if let Some(s) = self.calibration_m_s2_per_fs
            && (!s.is_finite() || s <= 0.0)
        {
            return Err("calibration_m_s2_per_fs must be finite and positive".to_string());
        }
        if !self.proxy_eav_a8_fs.is_finite()
            || !self.proxy_elv_a8_fs.is_finite()
            || self.proxy_eav_a8_fs <= 0.0
            || self.proxy_elv_a8_fs <= self.proxy_eav_a8_fs
        {
            return Err(
                "proxy_eav_a8_fs and proxy_elv_a8_fs must satisfy 0 < eav < elv".to_string(),
            );
        }
        Ok(())
    }
}

/// Cumulative ISO 2631-1 / ISO 5349-1 vibration-dose snapshot.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct VibrationDoseSnapshot {
    /// Sample clock in hertz.
    pub sample_rate_hz: u32,
    /// Active ISO frequency weighting (`iso_2631_wk`, `iso_2631_wd`, or `iso_5349_wh`).
    pub weighting: VibrationWeighting,
    /// Cumulative mono tactile frames observed.
    pub frames_processed: u64,
    /// Cumulative elapsed duration in seconds.
    pub elapsed_seconds: f64,
    /// Frequency-weighted digital RMS in full-scale units (`[0, 1]`).
    pub weighted_rms_fs: f64,
    /// Frequency-weighted 8-hour equivalent digital RMS (`weighted_rms_fs * sqrt(T / 28800)`).
    pub weighted_a8_fs: f64,
    /// Calibrated 8-hour equivalent acceleration `A(8)` in `m/s²`, or `None` when uncalibrated.
    pub estimated_a8_m_s2: Option<f64>,
    /// Calibrated fourth-power vibration dose value `VDV` in `m/s^1.75`, or `None` when uncalibrated.
    pub estimated_vdv_m_s175: Option<f64>,
    /// Normative daily exposure action value `A(8)` (`m/s²`).
    pub normative_eav_a8_m_s2: f64,
    /// Normative daily exposure limit value `A(8)` (`m/s²`).
    pub normative_elv_a8_m_s2: f64,
    /// Smooth monotonic dose-taper multiplier in `[0.0, 1.0]` (`1.0` at/below EAV, `0.0` at/above ELV).
    pub dose_taper_gain: f64,
    /// Exposure status tier.
    pub status: VibrationDoseStatus,
    /// Explicit authority boundary distinguishing uncalibrated digital proxy from measured vibrometry.
    pub authority: &'static str,
}

/// Causal ISO 2631-1 (`W_k`, `W_d`) and ISO 5349-1 (`W_h`) frequency-weighted vibration-dose tracker.
#[derive(Debug, Clone)]
pub struct VibrationDoseTracker {
    sample_rate_hz: u32,
    config: VibrationDoseConfig,
    hp: Biquad64,
    lp: Biquad64,
    av: Biquad64,
    step: Biquad64,
    frames_processed: u64,
    sum_sq: f64,
    sum_quad: f64,
}

impl VibrationDoseTracker {
    /// Construct a validated ISO vibration-dose tracker at `sample_rate_hz`.
    pub fn try_new(sample_rate_hz: u32, config: VibrationDoseConfig) -> Result<Self, String> {
        validate_sample_rate(sample_rate_hz)?;
        config.validate()?;
        let (hp, lp, av, step) =
            design_iso_weighting_sections(f64::from(sample_rate_hz), config.weighting);
        Ok(Self {
            sample_rate_hz,
            config,
            hp,
            lp,
            av,
            step,
            frames_processed: 0,
            sum_sq: 0.0,
            sum_quad: 0.0,
        })
    }

    /// Return the exact theoretical frequency-weighting magnitude `|W(f)|` of this digital filter at `freq_hz`.
    pub fn weighting_magnitude_at(&self, freq_hz: f64) -> f64 {
        let sr = f64::from(self.sample_rate_hz);
        self.hp.magnitude_at(freq_hz, sr)
            * self.lp.magnitude_at(freq_hz, sr)
            * self.av.magnitude_at(freq_hz, sr)
            * self.step.magnitude_at(freq_hz, sr)
    }

    /// Reset filter states and cumulative dose integrals to zero.
    pub fn reset(&mut self) {
        self.hp.reset();
        self.lp.reset();
        self.av.reset();
        self.step.reset();
        self.frames_processed = 0;
        self.sum_sq = 0.0;
        self.sum_quad = 0.0;
    }

    /// Ingest one post-limiter tactile output sample into the ISO weighting filter and dose integrator.
    #[inline]
    pub fn ingest_sample(&mut self, sample: f32) {
        let x = if sample.is_finite() {
            f64::from(sample)
        } else {
            0.0
        };
        let y1 = self.hp.process(x);
        let y2 = self.lp.process(y1);
        let y3 = self.av.process(y2);
        let y = self.step.process(y3);
        let y2_sq = y * y;
        self.sum_sq += y2_sq;
        self.sum_quad += y2_sq * y2_sq;
        self.frames_processed += 1;
    }

    /// Ingest a slice of post-limiter tactile output samples and return the updated snapshot.
    pub fn ingest_slice(&mut self, samples: &[f32]) -> VibrationDoseSnapshot {
        for &s in samples {
            self.ingest_sample(s);
        }
        self.snapshot()
    }

    /// Return the current monotonic dose taper gain in `[0.0, 1.0]` without allocating.
    #[inline]
    pub fn current_taper_gain(&self) -> f64 {
        let sr = f64::from(self.sample_rate_hz);
        let weighted_a8_fs = if self.frames_processed == 0 {
            0.0
        } else {
            libm::sqrt(self.sum_sq / (sr * EIGHT_HOUR_SECONDS))
        };
        let (metric, eav, elv) = match self.config.calibration_m_s2_per_fs {
            Some(sens) => (
                weighted_a8_fs * sens,
                self.config.weighting.eav_a8_m_s2(),
                self.config.weighting.elv_a8_m_s2(),
            ),
            None => (
                weighted_a8_fs,
                self.config.proxy_eav_a8_fs,
                self.config.proxy_elv_a8_fs,
            ),
        };
        compute_monotonic_dose_taper(metric, eav, elv)
    }

    /// Return the current cumulative ISO vibration-dose snapshot.
    pub fn snapshot(&self) -> VibrationDoseSnapshot {
        let sr = f64::from(self.sample_rate_hz);
        let elapsed_seconds = (self.frames_processed as f64) / sr;
        let weighted_rms_fs = if self.frames_processed == 0 {
            0.0
        } else {
            libm::sqrt(self.sum_sq / (self.frames_processed as f64))
        };
        let weighted_a8_fs = if self.frames_processed == 0 {
            0.0
        } else {
            libm::sqrt(self.sum_sq / (sr * EIGHT_HOUR_SECONDS))
        };
        let (estimated_a8_m_s2, estimated_vdv_m_s175, authority) =
            match self.config.calibration_m_s2_per_fs {
                Some(sens) => {
                    let a8 = weighted_a8_fs * sens;
                    let vdv = if self.frames_processed == 0 {
                        0.0
                    } else {
                        libm::pow(self.sum_quad / sr, 0.25) * sens
                    };
                    let auth = match self.config.weighting {
                        VibrationWeighting::Iso2631Wk | VibrationWeighting::Iso2631Wd => {
                            ISO_2631_CALIBRATED_AUTHORITY
                        }
                        VibrationWeighting::Iso5349Wh => ISO_5349_CALIBRATED_AUTHORITY,
                    };
                    (Some(a8), Some(vdv), auth)
                }
                None => {
                    let auth = match self.config.weighting {
                        VibrationWeighting::Iso2631Wk | VibrationWeighting::Iso2631Wd => {
                            ISO_2631_PROXY_AUTHORITY
                        }
                        VibrationWeighting::Iso5349Wh => ISO_5349_PROXY_AUTHORITY,
                    };
                    (None, None, auth)
                }
            };
        let dose_taper_gain = self.current_taper_gain();
        let status = if dose_taper_gain <= 0.0 {
            VibrationDoseStatus::LimitReached
        } else if dose_taper_gain < 1.0 {
            VibrationDoseStatus::Tapering
        } else {
            VibrationDoseStatus::Nominal
        };
        VibrationDoseSnapshot {
            sample_rate_hz: self.sample_rate_hz,
            weighting: self.config.weighting,
            frames_processed: self.frames_processed,
            elapsed_seconds,
            weighted_rms_fs,
            weighted_a8_fs,
            estimated_a8_m_s2,
            estimated_vdv_m_s175,
            normative_eav_a8_m_s2: self.config.weighting.eav_a8_m_s2(),
            normative_elv_a8_m_s2: self.config.weighting.elv_a8_m_s2(),
            dose_taper_gain,
            status,
            authority,
        }
    }
}

/// Smooth, strictly monotonic cosine dose taper in `[0.0, 1.0]`.
///
/// Returns `1.0` at or below `eav`, monotonically decreases across `(eav, elv)`,
/// and clamps to `0.0` at or above `elv`. Non-finite metrics fail closed to `0.0`.
pub fn compute_monotonic_dose_taper(metric: f64, eav: f64, elv: f64) -> f64 {
    if !metric.is_finite() || !eav.is_finite() || !elv.is_finite() || elv <= eav {
        return 0.0;
    }
    if metric <= eav {
        return 1.0;
    }
    if metric >= elv {
        return 0.0;
    }
    let progress = (metric - eav) / (elv - eav);
    let gain = 0.5 * (1.0 + libm::cos(PI * progress));
    gain.clamp(0.0, 1.0)
}
