// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Closed-loop engine render golden digests

//! Pin every rendered sample and telemetry value of the closed-loop engine, bit for bit.
//!
//! Ten scripted scenarios drive [`ClosedLoopAudioEngine`] through all three modes over
//! 9 s of 128-frame quanta at 48 kHz. Together they cover slow-wave sleep with a measured
//! route, an SSPE forecaster, Bluetooth A2DP, an unmeasured route, a 60 ms route and the
//! engine's default sleep gate, which stays shut for the whole script; PAC
//! with a measured route and SSPE; and RSA with a measured and an unmeasured route. The
//! script includes warning packets, a missed beat, a backwards render clock step and a
//! manual safety stop. Each scenario's FNV-1a digest over the left and right samples and
//! the telemetry of every quantum must equal its recorded value.
//!
//! The digests were recorded when `render_quantum` was split into stages, from the engine
//! before and after that split, which agreed bit for bit. A change that alters rendering
//! must update them deliberately, and its commit must say why the sound changed.
//!
//! On 1 January 2027 the engine began to refuse slow-wave cues without a sleep gate. The
//! slow-wave scenarios configure a gate that opens after one second since then, and the two
//! that render bursts have new digests.

use core::f64::consts::TAU;
use fluctara_closedloop::{
    AudioRouteLatencyProfile, ClosedLoopActuationMode, ClosedLoopAudioEngine, SleepCueGateConfig,
};
use fluctara_signal::{RealtimeQualityFlag, SspeConfig};

/// Running FNV-1a 64-bit digest.
struct Digest(u64);

impl Digest {
    const fn new() -> Self {
        Self(0xCBF2_9CE4_8422_2325)
    }

    fn bytes(&mut self, bytes: &[u8]) {
        for &b in bytes {
            self.0 ^= u64::from(b);
            self.0 = self.0.wrapping_mul(0x0000_0100_0000_01B3);
        }
    }

    fn quantum(&mut self, engine: &ClosedLoopAudioEngine, frames: usize) {
        for &s in engine.left_output(frames) {
            self.bytes(&s.to_bits().to_le_bytes());
        }
        for &s in engine.right_output(frames) {
            self.bytes(&s.to_bits().to_le_bytes());
        }
        for &t in engine.telemetry() {
            self.bytes(&t.to_bits().to_le_bytes());
        }
    }
}

/// Render `frames` frames in 128-frame quanta, digesting each quantum.
fn render_block(
    engine: &mut ClosedLoopAudioEngine,
    d: &mut Digest,
    now_ms: &mut f64,
    frames: usize,
) {
    let mut remaining = frames;
    while remaining > 0 {
        let q = remaining.min(128);
        engine.render_quantum(q, *now_ms).expect("render");
        d.quantum(engine, q);
        *now_ms += (q as f64) * 1_000.0 / 48_000.0;
        remaining -= q;
    }
}

/// One deterministic chunk of a cosine rhythm with a seeded jitter.
fn eeg_chunk(start: usize, n: usize, fs: f64, hz: f64, amp: f64, noise: &mut u64) -> Vec<f64> {
    (0..n)
        .map(|k| {
            *noise = noise
                .wrapping_mul(6_364_136_223_846_793_005)
                .wrapping_add(1);
            let jitter = ((*noise >> 33) as f64 / (1_u64 << 31) as f64 - 0.5) * 0.2 * amp;
            let t = ((start + k) as f64) / fs;
            amp * libm::cos(TAU * hz * t) + jitter
        })
        .collect()
}

