// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Bounded Decoded-Audio Fingerprint

//! Gain-invariant decoded-PCM fingerprints for candidate similarity triage.
//!
//! The fingerprint is not proof of authorship, integrity, entitlement, or
//! unchanged content. Exact SHA-256 equality remains the cryptographic result.

use std::f64::consts::TAU;
use std::sync::OnceLock;

/// Algorithm identifier bound into public authenticity reports.
pub const AUDIO_FINGERPRINT_ALGORITHM: &str = "fluctara-audio-fingerprint-v1";
/// Normalised analysis rate in samples per second.
pub const FINGERPRINT_SAMPLE_RATE_HZ: u32 = 8_000;
/// Number of time anchors sampled across the active decoded signal.
pub const FINGERPRINT_SEGMENTS: usize = 32;
/// Samples observed at each time anchor.
pub const FINGERPRINT_WINDOW_FRAMES: usize = 2_048;
/// Log-spaced spectral probes retained per anchor.
pub const FINGERPRINT_BANDS: usize = 96;
/// Maximum decoded duration accepted by the kernel.
pub const MAX_FINGERPRINT_DURATION_SECONDS: usize = 7_200;

const MIN_INPUT_RATE_HZ: u32 = 8_000;
const MAX_INPUT_RATE_HZ: u32 = 384_000;
const MIN_ACTIVE_FRAMES: usize = FINGERPRINT_SAMPLE_RATE_HZ as usize;
const ACTIVE_THRESHOLD_RATIO: f64 = 0.01;
const ACTIVE_PADDING_FRAMES: usize = 320;
const MIN_BAND_HZ: f64 = 60.0;
const MAX_BAND_HZ: f64 = 3_800.0;

type SpectralBasis = Vec<(Vec<f64>, Vec<f64>)>;

static SPECTRAL_BASIS: OnceLock<SpectralBasis> = OnceLock::new();

fn validate_samples(samples: &[f64], sample_rate_hz: u32) -> Result<(), String> {
    if !(MIN_INPUT_RATE_HZ..=MAX_INPUT_RATE_HZ).contains(&sample_rate_hz) {
        return Err("sample_rate_hz must be in 8000..=384000".into());
    }
    let maximum = sample_rate_hz as usize * MAX_FINGERPRINT_DURATION_SECONDS;
    if samples.is_empty() || samples.len() > maximum {
        return Err("decoded PCM duration is empty or exceeds two hours".into());
    }
    if samples
        .iter()
        .any(|sample| !sample.is_finite() || !(-1.0..=1.0).contains(sample))
    {
        return Err("decoded PCM samples must be finite and in [-1, 1]".into());
    }
    Ok(())
}

fn resample(samples: &[f64], sample_rate_hz: u32) -> Vec<f64> {
    let numerator = samples.len() * FINGERPRINT_SAMPLE_RATE_HZ as usize;
    let target_len = (numerator + sample_rate_hz as usize / 2) / sample_rate_hz as usize;
    (0..target_len)
        .map(|index| {
            let position =
                index as f64 * f64::from(sample_rate_hz) / f64::from(FINGERPRINT_SAMPLE_RATE_HZ);
            let left = (position.floor() as usize).min(samples.len() - 1);
            let right = (left + 1).min(samples.len() - 1);
            let fraction = position - left as f64;
            samples[left] * (1.0 - fraction) + samples[right] * fraction
        })
        .collect()
}

fn active_signal(mut samples: Vec<f64>) -> Result<Vec<f64>, String> {
    let mean = samples.iter().sum::<f64>() / samples.len() as f64;
    for sample in &mut samples {
        *sample -= mean;
    }
    let peak = samples
        .iter()
        .map(|sample| sample.abs())
        .fold(0.0, f64::max);
    if peak <= 1.0e-12 {
        return Err("decoded PCM has no measurable active signal".into());
    }
    let threshold = peak * ACTIVE_THRESHOLD_RATIO;
    let first = samples
        .iter()
        .position(|sample| sample.abs() >= threshold)
        .ok_or_else(|| "decoded PCM has no measurable active signal".to_string())?;
    let last = samples
        .iter()
        .rposition(|sample| sample.abs() >= threshold)
        .ok_or_else(|| "decoded PCM has no measurable active signal".to_string())?;
    let start = first.saturating_sub(ACTIVE_PADDING_FRAMES);
    let end = (last + ACTIVE_PADDING_FRAMES + 1).min(samples.len());
    let active = samples[start..end]
        .iter()
        .map(|sample| sample / peak)
        .collect::<Vec<_>>();
    if active.len() < MIN_ACTIVE_FRAMES {
        return Err("decoded PCM needs at least one active second".into());
    }
    Ok(active)
}

