// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Offline centred FIR filtering with mirrored boundaries

//! Offline centred FIR filtering with mirrored boundaries.

use fluctara_dsp_core::RealFftPlan64;

/// Filter a nonempty buffer with the odd, symmetric ultrasonic guard kernel.
/// This offline path reflects the endpoints and computes in f64. The streaming
/// convolver instead maintains partition history across consecutive blocks.
pub(crate) fn convolve_mirrored(samples: &[f32], kernel: &[f64]) -> Vec<f32> {
    if kernel.len() >= FFT_CONVOLUTION_MIN_TAPS && samples.len() >= FFT_CONVOLUTION_MIN_LEN {
        convolve_overlap_save_mirrored(samples, kernel)
    } else {
        convolve_direct_mirrored(samples, kernel)
    }
}

fn mirror_index(index: isize, len: usize) -> usize {
    if len <= 1 {
        return 0;
    }
    let last = (len - 1) as isize;
    let mut i = index;
    while i < 0 || i > last {
        if i < 0 {
            i = -i;
        }
        if i > last {
            i = 2 * last - i;
        }
    }
    i as usize
}

/// Minimum kernel length (inclusive) above which mirrored FIR filtering uses
/// overlap-save FFT convolution (`taps > 64`).
pub(crate) const FFT_CONVOLUTION_MIN_TAPS: usize = 65;

/// Minimum buffer length (inclusive) for engaging overlap-save FFT convolution
/// when `taps > 64`; shorter buffers finish in microseconds via the direct loop.
pub(crate) const FFT_CONVOLUTION_MIN_LEN: usize = 64;

/// Apply the taps directly for short buffers and reference comparisons.
pub(crate) fn convolve_direct_mirrored(samples: &[f32], kernel: &[f64]) -> Vec<f32> {
    let half = (kernel.len() - 1) / 2;
    let len = samples.len();
    let mut filtered = Vec::with_capacity(len);
    for frame in 0..len {
        let mut acc = 0.0_f64;
        if frame >= half && frame + half < len {
            let slice = &samples[frame - half..=frame + half];
            for (&coeff, &sample) in kernel.iter().zip(slice) {
                acc += coeff * f64::from(sample);
            }
        } else {
            let base = frame as isize - half as isize;
            for (tap, &coeff) in kernel.iter().enumerate() {
                let idx = mirror_index(base + tap as isize, len);
                acc += coeff * f64::from(samples[idx]);
            }
        }
        filtered.push(acc as f32);
    }
    filtered
}

/// Use overlap-save FFT blocks for long kernels and discard aliased prefixes.
pub(crate) fn convolve_overlap_save_mirrored(samples: &[f32], kernel: &[f64]) -> Vec<f32> {
    let taps = kernel.len();
    let half = (taps - 1) / 2;
    let overlap = taps - 1;
    let len = samples.len();

    // Target 4096-point blocks for long kernels (<= 32 KiB per f64 buffer, L1/L2 friendly)
    // and shrink to a single tight power-of-two transform when the full mirrored extent fits.
    let min_fft = (taps * 2).next_power_of_two().max(4);
    let steady_fft = (taps * 8).next_power_of_two().clamp(min_fft, 4096);
    let single_block_fft = len.saturating_add(overlap).next_power_of_two().max(min_fft);
    let fft_len = steady_fft.min(single_block_fft);
    let valid_step = fft_len - overlap;

    let plan = RealFftPlan64::new(fft_len);
    let spec_len = plan.spectrum_len();
    let sc_len = plan.scratch_len();

    let mut time_buf = vec![0.0_f64; fft_len];
    let mut h_re = vec![0.0_f64; spec_len];
    let mut h_im = vec![0.0_f64; spec_len];
    let mut x_re = vec![0.0_f64; spec_len];
    let mut x_im = vec![0.0_f64; spec_len];
    let mut sc_re = vec![0.0_f64; sc_len];
    let mut sc_im = vec![0.0_f64; sc_len];

    // Place time-reversed kernel at 0..taps so circular convolution at j = overlap + r
    // evaluates sum_{tap=0}^{taps-1} kernel[tap] * x_mirrored[out_start + r - half + tap].
    for (k, &coeff) in kernel.iter().rev().enumerate() {
        time_buf[k] = coeff;
    }
    plan.rfft_split(&time_buf, &mut h_re, &mut h_im, &mut sc_re, &mut sc_im);

    let mut filtered = Vec::with_capacity(len);
    let mut out_start = 0_usize;
    while out_start < len {
        let chunk_len = (len - out_start).min(valid_step);
        let block_needed = chunk_len + overlap;
        let base = out_start as isize - half as isize;

        let left_pad = half.saturating_sub(out_start).min(block_needed);
        for (i, dst) in time_buf[..left_pad].iter_mut().enumerate() {
            let idx = mirror_index(base + i as isize, len);
            *dst = f64::from(samples[idx]);
        }

        let src_start = (base + left_pad as isize) as usize;
        let direct_len = len
            .saturating_sub(src_start)
            .min(block_needed.saturating_sub(left_pad));
        for (dst, &sample) in time_buf[left_pad..left_pad + direct_len]
            .iter_mut()
            .zip(&samples[src_start..src_start + direct_len])
        {
            *dst = f64::from(sample);
        }

        let right_start = left_pad + direct_len;
        for (offset, dst) in time_buf[right_start..block_needed].iter_mut().enumerate() {
            let idx = mirror_index(base + (right_start + offset) as isize, len);
            *dst = f64::from(samples[idx]);
        }
        time_buf[block_needed..fft_len].fill(0.0);

        plan.rfft_split(&time_buf, &mut x_re, &mut x_im, &mut sc_re, &mut sc_im);
        for k in 0..spec_len {
            let xr = x_re[k];
            let xi = x_im[k];
            let hr = h_re[k];
            let hi = h_im[k];
            x_re[k] = xr * hr - xi * hi;
            x_im[k] = xr * hi + xi * hr;
        }
        plan.irfft_split(&x_re, &x_im, &mut time_buf, &mut sc_re, &mut sc_im);

        filtered.extend(
            time_buf[overlap..overlap + chunk_len]
                .iter()
                .map(|&v| v as f32),
        );
        out_start += chunk_len;
    }

    filtered
}
