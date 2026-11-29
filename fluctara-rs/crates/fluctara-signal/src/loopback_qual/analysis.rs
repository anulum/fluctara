// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Loopback capture correlation analysis

//! Deterministic correlation, peak and sidelobe detection, and multi-run latency statistics over a recorded loopback capture.

use super::*;
use num_complex::Complex64;

/// Deterministic `libm`-backed radix-2 Cooley-Tukey FFT/IFFT guaranteeing
/// zero-ULP parity between `x86_64` and `wasm32`.
fn libm_fft_in_place(buf: &mut [Complex64], inverse: bool) {
    let n = buf.len();
    debug_assert!(n.is_power_of_two());
    let bits = n.trailing_zeros();

    for i in 0..n {
        let mut rev = 0usize;
        let mut x = i;
        for _ in 0..bits {
            rev = (rev << 1) | (x & 1);
            x >>= 1;
        }
        if i < rev {
            buf.swap(i, rev);
        }
    }

    let sign = if inverse { 1.0 } else { -1.0 };
    let mut size = 2usize;
    while size <= n {
        let half = size / 2;
        let step_angle = sign * core::f64::consts::TAU / (size as f64);
        let mut start = 0usize;
        while start < n {
            for k in 0..half {
                let angle = step_angle * (k as f64);
                let twiddle = Complex64::new(libm::cos(angle), libm::sin(angle));
                let u = buf[start + k];
                let v = buf[start + k + half] * twiddle;
                buf[start + k] = u + v;
                buf[start + k + half] = u - v;
            }
            start += size;
        }
        size <<= 1;
    }

    if inverse {
        let scale = 1.0 / (n as f64);
        for c in buf.iter_mut() {
            *c *= scale;
        }
    }
}

/// Linear cross-correlation `corr[lag] = sum_{k=0}^{L-1} (segment[lag + k] - mean) * probe[k]`
/// for `lag in 0..=max_lag`, accelerated via deterministic `libm` radix-2 FFT.
fn linear_cross_correlate(segment: &[f64], probe: &[f64], max_lag: usize) -> Vec<f64> {
    let seg_len = segment.len();
    let probe_len = probe.len();
    debug_assert!(seg_len >= max_lag + probe_len);

    let mean = segment.iter().copied().sum::<f64>() / (seg_len as f64);
    let fft_len = (seg_len + probe_len).next_power_of_two();

    let mut x = vec![Complex64::new(0.0, 0.0); fft_len];
    let mut h = vec![Complex64::new(0.0, 0.0); fft_len];
    for (dst, &s) in x.iter_mut().zip(segment.iter()) {
        dst.re = s - mean;
    }
    for (dst, &p) in h.iter_mut().zip(probe.iter()) {
        dst.re = p;
    }

    libm_fft_in_place(&mut x, false);
    libm_fft_in_place(&mut h, false);
    for (xi, hi) in x.iter_mut().zip(h.iter()) {
        *xi *= hi.conj();
    }
    libm_fft_in_place(&mut x, true);

    x.iter().take(max_lag + 1).map(|c| c.re).collect()
}

