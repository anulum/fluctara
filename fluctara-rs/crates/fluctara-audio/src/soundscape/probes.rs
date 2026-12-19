// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Carrier integrity probes and interval observations

//! Carrier integrity probes and interval observations.

use super::{IntegrityProbe, ProbeKind, ProbeObservation, linear_to_db};
use serde::{Deserialize, Serialize};
use std::f64::consts::{PI, TAU};

const RECONSTRUCTION_ERROR_LIMIT: f64 = 2.0e-6;
const GAIN_ERROR_LIMIT_DB: f64 = 0.001;
const PHASE_DRIFT_LIMIT_RAD: f64 = 0.001;
const MODULATION_DEPTH_ERROR_LIMIT: f64 = 0.005;

/// Compare reconstructed carriers with the reference and the routed bed.
pub(super) fn observe_probe(
    probe: &IntegrityProbe,
    carrier: &[Vec<f32>],
    reconstructed: &[Vec<f32>],
    bed: &[Vec<f32>],
    sample_rate_hz: u32,
) -> ProbeObservation {
    let reconstruction_max_abs_error = probe
        .channels
        .iter()
        .flat_map(|&channel| carrier[channel].iter().zip(&reconstructed[channel]))
        .map(|(&expected, &observed)| (f64::from(expected) - f64::from(observed)).abs())
        .fold(0.0, f64::max);
    let expected_power = channel_power(carrier, &probe.channels);
    let reconstructed_power = channel_power(reconstructed, &probe.channels);
    let measured_gain = (reconstructed_power / expected_power.max(1.0e-30)).sqrt();
    let carrier_gain_error_db = linear_to_db(measured_gain);

    let frequency_before = dominant_near(
        &carrier[probe.channels[0]],
        probe.carrier_hz,
        probe.spectral_half_width_hz,
        sample_rate_hz,
    );
    let frequency_after = dominant_near(
        &reconstructed[probe.channels[0]],
        probe.carrier_hz,
        probe.spectral_half_width_hz,
        sample_rate_hz,
    );
    let carrier_frequency_drift_hz = (frequency_after - frequency_before).abs();

    let protected_frequencies: Vec<f64> = if probe.kind == ProbeKind::Binaural {
        vec![
            probe.carrier_hz,
            probe.secondary_carrier_hz.unwrap_or(probe.carrier_hz),
        ]
    } else {
        vec![probe.carrier_hz; probe.channels.len()]
    };
    let spectral_margin_db = probe
        .channels
        .iter()
        .zip(&protected_frequencies)
        .map(|(&channel, &frequency)| {
            let carrier_power = band_power(
                &carrier[channel],
                frequency,
                probe.spectral_half_width_hz,
                sample_rate_hz,
            );
            let bed_power = band_power(
                &bed[channel],
                frequency,
                probe.spectral_half_width_hz,
                sample_rate_hz,
            );
            power_margin_db(carrier_power, bed_power)
        })
        .fold(f64::INFINITY, f64::min);

    let mut beat_frequency_drift_hz = None;
    let mut interaural_phase_drift_rad = None;
    if probe.kind == ProbeKind::Binaural {
        let right_frequency = probe.secondary_carrier_hz.unwrap_or(probe.carrier_hz);
        let left = probe.channels[0];
        let right = probe.channels[1];
        let right_before = dominant_near(
            &carrier[right],
            right_frequency,
            probe.spectral_half_width_hz,
            sample_rate_hz,
        );
        let right_after = dominant_near(
            &reconstructed[right],
            right_frequency,
            probe.spectral_half_width_hz,
            sample_rate_hz,
        );
        beat_frequency_drift_hz =
            Some(((right_after - frequency_after) - (right_before - frequency_before)).abs());
        let phase_before = phase_at(&carrier[left], probe.carrier_hz, sample_rate_hz)
            - phase_at(&carrier[right], right_frequency, sample_rate_hz);
        let phase_after = phase_at(&reconstructed[left], probe.carrier_hz, sample_rate_hz)
            - phase_at(&reconstructed[right], right_frequency, sample_rate_hz);
        interaural_phase_drift_rad = Some(wrapped_phase_difference(phase_after, phase_before));
    }

    let mut modulation_rate_drift_hz = None;
    let mut modulation_depth_relative_error = None;
    let mut temporal_margin_db = None;
    if let Some(modulation_hz) = probe.modulation_hz {
        let carrier_envelope = combined_square_envelope(carrier, &probe.channels);
        let reconstructed_envelope = combined_square_envelope(reconstructed, &probe.channels);
        let bed_envelope = combined_square_envelope(bed, &probe.channels);
        let before_rate = dominant_near(
            &carrier_envelope,
            modulation_hz,
            probe.spectral_half_width_hz.max(0.25),
            sample_rate_hz,
        );
        let after_rate = dominant_near(
            &reconstructed_envelope,
            modulation_hz,
            probe.spectral_half_width_hz.max(0.25),
            sample_rate_hz,
        );
        modulation_rate_drift_hz = Some((after_rate - before_rate).abs());
        let before_depth = modulation_depth(&carrier_envelope, modulation_hz, sample_rate_hz);
        let after_depth = modulation_depth(&reconstructed_envelope, modulation_hz, sample_rate_hz);
        modulation_depth_relative_error =
            Some((after_depth - before_depth).abs() / before_depth.abs().max(1.0e-12));
        temporal_margin_db = Some(power_margin_db(
            tone_power(&carrier_envelope, modulation_hz, sample_rate_hz),
            tone_power(&bed_envelope, modulation_hz, sample_rate_hz),
        ));
    }

    let frequency_limit = (f64::from(sample_rate_hz) / carrier[0].len() as f64).max(0.25);
    let modulation_limit = (f64::from(sample_rate_hz) / carrier[0].len() as f64).max(0.05);
    let passed = reconstruction_max_abs_error <= RECONSTRUCTION_ERROR_LIMIT
        && carrier_gain_error_db.abs() <= GAIN_ERROR_LIMIT_DB
        && carrier_frequency_drift_hz <= frequency_limit
        && beat_frequency_drift_hz.is_none_or(|drift| drift <= modulation_limit)
        && interaural_phase_drift_rad.is_none_or(|drift| drift <= PHASE_DRIFT_LIMIT_RAD)
        && modulation_rate_drift_hz.is_none_or(|drift| drift <= modulation_limit)
        && modulation_depth_relative_error
            .is_none_or(|error| error <= MODULATION_DEPTH_ERROR_LIMIT)
        && spectral_margin_db >= probe.min_spectral_margin_db
        && temporal_margin_db
            .zip(probe.min_temporal_margin_db)
            .is_none_or(|(observed, required)| observed >= required);

    ProbeObservation {
        probe_id: probe.probe_id.clone(),
        kind: probe.kind,
        reconstruction_max_abs_error,
        carrier_gain_error_db,
        carrier_frequency_drift_hz,
        beat_frequency_drift_hz,
        interaural_phase_drift_rad,
        modulation_rate_drift_hz,
        modulation_depth_relative_error,
        spectral_margin_db,
        required_spectral_margin_db: probe.min_spectral_margin_db,
        temporal_margin_db,
        required_temporal_margin_db: probe.min_temporal_margin_db,
        passed,
    }
}

