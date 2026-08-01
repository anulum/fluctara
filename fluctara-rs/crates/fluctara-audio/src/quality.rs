// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Objective Audio Quality Oracle

//! CI-sized sample-domain audio quality observations.
//!
//! These metrics detect change and defects; they are not perceptual thresholds.
//! An inaudibility claim requires controlled human evidence.

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::f64::consts::TAU;

/// Versioned contract emitted by the deterministic quality kernel.
pub const QUALITY_REPORT_SCHEMA: &str = "fluctara.audio-quality-report.v2";
/// Algorithm bundle identifier. Changing a filter, window, unit, or threshold
/// interpretation requires a new identifier even when the JSON shape is stable.
pub const QUALITY_ALGORITHM: &str = "fluctara-aqk-bs1770-5-v1";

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
    fn validate(&self) -> Result<(), String> {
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

fn rms(values: impl Iterator<Item = f64>, count: usize) -> f64 {
    if count == 0 {
        return 0.0;
    }
    (values.map(|value| value * value).sum::<f64>() / count as f64).sqrt()
}

/// Measure a decoded channel without assigning perceptual meaning.
pub fn observe_channel(samples: &[f32]) -> ChannelObservation {
    let dc_offset = if samples.is_empty() {
        0.0
    } else {
        samples.iter().map(|&sample| f64::from(sample)).sum::<f64>() / samples.len() as f64
    };
    ChannelObservation {
        dc_offset,
        rms: rms(
            samples.iter().map(|&sample| f64::from(sample)),
            samples.len(),
        ),
        sample_peak: samples
            .iter()
            .map(|sample| sample.abs())
            .fold(0.0, f32::max),
        full_scale_samples: samples.iter().filter(|sample| sample.abs() >= 1.0).count(),
    }
}

fn high_band_fraction(samples: &[f32], sample_rate: u32, high_band_hz: f64) -> f64 {
    if samples.len() < 4 {
        return 0.0;
    }
    let mean = samples.iter().map(|&sample| f64::from(sample)).sum::<f64>() / samples.len() as f64;
    let n = samples.len();
    let mut total = 0.0;
    let mut high = 0.0;
    for bin in 0..=n / 2 {
        let frequency = bin as f64 * f64::from(sample_rate) / n as f64;
        let mut real = 0.0;
        let mut imaginary = 0.0;
        for (index, &sample) in samples.iter().enumerate() {
            let hann = 0.5 - 0.5 * (TAU * index as f64 / (n - 1) as f64).cos();
            let angle = TAU * bin as f64 * index as f64 / n as f64;
            let value = (f64::from(sample) - mean) * hann;
            real += value * angle.cos();
            imaginary -= value * angle.sin();
        }
        let power = real * real + imaginary * imaginary;
        total += power;
        if frequency >= high_band_hz {
            high += power;
        }
    }
    if total > 0.0 { high / total } else { 0.0 }
}

/// Measure sample, slope, and local spectral energy at one boundary.
///
/// Returns `None` when the boundary or rate cannot provide the required local
/// samples. This fail-closed shape avoids panics in runtime quality reporting.
pub fn observe_seam(
    samples: &[f32],
    boundary: usize,
    sample_rate: u32,
    context_ms: f64,
    high_band_hz: f64,
) -> Option<SeamObservation> {
    if boundary < 2
        || boundary >= samples.len().saturating_sub(1)
        || sample_rate == 0
        || context_ms <= 0.0
    {
        return None;
    }
    let jump = f64::from(samples[boundary] - samples[boundary - 1]);
    let incoming_slope = f64::from(samples[boundary + 1] - samples[boundary]);
    let outgoing_slope = f64::from(samples[boundary - 1] - samples[boundary - 2]);
    let radius = ((context_ms * f64::from(sample_rate) / 1_000.0).round() as usize).max(4);
    let start = boundary.saturating_sub(radius);
    let end = boundary.saturating_add(radius).min(samples.len());
    let local = &samples[start..end];
    let derivatives = local.windows(2).map(|pair| f64::from(pair[1] - pair[0]));
    let derivative_count = local.len().saturating_sub(1);
    let derivative_rms = rms(derivatives, derivative_count);
    let edge_radius = ((0.005 * f64::from(sample_rate)).round() as usize).max(2);
    let edge_start = boundary.saturating_sub(edge_radius);
    let edge_end = boundary.saturating_add(edge_radius).min(samples.len());
    let edge = &samples[edge_start..edge_end];
    let left_start = boundary.saturating_sub(3 * edge_radius);
    let left_end = boundary.saturating_sub(2 * edge_radius);
    let right_start = boundary.saturating_add(2 * edge_radius).min(samples.len());
    let right_end = boundary.saturating_add(3 * edge_radius).min(samples.len());
    let shoulder_count =
        left_end.saturating_sub(left_start) + right_end.saturating_sub(right_start);
    let shoulder_samples = samples[left_start..left_end]
        .iter()
        .chain(samples[right_start..right_end].iter())
        .map(|&sample| f64::from(sample));
    let edge_rms = rms(edge.iter().map(|&sample| f64::from(sample)), edge.len());
    let shoulder_rms = rms(shoulder_samples, shoulder_count);
    Some(SeamObservation {
        boundary_frame: boundary,
        sample_jump: jump,
        slope_jump: incoming_slope - outgoing_slope,
        jump_over_derivative_rms: jump.abs() / derivative_rms.max(1.0e-15),
        high_band_fraction: high_band_fraction(local, sample_rate, high_band_hz),
        edge_rms,
        shoulder_rms,
        edge_to_shoulder_rms: edge_rms / shoulder_rms.max(1.0e-15),
    })
}

/// Largest fractional-cycle loop error for declared periodic components.
pub fn cycle_alignment_error(
    frequencies_hz: &[f64],
    frames: usize,
    sample_rate: u32,
) -> Option<f64> {
    if sample_rate == 0 {
        return None;
    }
    let duration_s = frames as f64 / f64::from(sample_rate);
    Some(frequencies_hz.iter().fold(0.0_f64, |largest, frequency| {
        let cycles = frequency * duration_s;
        largest.max((cycles - cycles.round()).abs())
    }))
}

fn db(value: f64) -> Option<f64> {
    (value > 0.0).then(|| 20.0 * value.log10())
}

fn sha256_hex(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

fn audio_sha256(channels: &[Vec<f32>]) -> String {
    let frames = channels.first().map_or(0, Vec::len);
    let mut hasher = Sha256::new();
    for frame in 0..frames {
        for channel in channels {
            hasher.update(channel[frame].to_le_bytes());
        }
    }
    format!("{:x}", hasher.finalize())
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
    format!("{:x}", hasher.finalize())
}

#[derive(Clone, Copy)]
struct Biquad {
    b0: f64,
    b1: f64,
    b2: f64,
    a1: f64,
    a2: f64,
}

impl Biquad {
    fn high_shelf(sample_rate: u32) -> Self {
        let gain_db = 3.999_843_853_97;
        let frequency_hz = 1_681.974_450_955_533;
        let q = 0.707_175_236_955_419_6;
        let a = 10.0_f64.powf(gain_db / 40.0);
        let omega = TAU * frequency_hz / f64::from(sample_rate);
        let cosine = omega.cos();
        let alpha = omega.sin() / (2.0 * q);
        let root_a_alpha = 2.0 * a.sqrt() * alpha;
        let a0 = (a + 1.0) - (a - 1.0) * cosine + root_a_alpha;
        Self {
            b0: a * ((a + 1.0) + (a - 1.0) * cosine + root_a_alpha) / a0,
            b1: -2.0 * a * ((a - 1.0) + (a + 1.0) * cosine) / a0,
            b2: a * ((a + 1.0) + (a - 1.0) * cosine - root_a_alpha) / a0,
            a1: 2.0 * ((a - 1.0) - (a + 1.0) * cosine) / a0,
            a2: ((a + 1.0) - (a - 1.0) * cosine - root_a_alpha) / a0,
        }
    }

    fn high_pass(sample_rate: u32) -> Self {
        let frequency_hz = 38.135_470_876_024_44;
        let q = 0.500_327_037_323_877_3;
        let omega = TAU * frequency_hz / f64::from(sample_rate);
        let cosine = omega.cos();
        let alpha = omega.sin() / (2.0 * q);
        let a0 = 1.0 + alpha;
        Self {
            b0: (1.0 + cosine) / (2.0 * a0),
            b1: -(1.0 + cosine) / a0,
            b2: (1.0 + cosine) / (2.0 * a0),
            a1: -2.0 * cosine / a0,
            a2: (1.0 - alpha) / a0,
        }
    }

    fn process(self, samples: &[f32]) -> Vec<f64> {
        let mut output = Vec::with_capacity(samples.len());
        let (mut x1, mut x2, mut y1, mut y2) = (0.0, 0.0, 0.0, 0.0);
        for &sample in samples {
            let x0 = f64::from(sample);
            let y0 = self.b0 * x0 + self.b1 * x1 + self.b2 * x2 - self.a1 * y1 - self.a2 * y2;
            output.push(y0);
            x2 = x1;
            x1 = x0;
            y2 = y1;
            y1 = y0;
        }
        output
    }
}

fn k_weight(samples: &[f32], sample_rate: u32) -> Vec<f64> {
    let shelf = Biquad::high_shelf(sample_rate).process(samples);
    let shelf_f32: Vec<f32> = shelf.iter().map(|&sample| sample as f32).collect();
    Biquad::high_pass(sample_rate).process(&shelf_f32)
}

/// ITU-R BS.1770-style K-weighted 400 ms blocks with absolute and relative
/// gating. This implementation supports equally weighted mono/stereo routes;
/// surround channel weights require an explicit future channel-layout contract.
fn integrated_loudness(channels: &[Vec<f32>], sample_rate: u32) -> Option<f64> {
    if channels.is_empty() || channels.len() > 2 {
        return None;
    }
    let block = ((0.4 * f64::from(sample_rate)).round() as usize).max(1);
    let hop = ((0.1 * f64::from(sample_rate)).round() as usize).max(1);
    let frames = channels[0].len();
    if frames < block {
        return None;
    }
    let weighted: Vec<Vec<f64>> = channels
        .iter()
        .map(|channel| k_weight(channel, sample_rate))
        .collect();
    let mut energies = Vec::new();
    for start in (0..=frames - block).step_by(hop) {
        let energy = weighted
            .iter()
            .map(|channel| {
                channel[start..start + block]
                    .iter()
                    .map(|sample| sample * sample)
                    .sum::<f64>()
                    / block as f64
            })
            .sum::<f64>();
        if energy > 0.0 {
            energies.push(energy);
        }
    }
    let absolute: Vec<f64> = energies
        .into_iter()
        .filter(|energy| -0.691 + 10.0 * energy.log10() >= -70.0)
        .collect();
    if absolute.is_empty() {
        return None;
    }
    let ungated_energy = absolute.iter().sum::<f64>() / absolute.len() as f64;
    let relative_gate = -0.691 + 10.0 * ungated_energy.log10() - 10.0;
    let gated: Vec<f64> = absolute
        .into_iter()
        .filter(|energy| -0.691 + 10.0 * energy.log10() >= relative_gate)
        .collect();
    (!gated.is_empty()).then(|| {
        let energy = gated.iter().sum::<f64>() / gated.len() as f64;
        -0.691 + 10.0 * energy.log10()
    })
}

// Four polyphase FIR banks from ITU-R BS.1770 Annex 2. The fixed coefficients
// make inter-sample peak decisions reproducible across hosts.
const TRUE_PEAK_FIR: [[f64; 12]; 4] = [
    [
        0.001708984375,
        0.010986328125,
        -0.0196533203125,
        0.033203125,
        -0.0594482421875,
        0.1373291015625,
        0.97216796875,
        -0.102294921875,
        0.047607421875,
        -0.026611328125,
        0.014892578125,
        -0.00830078125,
    ],
    [
        -0.0291748046875,
        0.029296875,
        -0.0517578125,
        0.089111328125,
        -0.16650390625,
        0.465087890625,
        0.77978515625,
        -0.2003173828125,
        0.1015625,
        -0.0582275390625,
        0.0330810546875,
        -0.0189208984375,
    ],
    [
        -0.0189208984375,
        0.0330810546875,
        -0.0582275390625,
        0.1015625,
        -0.2003173828125,
        0.77978515625,
        0.465087890625,
        -0.16650390625,
        0.089111328125,
        -0.0517578125,
        0.029296875,
        -0.0291748046875,
    ],
    [
        -0.00830078125,
        0.014892578125,
        -0.026611328125,
        0.047607421875,
        -0.102294921875,
        0.97216796875,
        0.1373291015625,
        -0.0594482421875,
        0.033203125,
        -0.0196533203125,
        0.010986328125,
        0.001708984375,
    ],
];

fn true_peak_linear(samples: &[f32]) -> f64 {
    let mut peak = samples
        .iter()
        .map(|sample| f64::from(sample.abs()))
        .fold(0.0, f64::max);
    for frame in 0..samples.len().saturating_add(11) {
        for phase in TRUE_PEAK_FIR {
            let value = phase
                .iter()
                .enumerate()
                .filter_map(|(tap, coefficient)| {
                    frame
                        .checked_sub(tap)
                        .and_then(|index| samples.get(index))
                        .map(|sample| coefficient * f64::from(*sample))
                })
                .sum::<f64>()
                .abs();
            peak = peak.max(value);
        }
    }
    peak
}

fn fft_power(
    samples: &[f32],
    window_frames: usize,
    sample_rate: u32,
    high_band_hz: f64,
) -> SpectralObservation {
    let mut power = vec![0.0; window_frames / 2 + 1];
    let mut windows = 0usize;
    let hop = window_frames / 2;
    let mut starts: Vec<usize> = if samples.len() >= window_frames {
        (0..=samples.len() - window_frames).step_by(hop).collect()
    } else {
        vec![0]
    };
    if starts.is_empty() {
        starts.push(0);
    }
    for start in starts {
        let mut real: Vec<f64> = (0..window_frames)
            .map(|index| {
                let sample = samples.get(start + index).copied().unwrap_or(0.0);
                let hann = 0.5 - 0.5 * (TAU * index as f64 / (window_frames - 1) as f64).cos();
                f64::from(sample) * hann
            })
            .collect();
        let mut imaginary = vec![0.0; window_frames];
        let mut j = 0usize;
        for i in 1..window_frames {
            let mut bit = window_frames >> 1;
            while j & bit != 0 {
                j ^= bit;
                bit >>= 1;
            }
            j ^= bit;
            if i < j {
                real.swap(i, j);
                imaginary.swap(i, j);
            }
        }
        let mut length = 2;
        while length <= window_frames {
            let angle = -TAU / length as f64;
            for offset in (0..window_frames).step_by(length) {
                for index in 0..length / 2 {
                    let cosine = (angle * index as f64).cos();
                    let sine = (angle * index as f64).sin();
                    let right = offset + index + length / 2;
                    let left = offset + index;
                    let tr = cosine * real[right] - sine * imaginary[right];
                    let ti = sine * real[right] + cosine * imaginary[right];
                    real[right] = real[left] - tr;
                    imaginary[right] = imaginary[left] - ti;
                    real[left] += tr;
                    imaginary[left] += ti;
                }
            }
            length *= 2;
        }
        for bin in 0..power.len() {
            power[bin] += real[bin] * real[bin] + imaginary[bin] * imaginary[bin];
        }
        windows += 1;
    }
    let total = power.iter().sum::<f64>();
    if total <= 0.0 {
        return SpectralObservation {
            centroid_hz: 0.0,
            high_band_fraction: 0.0,
            window_frames,
            windows_observed: windows,
        };
    }
    let frequency_step = f64::from(sample_rate) / window_frames as f64;
    let centroid_hz = power
        .iter()
        .enumerate()
        .map(|(bin, value)| bin as f64 * frequency_step * value)
        .sum::<f64>()
        / total;
    let high = power
        .iter()
        .enumerate()
        .filter(|(bin, _)| *bin as f64 * frequency_step >= high_band_hz)
        .map(|(_, value)| value)
        .sum::<f64>();
    SpectralObservation {
        centroid_hz,
        high_band_fraction: high / total,
        window_frames,
        windows_observed: windows,
    }
}

fn channel_pair(
    left: &[f32],
    right: &[f32],
    left_index: usize,
    right_index: usize,
    warning_threshold: f64,
) -> ChannelPairObservation {
    let frames = left.len().min(right.len());
    let left_mean =
        left[..frames].iter().map(|&v| f64::from(v)).sum::<f64>() / frames.max(1) as f64;
    let right_mean =
        right[..frames].iter().map(|&v| f64::from(v)).sum::<f64>() / frames.max(1) as f64;
    let mut covariance = 0.0;
    let mut left_power = 0.0;
    let mut right_power = 0.0;
    let mut mid_power = 0.0;
    let mut side_power = 0.0;
    for (&left_sample, &right_sample) in left[..frames].iter().zip(&right[..frames]) {
        let l = f64::from(left_sample);
        let r = f64::from(right_sample);
        covariance += (l - left_mean) * (r - right_mean);
        left_power += (l - left_mean).powi(2);
        right_power += (r - right_mean).powi(2);
        mid_power += ((l + r) * 0.5).powi(2);
        side_power += ((l - r) * 0.5).powi(2);
    }
    let denominator = (left_power * right_power).sqrt();
    let correlation = if denominator > 0.0 {
        covariance / denominator
    } else {
        0.0
    };
    ChannelPairObservation {
        left_index,
        right_index,
        correlation,
        mid_to_side_power_ratio: mid_power / side_power.max(1.0e-30),
        polarity_warning: correlation <= warning_threshold,
    }
}

fn violation(metric: &str, observed: impl ToString, limit: impl ToString) -> QualityViolation {
    QualityViolation {
        metric: metric.into(),
        observed: observed.to_string(),
        limit: limit.to_string(),
    }
}

fn quality_report_payload(report: &QualityReport) -> Result<Vec<u8>, String> {
    let mut canonical = serde_json::to_value(report)
        .map_err(|error| format!("receipt serialization failed: {error}"))?;
    if let serde_json::Value::Object(fields) = &mut canonical {
        fields.remove("receipt_sha256");
    }
    fn canonicalize(value: &mut serde_json::Value) {
        match value {
            serde_json::Value::Number(number) if number.is_f64() => {
                if let Some(number) = number.as_f64() {
                    *value = serde_json::Value::String(format!("{number:.9}"));
                }
            }
            serde_json::Value::Array(values) => values.iter_mut().for_each(canonicalize),
            serde_json::Value::Object(values) => values.values_mut().for_each(canonicalize),
            _ => {}
        }
    }
    canonicalize(&mut canonical);
    serde_json::to_vec(&canonical)
        .map_err(|error| format!("canonical receipt serialization failed: {error}"))
}

fn quality_report_digest(report: &QualityReport) -> Result<String, String> {
    Ok(sha256_hex(&quality_report_payload(report)?))
}

/// Verify that no report field or derived pass decision changed after analysis.
pub fn verify_quality_report(report: &QualityReport) -> bool {
    report.schema_version == QUALITY_REPORT_SCHEMA
        && report.algorithm == QUALITY_ALGORITHM
        && report.receipt_format == "sha256-canonical-json-rust-f64-9-v1"
        && report.passed == report.violations.is_empty()
        && quality_report_digest(report).is_ok_and(|digest| digest == report.receipt_sha256)
}

/// Analyze planar PCM and issue a deterministic, hash-bound, fail-closed report.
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
        None if sample_peak_linear > 0.0 => {
            violations.push(violation(
                "true_peak_dbtp",
                "unavailable",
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
        standards_conformance: "not claimed until the current EBU Loudness Test Set passes".into(),
        loudness_method: "BS.1770-5-grounded K-weighted 400 ms absolute/relative gate; equally weighted mono/stereo only".into(),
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

/// Compare a decoded codec round-trip with its exact reference. Delay alignment
/// belongs to the decoder adapter; this function fails closed on shape mismatch.
pub fn observe_codec_survival(
    reference: &[Vec<f32>],
    decoded: &[Vec<f32>],
) -> Result<CodecSurvivalObservation, String> {
    if reference.is_empty()
        || reference.len() != decoded.len()
        || reference.iter().any(Vec::is_empty)
        || reference
            .iter()
            .map(Vec::len)
            .any(|len| len != reference[0].len())
        || decoded
            .iter()
            .map(Vec::len)
            .any(|len| len != reference[0].len())
    {
        return Err("reference and decoded audio must have equal non-empty planar shapes".into());
    }
    let frames = reference[0].len();
    let mut signal_power = 0.0;
    let mut error_power = 0.0;
    let mut max_absolute_error_linear = 0.0_f64;
    let mut correlations = Vec::with_capacity(reference.len());
    for (reference_channel, decoded_channel) in reference.iter().zip(decoded) {
        let pair = channel_pair(reference_channel, decoded_channel, 0, 0, -1.0);
        correlations.push(pair.correlation);
        for (&expected, &observed) in reference_channel.iter().zip(decoded_channel) {
            let expected = f64::from(expected);
            let error = f64::from(observed) - expected;
            signal_power += expected * expected;
            error_power += error * error;
            max_absolute_error_linear = max_absolute_error_linear.max(error.abs());
        }
    }
    let snr_db = (signal_power > 0.0 && error_power > 0.0)
        .then(|| 10.0 * (signal_power / error_power).log10());
    let suspected_channel_swap = if reference.len() == 2 {
        let direct = correlations.iter().sum::<f64>() / 2.0;
        let swapped = (channel_pair(&reference[0], &decoded[1], 0, 1, -1.0).correlation
            + channel_pair(&reference[1], &decoded[0], 1, 0, -1.0).correlation)
            / 2.0;
        swapped > direct + 0.05
    } else {
        false
    };
    Ok(CodecSurvivalObservation {
        channels: reference.len(),
        frames_compared: frames,
        correlation_by_channel: correlations,
        snr_db,
        max_absolute_error_linear,
        suspected_channel_swap,
    })
}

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

#[cfg(test)]
mod tests {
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
            .map(|frame| {
                amplitude * (TAU * 997.0 * frame as f64 / f64::from(sample_rate)).sin() as f32
            })
            .collect();
        let right: Vec<f32> = (0..frames)
            .map(|frame| {
                amplitude
                    * (TAU * 1_013.0 * frame as f64 / f64::from(sample_rate) + 0.4).sin() as f32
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
        assert!(observe_codec_survival(&[vec![0.0]], &[vec![0.0, 1.0]]).is_err());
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
        assert!(report.loudness_method.contains("mono/stereo only"));
        assert!(
            report
                .channel_pair_observations
                .iter()
                .any(|pair| pair.polarity_warning)
        );
        assert!(report.passed);
    }
}
