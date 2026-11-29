// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Loopback qualification tests

use super::*;

/// Deterministic xorshift64* PRNG for reproducible white-noise fixtures across targets.
fn xorshift_gaussian(state: &mut u64) -> f64 {
    let mut next_u = || {
        let mut x = *state;
        x ^= x >> 12;
        x ^= x << 25;
        x ^= x >> 27;
        *state = x;
        let v = x.wrapping_mul(0x2545_F491_4F6C_DD1D);
        ((v >> 11) as f64) * (1.0 / ((1u64 << 53) as f64))
    };
    let u1 = next_u().max(1e-12);
    let u2 = next_u();
    libm::sqrt(-2.0 * libm::log(u1)) * libm::cos(core::f64::consts::TAU * u2)
}

/// Synthesise a delayed + noisy acoustic loopback capture using linear fractional delay.
fn simulate_capture(
    plan: &LoopbackProbePlan,
    per_run_delays_ms: &[f64],
    gain: f64,
    noise_std: f64,
    seed: u64,
) -> Vec<f64> {
    let fs = f64::from(plan.config.sample_rate_hz);
    let mut recorded = vec![0.0_f64; plan.total_capture_samples];
    let mut rng = seed;
    for sample in &mut recorded {
        *sample = noise_std * xorshift_gaussian(&mut rng);
    }

    let seq_len = match plan.config.probe_kind {
        LoopbackProbeKind::GolayPair2048 => GOLAY_PAIR_LEN,
        LoopbackProbeKind::Mls2047 => MLS_LEN,
    };
    for (run_idx, offsets) in plan.run_offsets.iter().enumerate() {
        let delay_ms = per_run_delays_ms[run_idx % per_run_delays_ms.len()];
        let delay_samples = delay_ms * 1e-3 * fs;
        let whole = libm::floor(delay_samples) as usize;
        let frac = delay_samples - (whole as f64);

        let mut inject_burst = |start: usize| {
            for k in 0..seq_len {
                let src = f64::from(plan.samples[start + k]) * gain;
                let idx0 = start + k + whole;
                if idx0 < recorded.len() {
                    recorded[idx0] += src * (1.0 - frac);
                }
                if idx0 + 1 < recorded.len() {
                    recorded[idx0 + 1] += src * frac;
                }
            }
        };
        inject_burst(offsets.offset_a);
        if let Some(off_b) = offsets.offset_b {
            inject_burst(off_b);
        }
    }
    recorded
}

#[test]
fn golay_pair_has_exact_zero_aperiodic_sidelobes() {
    let (a, b) = generate_golay_pair(64).expect("golay 64");
    assert_eq!(a.len(), 64);
    assert_eq!(b.len(), 64);
    for lag in 0..64 {
        let mut sum_a = 0.0;
        let mut sum_b = 0.0;
        for i in 0..(64 - lag) {
            sum_a += a[i] * a[i + lag];
            sum_b += b[i] * b[i + lag];
        }
        let total = sum_a + sum_b;
        if lag == 0 {
            assert!((total - 128.0).abs() < 1e-12);
        } else {
            assert!(
                total.abs() < 1e-12,
                "non-zero Golay sidelobe at lag {lag}: {total}"
            );
        }
    }
    let (a2048, b2048) = generate_golay_pair(GOLAY_PAIR_LEN).expect("golay 2048");
    assert_eq!(a2048.len(), GOLAY_PAIR_LEN);
    assert_eq!(b2048.len(), GOLAY_PAIR_LEN);
    assert!(generate_golay_pair(1000).is_err());
}

#[test]
fn mls_11_has_exact_balance_and_flat_circular_autocorrelation() {
    let mls = generate_mls_11();
    assert_eq!(mls.len(), MLS_LEN);
    let sum: f64 = mls.iter().copied().sum();
    assert!((sum + 1.0).abs() < 1e-12 || (sum - 1.0).abs() < 1e-12);
    for lag in [0usize, 1, 7, 513, 1024, 2046] {
        let mut acc = 0.0;
        for i in 0..MLS_LEN {
            acc += mls[i] * mls[(i + lag) % MLS_LEN];
        }
        if lag == 0 {
            assert!((acc - (MLS_LEN as f64)).abs() < 1e-12);
        } else {
            assert!(
                (acc + 1.0).abs() < 1e-12,
                "MLS circular autocorrelation at lag {lag} was {acc}, expected -1"
            );
        }
    }
}

