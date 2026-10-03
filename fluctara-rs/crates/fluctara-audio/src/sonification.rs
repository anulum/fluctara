// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Deterministic Sinusoidal Sonification Renderer

//! Bounded phase-continuous rendering for provenance-bound sonification IR.
//!
//! The renderer turns already validated audible control points into stereo
//! sinusoidal PCM. It assigns no physical, causal, biological, or therapeutic
//! meaning to those controls. Mapping provenance and quality decisions remain
//! responsibilities of the calling compiler.

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::f64::consts::{PI, TAU};

/// Wire contract accepted by the deterministic renderer.
pub const SONIFICATION_RENDER_SCHEMA: &str = "fluctara.sonification-render.v1";
/// Exact numerical algorithm identity bound into every render manifest.
pub const SONIFICATION_RENDERER_VERSION: &str = "fluctara-sinusoidal-linear-v1";
const MAX_RENDER_FRAMES: usize = 1_500_000;

/// One audible control point in a sonification render request.
#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct SonificationEvent {
    /// Instantaneous sinusoid frequency in hertz.
    pub frequency_hz: f64,
    /// Peak linear amplitude, bounded conservatively below full scale.
    pub amplitude: f64,
    /// Stereo position from full left (-1) through centre (0) to right (+1).
    pub pan: f64,
}

/// Complete bounded request for one deterministic sinusoidal render.
#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct SonificationRenderRequest {
    /// Versioned wire schema.
    pub schema_version: String,
    /// Output sample rate in hertz.
    pub sample_rate_hz: u32,
    /// Uniform frames allocated to every control point.
    pub frames_per_event: usize,
    /// Ordered audible controls; adjacent controls are linearly interpolated.
    pub events: Vec<SonificationEvent>,
}

/// Objective renderer facts returned with the PCM buffers.
#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct SonificationRenderManifest {
    /// Versioned wire schema.
    pub schema_version: String,
    /// Exact renderer algorithm identity.
    pub renderer_version: String,
    /// Output sample rate in hertz.
    pub sample_rate_hz: u32,
    /// Number of channels in the returned planar PCM.
    pub channels: usize,
    /// Number of frames per channel.
    pub frames: usize,
    /// SHA-256 over frame-major little-endian float32 PCM.
    pub pcm_sha256: String,
}

/// Rendered planar stereo PCM plus its objective manifest.
#[derive(Clone, Debug, PartialEq)]
pub struct SonificationRenderOutcome {
    /// Left and right planar channels.
    pub channels: Vec<Vec<f32>>,
    /// Hash-bound renderer facts.
    pub manifest: SonificationRenderManifest,
}

fn validate_request(request: &SonificationRenderRequest) -> Result<usize, String> {
    if request.schema_version != SONIFICATION_RENDER_SCHEMA {
        return Err("unsupported sonification render schema".into());
    }
    if !(8_000..=48_000).contains(&request.sample_rate_hz) {
        return Err("sample_rate_hz must be in 8000..=48000".into());
    }
    if !(80..=96_000).contains(&request.frames_per_event) {
        return Err("frames_per_event must be in 80..=96000".into());
    }
    if !(2..=256).contains(&request.events.len()) {
        return Err("events length must be in 2..=256".into());
    }
    let frames = request
        .frames_per_event
        .checked_mul(request.events.len())
        .ok_or("render frame count overflow".to_string())?;
    if frames > MAX_RENDER_FRAMES {
        return Err(format!("render exceeds {MAX_RENDER_FRAMES} frames"));
    }
    for event in &request.events {
        if !event.frequency_hz.is_finite() || !(80.0..=1_000.0).contains(&event.frequency_hz) {
            return Err("frequency_hz must be finite and in 80..=1000".into());
        }
        if !event.amplitude.is_finite() || !(0.0..=0.25).contains(&event.amplitude) {
            return Err("amplitude must be finite and in 0..=0.25".into());
        }
        if !event.pan.is_finite() || !(-1.0..=1.0).contains(&event.pan) {
            return Err("pan must be finite and in -1..=1".into());
        }
    }
    Ok(frames)
}

