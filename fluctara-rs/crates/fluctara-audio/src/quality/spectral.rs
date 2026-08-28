// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Audio Quality Spectral Observations

//! Spectral and cross-channel measurements.

use std::f64::consts::TAU;

use super::contracts::{ChannelPairObservation, SpectralObservation};

pub(super) fn fft_power(
    samples: &[f32],
    window_frames: usize,
    sample_rate: u32,
    high_band_hz: f64,
) -> SpectralObservation {
    let mut power = vec![0.0; window_frames / 2 + 1];
    let mut windows = 0usize;
    let hop = window_frames / 2;
    let starts: Vec<usize> = if samples.len() >= window_frames {
        (0..=samples.len() - window_frames).step_by(hop).collect()
    } else {
        vec![0]
    };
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

pub(super) fn channel_pair(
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
