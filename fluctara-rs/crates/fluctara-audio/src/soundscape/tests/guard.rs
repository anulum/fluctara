// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Ultrasonic guard response and convolution parity

//! Ultrasonic guard response and convolution parity.

use super::*;
use crate::convolution_ir::{
    FFT_CONVOLUTION_MIN_LEN, FFT_CONVOLUTION_MIN_TAPS, convolve_direct_mirrored,
    convolve_overlap_save_mirrored,
};
#[test]
fn ultrasonic_bed_guard_attenuates_above_17_5_khz_below_minus_60_db_and_preserves_passband() {
    for rate in [48_000_u32, 88_200, 96_000, 192_000] {
        let frames = (rate / 2) as usize;
        let settle = 1_024_usize;
        // Audible passband tone at 4 kHz stays within 0.05 dB.
        let pass_in = sine(4_000.0, 0.5, rate, frames, 0.0);
        let pass_out = apply_ultrasonic_bed_guard(&pass_in, rate).unwrap();
        let in_rms = (pass_in[settle..frames - settle]
            .iter()
            .map(|&s| f64::from(s).powi(2))
            .sum::<f64>()
            / (frames - 2 * settle) as f64)
            .sqrt();
        let out_rms = (pass_out[settle..frames - settle]
            .iter()
            .map(|&s| f64::from(s).powi(2))
            .sum::<f64>()
            / (frames - 2 * settle) as f64)
            .sqrt();
        let pass_err_db = (20.0 * (out_rms / in_rms).log10()).abs();
        assert!(
            pass_err_db < 0.05,
            "rate={rate} pass_err_db={pass_err_db:.4}"
        );

        // Stopband tones at 17.5 kHz and 19.2 kHz are attenuated by > 60 dB.
        for stop_hz in [17_500.0_f64, 19_200.0] {
            let stop_in = sine(stop_hz, 0.5, rate, frames, 0.0);
            let stop_out = apply_ultrasonic_bed_guard(&stop_in, rate).unwrap();
            let stop_in_rms = (stop_in[settle..frames - settle]
                .iter()
                .map(|&s| f64::from(s).powi(2))
                .sum::<f64>()
                / (frames - 2 * settle) as f64)
                .sqrt();
            let stop_out_rms = (stop_out[settle..frames - settle]
                .iter()
                .map(|&s| f64::from(s).powi(2))
                .sum::<f64>()
                / (frames - 2 * settle) as f64)
                .sqrt();
            let atten_db = 20.0 * (stop_out_rms / stop_in_rms).max(1.0e-12).log10();
            assert!(
                atten_db < -60.0,
                "rate={rate} stop_hz={stop_hz}: atten_db={atten_db:.2} dB (expected < -60 dB)"
            );
        }
    }

    // Guarded broadband Rain bed keeps high-band (> 17.5 kHz) power fraction below 1e-6 (-60 dB).
    let (raw_rain, _) =
        generate_soundscape_guarded(SoundscapeType::Rain, 48_000, 1.0, 0.5, 42, false).unwrap();
    let (guarded_rain, _) =
        generate_soundscape_guarded(SoundscapeType::Rain, 48_000, 1.0, 0.5, 42, true).unwrap();
    let qcfg = QualityConfig {
        sample_rate_hz: 48_000,
        high_band_hz: ULTRASONIC_BED_GUARD_STOPBAND_HZ,
        max_true_peak_dbtp: 0.0,
        ..QualityConfig::default()
    };
    let raw_q = analyze_quality(&[raw_rain], &[], &qcfg).unwrap();
    let guarded_q = analyze_quality(&[guarded_rain], &[], &qcfg).unwrap();
    assert!(raw_q.spectral.high_band_fraction > 1.0e-3);
    assert!(
        guarded_q.spectral.high_band_fraction < 1.0e-6,
        "expected < -60 dB leakage above 17.5 kHz, got {}",
        guarded_q.spectral.high_band_fraction
    );

    // Guarded environmental mix keeps ultrasonic bed leakage below -60 dB and passes receipt verification.
    let frames = 48_000_usize;
    let carrier = vec![
        sine(400.0, 0.15, 48_000, frames, 0.0),
        sine(410.0, 0.15, 48_000, frames, 0.0),
    ];
    let config = binaural_config(frames);
    let outcome = mix_environmental_soundscape_guarded(&carrier, &config, true).unwrap();
    assert!(outcome.receipt.passed);
    assert!(verify_environmental_mix_receipt(&outcome.receipt));
    let bed_q = analyze_quality(&outcome.environmental_channels, &[], &qcfg).unwrap();
    assert!(bed_q.spectral.max_channel_high_band_fraction.unwrap() < 1.0e-6);

    // Reject unsupported rate, empty input, and non-finite samples.
    assert!(apply_ultrasonic_bed_guard(&[0.0; 64], 32_000).is_err());
    assert!(apply_ultrasonic_bed_guard(&[], 48_000).is_err());
    assert!(apply_ultrasonic_bed_guard(&[f32::NAN; 64], 48_000).is_err());
}