/// Detect the direct-path peak lag (sub-sample parabolic interpolation) and PSLR in dB.
fn detect_peak_and_pslr(corr: &[f64], sample_rate_hz: u32) -> (f64, f64) {
    let n = corr.len();
    if n == 0 {
        return (0.0, 0.0);
    }
    let fs = f64::from(sample_rate_hz);
    let excl_half = (libm::round(MAIN_LOBE_EXCLUSION_SECONDS * fs) as usize).max(4);
    let lookback = (libm::round(DIRECT_PATH_LOOKBACK_SECONDS * fs) as usize).max(excl_half + 1);

    let mut global_idx = 0usize;
    let mut global_mag = 0.0_f64;
    for (idx, &v) in corr.iter().enumerate() {
        let mag = libm::fabs(v);
        if mag > global_mag {
            global_mag = mag;
            global_idx = idx;
        }
    }
    if global_mag <= 1e-12 {
        return (0.0, 0.0);
    }

    // Measure conservative sidelobe ceiling away from the global peak first.
    let global_sidelobe = max_outside_band(corr, global_idx, excl_half);

    // Check for an earlier direct-path arrival preceding a stronger room reflection
    // (must exceed 50% of global peak and itself exceed 18 dB above the sidelobe floor).
    let mut peak_idx = global_idx;
    let mut peak_mag = global_mag;
    let earliest_start = global_idx.saturating_sub(lookback);
    let earliest_end = global_idx.saturating_sub(excl_half + 1);
    let min_direct_snr_linear = libm::pow(10.0, LOOPBACK_MIN_PSLR_DB / 20.0);
    let direct_threshold = (0.5 * global_mag).max(global_sidelobe * min_direct_snr_linear);
    if earliest_end > earliest_start {
        for idx in earliest_start..earliest_end {
            let mag = libm::fabs(corr[idx]);
            if mag >= direct_threshold {
                let left = if idx > 0 {
                    libm::fabs(corr[idx - 1])
                } else {
                    0.0
                };
                let right = if idx + 1 < n {
                    libm::fabs(corr[idx + 1])
                } else {
                    0.0
                };
                if mag >= left && mag >= right {
                    peak_idx = idx;
                    peak_mag = mag;
                    break;
                }
            }
        }
    }

    let max_sidelobe = max_outside_band(corr, peak_idx, excl_half);
    let pslr_db = if max_sidelobe <= 1e-12 {
        MAX_REPORTED_PSLR_DB
    } else {
        (20.0 * libm::log10(peak_mag / max_sidelobe)).clamp(0.0, MAX_REPORTED_PSLR_DB)
    };

    // Sub-sample parabolic interpolation on sign-aligned triplet around `peak_idx`.
    let mut exact_lag = peak_idx as f64;
    if peak_idx > 0 && peak_idx + 1 < n {
        let sign = if corr[peak_idx] >= 0.0 { 1.0 } else { -1.0 };
        let y_m1 = corr[peak_idx - 1] * sign;
        let y_0 = corr[peak_idx] * sign;
        let y_p1 = corr[peak_idx + 1] * sign;
        let denom = y_m1 - 2.0 * y_0 + y_p1;
        if libm::fabs(denom) > 1e-15 && y_0 >= y_m1 && y_0 >= y_p1 {
            let delta = (0.5 * (y_m1 - y_p1) / denom).clamp(-0.5, 0.5);
            exact_lag += delta;
        }
    }

    let latency_ms = exact_lag * 1000.0 / fs;
    (latency_ms, pslr_db)
}

fn max_outside_band(corr: &[f64], center: usize, half_width: usize) -> f64 {
    let low = center.saturating_sub(half_width);
    let high = center.saturating_add(half_width);
    let mut best = 0.0_f64;
    for (idx, &v) in corr.iter().enumerate() {
        if idx < low || idx > high {
            let mag = libm::fabs(v);
            if mag > best {
                best = mag;
            }
        }
    }
    best
}

fn median_f64(values: &[f64]) -> f64 {
    let mut sorted = values.to_vec();
    sorted.sort_by(|a, b| a.total_cmp(b));
    let n = sorted.len();
    if n == 0 {
        0.0
    } else if n % 2 == 1 {
        sorted[n / 2]
    } else {
        0.5 * (sorted[n / 2 - 1] + sorted[n / 2])
    }
}

fn sample_std_dev(values: &[f64], mean: f64) -> f64 {
    if values.len() < 2 {
        return 0.0;
    }
    let ss = values
        .iter()
        .map(|&v| {
            let d = v - mean;
            d * d
        })
        .sum::<f64>();
    libm::sqrt(ss / ((values.len() - 1) as f64))
}

