// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Loopback probe sequence generation

//! Complementary Golay pair and MLS probe generation and guided capture planning.

use super::*;

/// Generate a complementary Golay pair `(A, B)` of length `length` in `{-1.0, +1.0}`.
///
/// Uses the exact Golay–Rudin–Shapiro doubling recursion so the sum of aperiodic
/// autocorrelations cancels every non-zero lag identically:
/// `R_AA[k] + R_BB[k] = 2 * length * delta[k]`.
pub fn generate_golay_pair(length: usize) -> Result<(Vec<f64>, Vec<f64>), LoopbackQualError> {
    if !(2..=16_384).contains(&length) || !length.is_power_of_two() {
        return Err(LoopbackQualError::InvalidGolayLength(length));
    }
    let mut a = vec![1.0_f64, 1.0_f64];
    let mut b = vec![1.0_f64, -1.0_f64];
    while a.len() < length {
        let mut next_a = Vec::with_capacity(a.len() * 2);
        let mut next_b = Vec::with_capacity(b.len() * 2);
        next_a.extend_from_slice(&a);
        next_a.extend_from_slice(&b);
        next_b.extend_from_slice(&a);
        next_b.extend(b.iter().map(|&v| -v));
        a = next_a;
        b = next_b;
    }
    Ok((a, b))
}

/// Generate the canonical 11-stage Maximum Length Sequence (`L = 2047`) in `{-1.0, +1.0}`.
///
/// Uses primitive polynomial `x^11 + x^2 + 1` over `GF(2)` initialised at `0x7FF`,
/// guaranteeing exact period `2047` and flat circular sidelobes `-1 / 2047`.
pub fn generate_mls_11() -> Vec<f64> {
    let mut state: u32 = 0x7FF;
    let mut out = Vec::with_capacity(MLS_LEN);
    for _ in 0..MLS_LEN {
        let bit = state & 1;
        out.push(if bit == 0 { 1.0 } else { -1.0 });
        // Primitive feedback taps for x^11 + x^2 + 1: bit 0 XOR bit 2 shifted into bit 10.
        let feedback = (state ^ (state >> 2)) & 1;
        state = (state >> 1) | (feedback << (MLS_ORDER - 1));
    }
    out
}

/// Build the bounded `<= -20 dBFS` 3-second multi-burst loopback probe stimulus.
pub fn build_loopback_probe(
    config: LoopbackProbeConfig,
) -> Result<LoopbackProbePlan, LoopbackQualError> {
    config.validate()?;
    let fs = f64::from(config.sample_rate_hz);
    let amp = config.amplitude.min(LOOPBACK_MAX_AMPLITUDE);
    let lead_in = libm::round(LEAD_IN_SECONDS * fs) as usize;
    let golay_guard = libm::round(GOLAY_GUARD_SECONDS * fs) as usize;
    let mls_guard = libm::round(MLS_GUARD_SECONDS * fs) as usize;
    let tail = libm::round(CAPTURE_TAIL_SECONDS * fs) as usize;
    let max_search_lag_samples = libm::ceil(LOOPBACK_MAX_SEARCH_LATENCY_MS * 1e-3 * fs) as usize;

    let mut samples = Vec::new();
    samples.resize(lead_in, 0.0_f32);
    let mut run_offsets = Vec::with_capacity(config.repeats);

    match config.probe_kind {
        LoopbackProbeKind::GolayPair2048 => {
            let (golay_a, golay_b) = generate_golay_pair(GOLAY_PAIR_LEN)?;
            for run in 0..config.repeats {
                let offset_a = samples.len();
                for &chip in &golay_a {
                    samples.push((chip * amp) as f32);
                }
                samples.resize(samples.len() + golay_guard, 0.0_f32);
                let offset_b = samples.len();
                for &chip in &golay_b {
                    samples.push((chip * amp) as f32);
                }
                if run + 1 < config.repeats {
                    samples.resize(samples.len() + golay_guard, 0.0_f32);
                }
                run_offsets.push(LoopbackRunOffsets {
                    offset_a,
                    offset_b: Some(offset_b),
                });
            }
        }
        LoopbackProbeKind::Mls2047 => {
            let mls = generate_mls_11();
            for run in 0..config.repeats {
                let offset_a = samples.len();
                for &chip in &mls {
                    samples.push((chip * amp) as f32);
                }
                if run + 1 < config.repeats {
                    samples.resize(samples.len() + mls_guard, 0.0_f32);
                }
                run_offsets.push(LoopbackRunOffsets {
                    offset_a,
                    offset_b: None,
                });
            }
        }
    }

    let last_offset = run_offsets
        .last()
        .map(|o| o.offset_b.unwrap_or(o.offset_a))
        .unwrap_or(0);
    let seq_len = match config.probe_kind {
        LoopbackProbeKind::GolayPair2048 => GOLAY_PAIR_LEN,
        LoopbackProbeKind::Mls2047 => MLS_LEN,
    };
    let min_for_search = last_offset + max_search_lag_samples + seq_len;
    let target_capture_samples = if config.repeats == LOOPBACK_DEFAULT_REPEATS {
        libm::round(LOOPBACK_TARGET_DURATION_SECONDS * fs) as usize
    } else {
        0
    };
    let total_capture_samples = (samples.len() + tail)
        .max(min_for_search)
        .max(target_capture_samples);
    let duration_s = (total_capture_samples as f64) / fs;

    Ok(LoopbackProbePlan {
        config,
        samples,
        total_capture_samples,
        run_offsets,
        max_search_lag_samples,
        duration_s,
    })
}
