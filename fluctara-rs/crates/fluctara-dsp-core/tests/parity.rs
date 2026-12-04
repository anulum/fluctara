// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — DSP Core Bit-Exactness and Signal-Processing Tests

//! Deterministic bit-exactness, analytical transfer-function, and validation tests
//! for `#![no_std]` `fluctara-dsp-core` primitives.

use core::f64::consts::TAU;

use fluctara_dsp_core::{
    BinauralCore, DeclickSlew, IsochronicCore, KWeightingFilter, KWeightingStereo,
    LinearParameterRamp, NoiseColor, NoiseCore, PhaseAccumulator32, PhaseAccumulator64,
    StereoBiquad, StereoBlockProcessor, StudioNoiseCore, StudioStreamError, StudioTonalConfig,
    StudioTonalCore, VelvetPinkCore, VelvetPinkCoreConfig, bandpass_biquad, k_weighting_biquads,
    k_weighting_coefficients, kasdin_ar_coeffs, kellet_coefficients_for_rate,
    studio_parameter_ramp_frames, try_bandpass_biquad,
};

#[test]
fn k_weighting_matches_itu_bs1770_reference_response_across_rates() {
    for low_sr in [0_u32, 1, 2_000, 4_000, 7_999] {
        assert!(k_weighting_biquads(low_sr).is_none());
        assert!(k_weighting_coefficients(low_sr).is_none());
        assert!(KWeightingFilter::new(low_sr).is_none());
        assert!(KWeightingStereo::new(low_sr).is_none());
    }

    // 48 kHz Stage-2 RLB numerator stays bit-exact [1.0, -2.0, 1.0] (ITU-R BS.1770-5 Table 2).
    let (_, s2_48k) = k_weighting_biquads(48_000).expect("48 kHz anchor");
    assert_eq!(s2_48k.b0.to_bits(), 1.0_f64.to_bits());
    assert_eq!(s2_48k.b1.to_bits(), (-2.0_f64).to_bits());
    assert_eq!(s2_48k.b2.to_bits(), 1.0_f64.to_bits());
    let ref_passband_db = 20.0 * s2_48k.magnitude_at(core::f64::consts::PI).log10();

    for sr in [8_000_u32, 44_100, 48_000, 88_200, 96_000, 192_000] {
        let (_, s2) = k_weighting_biquads(sr).expect("valid rate");
        let passband_db = 20.0 * s2.magnitude_at(core::f64::consts::PI).log10();
        assert!(
            (passband_db - ref_passband_db).abs() < 1.0e-12,
            "sr={sr}: Stage-2 passband {passband_db:.6} dB drifted from 48 kHz anchor {ref_passband_db:.6} dB"
        );
    }

    for sr in [44_100_u32, 48_000, 88_200, 96_000, 192_000] {
        let (s1, s2) = k_weighting_biquads(sr).expect("valid rate");
        let omega_1k = TAU * 1_000.0 / f64::from(sr);
        let mag_1k_db = 20.0 * (s1.magnitude_at(omega_1k) * s2.magnitude_at(omega_1k)).log10();
        // ITU-R BS.1770-5 K-weighting gain at 1 kHz is ~+0.68 dB (pre-filter shelf + RLB HPF).
        assert!(
            (0.60..=0.76).contains(&mag_1k_db),
            "sr={sr}: K-weighting 1 kHz gain {mag_1k_db:.3} dB outside BS.1770 reference window"
        );
        // High-frequency shelf approaches +4.0 dB at 8 kHz.
        let omega_8k = TAU * 8_000.0 / f64::from(sr);
        let mag_8k_db = 20.0 * (s1.magnitude_at(omega_8k) * s2.magnitude_at(omega_8k)).log10();
        assert!(
            (3.7..=4.2).contains(&mag_8k_db),
            "sr={sr}: K-weighting 8 kHz gain {mag_8k_db:.3} dB outside +4 dB shelf window"
        );
        // Sub-20 Hz attenuation from RLB Stage-2 high-pass.
        let omega_20 = TAU * 20.0 / f64::from(sr);
        let mag_20_db = 20.0 * (s1.magnitude_at(omega_20) * s2.magnitude_at(omega_20)).log10();
        assert!(
            mag_20_db < -6.0,
            "sr={sr}: K-weighting 20 Hz gain {mag_20_db:.3} dB should attenuate below -6 dB"
        );

        // Convolved 4th-order direct form matches cascaded biquads bit-closely on impulse.
        let (num, den) = k_weighting_coefficients(sr).expect("coeffs");
        let mut cascade = KWeightingFilter::new(sr).expect("cascade");
        let mut state = [0.0_f64; 5];
        for n in 0..64 {
            let x = if n == 0 { 1.0 } else { 0.0 };
            let y_cascade = cascade.step(x);
            state[0] =
                x - (den[1] * state[1] + den[2] * state[2] + den[3] * state[3] + den[4] * state[4]);
            let y_direct = num[0] * state[0]
                + num[1] * state[1]
                + num[2] * state[2]
                + num[3] * state[3]
                + num[4] * state[4];
            state.copy_within(1..4, 2);
            state[1] = state[0];
            assert!(
                (y_cascade - y_direct).abs() < 1.0e-10,
                "sr={sr} n={n}: cascade {y_cascade} vs direct {y_direct}"
            );
        }
    }
}

