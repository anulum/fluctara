// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Audio Quality Channel Observations

//! Channel, seam, and cycle-alignment measurements.

use std::f64::consts::TAU;

use super::contracts::{ChannelObservation, SeamObservation};

fn rms(values: impl Iterator<Item = f64>, count: usize) -> f64 {
    if count == 0 {
        return 0.0;
    }
    (values.map(|value| value * value).sum::<f64>() / count as f64).sqrt()
}

/// Measure a decoded channel without assigning perceptual meaning.
/// Empty input produces zero observations. Non-finite samples are not rejected;
/// use [`super::analyze_quality`] for checked whole-object analysis.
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
/// `context_ms` is a radius in milliseconds, with a minimum four-frame radius;
/// `high_band_hz` is the local power threshold in hertz. Callers must supply
/// finite samples and parameters; this low-level observer is not a validator.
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
///
/// Each value is `abs(frequency_hz * frames / sample_rate - nearest_integer)`;
/// the maximum is in `[0, 0.5]` for finite inputs. Empty frequency lists return
/// `Some(0)`, and a zero sample rate returns `None`. Frequencies are unchecked;
/// an aligned clock is metadata evidence and does not establish a clean PCM seam.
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