/// Whole cycles a bounded interval must contain before a cycle-dependent
/// estimate may be reported from it.
pub const MIN_OBSERVED_CYCLES: f64 = 4.0;

/// One bounded interval of a capture, named so evidence says where it looked.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ObservationInterval {
    /// Caller-chosen name of the inspected capture region.
    pub label: String,
    /// Zero-based first frame within the supplied capture arrays.
    pub start_frame: usize,
    /// Positive number of capture frames inspected.
    pub frame_count: usize,
}

/// Measures a bounded interval can carry whatever its length, because none of
/// them assumes a period.
///
/// A transition is refused a spectrum, and that must not leave it with nothing
/// to say. Peaks bound headroom; the largest per-sample step finds a
/// discontinuity, which is what a mis-scheduled crossfade sounds like; and the
/// step the reconstruction adds beyond the reference's own says whether the
/// decomposition introduced one. All three are exact on any interval.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct LocalSignalChecks {
    /// Largest carrier sample magnitude over the interval and protected channels, in linear units.
    pub peak_abs_carrier: f64,
    /// Largest reconstructed sample magnitude over the same interval/channels.
    pub peak_abs_reconstructed: f64,
    /// Largest absolute adjacent-sample change in the carrier interval, in linear units.
    pub max_sample_step_carrier: f64,
    /// Largest absolute adjacent-sample change in the reconstructed interval.
    pub max_sample_step_reconstructed: f64,
    /// How much larger the reconstruction's largest step is than the reference's.
    /// Positive means the reconstruction is less smooth than what it reproduces.
    pub excess_step: f64,
}