fn band_frequency(index: usize) -> f64 {
    MIN_BAND_HZ * (MAX_BAND_HZ / MIN_BAND_HZ).powf(index as f64 / (FINGERPRINT_BANDS - 1) as f64)
}

fn spectral_basis() -> &'static SpectralBasis {
    SPECTRAL_BASIS.get_or_init(|| {
        (0..FINGERPRINT_BANDS)
            .map(|band| {
                let frequency_hz = band_frequency(band);
                (0..FINGERPRINT_WINDOW_FRAMES)
                    .map(|index| {
                        let hann = 0.5
                            - 0.5
                                * (TAU * index as f64 / (FINGERPRINT_WINDOW_FRAMES - 1) as f64)
                                    .cos();
                        let angle = TAU * frequency_hz * index as f64
                            / f64::from(FINGERPRINT_SAMPLE_RATE_HZ);
                        (hann * angle.cos(), hann * angle.sin())
                    })
                    .unzip()
            })
            .collect()
    })
}

fn band_power(window: &[f64], cosine: &[f64], sine: &[f64]) -> f64 {
    let real = window
        .iter()
        .zip(cosine)
        .map(|(sample, basis)| sample * basis)
        .sum::<f64>();
    let imaginary = window
        .iter()
        .zip(sine)
        .map(|(sample, basis)| sample * basis)
        .sum::<f64>();
    real * real + imaginary * imaginary
}

fn dominant_bands(window: &[f64]) -> (u8, u8) {
    let mut first = (0usize, f64::NEG_INFINITY);
    let mut second = (0usize, f64::NEG_INFINITY);
    for (index, (cosine, sine)) in spectral_basis().iter().enumerate() {
        let power = band_power(window, cosine, sine);
        if power >= first.1 {
            second = first;
            first = (index, power);
        } else if power >= second.1 {
            second = (index, power);
        }
    }
    (first.0 as u8, second.0 as u8)
}

/// Return a 512-bit hexadecimal signature from bounded decoded mono PCM.
///
/// Input rate is hertz and samples are finite linear values in `[-1, 1]`.
/// Linear resampling to 8 kHz, DC removal, active-region trimming and peak
/// normalisation precede 32 Hann-window anchors. The 128 lowercase hexadecimal
/// characters encode two distinct dominant-band indexes per anchor; this is not
/// a cryptographic digest or a guarantee of similarity under arbitrary codecs.
///
/// # Errors
/// Rejects rates outside 8,000..=384,000 Hz, empty/over-two-hour PCM, non-finite
/// or out-of-range samples, negligible activity, or fewer than 8,000 active frames
/// after trimming and padding at the analysis rate.
pub fn audio_fingerprint(samples: &[f64], sample_rate_hz: u32) -> Result<String, String> {
    validate_samples(samples, sample_rate_hz)?;
    let active = active_signal(resample(samples, sample_rate_hz))?;
    let span = active.len() - FINGERPRINT_WINDOW_FRAMES;
    let mut signature = Vec::with_capacity(FINGERPRINT_SEGMENTS * 2);
    for anchor in 0..FINGERPRINT_SEGMENTS {
        let start = (anchor * span + (FINGERPRINT_SEGMENTS - 1) / 2) / (FINGERPRINT_SEGMENTS - 1);
        let (first, second) = dominant_bands(&active[start..start + FINGERPRINT_WINDOW_FRAMES]);
        signature.push(first);
        signature.push(second);
    }
    Ok(signature.iter().map(|byte| format!("{byte:02x}")).collect())
}

fn decode_signature(value: &str) -> Result<Vec<u8>, String> {
    if value.len() != FINGERPRINT_SEGMENTS * 4
        || !value
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
    {
        return Err("fingerprint must contain 128 hexadecimal characters".into());
    }
    let decoded = (0..value.len())
        .step_by(2)
        .map(|index| u8::from_str_radix(&value[index..index + 2], 16))
        .collect::<Result<Vec<_>, _>>()
        .map_err(|_| "fingerprint hexadecimal decoding failed".to_string())?;
    // `slice::as_chunks` (Rust 1.88) could express these pairs; the loop is kept.
    #[allow(unknown_lints, clippy::chunks_exact_to_as_chunks)]
    if decoded.chunks_exact(2).any(|pair| {
        pair[0] as usize >= FINGERPRINT_BANDS
            || pair[1] as usize >= FINGERPRINT_BANDS
            || pair[0] == pair[1]
    }) {
        return Err("fingerprint contains an invalid band pair".into());
    }
    Ok(decoded)
}