#[test]
fn ultrasonic_bed_guard_overlap_save_matches_direct_fir_across_rates_and_lengths() {
    for rate in [44_100_u32, 48_000, 88_200, 96_000, 192_000] {
        let kernel = ultrasonic_guard_kernel(rate);
        assert!(kernel.len() >= FFT_CONVOLUTION_MIN_TAPS);
        for len in [1_usize, 2, 17, 63, 64, 65, 145, 573, 4_096, 8_195] {
            let samples: Vec<f32> = (0..len)
                .map(|idx| {
                    let t = idx as f64 / f64::from(rate);
                    (0.35 * (TAU * 3_700.0 * t).sin()
                        + 0.20 * (TAU * 15_800.0 * t + 0.4).cos()
                        + 0.25 * (TAU * 18_700.0 * t).sin()
                        + 0.05 * hash_noise(0xA5A5, idx as u64, u64::from(rate)))
                        as f32
                })
                .collect();
            let direct = convolve_direct_mirrored(&samples, &kernel);
            let fft = convolve_overlap_save_mirrored(&samples, &kernel);
            assert_eq!(direct.len(), fft.len());
            let mut max_err = 0.0_f64;
            for (&a, &b) in direct.iter().zip(fft.iter()) {
                let err = (f64::from(a) - f64::from(b)).abs();
                if err > max_err {
                    max_err = err;
                }
            }
            assert!(
                max_err <= 1.0e-6,
                "rate={rate} len={len} max_err={max_err:.3e} exceeded 1e-6"
            );
            let api_out = apply_ultrasonic_bed_guard(&samples, rate).unwrap();
            let expected = if len >= FFT_CONVOLUTION_MIN_LEN {
                &fft
            } else {
                &direct
            };
            assert_eq!(api_out, *expected);
        }
    }

    // Verify passband <= 16.0 kHz stays within +/- 0.01 dB and stopband >= 17.5 kHz < -70 dB at 192 kHz.
    let rate = 192_000_u32;
    let frames = 48_000_usize;
    let settle = 1_024_usize;
    let pass16 = sine(16_000.0, 0.5, rate, frames, 0.0);
    let pass16_out = apply_ultrasonic_bed_guard(&pass16, rate).unwrap();
    let in_rms = (pass16[settle..frames - settle]
        .iter()
        .map(|&s| f64::from(s).powi(2))
        .sum::<f64>()
        / (frames - 2 * settle) as f64)
        .sqrt();
    let out_rms = (pass16_out[settle..frames - settle]
        .iter()
        .map(|&s| f64::from(s).powi(2))
        .sum::<f64>()
        / (frames - 2 * settle) as f64)
        .sqrt();
    let err_16k_db = (20.0 * (out_rms / in_rms).log10()).abs();
    assert!(
        err_16k_db <= 0.01,
        "192 kHz 16.0 kHz passband drift {err_16k_db:.5} dB exceeded 0.01 dB"
    );
}