#[test]
fn biquad_denormal_flush_nan_recovery_and_pole_validation() {
    // Pole validation rejects non-positive rates, freq >= 0.495*fs, and q <= 0 / non-finite.
    assert!(try_bandpass_biquad(0, 1_000.0, 1.0).is_none());
    assert!(try_bandpass_biquad(48_000, 0.0, 1.0).is_none());
    assert!(try_bandpass_biquad(48_000, 23_800.0, 1.0).is_none());
    assert!(try_bandpass_biquad(48_000, 1_000.0, 0.0).is_none());
    assert!(try_bandpass_biquad(48_000, 1_000.0, -0.5).is_none());
    assert!(try_bandpass_biquad(48_000, f64::NAN, 1.0).is_none());
    assert!(try_bandpass_biquad(48_000, 1_000.0, f64::INFINITY).is_none());

    // Infallible bandpass_biquad falls back to safe unity identity instead of unstable poles.
    let fallback = bandpass_biquad(48_000, 1_000.0, -0.5);
    assert_eq!(fallback.b0, 1.0);
    assert_eq!(fallback.a1, 0.0);
    assert_eq!(fallback.a2, 0.0);

    // Denormal flush prevents subnormal states (< 1e-25) during long silence tails.
    let mut bq = bandpass_biquad(48_000, 1_000.0, 2.0);
    let _ = bq.step(1.0);
    for _ in 0..200_000 {
        let _ = bq.step(0.0);
        assert!(bq.z1 == 0.0 || bq.z1.abs() >= 1.0e-25);
        assert!(bq.z2 == 0.0 || bq.z2.abs() >= 1.0e-25);
    }
    assert_eq!(bq.z1, 0.0);
    assert_eq!(bq.z2, 0.0);

    // Non-finite input resets filter state cleanly instead of poisoning subsequent samples.
    assert_eq!(bq.step(f64::NAN), 0.0);
    assert_eq!(bq.step(f64::INFINITY), 0.0);
    let recovered = bq.step(0.5);
    assert!(recovered.is_finite() && recovered.abs() > 0.0);
}

