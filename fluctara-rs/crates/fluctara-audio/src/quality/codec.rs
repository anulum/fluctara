// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Audio Codec Survival

//! Codec round-trip observations against exact references.

use super::contracts::CodecSurvivalObservation;
use super::spectral::channel_pair;

/// Compare a decoded codec round-trip with its exact reference. Delay alignment
/// belongs to the decoder adapter; this function fails closed on shape mismatch.
/// Samples must be finite and already aligned; this observer does not check
/// finiteness, resample, trim encoder padding or run a codec itself. Exact or
/// zero-power comparisons have absent SNR rather than an infinite numeric value.
///
/// # Errors
/// Rejects unequal channel counts, empty channels or unequal frame counts.
pub fn observe_codec_survival(
    reference: &[Vec<f32>],
    decoded: &[Vec<f32>],
) -> Result<CodecSurvivalObservation, String> {
    if reference.is_empty()
        || reference.len() != decoded.len()
        || reference.iter().any(Vec::is_empty)
        || reference
            .iter()
            .map(Vec::len)
            .any(|len| len != reference[0].len())
        || decoded
            .iter()
            .map(Vec::len)
            .any(|len| len != reference[0].len())
    {
        return Err("reference and decoded audio must have equal non-empty planar shapes".into());
    }
    let frames = reference[0].len();
    let mut signal_power = 0.0;
    let mut error_power = 0.0;
    let mut max_absolute_error_linear = 0.0_f64;
    let mut correlations = Vec::with_capacity(reference.len());
    for (reference_channel, decoded_channel) in reference.iter().zip(decoded) {
        let pair = channel_pair(reference_channel, decoded_channel, 0, 0, -1.0);
        correlations.push(pair.correlation);
        for (&expected, &observed) in reference_channel.iter().zip(decoded_channel) {
            let expected = f64::from(expected);
            let error = f64::from(observed) - expected;
            signal_power += expected * expected;
            error_power += error * error;
            max_absolute_error_linear = max_absolute_error_linear.max(error.abs());
        }
    }
    let snr_db = (signal_power > 0.0 && error_power > 0.0)
        .then(|| 10.0 * (signal_power / error_power).log10());
    let suspected_channel_swap = if reference.len() == 2 {
        let direct = correlations.iter().sum::<f64>() / 2.0;
        let swapped = (channel_pair(&reference[0], &decoded[1], 0, 1, -1.0).correlation
            + channel_pair(&reference[1], &decoded[0], 1, 0, -1.0).correlation)
            / 2.0;
        swapped > direct + 0.05
    } else {
        false
    };
    Ok(CodecSurvivalObservation {
        channels: reference.len(),
        frames_compared: frames,
        correlation_by_channel: correlations,
        snr_db,
        max_absolute_error_linear,
        suspected_channel_swap,
    })
}