/// Exact, period-free measures over one interval of one channel set.
fn local_signal_checks(
    carrier: &[Vec<f32>],
    reconstructed: &[Vec<f32>],
    channels: &[usize],
) -> LocalSignalChecks {
    let peak = |samples: &[Vec<f32>]| -> f64 {
        channels
            .iter()
            .flat_map(|&channel| samples[channel].iter())
            .map(|&sample| f64::from(sample).abs())
            .fold(0.0, f64::max)
    };
    let max_step = |samples: &[Vec<f32>]| -> f64 {
        channels
            .iter()
            .flat_map(|&channel| samples[channel].windows(2))
            .map(|pair| (f64::from(pair[1]) - f64::from(pair[0])).abs())
            .fold(0.0, f64::max)
    };
    let carrier_step = max_step(carrier);
    let reconstructed_step = max_step(reconstructed);
    LocalSignalChecks {
        peak_abs_carrier: peak(carrier),
        peak_abs_reconstructed: peak(reconstructed),
        max_sample_step_carrier: carrier_step,
        max_sample_step_reconstructed: reconstructed_step,
        excess_step: reconstructed_step - carrier_step,
    }
}

/// What a bounded interval supports, and — explicitly — what it does not.
///
/// `observe_probe` scales its own frequency tolerance by the length of what it
/// is given, so a short slice passes it against a limit so coarse that the pass
/// carries no information. A transition is exactly that case: the interval is
/// short by nature, and a beat measured in hertz needs seconds to be seen at
/// all. Reporting a spectral figure from such an interval would fabricate the
/// periods it never observed, so this reports the reconstruction error — which
/// is sample-wise and needs no cycles — and leaves `spectral` empty, saying how
/// many frames it would have needed.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct LocalProbeObservation {
    /// Identifier of the inspected integrity probe.
    pub probe_id: String,
    /// Caller-supplied name of the capture interval.
    pub label: String,
    /// First inspected frame in the original capture coordinate system.
    pub start_frame: usize,
    /// Number of frames in the inspected interval.
    pub frame_count: usize,
    /// Largest per-sample difference inside the interval. Valid at any length.
    pub reconstruction_max_abs_error: f64,
    /// The cycle this probe's kind depends on, if it has one.
    pub cycle_hz: Option<f64>,
    /// Frames needed for `MIN_OBSERVED_CYCLES` of that cycle and to resolve the
    /// declared spectral half-width.
    pub required_frames: usize,
    /// Exact measures that hold at any length, so a refused interval still
    /// reports something true.
    pub local: LocalSignalChecks,
    /// Present only when the interval is long enough to have earned it.
    pub spectral: Option<ProbeObservation>,
}