#[test]
fn probe_respects_minus_20_dbfs_ceiling_and_3s_duration() {
    let cfg = LoopbackProbeConfig::default_for(48_000).expect("cfg");
    let plan = build_loopback_probe(cfg).expect("plan");
    let peak = plan
        .samples
        .iter()
        .fold(0.0_f32, |acc, &s| acc.max(s.abs()));
    assert!(
        peak <= 0.100001_f32,
        "probe peak {peak} exceeded -20 dBFS ceiling (0.1)"
    );
    assert!(
        (2.5..=3.2).contains(&plan.duration_s),
        "unexpected 3-second probe duration {} s",
        plan.duration_s
    );
    assert!(
        LoopbackProbeConfig {
            amplitude: 0.25,
            ..cfg
        }
        .validate()
        .is_err()
    );
    assert!(LoopbackProbeConfig::default_for(8_000).is_err());
}

#[test]
fn golay_recovers_14_5ms_38ms_and_refuses_185ms_a2dp_and_low_snr() {
    let cfg = LoopbackProbeConfig::default_for(48_000).expect("cfg");
    let plan = build_loopback_probe(cfg).expect("plan");

    // 1) Clean wired 14.5 ms with moderate acoustic noise -> sub-0.5 ms accuracy & admitted.
    let cap_14 = simulate_capture(&plan, &[14.48, 14.50, 14.53], 0.8, 0.03, 0xA11CE);
    let res_14 = analyze_loopback_capture(cfg, &cap_14).expect("14.5 ms");
    assert!(res_14.upper_bound_admitted);
    assert_eq!(res_14.refusal_reason, LoopbackRefusalReason::None);
    assert!(
        (res_14.round_trip_latency_ms - 14.5).abs() < 0.5,
        "14.5 ms estimate error too high: {}",
        res_14.round_trip_latency_ms
    );
    assert!(res_14.min_pslr_db >= 18.0);
    assert!(res_14.jitter_ms < 0.5);

    // 2) Boundary wired 38.0 ms (inverted polarity, noisy) -> sub-0.5 ms accuracy & admitted.
    let cap_38 = simulate_capture(&plan, &[37.95, 38.00, 38.04], -0.7, 0.03, 0xB0B0);
    let res_38 = analyze_loopback_capture(cfg, &cap_38).expect("38.0 ms");
    assert!(res_38.upper_bound_admitted);
    assert_eq!(res_38.refusal_reason, LoopbackRefusalReason::None);
    assert!((res_38.round_trip_latency_ms - 38.0).abs() < 0.5);

    // 3) Bluetooth A2DP 185.0 ms -> accurately measured (< 0.5 ms error) AND deterministically refused!
    let cap_185 = simulate_capture(&plan, &[184.9, 185.0, 185.2], 0.8, 0.02, 0xC0DE);
    let res_185 = analyze_loopback_capture(cfg, &cap_185).expect("185.0 ms");
    assert!(!res_185.upper_bound_admitted);
    assert_eq!(
        res_185.refusal_reason,
        LoopbackRefusalReason::RoundTripExceeded40ms
    );
    assert!((res_185.round_trip_latency_ms - 185.0).abs() < 0.5);
    assert!(res_185.min_pslr_db >= 18.0);

    // 4) Pure noise / silent capture (< 18 dB PSLR) -> refused with InsufficientSnr.
    let cap_noise = simulate_capture(&plan, &[14.5], 0.0, 0.05, 0xDEAD);
    let res_noise = analyze_loopback_capture(cfg, &cap_noise).expect("noise");
    assert!(!res_noise.upper_bound_admitted);
    assert_eq!(
        res_noise.refusal_reason,
        LoopbackRefusalReason::InsufficientSnr
    );
    assert!(res_noise.min_pslr_db < 18.0);

    // 5) Excessive jitter (> 5 ms) even under 40 ms -> refused with ExcessiveJitter.
    let cap_jitter = simulate_capture(&plan, &[10.0, 22.0, 34.0], 0.8, 0.01, 0xFACE);
    let res_jitter = analyze_loopback_capture(cfg, &cap_jitter).expect("jitter");
    assert!(!res_jitter.upper_bound_admitted);
    assert_eq!(
        res_jitter.refusal_reason,
        LoopbackRefusalReason::ExcessiveJitter
    );
    assert!(res_jitter.jitter_ms > 5.0);
}