fn session_envelope(frame: usize, frames: usize, ramp_frames: usize) -> f64 {
    if frame < ramp_frames {
        0.5 - 0.5 * (PI * frame as f64 / (ramp_frames - 1) as f64).cos()
    } else if frame >= frames - ramp_frames {
        let mirrored = frames - 1 - frame;
        0.5 - 0.5 * (PI * mirrored as f64 / (ramp_frames - 1) as f64).cos()
    } else {
        1.0
    }
}

fn pcm_digest(left: &[f32], right: &[f32]) -> String {
    let mut hasher = Sha256::new();
    for (&left_sample, &right_sample) in left.iter().zip(right) {
        hasher.update(left_sample.to_le_bytes());
        hasher.update(right_sample.to_le_bytes());
    }
    hex::encode(hasher.finalize())
}

/// Render phase-continuous, linearly interpolated stereo sinusoids.
///
/// Each event owns `frames_per_event` frames and interpolates toward its next
/// event; the final event is held. Phase continues across all events, pan uses
/// linear channel attenuation, and approximately 10 ms raised-cosine ramps
/// silence the two programme endpoints. The output manifest binds exact
/// frame-major little-endian f32 stereo samples with SHA-256.
///
/// # Errors
/// Rejects unknown schema, rates outside 8,000..=48,000 Hz, event spans outside
/// 80..=96,000 frames, event counts outside 2..=256, total output over 1,500,000
/// frames, or non-finite/out-of-range controls. Frequencies must be 80..=1,000 Hz,
/// amplitudes 0..=0.25 and pan −1..=1. Validation occurs before PCM allocation.
///
/// # Example
/// ```
/// use fluctara_audio::{SONIFICATION_RENDER_SCHEMA, SonificationEvent,
///     SonificationRenderRequest, render_sonification};
/// let request = SonificationRenderRequest {
///     schema_version: SONIFICATION_RENDER_SCHEMA.into(),
///     sample_rate_hz: 8_000,
///     frames_per_event: 800,
///     events: vec![
///         SonificationEvent { frequency_hz: 220.0, amplitude: 0.1, pan: -1.0 },
///         SonificationEvent { frequency_hz: 440.0, amplitude: 0.1, pan: 1.0 },
///     ],
/// };
/// let first = render_sonification(&request)?;
/// assert_eq!(first, render_sonification(&request)?);
/// assert_eq!(first.channels[0][0], 0.0);
/// assert_eq!(first.channels[1][1_599], 0.0);
/// # Ok::<(), String>(())
/// ```
pub fn render_sonification(
    request: &SonificationRenderRequest,
) -> Result<SonificationRenderOutcome, String> {
    let frames = validate_request(request)?;
    let mut left = Vec::with_capacity(frames);
    let mut right = Vec::with_capacity(frames);
    let mut phase = 0.0_f64;
    let ramp_frames = (request.sample_rate_hz as usize / 100).min(frames / 2);

    for frame in 0..frames {
        let event_index = frame / request.frames_per_event;
        let local_frame = frame % request.frames_per_event;
        let current = &request.events[event_index];
        let next = request.events.get(event_index + 1).unwrap_or(current);
        let alpha = local_frame as f64 / request.frames_per_event as f64;
        let frequency_hz =
            current.frequency_hz + (next.frequency_hz - current.frequency_hz) * alpha;
        let amplitude = current.amplitude + (next.amplitude - current.amplitude) * alpha;
        let pan = current.pan + (next.pan - current.pan) * alpha;
        let envelope = session_envelope(frame, frames, ramp_frames);
        let sample = phase.sin() * amplitude * envelope;
        let left_gain = 1.0 - pan.max(0.0);
        let right_gain = 1.0 + pan.min(0.0);
        left.push((sample * left_gain) as f32);
        right.push((sample * right_gain) as f32);
        phase = (phase + TAU * frequency_hz / request.sample_rate_hz as f64).rem_euclid(TAU);
    }

    let pcm_sha256 = pcm_digest(&left, &right);
    Ok(SonificationRenderOutcome {
        channels: vec![left, right],
        manifest: SonificationRenderManifest {
            schema_version: SONIFICATION_RENDER_SCHEMA.into(),
            renderer_version: SONIFICATION_RENDERER_VERSION.into(),
            sample_rate_hz: request.sample_rate_hz,
            channels: 2,
            frames,
            pcm_sha256,
        },
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn request() -> SonificationRenderRequest {
        SonificationRenderRequest {
            schema_version: SONIFICATION_RENDER_SCHEMA.into(),
            sample_rate_hz: 8_000,
            frames_per_event: 800,
            events: vec![
                SonificationEvent {
                    frequency_hz: 220.0,
                    amplitude: 0.1,
                    pan: -1.0,
                },
                SonificationEvent {
                    frequency_hz: 440.0,
                    amplitude: 0.2,
                    pan: 1.0,
                },
            ],
        }
    }

    #[test]
    fn deterministic_render_is_bounded_and_faded() {
        let first = render_sonification(&request()).unwrap();
        let second = render_sonification(&request()).unwrap();
        assert_eq!(first, second);
        assert_eq!(first.manifest.frames, 1_600);
        assert_eq!(first.channels[0][0], 0.0);
        assert_eq!(*first.channels[1].last().unwrap(), 0.0);
        assert!(
            first
                .channels
                .iter()
                .flatten()
                .all(|sample| sample.abs() <= 0.25)
        );
    }

    #[test]
    fn pan_and_interpolation_reach_both_channels() {
        let output = render_sonification(&request()).unwrap();
        assert!(output.channels[0][100].abs() > output.channels[1][100].abs());
        assert!(output.channels[1][1_000].abs() > output.channels[0][1_000].abs());
        assert_ne!(output.manifest.pcm_sha256, "0".repeat(64));
    }

    #[test]
    fn malformed_requests_fail_closed() {
        let cases = [
            ("schema", serde_json::json!({"schema_version":"bad"})),
            ("rate", serde_json::json!({"sample_rate_hz":7999})),
            ("frames", serde_json::json!({"frames_per_event":79})),
            ("events", serde_json::json!({"events":[]})),
        ];
        for (field, patch) in cases {
            let mut value = serde_json::to_value(request()).unwrap();
            value
                .as_object_mut()
                .unwrap()
                .extend(patch.as_object().unwrap().clone());
            let parsed: SonificationRenderRequest = serde_json::from_value(value).unwrap();
            assert!(render_sonification(&parsed).is_err(), "{field}");
        }
        for event_patch in [
            serde_json::json!({"frequency_hz":79.0}),
            serde_json::json!({"amplitude":0.251}),
            serde_json::json!({"pan":1.1}),
        ] {
            let mut candidate = request();
            let mut event = serde_json::to_value(&candidate.events[0]).unwrap();
            event
                .as_object_mut()
                .unwrap()
                .extend(event_patch.as_object().unwrap().clone());
            candidate.events[0] = serde_json::from_value(event).unwrap();
            assert!(render_sonification(&candidate).is_err());
        }
        for invalid_event in [
            SonificationEvent {
                frequency_hz: f64::NAN,
                amplitude: 0.1,
                pan: 0.0,
            },
            SonificationEvent {
                frequency_hz: 220.0,
                amplitude: f64::NAN,
                pan: 0.0,
            },
            SonificationEvent {
                frequency_hz: 220.0,
                amplitude: 0.1,
                pan: f64::NAN,
            },
        ] {
            let mut candidate = request();
            candidate.events[0] = invalid_event;
            assert!(render_sonification(&candidate).is_err());
        }
        let mut oversized = request();
        oversized.sample_rate_hz = 48_000;
        oversized.frames_per_event = 96_000;
        oversized.events = vec![oversized.events[0].clone(); 16];
        assert!(render_sonification(&oversized).is_err());
    }
}