/// Frames an interval needs before this probe's cycle-dependent estimates hold.
pub(super) fn required_interval_frames(
    probe: &IntegrityProbe,
    sample_rate_hz: u32,
) -> (Option<f64>, usize) {
    let rate = f64::from(sample_rate_hz);
    let cycle_hz = match probe.kind {
        ProbeKind::Binaural => probe
            .secondary_carrier_hz
            .map(|secondary| (secondary - probe.carrier_hz).abs())
            .filter(|difference| *difference > 0.0),
        ProbeKind::Isochronic => probe.modulation_hz.filter(|rate| *rate > 0.0),
        ProbeKind::Generic => None,
    };
    // Two independent requirements: enough whole cycles of the probe's own
    // cycle, and enough length to resolve the band it protects. A discrete
    // spectrum's resolution is the rate over the sample count, so a half-width
    // narrower than that cannot be distinguished however many cycles are seen.
    let for_cycles = cycle_hz
        .map(|hz| (MIN_OBSERVED_CYCLES * rate / hz).ceil() as usize)
        .unwrap_or(0);
    let for_resolution = if probe.spectral_half_width_hz > 0.0 {
        (rate / probe.spectral_half_width_hz).ceil() as usize
    } else {
        0
    };
    (cycle_hz, for_cycles.max(for_resolution).max(1))
}

/// Observe one probe over a bounded interval of an existing capture.
///
/// The interval is sliced out of the same channel-major arrays the whole-capture
/// path uses and handed to the same `observe_probe`; no signal processing is
/// repeated here and no tone is retuned. What this adds is the refusal: a
/// spectral observation is reported only when the interval could have carried
/// it.
///
/// # Errors
///
/// Returns an error when the interval is empty, leaves the capture, or names
/// channels the capture does not have.
///
/// The caller must provide an already validated probe, positive clock and finite
/// rectangular capture arrays. This API checks the named interval/channel
/// extents only; it does not revalidate all mix-request frequency or shape rules.
/// Short intervals retain period-free reconstruction and local sample checks
/// while reporting `spectral == None`, never an implicit successful spectrum.
pub fn observe_probe_interval(
    probe: &IntegrityProbe,
    carrier: &[Vec<f32>],
    reconstructed: &[Vec<f32>],
    bed: &[Vec<f32>],
    sample_rate_hz: u32,
    interval: &ObservationInterval,
) -> Result<LocalProbeObservation, String> {
    if interval.frame_count == 0 {
        return Err("observation interval is empty".to_string());
    }
    if probe.channels.is_empty() {
        return Err("probe names no channels".to_string());
    }
    let end = interval
        .start_frame
        .checked_add(interval.frame_count)
        .ok_or_else(|| "observation interval overflows".to_string())?;
    for channels in [carrier, reconstructed, bed] {
        for &channel in &probe.channels {
            let samples = channels
                .get(channel)
                .ok_or_else(|| format!("capture has no channel {channel}"))?;
            if end > samples.len() {
                return Err(format!(
                    "observation interval ends at {end} beyond the {} captured frames",
                    samples.len()
                ));
            }
        }
    }

    let slice = |channels: &[Vec<f32>]| -> Vec<Vec<f32>> {
        channels
            .iter()
            .map(|samples| {
                if end <= samples.len() {
                    samples[interval.start_frame..end].to_vec()
                } else {
                    Vec::new()
                }
            })
            .collect()
    };
    let carrier_slice = slice(carrier);
    let reconstructed_slice = slice(reconstructed);
    let bed_slice = slice(bed);

    let reconstruction_max_abs_error = probe
        .channels
        .iter()
        .flat_map(|&channel| {
            carrier_slice[channel]
                .iter()
                .zip(&reconstructed_slice[channel])
        })
        .map(|(&expected, &observed)| (f64::from(expected) - f64::from(observed)).abs())
        .fold(0.0, f64::max);

    let (cycle_hz, required_frames) = required_interval_frames(probe, sample_rate_hz);
    let spectral = if interval.frame_count >= required_frames {
        Some(observe_probe(
            probe,
            &carrier_slice,
            &reconstructed_slice,
            &bed_slice,
            sample_rate_hz,
        ))
    } else {
        None
    };

    Ok(LocalProbeObservation {
        probe_id: probe.probe_id.clone(),
        label: interval.label.clone(),
        start_frame: interval.start_frame,
        frame_count: interval.frame_count,
        reconstruction_max_abs_error,
        cycle_hz,
        required_frames,
        local: local_signal_checks(&carrier_slice, &reconstructed_slice, &probe.channels),
        spectral,
    })
}