/// Run one scripted scenario and return its digest.
///
/// `open_gate` configures a sleep gate that opens after one second of slow waves.
fn scenario(
    mode: ClosedLoopActuationMode,
    route: AudioRouteLatencyProfile,
    sspe: bool,
    open_gate: bool,
) -> u64 {
    let mut d = Digest::new();
    let mut engine = ClosedLoopAudioEngine::new(48_000, mode).expect("engine");
    engine.set_route_profile(route).expect("route");
    if sspe {
        let cfg = SspeConfig::narrowband(250.0, 0.85).expect("sspe");
        engine
            .configure_sspe_slot(mode.primary_slot(), cfg)
            .expect("sspe slot");
        engine.set_max_phase_variance_rad2(0.25).expect("variance");
    }
    if open_gate {
        engine
            .configure_sleep_gate(SleepCueGateConfig {
                min_sustained_n2_n3_seconds: 1.0,
                ..SleepCueGateConfig::default_for_rate(250.0)
            })
            .expect("sleep gate");
    }
    let mut noise = 0x1234_5678_9ABC_DEF0_u64;
    let mut now_ms = 0.0_f64;
    let fs = 250.0_f64;
    let mut idx = 0_usize;
    for chunk in 0..90 {
        match mode {
            ClosedLoopActuationMode::SwsPlas => {
                let eeg = eeg_chunk(idx, 25, fs, 0.85, 60.0, &mut noise);
                let flag = if chunk % 23 == 7 {
                    RealtimeQualityFlag::Warning
                } else {
                    RealtimeQualityFlag::Normal
                };
                let _ = engine.ingest_samples(0, &eeg, fs, 500_000, flag, now_ms);
            }
            ClosedLoopActuationMode::ThetaGammaPac => {
                let eeg = eeg_chunk(idx, 25, fs, 6.0, 30.0, &mut noise);
                let _ = engine.ingest_samples(
                    1,
                    &eeg,
                    fs,
                    500_000,
                    RealtimeQualityFlag::Normal,
                    now_ms,
                );
            }
            ClosedLoopActuationMode::RsaBaroreflex => {
                // One IBI per 100 ms block: 70 bpm with a 0.1 Hz respiratory swing and a missed beat.
                let t = f64::from(chunk) * 0.1;
                let ibi = if chunk == 40 {
                    1_700.0
                } else {
                    857.0 + 90.0 * libm::sin(TAU * 0.1 * t)
                };
                let _ = engine.ingest_samples(
                    2,
                    &[ibi],
                    4.0,
                    500_000,
                    RealtimeQualityFlag::Normal,
                    now_ms,
                );
            }
        }
        idx += 25;
        if chunk == 60 {
            let _ = engine.manual_safety_stop(now_ms);
        }
        if chunk == 45 {
            // A short backwards step of the render clock.
            now_ms -= 3.0;
        }
        render_block(&mut engine, &mut d, &mut now_ms, 4_800);
    }
    d.0
}

#[test]
fn every_scenario_renders_its_recorded_digest() {
    let measured = AudioRouteLatencyProfile::measured(6.0, false);
    let cases: [(
        &str,
        ClosedLoopActuationMode,
        AudioRouteLatencyProfile,
        bool,
        bool,
        u64,
    ); 10] = [
        (
            "sws measured",
            ClosedLoopActuationMode::SwsPlas,
            measured,
            false,
            true,
            0xefc6_c447_8bff_64f3,
        ),
        (
            "sws sspe",
            ClosedLoopActuationMode::SwsPlas,
            measured,
            true,
            true,
            0x5d4f_b920_50d4_c915,
        ),
        (
            "sws a2dp",
            ClosedLoopActuationMode::SwsPlas,
            AudioRouteLatencyProfile::measured(6.0, true),
            false,
            true,
            0x9bd2_79f7_6e24_2f1b,
        ),
        (
            "sws unmeasured",
            ClosedLoopActuationMode::SwsPlas,
            AudioRouteLatencyProfile::unmeasured(false),
            false,
            true,
            0x5f2e_08e0_42df_334e,
        ),
        (
            "sws 60ms",
            ClosedLoopActuationMode::SwsPlas,
            AudioRouteLatencyProfile::measured(60.0, false),
            false,
            true,
            0x8c07_8978_80c6_9ef1,
        ),
        (
            "sws default gate",
            ClosedLoopActuationMode::SwsPlas,
            measured,
            false,
            false,
            0x190d_f263_420a_704b,
        ),
        (
            "pac measured",
            ClosedLoopActuationMode::ThetaGammaPac,
            measured,
            false,
            false,
            0x359b_bfd8_5f4a_9019,
        ),
        (
            "pac sspe",
            ClosedLoopActuationMode::ThetaGammaPac,
            measured,
            true,
            false,
            0xd7e0_f946_cf6d_c2da,
        ),
        (
            "rsa measured",
            ClosedLoopActuationMode::RsaBaroreflex,
            measured,
            false,
            false,
            0x52c1_1d53_b738_16bb,
        ),
        (
            "rsa unmeasured",
            ClosedLoopActuationMode::RsaBaroreflex,
            AudioRouteLatencyProfile::unmeasured(false),
            false,
            false,
            0x90dd_372a_c8db_885a,
        ),
    ];
    let rendered: Vec<(&str, u64, u64)> = cases
        .iter()
        .map(|&(label, mode, route, sspe, open_gate, expected)| {
            (label, scenario(mode, route, sspe, open_gate), expected)
        })
        .collect();
    let mismatched: Vec<String> = rendered
        .iter()
        .filter(|(_, got, expected)| got != expected)
        .map(|(label, got, expected)| {
            format!("{label}: rendered {got:#018x}, recorded {expected:#018x}")
        })
        .collect();
    assert!(
        mismatched.is_empty(),
        "render digests changed:\n{}",
        mismatched.join("\n")
    );

    let mut distinct: Vec<u64> = rendered.iter().map(|&(_, got, _)| got).collect();
    distinct.sort_unstable();
    distinct.dedup();
    assert_eq!(
        distinct.len(),
        rendered.len(),
        "every scenario must render something different"
    );
}