#[test]
fn studio_tonal_and_noise_chunked_bit_exact_and_reset_determinism() {
    let cfg = StudioTonalConfig {
        sample_rate: 48_000,
        left_hz: 210.0,
        right_hz: 216.0,
        pulse_hz: 6.0,
        amplitude: 0.3,
        isochronic: true,
        duty_cycle: 0.5,
        edge_samples: 240,
        initial_phase: [0.2, 0.5, 0.1],
    };
    let mut continuous = StudioTonalCore::new(cfg).expect("continuous");
    let mut chunked = StudioTonalCore::new(cfg).expect("chunked");

    let mut full_l = [0.0_f32; 512];
    let mut full_r = [0.0_f32; 512];
    continuous.process_block(&mut full_l, &mut full_r);

    let mut chunk_l = [0.0_f32; 512];
    let mut chunk_r = [0.0_f32; 512];
    for start in (0..512).step_by(64) {
        chunked.process_block(
            &mut chunk_l[start..start + 64],
            &mut chunk_r[start..start + 64],
        );
    }
    assert_eq!(full_l, chunk_l, "0-ULP chunked parity failed on left");
    assert_eq!(full_r, chunk_r, "0-ULP chunked parity failed on right");
    assert_eq!(continuous.phase(), chunked.phase());

    chunked.reset();
    let mut replay_l = [0.0_f32; 512];
    let mut replay_r = [0.0_f32; 512];
    chunked.process_block(&mut replay_l, &mut replay_r);
    assert_eq!(full_l, replay_l);
    assert_eq!(full_r, replay_r);

    // StudioNoiseCore chunked 0-ULP parity across all 5 colours.
    for color in [
        NoiseColor::White,
        NoiseColor::Pink,
        NoiseColor::Brown,
        NoiseColor::Blue,
        NoiseColor::Violet,
    ] {
        let mut a = StudioNoiseCore::new(0, color, 0.4).expect("a");
        let mut b = StudioNoiseCore::new(0, color, 0.4).expect("b");
        let mut al = [0.0_f32; 256];
        let mut ar = [0.0_f32; 256];
        a.process_block(&mut al, &mut ar);
        assert_eq!(al, ar);
        let mut bl = [0.0_f32; 256];
        let mut br = [0.0_f32; 256];
        for start in (0..256).step_by(32) {
            b.process_block(&mut bl[start..start + 32], &mut br[start..start + 32]);
        }
        assert_eq!(al, bl, "0-ULP noise chunk parity failed for {color:?}");
    }
}