fn channel_power(channels: &[Vec<f32>], indices: &[usize]) -> f64 {
    let samples = indices
        .iter()
        .map(|&index| channels[index].len())
        .sum::<usize>();
    if samples == 0 {
        return 0.0;
    }
    indices
        .iter()
        .flat_map(|&index| &channels[index])
        .map(|&sample| f64::from(sample).powi(2))
        .sum::<f64>()
        / samples as f64
}

fn combined_square_envelope(channels: &[Vec<f32>], indices: &[usize]) -> Vec<f32> {
    let frames = channels[indices[0]].len();
    (0..frames)
        .map(|frame| {
            (indices
                .iter()
                .map(|&channel| f64::from(channels[channel][frame]).powi(2))
                .sum::<f64>()
                / indices.len() as f64) as f32
        })
        .collect()
}

fn complex_projection(samples: &[f32], frequency_hz: f64, sample_rate_hz: u32) -> (f64, f64) {
    if samples.is_empty() {
        return (0.0, 0.0);
    }
    let rate = f64::from(sample_rate_hz);
    let (real, imaginary) =
        samples
            .iter()
            .enumerate()
            .fold((0.0, 0.0), |(real, imaginary), (frame, &sample)| {
                let phase = TAU * frequency_hz * frame as f64 / rate;
                (
                    real + f64::from(sample) * phase.cos(),
                    imaginary - f64::from(sample) * phase.sin(),
                )
            });
    let scale = 2.0 / samples.len() as f64;
    (real * scale, imaginary * scale)
}

fn tone_power(samples: &[f32], frequency_hz: f64, sample_rate_hz: u32) -> f64 {
    let (real, imaginary) = complex_projection(samples, frequency_hz, sample_rate_hz);
    real * real + imaginary * imaginary
}

fn band_power(samples: &[f32], center_hz: f64, half_width_hz: f64, rate: u32) -> f64 {
    let width = half_width_hz.max(f64::from(rate) / samples.len().max(1) as f64);
    [-1.0, -0.5, 0.0, 0.5, 1.0]
        .iter()
        .map(|offset| tone_power(samples, (center_hz + offset * width).max(0.0), rate))
        .sum::<f64>()
        / 5.0
}

fn dominant_near(samples: &[f32], center_hz: f64, half_width_hz: f64, rate: u32) -> f64 {
    let width = half_width_hz.max(f64::from(rate) / samples.len().max(1) as f64);
    (0..=16)
        .map(|step| center_hz - width + 2.0 * width * step as f64 / 16.0)
        .filter(|frequency| *frequency > 0.0)
        .max_by(|left, right| {
            tone_power(samples, *left, rate).total_cmp(&tone_power(samples, *right, rate))
        })
        .unwrap_or(center_hz)
}

fn phase_at(samples: &[f32], frequency_hz: f64, rate: u32) -> f64 {
    let (real, imaginary) = complex_projection(samples, frequency_hz, rate);
    imaginary.atan2(real)
}

fn wrapped_phase_difference(left: f64, right: f64) -> f64 {
    ((left - right + PI).rem_euclid(TAU) - PI).abs()
}

fn modulation_depth(envelope: &[f32], frequency_hz: f64, rate: u32) -> f64 {
    let dc = envelope
        .iter()
        .map(|&sample| f64::from(sample))
        .sum::<f64>()
        / envelope.len().max(1) as f64;
    tone_power(envelope, frequency_hz, rate).sqrt() / dc.abs().max(1.0e-30)
}

fn power_margin_db(signal: f64, masker: f64) -> f64 {
    10.0 * (signal.max(1.0e-30) / masker.max(1.0e-30)).log10()
}
