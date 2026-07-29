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

use std::f64::consts::TAU;

/// Whole-channel sample-domain facts.
#[derive(Debug, Clone, PartialEq)]
pub struct ChannelObservation {
    pub dc_offset: f64,
    pub rms: f64,
    pub sample_peak: f32,
    pub full_scale_samples: usize,
}

/// Facts local to one boundary in one channel.
#[derive(Debug, Clone, PartialEq)]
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
}