/// Compare two signatures as the fraction of retained band features shared.
///
/// Band-pair order is ignored within each anchor. The result is in `[0, 1]`,
/// where 1 means all retained features match, not exact audio-byte identity.
///
/// # Errors
/// Rejects anything except 128 lowercase hexadecimal characters encoding 32 pairs
/// of distinct band indexes below [`FINGERPRINT_BANDS`].
pub fn fingerprint_similarity(left: &str, right: &str) -> Result<f64, String> {
    let left = decode_signature(left)?;
    let right = decode_signature(right)?;
    // `slice::as_chunks` (Rust 1.88) could express these pairs; the loop is kept.
    #[allow(unknown_lints, clippy::chunks_exact_to_as_chunks)]
    let matched = left
        .chunks_exact(2)
        .zip(right.chunks_exact(2))
        .map(|(left_pair, right_pair)| {
            let direct = usize::from(left_pair[0] == right_pair[0])
                + usize::from(left_pair[1] == right_pair[1]);
            let crossed = usize::from(left_pair[0] == right_pair[1])
                + usize::from(left_pair[1] == right_pair[0]);
            direct.max(crossed)
        })
        .sum::<usize>();
    Ok(matched as f64 / (FINGERPRINT_SEGMENTS * 2) as f64)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn signal(frequencies: &[f64], seconds: usize) -> Vec<f64> {
        let frames = FINGERPRINT_SAMPLE_RATE_HZ as usize * seconds;
        (0..frames)
            .map(|index| {
                let time = index as f64 / f64::from(FINGERPRINT_SAMPLE_RATE_HZ);
                frequencies
                    .iter()
                    .enumerate()
                    .map(|(order, frequency)| {
                        0.15 / (order + 1) as f64
                            * (TAU * frequency * time + order as f64 * 0.2).sin()
                    })
                    .sum()
            })
            .collect()
    }

    #[test]
    fn fingerprint_is_gain_invariant_and_content_discriminating() {
        let canonical = signal(&[997.0, 1_013.0, 220.0, 37.0], 2);
        let quieter = canonical
            .iter()
            .map(|sample| sample * 0.4)
            .collect::<Vec<_>>();
        let unrelated = signal(&[440.0, 447.0, 90.0, 180.0], 2);
        let expected = audio_fingerprint(&canonical, FINGERPRINT_SAMPLE_RATE_HZ).unwrap();
        let gained = audio_fingerprint(&quieter, FINGERPRINT_SAMPLE_RATE_HZ).unwrap();
        let other = audio_fingerprint(&unrelated, FINGERPRINT_SAMPLE_RATE_HZ).unwrap();
        assert_eq!(expected, gained);
        assert_eq!(fingerprint_similarity(&expected, &gained).unwrap(), 1.0);
        assert!(fingerprint_similarity(&expected, &other).unwrap() < 0.5);
    }

    #[test]
    fn fingerprint_rejects_invalid_pcm_and_signatures() {
        let signal = signal(&[440.0], 1);
        assert!(audio_fingerprint(&signal, 1).is_err());
        assert!(audio_fingerprint(&[], FINGERPRINT_SAMPLE_RATE_HZ).is_err());
        assert!(audio_fingerprint(&[f64::NAN], FINGERPRINT_SAMPLE_RATE_HZ).is_err());
        assert!(audio_fingerprint(&[2.0], FINGERPRINT_SAMPLE_RATE_HZ).is_err());
        assert!(audio_fingerprint(&vec![0.0; 8_000], FINGERPRINT_SAMPLE_RATE_HZ).is_err());
        assert!(audio_fingerprint(&signal[..4_000], FINGERPRINT_SAMPLE_RATE_HZ).is_err());
        assert!(fingerprint_similarity("00", "00").is_err());
        assert!(fingerprint_similarity(&"0A".repeat(64), &"0a".repeat(64)).is_err());
        assert!(fingerprint_similarity(&"ff".repeat(64), &"ff".repeat(64)).is_err());
        assert!(fingerprint_similarity(&"00".repeat(64), &"00".repeat(64)).is_err());
    }
}