/// Correlate a recorded mono capture (`f64`) against the configured Golay/MLS stimulus.
///
/// Refuses captures shorter than `plan.total_capture_samples` or containing non-finite values.
/// Admits the conservative round-trip upper bound **strictly** when `min_pslr_db >= 18.0 dB`,
/// both median and max round-trip latency are `< 40.0 ms`, and multi-run jitter is `<= 5.0 ms`.
pub fn analyze_loopback_capture(
    config: LoopbackProbeConfig,
    recorded: &[f64],
) -> Result<LoopbackQualificationResult, LoopbackQualError> {
    let plan = build_loopback_probe(config)?;
    let seq_len = match config.probe_kind {
        LoopbackProbeKind::GolayPair2048 => GOLAY_PAIR_LEN,
        LoopbackProbeKind::Mls2047 => MLS_LEN,
    };
    let last_offset = plan
        .run_offsets
        .last()
        .map(|o| o.offset_b.unwrap_or(o.offset_a))
        .unwrap_or(0);
    let required = last_offset + plan.max_search_lag_samples + seq_len;
    if recorded.len() < required {
        return Err(LoopbackQualError::CaptureTooShort {
            actual: recorded.len(),
            required,
        });
    }
    if recorded.iter().any(|v| !v.is_finite()) {
        return Err(LoopbackQualError::NonFiniteCapture);
    }

    let mut per_run_latencies_ms = Vec::with_capacity(config.repeats);
    let mut per_run_pslr_db = Vec::with_capacity(config.repeats);
    let win_len = plan.max_search_lag_samples + seq_len;

    match config.probe_kind {
        LoopbackProbeKind::GolayPair2048 => {
            let (golay_a, golay_b) = generate_golay_pair(GOLAY_PAIR_LEN)?;
            for offsets in &plan.run_offsets {
                let offset_b = offsets.offset_b.unwrap_or(offsets.offset_a);
                let seg_a = &recorded[offsets.offset_a..offsets.offset_a + win_len];
                let seg_b = &recorded[offset_b..offset_b + win_len];
                let corr_a = linear_cross_correlate(seg_a, &golay_a, plan.max_search_lag_samples);
                let corr_b = linear_cross_correlate(seg_b, &golay_b, plan.max_search_lag_samples);
                let combined: Vec<f64> = corr_a
                    .iter()
                    .zip(corr_b.iter())
                    .map(|(&a, &b)| a + b)
                    .collect();
                let (lat_ms, pslr_db) = detect_peak_and_pslr(&combined, config.sample_rate_hz);
                per_run_latencies_ms.push(lat_ms);
                per_run_pslr_db.push(pslr_db);
            }
        }
        LoopbackProbeKind::Mls2047 => {
            let mls = generate_mls_11();
            for offsets in &plan.run_offsets {
                let seg = &recorded[offsets.offset_a..offsets.offset_a + win_len];
                let corr = linear_cross_correlate(seg, &mls, plan.max_search_lag_samples);
                let (lat_ms, pslr_db) = detect_peak_and_pslr(&corr, config.sample_rate_hz);
                per_run_latencies_ms.push(lat_ms);
                per_run_pslr_db.push(pslr_db);
            }
        }
    }

    let round_trip_latency_ms = median_f64(&per_run_latencies_ms);
    let mean_round_trip_latency_ms =
        per_run_latencies_ms.iter().copied().sum::<f64>() / (per_run_latencies_ms.len() as f64);
    let max_round_trip_latency_ms = per_run_latencies_ms.iter().copied().fold(0.0_f64, f64::max);
    let jitter_ms = sample_std_dev(&per_run_latencies_ms, mean_round_trip_latency_ms);
    let min_pslr_db = per_run_pslr_db
        .iter()
        .copied()
        .fold(f64::INFINITY, f64::min);

    let alignment_uncertainty_ms = loopback_alignment_uncertainty_ms(config.sample_rate_hz);
    let (upper_bound_admitted, refusal_reason) = if min_pslr_db < LOOPBACK_MIN_PSLR_DB {
        (false, LoopbackRefusalReason::InsufficientSnr)
    } else if round_trip_latency_ms + alignment_uncertainty_ms >= LOOPBACK_TIER1_MAX_ROUND_TRIP_MS
        || max_round_trip_latency_ms + alignment_uncertainty_ms >= LOOPBACK_TIER1_MAX_ROUND_TRIP_MS
    {
        (false, LoopbackRefusalReason::RoundTripExceeded40ms)
    } else if jitter_ms > LOOPBACK_MAX_JITTER_MS {
        (false, LoopbackRefusalReason::ExcessiveJitter)
    } else {
        (true, LoopbackRefusalReason::None)
    };

    Ok(LoopbackQualificationResult {
        probe_kind: config.probe_kind,
        sample_rate_hz: config.sample_rate_hz,
        repeats: config.repeats,
        round_trip_latency_ms,
        mean_round_trip_latency_ms,
        max_round_trip_latency_ms,
        jitter_ms,
        min_pslr_db,
        per_run_latencies_ms,
        per_run_pslr_db,
        upper_bound_admitted,
        refusal_reason,
    })
}

/// Convenience `f32` wrapper over [`analyze_loopback_capture`] for Web Audio `Float32Array` captures.
pub fn analyze_loopback_capture_f32(
    config: LoopbackProbeConfig,
    recorded: &[f32],
) -> Result<LoopbackQualificationResult, LoopbackQualError> {
    let samples: Vec<f64> = recorded.iter().map(|&v| f64::from(v)).collect();
    analyze_loopback_capture(config, &samples)
}