#[test]
fn ramps_accumulators_velvet_and_validation_refusals() {
    assert_eq!(studio_parameter_ramp_frames(48_000), 576);
    assert_eq!(studio_parameter_ramp_frames(1), 1);

    let mut ramp = LinearParameterRamp::new(0.2);
    ramp.set_target(1.0, 4);
    assert_eq!(ramp.remaining(), 4);
    let seq = [
        ramp.next_sample(),
        ramp.next_sample(),
        ramp.next_sample(),
        ramp.next_sample(),
        ramp.next_sample(),
    ];
    assert!((seq[0] - 0.4).abs() < 1.0e-12);
    assert_eq!(seq[3], 1.0);
    assert_eq!(seq[4], 1.0);
    assert_eq!(ramp.remaining(), 0);

    // DeclickSlew glides cleanly and resets.
    let mut slew = DeclickSlew::new(0.0, 4);
    slew.set_target_gain(f64::NAN);
    assert_eq!(slew.current_gain(), 0.0);
    slew.set_target_gain(1.0);
    let mut sl = [1.0_f32; 6];
    let mut sr = [1.0_f32; 6];
    slew.process_block(&mut sl, &mut sr);
    assert!((sl[0] - 0.25).abs() < 1.0e-6);
    assert_eq!(sl[3], 1.0);
    assert_eq!(sl[5], 1.0);
    slew.reset();
    assert_eq!(slew.current_gain(), 0.0);

    // Phase accumulators wrap cleanly without NaN or drift.
    let mut acc32 = PhaseAccumulator32::from_radians(0.0);
    let inc = PhaseAccumulator32::increment_for_hz(1_000.0, 48_000);
    for _ in 0..48 {
        let _ = acc32.next_radians(inc);
    }
    assert!(acc32.radians() < 1.0e-4 || (TAU - acc32.radians()) < 1.0e-4);

    let mut acc64 = PhaseAccumulator64::new(-0.5);
    assert!((acc64.radians() - (TAU - 0.5)).abs() < 1.0e-12);
    let _ = acc64.advance(0.5);
    assert!(acc64.radians() < 1.0e-12);

    // Kellet & Kasdin coefficient invariants.
    let (p44, g44) = kellet_coefficients_for_rate(44_100);
    let (p48, g48) = kellet_coefficients_for_rate(48_000);
    assert_ne!(p44, p48);
    assert!(g44.iter().all(|v| *v > 0.0) && g48.iter().all(|v| *v > 0.0));
    let ar = kasdin_ar_coeffs(1.0);
    assert!(ar[0] < 0.0 && ar.iter().all(|v| v.is_finite()));

    // StereoBiquad bandpass resonance peaks at centre frequency.
    let bp = bandpass_biquad(48_000, 1_000.0, 4.0);
    assert!((bp.magnitude_at(TAU * 1_000.0 / 48_000.0) - 1.0).abs() < 1.0e-9);
    assert!(bp.magnitude_at(TAU * 100.0 / 48_000.0) < 0.1);
    let mut sbp = StereoBiquad::new(bp);
    let mut bl = [1.0_f32; 16];
    let mut br = [1.0_f32; 16];
    sbp.process_block(&mut bl, &mut br);
    assert_eq!(bl, br);
    sbp.reset();

    // BinauralCore & IsochronicCore & VelvetPinkCore validation refusals and reset replay.
    assert!(BinauralCore::new(0, 220.0, 6.0, 0.2).is_none());
    assert!(BinauralCore::new(48_000, 30_000.0, 6.0, 0.2).is_none());
    assert!(IsochronicCore::new(48_000, 220.0, 10.0, 0.2, 0.0, 64).is_none());
    assert!(
        VelvetPinkCore::new(VelvetPinkCoreConfig {
            sample_rate_hz: 4_000,
            alpha: 1.0,
            center_hz: 400.0,
            q_factor: 2.0,
            velvet_density_hz: 2_000.0,
            velvet_mix: 0.5,
            gain: 0.2,
            seed: 1,
        })
        .is_none()
    );
    assert_eq!(
        StudioNoiseCore::new(1, NoiseColor::Pink, 1.5).unwrap_err(),
        StudioStreamError::InvalidAmplitude
    );

    let mut v = VelvetPinkCore::new(VelvetPinkCoreConfig {
        sample_rate_hz: 48_000,
        alpha: 1.0,
        center_hz: 400.0,
        q_factor: 2.0,
        velvet_density_hz: 2_000.0,
        velvet_mix: 0.65,
        gain: 0.25,
        seed: 99,
    })
    .expect("valid velvet");
    let mut vl1 = [0.0_f32; 128];
    let mut vr1 = [0.0_f32; 128];
    v.process_block(&mut vl1, &mut vr1);
    assert_ne!(vl1, vr1, "stereo velvet channels must be decorrelated");
    v.reset();
    let mut vl2 = [0.0_f32; 128];
    let mut vr2 = [0.0_f32; 128];
    v.process_block(&mut vl2, &mut vr2);
    assert_eq!(vl1, vl2);
    assert_eq!(vr1, vr2);

    // NoiseCore determinism across reset.
    let mut nc = NoiseCore::with_sample_rate(7, 48_000);
    let mut nl1 = [0.0_f32; 64];
    let mut nr1 = [0.0_f32; 64];
    nc.process_block(&mut nl1, &mut nr1);
    nc.reset();
    let mut nl2 = [0.0_f32; 64];
    let mut nr2 = [0.0_f32; 64];
    nc.process_block(&mut nl2, &mut nr2);
    assert_eq!(nl1, nl2);
}
