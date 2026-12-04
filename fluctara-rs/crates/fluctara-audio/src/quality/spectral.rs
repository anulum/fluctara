// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Audio Quality Spectral Observations

//! Spectral and cross-channel measurements.

use std::f64::consts::TAU;

use fluctara_dsp_core::{Radix2FftPlan64, RealFftPlan64};

use super::contracts::{
    ChannelPairObservation, ChannelSpectralObservation, MidSideSpectralObservation,
    SpectralObservation,
};

fn summarize_power(
    power: &[f64],
    window_frames: usize,
    sample_rate: u32,
    high_band_hz: f64,
    zero_floor: f64,
) -> (f64, f64) {
    let total = power.iter().sum::<f64>();
    if total <= zero_floor {
        return (0.0, 0.0);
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
    (centroid_hz, high / total)
}

pub(super) fn analyze_channels_spectral(
    channels: &[Vec<f32>],
    window_frames: usize,
    sample_rate: u32,
    high_band_hz: f64,
) -> SpectralObservation {
    let frames = channels.first().map_or(0, Vec::len);
    let half_bins = window_frames / 2 + 1;
    let hop = window_frames / 2;
    let starts: Vec<usize> = if frames >= window_frames {
        (0..=frames - window_frames).step_by(hop).collect()
    } else {
        vec![0]
    };
    let hann: Vec<f64> = (0..window_frames)
        .map(|index| 0.5 - 0.5 * (TAU * index as f64 / (window_frames - 1) as f64).cos())
        .collect();
    let windows = starts.len();

    if channels.len() == 1 {
        let mut power = vec![0.0; half_bins];
        let samples = &channels[0];
        if window_frames >= 4 {
            let plan = RealFftPlan64::new(window_frames);
            let mut windowed = vec![0.0; window_frames];
            let mut spec_re = vec![0.0; half_bins];
            let mut spec_im = vec![0.0; half_bins];
            let mut sc_re = vec![0.0; plan.scratch_len()];
            let mut sc_im = vec![0.0; plan.scratch_len()];
            for &start in &starts {
                for (index, &w) in hann.iter().enumerate() {
                    windowed[index] =
                        f64::from(samples.get(start + index).copied().unwrap_or(0.0)) * w;
                }
                plan.rfft_split(
                    &windowed,
                    &mut spec_re,
                    &mut spec_im,
                    &mut sc_re,
                    &mut sc_im,
                );
                for bin in 0..half_bins {
                    power[bin] += spec_re[bin] * spec_re[bin] + spec_im[bin] * spec_im[bin];
                }
            }
        } else {
            let plan = Radix2FftPlan64::new(window_frames);
            let mut real = vec![0.0; window_frames];
            let mut imag = vec![0.0; window_frames];
            for &start in &starts {
                for (index, &w) in hann.iter().enumerate() {
                    real[index] = f64::from(samples.get(start + index).copied().unwrap_or(0.0)) * w;
                    imag[index] = 0.0;
                }
                plan.fft_split_in_place(&mut real, &mut imag);
                for bin in 0..half_bins {
                    power[bin] += real[bin] * real[bin] + imag[bin] * imag[bin];
                }
            }
        }
        let (centroid_hz, high_band_fraction) =
            summarize_power(&power, window_frames, sample_rate, high_band_hz, 0.0);
        return SpectralObservation {
            centroid_hz,
            high_band_fraction,
            window_frames,
            windows_observed: windows,
            channels: None,
            mid_side: None,
            max_channel_high_band_fraction: None,
        };
    }

    if channels.len() == 2 {
        // Pack f32-averaged mid = (L + R) / 2 as real and side = (L - R) / 2 as imaginary into
        // one complex FFT per window: preserves bit-exact v2 mono centroid parity while deriving
        // L = M + S and R = M - S in the exact same single FFT pass.
        let plan = Radix2FftPlan64::new(window_frames);
        let mut power_l = vec![0.0; half_bins];
        let mut power_r = vec![0.0; half_bins];
        let mut power_mid = vec![0.0; half_bins];
        let mut power_side = vec![0.0; half_bins];
        let mut real = vec![0.0; window_frames];
        let mut imag = vec![0.0; window_frames];
        let left = &channels[0];
        let right = &channels[1];
        for &start in &starts {
            for (index, &w) in hann.iter().enumerate() {
                let l = left.get(start + index).copied().unwrap_or(0.0);
                let r = right.get(start + index).copied().unwrap_or(0.0);
                let mid = (l + r) / 2.0_f32;
                let side = (l - r) / 2.0_f32;
                real[index] = f64::from(mid) * w;
                imag[index] = f64::from(side) * w;
            }
            plan.fft_split_in_place(&mut real, &mut imag);
            for bin in 0..half_bins {
                let mirror = if bin == 0 { 0 } else { window_frames - bin };
                let zr_k = real[bin];
                let zi_k = imag[bin];
                let zr_m = real[mirror];
                let zi_m = imag[mirror];
                // M[k] = 0.5 * (Z[k] + conj(Z[m])), S[k] = -0.5j * (Z[k] - conj(Z[m]))
                let m_re = 0.5 * (zr_k + zr_m);
                let m_im = 0.5 * (zi_k - zi_m);
                let s_re = 0.5 * (zi_k + zi_m);
                let s_im = 0.5 * (zr_m - zr_k);
                let lx_re = m_re + s_re;
                let lx_im = m_im + s_im;
                let ry_re = m_re - s_re;
                let ry_im = m_im - s_im;
                power_l[bin] += lx_re * lx_re + lx_im * lx_im;
                power_r[bin] += ry_re * ry_re + ry_im * ry_im;
                power_mid[bin] += m_re * m_re + m_im * m_im;
                power_side[bin] += s_re * s_re + s_im * s_im;
            }
        }
        let cancel_floor = (power_l.iter().sum::<f64>() + power_r.iter().sum::<f64>()) * 1.0e-20;
        let (l_centroid, l_high) =
            summarize_power(&power_l, window_frames, sample_rate, high_band_hz, 0.0);
        let (r_centroid, r_high) =
            summarize_power(&power_r, window_frames, sample_rate, high_band_hz, 0.0);
        let (mid_centroid, mid_high) = summarize_power(
            &power_mid,
            window_frames,
            sample_rate,
            high_band_hz,
            cancel_floor,
        );
        let (side_centroid, side_high) = summarize_power(
            &power_side,
            window_frames,
            sample_rate,
            high_band_hz,
            cancel_floor,
        );
        return SpectralObservation {
            centroid_hz: mid_centroid,
            high_band_fraction: mid_high,
            window_frames,
            windows_observed: windows,
            channels: Some(vec![
                ChannelSpectralObservation {
                    channel_index: 0,
                    centroid_hz: l_centroid,
                    high_band_fraction: l_high,
                },
                ChannelSpectralObservation {
                    channel_index: 1,
                    centroid_hz: r_centroid,
                    high_band_fraction: r_high,
                },
            ]),
            mid_side: Some(MidSideSpectralObservation {
                mid_centroid_hz: mid_centroid,
                mid_high_band_fraction: mid_high,
                side_centroid_hz: side_centroid,
                side_high_band_fraction: side_high,
            }),
            max_channel_high_band_fraction: Some(l_high.max(r_high)),
        };
    }

    // General multi-channel (>= 3 channels): compute per-channel, mono average, and L/R mid/side.
    let mut channel_powers = vec![vec![0.0; half_bins]; channels.len()];
    let mut power_mono = vec![0.0; half_bins];
    let mut power_mid = vec![0.0; half_bins];
    let mut power_side = vec![0.0; half_bins];
    let mut ch_re = vec![vec![0.0; half_bins]; channels.len()];
    let mut ch_im = vec![vec![0.0; half_bins]; channels.len()];
    let inv_channels = 1.0 / channels.len() as f64;
    let real_plan = (window_frames >= 4).then(|| RealFftPlan64::new(window_frames));
    let complex_plan = (window_frames < 4).then(|| Radix2FftPlan64::new(window_frames));
    let mut windowed = vec![0.0; window_frames];
    let mut imag = vec![0.0; window_frames];
    let mut sc_re = vec![0.0; window_frames / 2];
    let mut sc_im = vec![0.0; window_frames / 2];
    for &start in &starts {
        for (ch_idx, channel) in channels.iter().enumerate() {
            for (index, &w) in hann.iter().enumerate() {
                windowed[index] = f64::from(channel.get(start + index).copied().unwrap_or(0.0)) * w;
            }
            if let Some(plan) = &real_plan {
                plan.rfft_split(
                    &windowed,
                    &mut ch_re[ch_idx],
                    &mut ch_im[ch_idx],
                    &mut sc_re,
                    &mut sc_im,
                );
            } else if let Some(plan) = &complex_plan {
                imag.fill(0.0);
                plan.fft_split_in_place(&mut windowed, &mut imag);
                ch_re[ch_idx][..half_bins].copy_from_slice(&windowed[..half_bins]);
                ch_im[ch_idx][..half_bins].copy_from_slice(&imag[..half_bins]);
            }
            for bin in 0..half_bins {
                let re_v = ch_re[ch_idx][bin];
                let im_v = ch_im[ch_idx][bin];
                channel_powers[ch_idx][bin] += re_v * re_v + im_v * im_v;
            }
        }
        for bin in 0..half_bins {
            let mut sum_re = 0.0;
            let mut sum_im = 0.0;
            for ch_idx in 0..channels.len() {
                sum_re += ch_re[ch_idx][bin];
                sum_im += ch_im[ch_idx][bin];
            }
            let mono_re = sum_re * inv_channels;
            let mono_im = sum_im * inv_channels;
            power_mono[bin] += mono_re * mono_re + mono_im * mono_im;
            let m_re = 0.5 * (ch_re[0][bin] + ch_re[1][bin]);
            let m_im = 0.5 * (ch_im[0][bin] + ch_im[1][bin]);
            let s_re = 0.5 * (ch_re[0][bin] - ch_re[1][bin]);
            let s_im = 0.5 * (ch_im[0][bin] - ch_im[1][bin]);
            power_mid[bin] += m_re * m_re + m_im * m_im;
            power_side[bin] += s_re * s_re + s_im * s_im;
        }
    }
    let ch_energy: f64 = channel_powers.iter().map(|p| p.iter().sum::<f64>()).sum();
    let cancel_floor = ch_energy * 1.0e-20;
    let (mono_centroid, mono_high) = summarize_power(
        &power_mono,
        window_frames,
        sample_rate,
        high_band_hz,
        cancel_floor,
    );
    let (mid_centroid, mid_high) = summarize_power(
        &power_mid,
        window_frames,
        sample_rate,
        high_band_hz,
        cancel_floor,
    );
    let (side_centroid, side_high) = summarize_power(
        &power_side,
        window_frames,
        sample_rate,
        high_band_hz,
        cancel_floor,
    );
    let mut channel_obs = Vec::with_capacity(channels.len());
    let mut max_high = 0.0_f64;
    for (channel_index, power) in channel_powers.iter().enumerate() {
        let (centroid_hz, high_band_fraction) =
            summarize_power(power, window_frames, sample_rate, high_band_hz, 0.0);
        max_high = max_high.max(high_band_fraction);
        channel_obs.push(ChannelSpectralObservation {
            channel_index,
            centroid_hz,
            high_band_fraction,
        });
    }
    SpectralObservation {
        centroid_hz: mono_centroid,
        high_band_fraction: mono_high,
        window_frames,
        windows_observed: windows,
        channels: Some(channel_obs),
        mid_side: Some(MidSideSpectralObservation {
            mid_centroid_hz: mid_centroid,
            mid_high_band_fraction: mid_high,
            side_centroid_hz: side_centroid,
            side_high_band_fraction: side_high,
        }),
        max_channel_high_band_fraction: Some(max_high),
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