#[test]
fn mls_2047_recovers_14_5ms_and_refuses_185ms() {
    let cfg = LoopbackProbeConfig {
        probe_kind: LoopbackProbeKind::Mls2047,
        sample_rate_hz: 48_000,
        amplitude: LOOPBACK_MAX_AMPLITUDE,
        repeats: 3,
    };
    let plan = build_loopback_probe(cfg).expect("mls plan");
    let cap_14 = simulate_capture(&plan, &[14.5, 14.52, 14.48], 0.8, 0.02, 0x1234);
    let res_14 = analyze_loopback_capture(cfg, &cap_14).expect("mls 14.5");
    assert!(res_14.upper_bound_admitted);
    assert!((res_14.round_trip_latency_ms - 14.5).abs() < 0.5);

    let cap_185 = simulate_capture(&plan, &[185.0, 185.0, 185.0], 0.8, 0.02, 0x5678);
    let res_185 = analyze_loopback_capture(cfg, &cap_185).expect("mls 185");
    assert!(!res_185.upper_bound_admitted);
    assert_eq!(
        res_185.refusal_reason,
        LoopbackRefusalReason::RoundTripExceeded40ms
    );
}

#[test]
fn canonical_timing_report_json_reflects_loopback_phase_and_budget() {
    let cfg = LoopbackProbeConfig::default_for(48_000).expect("cfg");
    let plan = build_loopback_probe(cfg).expect("plan");
    let cap_14 = simulate_capture(&plan, &[14.5, 14.5, 14.5], 0.8, 0.01, 0x9999);
    let res_14 = analyze_loopback_capture(cfg, &cap_14).expect("res_14");
    let json_str = build_loopback_timing_report_json(
        &res_14,
        "Wired Studio Headphones",
        "2026-11-27T08:00:00Z",
        "2026-12-27T08:00:00Z",
        "browser-audio-loopback",
    )
    .expect("report json");
    let parsed: serde_json::Value = serde_json::from_str(&json_str).expect("valid json");
    assert_eq!(parsed["schema"], LOOPBACK_TIMING_SCHEMA_V1);
    assert_eq!(parsed["phase"], "loopback");
    assert_eq!(parsed["stages"][5]["stage"], "actuator");
    assert_eq!(parsed["stages"][5]["state"], "within_budget");
    assert_eq!(parsed["total"]["state"], "insufficient_evidence");
    assert_eq!(parsed["report_sha256"].as_str().unwrap().len(), 64);
    assert_eq!(
        serde_json::to_string(&LoopbackProbeKind::GolayPair2048).unwrap(),
        "\"golay_pair_2048\""
    );
    assert_eq!(
        serde_json::to_string(&LoopbackProbeKind::Mls2047).unwrap(),
        "\"mls_2047\""
    );
    assert_eq!(
        serde_json::to_string(&LoopbackRefusalReason::RoundTripExceeded40ms).unwrap(),
        "\"round_trip_exceeded_40ms\""
    );
}

#[test]
fn default_three_repeat_golay_and_mls_match_three_second_capture_and_conservative_uncertainty() {
    let golay = build_loopback_probe(LoopbackProbeConfig::default_for(48_000).unwrap()).unwrap();
    let mls = build_loopback_probe(LoopbackProbeConfig {
        probe_kind: LoopbackProbeKind::Mls2047,
        ..LoopbackProbeConfig::default_for(48_000).unwrap()
    })
    .unwrap();
    assert_eq!(golay.total_capture_samples, 144_000);
    assert_eq!(mls.total_capture_samples, 144_000);
    assert!((golay.duration_s - 3.0).abs() < 1e-9);
    assert!((mls.duration_s - 3.0).abs() < 1e-9);

    // Borderline 39.98 ms at 48 kHz (1919 samples = 39.97917 ms) + 2-sample uncertainty (0.04167 ms)
    // exceeds 40.0 ms and MUST be conservatively refused!
    let mut recorded = vec![0.0_f64; golay.total_capture_samples];
    for (i, &s) in golay.samples.iter().enumerate() {
        if i + 1919 < recorded.len() {
            recorded[i + 1919] = f64::from(s) * 0.8;
        }
    }
    let res =
        analyze_loopback_capture(LoopbackProbeConfig::default_for(48_000).unwrap(), &recorded)
            .unwrap();
    assert!(!res.upper_bound_admitted);
    assert_eq!(
        res.refusal_reason,
        LoopbackRefusalReason::RoundTripExceeded40ms
    );
}
