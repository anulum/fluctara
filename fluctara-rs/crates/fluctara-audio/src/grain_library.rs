// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Pinned recorded material a granular ambient source reads

//! Reading the pinned material a granular source draws grains from.
//!
//! The compiled counterpart of `fluctara.audio.ambient_grains`, restricted to
//! reading: writing a library is a curation step and stays on the Python side,
//! where the decoders and the resampler are.
//!
//! A library is one immutable directory holding `manifest.json` and
//! `samples.f32` — mono little-endian `f32`, every clip back to back. It exists
//! as a governed artefact rather than a folder of files because the transport
//! binds `pcm_sha256` to a request: a listener can check that the audio
//! delivered is the audio the receipt describes, and that survives the move to
//! recorded material only if the recordings are pinned too.
//!
//! Three checks run on load because they catch three different tamperings. The
//! payload digest catches substituted or corrupted material. The clip table's
//! tiling catches a manifest describing a layout the payload does not have. The
//! per-clip peak catches a manifest edited by hand without a rebuild, which the
//! digest alone cannot see — the peak is a maximum rather than a sum, so it is
//! exact and order-independent and can be compared for equality.
//!
//! # Boundaries
//!
//! This reads and verifies. It asserts no right to the material it holds:
//! licensing is settled outside the format, and a library built from unlicensed
//! recordings is development material whatever its manifest says.

// Keep the module's documentation guard as well as the whole-crate guard.
#![deny(missing_docs)]

use std::fs;
use std::io::Read;
use std::path::Path;

use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};

use crate::granular::GrainClipExtent;

/// Contract identity. A change to the layout or the checks requires a new one.
pub const GRAIN_LIBRARY_SCHEMA: &str = "fluctara.ambient-grain-library.v1";
/// Manifest file name inside a library directory.
pub const MANIFEST_NAME: &str = "manifest.json";
/// Payload file name inside a library directory.
pub const SAMPLES_NAME: &str = "samples.f32";
/// Sample rates a library may declare, matching what the transport serves.
pub const SUPPORTED_SAMPLE_RATES: [u32; 2] = [44_100, 48_000];
/// Longest library that will be read, in seconds of material.
pub const MAX_LIBRARY_SECONDS: f64 = 600.0;
/// Level every clip is normalised to when built, in linear RMS (−34 dBFS).
pub const TARGET_CLIP_RMS: f64 = 0.02;
/// Largest peak a clip may carry, leaving the ceiling to the headroom policy.
pub const MAX_CLIP_PEAK: f64 = 0.98;
/// Largest crest factor a clip may carry under [`TARGET_CLIP_RMS`] and [`MAX_CLIP_PEAK`].
pub const MAX_ADMITTED_CREST_LINEAR: f64 = MAX_CLIP_PEAK / TARGET_CLIP_RMS;
/// Authority statement distinguishing library crest statistics from worst-case peak bounds.
pub const GRAIN_LIBRARY_CREST_AUTHORITY: &str = "material_crest_statistic_not_session_peak_bound";
/// Largest manifest that will be read, in bytes.
pub const MAX_MANIFEST_BYTES: usize = 1_048_576;

/// One clip's identity, provenance and extent.
#[derive(Debug, Clone, PartialEq)]
pub struct GrainClipRecord {
    /// Stable identifier, unique within the library.
    pub clip_id: String,
    /// Provenance as recorded by the builder.
    pub source_name: String,
    /// Where this clip sits in the payload.
    pub extent: GrainClipExtent,
    /// Largest absolute sample in the clip, as stored.
    pub peak: f64,
}

impl GrainClipRecord {
    /// Return this clip's linear crest factor against `target_clip_rms`.
    pub fn crest_factor_linear(&self, target_clip_rms: f64) -> f64 {
        if !target_clip_rms.is_finite() || target_clip_rms <= 0.0 {
            return 0.0;
        }
        self.peak / target_clip_rms
    }

    /// Return this clip's crest factor in decibels against `target_clip_rms`.
    pub fn crest_factor_db(&self, target_clip_rms: f64) -> f64 {
        let ratio = self.crest_factor_linear(target_clip_rms);
        if ratio <= 0.0 {
            return f64::NEG_INFINITY;
        }
        20.0 * ratio.log10()
    }
}

/// Published level and crest summary for a verified grain library.
///
/// Separates the deterministic manifest peak crest (`max(clip.peak) / target_clip_rms`)
/// from the measured payload RMS crest (computed in ascending frame order). Neither
/// figure is a hard worst-case peak bound over arbitrary future sessions.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct GrainLibraryCrest {
    /// Declared target clip RMS the library was normalised to, in linear units.
    pub target_clip_rms_linear: f64,
    /// `20 * log10(target_clip_rms_linear)` in dBFS.
    pub target_clip_rms_dbfs: f64,
    /// Largest sample magnitude across every clip in the manifest.
    pub material_peak_linear: f64,
    /// `20 * log10(material_peak_linear)` in dBFS.
    pub material_peak_dbfs: f64,
    /// Deterministic `material_peak_linear / target_clip_rms_linear`.
    pub material_crest_factor_linear: f64,
    /// Deterministic `20 * log10(material_crest_factor_linear)` in decibels.
    pub material_crest_factor_db: f64,
    /// Measured RMS over the verified payload in ascending frame order.
    pub measured_rms_linear: f64,
    /// `20 * log10(measured_rms_linear)` in dBFS.
    pub measured_rms_dbfs: f64,
    /// Measured `material_peak_linear / measured_rms_linear`.
    pub measured_crest_factor_linear: f64,
    /// Measured `20 * log10(measured_crest_factor_linear)` in decibels.
    pub measured_crest_factor_db: f64,
    /// Explicit authority boundary preventing statistical crests from replacing safety bounds.
    pub authority: String,
}

/// A library's identity and clip table, before any payload has been read.
#[derive(Debug, Clone, PartialEq)]
pub struct GrainLibraryManifest {
    /// Which material this is.
    pub library_id: String,
    /// Which curation of it this is.
    pub library_version: String,
    /// The rate the material is stored at, and the only rate it may serve.
    pub sample_rate_hz: u32,
    /// Target RMS level each clip was normalised to, in linear units.
    pub target_clip_rms: f64,
    /// Hex digest over the payload, part of a granular source's identity.
    pub samples_sha256: String,
    /// Frames the clip table covers.
    pub total_frames: usize,
    /// The clip table, in payload order.
    pub clips: Vec<GrainClipRecord>,
}

impl GrainLibraryManifest {
    /// Return the largest recorded clip peak across the library.
    pub fn material_peak_linear(&self) -> f64 {
        self.clips
            .iter()
            .map(|clip| clip.peak)
            .fold(0.0_f64, f64::max)
    }

    /// Return the deterministic material crest factor (`material_peak / target_clip_rms`).
    pub fn material_crest_factor_linear(&self) -> f64 {
        if !self.target_clip_rms.is_finite() || self.target_clip_rms <= 0.0 {
            return 0.0;
        }
        self.material_peak_linear() / self.target_clip_rms
    }

    /// Return the deterministic material crest factor in decibels.
    pub fn material_crest_factor_db(&self) -> f64 {
        let ratio = self.material_crest_factor_linear();
        if ratio <= 0.0 {
            return f64::NEG_INFINITY;
        }
        20.0 * ratio.log10()
    }
}

/// A verified library: its manifest and its material.
#[derive(Debug, Clone, PartialEq)]
pub struct GrainLibrary {
    /// Identity and clip table.
    pub manifest: GrainLibraryManifest,
    /// The material itself, mono `f32`, one contiguous buffer.
    pub samples: Vec<f32>,
}

impl GrainLibrary {
    /// Return the clip extents in the form the renderer takes.
    pub fn extents(&self) -> Vec<GrainClipExtent> {
        self.manifest.clips.iter().map(|clip| clip.extent).collect()
    }

    /// Return how much material the library holds, in seconds.
    pub fn duration_seconds(&self) -> f64 {
        self.samples.len() as f64 / f64::from(self.manifest.sample_rate_hz)
    }

    /// Return the measured linear RMS of the payload accumulated in ascending frame order.
    pub fn measured_rms_linear(&self) -> f64 {
        if self.samples.is_empty() {
            return 0.0;
        }
        let mean_square = self
            .samples
            .iter()
            .map(|&sample| {
                let value = f64::from(sample);
                value * value
            })
            .sum::<f64>()
            / self.samples.len() as f64;
        mean_square.sqrt()
    }

    /// Return the published material and measured crest summary for this library.
    pub fn crest(&self) -> GrainLibraryCrest {
        let target_rms = self.manifest.target_clip_rms;
        let peak = self.manifest.material_peak_linear();
        let material_crest = self.manifest.material_crest_factor_linear();
        let measured_rms = self.measured_rms_linear();
        let measured_crest = if measured_rms > 0.0 {
            peak / measured_rms
        } else {
            0.0
        };
        let to_db = |value: f64| {
            if value > 0.0 {
                20.0 * value.log10()
            } else {
                f64::NEG_INFINITY
            }
        };
        GrainLibraryCrest {
            target_clip_rms_linear: target_rms,
            target_clip_rms_dbfs: to_db(target_rms),
            material_peak_linear: peak,
            material_peak_dbfs: to_db(peak),
            material_crest_factor_linear: material_crest,
            material_crest_factor_db: to_db(material_crest),
            measured_rms_linear: measured_rms,
            measured_rms_dbfs: to_db(measured_rms),
            measured_crest_factor_linear: measured_crest,
            measured_crest_factor_db: to_db(measured_crest),
            authority: GRAIN_LIBRARY_CREST_AUTHORITY.to_string(),
        }
    }

    /// Re-verify that this in-memory library's payload still satisfies its manifest.
    ///
    /// # Errors
    ///
    /// Returns `Err` when clip tiling, sample rate, target RMS, finiteness,
    /// SHA-256 payload digest, or any per-clip peak disagrees with the manifest.
    pub fn verify(&self) -> Result<(), String> {
        if !SUPPORTED_SAMPLE_RATES.contains(&self.manifest.sample_rate_hz) {
            return Err("library sample rate is not one the transport serves".to_string());
        }
        if !self.manifest.target_clip_rms.is_finite()
            || self.manifest.target_clip_rms <= 0.0
            || self.manifest.target_clip_rms > MAX_CLIP_PEAK
        {
            return Err("library manifest has invalid target_clip_rms".to_string());
        }
        if self.manifest.clips.is_empty() || self.manifest.total_frames == 0 {
            return Err("library manifest has no clip table".to_string());
        }
        if self.manifest.total_frames as f64
            > MAX_LIBRARY_SECONDS * f64::from(self.manifest.sample_rate_hz)
        {
            return Err("library holds more material than the maximum".to_string());
        }
        let mut expected_start = 0_usize;
        for (index, clip) in self.manifest.clips.iter().enumerate() {
            if clip.extent.start_frame != expected_start {
                return Err("clip table leaves a gap or an overlap".to_string());
            }
            if clip.extent.frame_count == 0 {
                return Err("clip is empty".to_string());
            }
            if self.manifest.clips[..index]
                .iter()
                .any(|seen| seen.clip_id == clip.clip_id)
            {
                return Err("clip identifier is not unique".to_string());
            }
            expected_start = expected_start
                .checked_add(clip.extent.frame_count)
                .ok_or_else(|| "clip table extent overflows".to_string())?;
        }
        if expected_start != self.manifest.total_frames {
            return Err("clip table does not cover the declared material".to_string());
        }
        if self.samples.len() != self.manifest.total_frames {
            return Err("library payload length does not match the clip table".to_string());
        }
        if self.samples.iter().any(|sample| !sample.is_finite()) {
            return Err("library payload carries a non-finite sample".to_string());
        }
        let mut digest = Sha256::new();
        for &sample in &self.samples {
            digest.update(sample.to_le_bytes());
        }
        let computed = digest
            .finalize()
            .iter()
            .map(|byte| format!("{byte:02x}"))
            .collect::<String>();
        if computed != self.manifest.samples_sha256 {
            return Err("library payload does not match its digest".to_string());
        }
        for clip in &self.manifest.clips {
            let stored = &self.samples
                [clip.extent.start_frame..clip.extent.start_frame + clip.extent.frame_count];
            let peak = stored
                .iter()
                .fold(0.0_f32, |largest, sample| largest.max(sample.abs()));
            if f64::from(peak) != clip.peak {
                return Err("clip peak does not match the payload".to_string());
            }
            if clip.peak <= 0.0 || clip.peak > MAX_CLIP_PEAK {
                return Err("clip peak is outside the permitted range".to_string());
            }
        }
        Ok(())
    }
}

/// Read a required non-empty string field, refusing with the caller's wording.
fn text(document: &Value, key: &str, message: &str) -> Result<String, String> {
    document
        .get(key)
        .and_then(Value::as_str)
        .filter(|value| !value.is_empty())
        .map(str::to_owned)
        .ok_or_else(|| message.to_string())
}

/// Read one clip row and check it continues the table exactly where the previous
/// one ended. Tiling is verified here, row by row, rather than reconstructed
/// afterwards: a gap is silence nobody declared and an overlap is material
/// counted twice.
fn clip_record(row: &Value, expected_start: usize) -> Result<GrainClipRecord, String> {
    if !row.is_object() {
        return Err("clip table row is not an object".to_string());
    }
    let clip_id = text(row, "clip_id", "clip has no identifier")?;
    let source_name = text(row, "source_name", "clip has no provenance")?;
    let start_frame = row
        .get("start_frame")
        .and_then(Value::as_u64)
        .ok_or_else(|| "clip has no integer extent".to_string())? as usize;
    let frame_count = row
        .get("frame_count")
        .and_then(Value::as_u64)
        .ok_or_else(|| "clip has no integer extent".to_string())? as usize;
    let peak = row
        .get("peak")
        .and_then(Value::as_f64)
        .ok_or_else(|| "clip has no peak".to_string())?;
    if start_frame != expected_start {
        return Err("clip table leaves a gap or an overlap".to_string());
    }
    if frame_count < 1 {
        return Err("clip is empty".to_string());
    }
    Ok(GrainClipRecord {
        clip_id,
        source_name,
        extent: GrainClipExtent {
            start_frame,
            frame_count,
        },
        peak,
    })
}

/// Read and shape-check a manifest without touching the payload.
///
/// Separated from [`load_library`] so the refusals can be exercised on bytes
/// rather than on directories, and so a caller inspecting a library's identity
/// need not read its material.
///
/// # Errors
///
/// Returns `Err` when the manifest is oversized, unparseable, not an object,
/// declares another schema, omits an identity field, declares an unsupported
/// rate, or carries a clip table that does not tile its declared material.
///
/// # Panics
/// Extreme clip lengths can overflow the unchecked extent accumulation before
/// the final duration check. Keep every encoded extent within the documented
/// library-size bounds. Payload digest syntax is checked only for 64-character
/// length here; actual digest equality and clip peaks are checked on payload load.
pub fn parse_manifest(bytes: &[u8]) -> Result<GrainLibraryManifest, String> {
    if bytes.len() > MAX_MANIFEST_BYTES {
        return Err("library manifest is too large".to_string());
    }
    let document: Value = serde_json::from_slice(bytes)
        .map_err(|_| "library manifest is not valid JSON".to_string())?;
    if !document.is_object() {
        return Err("library manifest is not an object".to_string());
    }
    if document.get("schema_version").and_then(Value::as_str) != Some(GRAIN_LIBRARY_SCHEMA) {
        return Err("library manifest declares a different schema".to_string());
    }
    let library_id = text(&document, "library_id", "library manifest has no identity")?;
    let library_version = text(
        &document,
        "library_version",
        "library manifest has no version",
    )?;
    let sample_rate_hz = document
        .get("sample_rate_hz")
        .and_then(Value::as_u64)
        .and_then(|rate| u32::try_from(rate).ok())
        .filter(|rate| SUPPORTED_SAMPLE_RATES.contains(rate))
        .ok_or_else(|| "library sample rate is not one the transport serves".to_string())?;
    let target_clip_rms = match document.get("target_clip_rms") {
        None => TARGET_CLIP_RMS,
        Some(value) => value
            .as_f64()
            .filter(|rms| rms.is_finite() && *rms > 0.0 && *rms <= MAX_CLIP_PEAK)
            .ok_or_else(|| "library manifest has invalid target_clip_rms".to_string())?,
    };
    let samples_sha256 = document
        .get("samples_sha256")
        .and_then(Value::as_str)
        .filter(|digest| digest.len() == 64)
        .map(str::to_owned)
        .ok_or_else(|| "library manifest has no payload digest".to_string())?;
    let total_frames = document
        .get("total_frames")
        .and_then(Value::as_u64)
        .filter(|frames| *frames >= 1)
        .ok_or_else(|| "library manifest declares no material".to_string())?
        as usize;

    let rows = document
        .get("clips")
        .and_then(Value::as_array)
        .filter(|rows| !rows.is_empty())
        .ok_or_else(|| "library manifest has no clip table".to_string())?;
    let mut clips = Vec::with_capacity(rows.len());
    let mut expected_start = 0_usize;
    for row in rows {
        let clip = clip_record(row, expected_start)?;
        if clips
            .iter()
            .any(|seen: &GrainClipRecord| seen.clip_id == clip.clip_id)
        {
            return Err("clip identifier is not unique".to_string());
        }
        expected_start += clip.extent.frame_count;
        clips.push(clip);
    }
    if expected_start != total_frames {
        return Err("clip table does not cover the declared material".to_string());
    }
    if total_frames as f64 > MAX_LIBRARY_SECONDS * f64::from(sample_rate_hz) {
        return Err("library holds more material than the maximum".to_string());
    }
    Ok(GrainLibraryManifest {
        library_id,
        library_version,
        sample_rate_hz,
        target_clip_rms,
        samples_sha256,
        total_frames,
        clips,
    })
}

/// Decode a payload and prove it is the one the manifest describes.
///
/// # Errors
///
/// Returns `Err` when the payload length disagrees with the clip table, its
/// digest disagrees with the manifest, it carries a non-finite sample, or a
/// clip's recorded peak disagrees with the material or falls outside the
/// permitted range.
///
/// # Panics
/// The manifest must come from [`parse_manifest`] and retain its checked extent
/// layout. Manually constructed or mutated out-of-range clip extents can panic
/// on indexing, and extreme frame totals can overflow the byte-length arithmetic.
pub fn verify_payload(manifest: &GrainLibraryManifest, payload: &[u8]) -> Result<Vec<f32>, String> {
    if payload.len() != manifest.total_frames * 4 {
        return Err("library payload length does not match the clip table".to_string());
    }
    let mut digest = Sha256::new();
    digest.update(payload);
    let computed = digest
        .finalize()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect::<String>();
    if computed != manifest.samples_sha256 {
        return Err("library payload does not match its digest".to_string());
    }
    // The length check above proves the payload is a whole number of frames, so
    // the remainder here is always empty.
    let (frames, _) = payload.as_chunks::<4>();
    let samples: Vec<f32> = frames.iter().copied().map(f32::from_le_bytes).collect();
    if samples.iter().any(|sample| !sample.is_finite()) {
        return Err("library payload carries a non-finite sample".to_string());
    }
    for clip in &manifest.clips {
        let stored =
            &samples[clip.extent.start_frame..clip.extent.start_frame + clip.extent.frame_count];
        let peak = stored
            .iter()
            .fold(0.0_f32, |largest, sample| largest.max(sample.abs()));
        if f64::from(peak) != clip.peak {
            return Err("clip peak does not match the payload".to_string());
        }
        if clip.peak <= 0.0 || clip.peak > MAX_CLIP_PEAK {
            return Err("clip peak is outside the permitted range".to_string());
        }
    }
    Ok(samples)
}

/// Read a library directory and prove it is the one its manifest describes.
///
/// # Errors
///
/// Returns `Err` when either file is missing or unreadable, or when any check in
/// [`parse_manifest`] or [`verify_payload`] fails. Messages never carry a native
/// path or a decoder's own text.
pub fn load_library(directory: &Path) -> Result<GrainLibrary, String> {
    let mut manifest_bytes = Vec::new();
    fs::File::open(directory.join(MANIFEST_NAME))
        .and_then(|file| {
            file.take((MAX_MANIFEST_BYTES + 1) as u64)
                .read_to_end(&mut manifest_bytes)
        })
        .map_err(|_| "library has no manifest".to_string())?;
    let manifest = parse_manifest(&manifest_bytes)?;
    let mut payload = Vec::new();
    fs::File::open(directory.join(SAMPLES_NAME))
        .and_then(|file| {
            file.take(manifest.total_frames as u64 * 4 + 1)
                .read_to_end(&mut payload)
        })
        .map_err(|_| "library has no payload".to_string())?;
    let samples = verify_payload(&manifest, &payload)?;
    Ok(GrainLibrary { manifest, samples })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    /// Return deterministic material and its little-endian payload.
    fn material() -> (Vec<f32>, Vec<u8>) {
        let samples: Vec<f32> = (0..600)
            .map(|index| ((index as f64 * 0.11).sin() * 0.4) as f32)
            .collect();
        let payload = samples
            .iter()
            .flat_map(|sample| sample.to_le_bytes())
            .collect();
        (samples, payload)
    }

    /// Return the hex SHA-256 a manifest would carry.
    fn digest_of(payload: &[u8]) -> String {
        let mut digest = Sha256::new();
        digest.update(payload);
        digest
            .finalize()
            .iter()
            .map(|byte| format!("{byte:02x}"))
            .collect()
    }

    /// Return the peak a manifest would record for these frames.
    fn peak_of(samples: &[f32]) -> f64 {
        f64::from(
            samples
                .iter()
                .fold(0.0_f32, |largest, sample| largest.max(sample.abs())),
        )
    }

    /// Return a manifest that agrees with the material, for a test to then break.
    fn manifest_document(samples: &[f32], payload: &[u8]) -> Value {
        json!({
            "schema_version": GRAIN_LIBRARY_SCHEMA,
            "library_id": "rain",
            "library_version": "2026.09.07",
            "sample_rate_hz": 48_000,
            "samples_sha256": digest_of(payload),
            "total_frames": samples.len(),
            "clips": [
                { "clip_id": "000", "source_name": "a", "start_frame": 0,
                  "frame_count": 300, "peak": peak_of(&samples[..300]) },
                { "clip_id": "001", "source_name": "b", "start_frame": 300,
                  "frame_count": 300, "peak": peak_of(&samples[300..]) },
            ]
        })
    }

    /// A manifest and payload that agree produce the material and its clip extents.
    #[test]
    fn a_consistent_library_parses_and_verifies() {
        let (samples, payload) = material();
        let document = manifest_document(&samples, &payload);

        let manifest = parse_manifest(document.to_string().as_bytes()).expect("manifest");
        let decoded = verify_payload(&manifest, &payload).expect("payload");

        assert_eq!(manifest.library_id, "rain");
        assert_eq!(manifest.sample_rate_hz, 48_000);
        assert_eq!(manifest.clips.len(), 2);
        assert_eq!(decoded, samples);
        let library = GrainLibrary {
            manifest,
            samples: decoded,
        };
        assert_eq!(library.extents().len(), 2);
        assert!((library.duration_seconds() - 600.0 / 48_000.0).abs() < 1e-12);
    }

    /// Different material under an unchanged manifest fails to verify.
    #[test]
    fn a_substituted_payload_is_caught_by_the_digest() {
        let (samples, payload) = material();
        let manifest = parse_manifest(manifest_document(&samples, &payload).to_string().as_bytes())
            .expect("manifest");
        let mut tampered = payload.clone();
        tampered[0] ^= 0xFF;

        assert_eq!(
            verify_payload(&manifest, &tampered),
            Err("library payload does not match its digest".to_string())
        );
    }

    /// A short payload is refused by length, not by an out-of-range read.
    #[test]
    fn a_truncated_payload_is_caught_before_the_digest() {
        let (samples, payload) = material();
        let manifest = parse_manifest(manifest_document(&samples, &payload).to_string().as_bytes())
            .expect("manifest");

        assert_eq!(
            verify_payload(&manifest, &payload[..payload.len() - 4]),
            Err("library payload length does not match the clip table".to_string())
        );
    }

    /// The per-clip peak catches a manifest edited without a rebuild, which the digest cannot see.
    #[test]
    fn a_hand_edited_peak_is_caught_although_the_digest_matches() {
        let (samples, payload) = material();
        let mut document = manifest_document(&samples, &payload);
        document["clips"][1]["peak"] = json!(0.5);
        let manifest = parse_manifest(document.to_string().as_bytes()).expect("manifest");

        assert_eq!(
            verify_payload(&manifest, &payload),
            Err("clip peak does not match the payload".to_string())
        );
    }

    /// A self-consistent library of silence still fails: a peak of zero is unusable material.
    #[test]
    fn a_payload_of_silence_is_refused_by_its_peak() {
        let samples = vec![0.0_f32; 600];
        let payload: Vec<u8> = samples
            .iter()
            .flat_map(|sample| sample.to_le_bytes())
            .collect();
        let manifest = parse_manifest(manifest_document(&samples, &payload).to_string().as_bytes())
            .expect("manifest");

        assert_eq!(
            verify_payload(&manifest, &payload),
            Err("clip peak is outside the permitted range".to_string())
        );
    }

    /// A digest can be recomputed over corruption; the finiteness check cannot.
    #[test]
    fn a_non_finite_payload_is_refused() {
        let mut samples: Vec<f32> = (0..600)
            .map(|index| ((index as f64 * 0.11).sin() * 0.4) as f32)
            .collect();
        samples[7] = f32::NAN;
        let payload: Vec<u8> = samples
            .iter()
            .flat_map(|sample| sample.to_le_bytes())
            .collect();
        let mut document = manifest_document(&samples, &payload);
        document["samples_sha256"] = json!(digest_of(&payload));
        let manifest = parse_manifest(document.to_string().as_bytes()).expect("manifest");

        assert_eq!(
            verify_payload(&manifest, &payload),
            Err("library payload carries a non-finite sample".to_string())
        );
    }

    /// Unparseable, non-object, foreign-schema and oversized manifests all refuse.
    #[test]
    fn a_manifest_that_is_not_this_contract_is_refused() {
        assert!(parse_manifest(b"{").is_err());
        assert!(parse_manifest(b"[]").is_err());
        assert!(parse_manifest(br#"{"schema_version":"other"}"#).is_err());
        assert!(parse_manifest(&vec![b' '; MAX_MANIFEST_BYTES + 1]).is_err());
    }

    /// Every field the loader relies on is checked before the payload is read.
    #[test]
    fn a_manifest_missing_an_identity_field_is_refused() {
        let (samples, payload) = material();
        for (key, replacement) in [
            ("library_id", json!("")),
            ("library_version", json!(3)),
            ("sample_rate_hz", json!(8_000)),
            ("samples_sha256", json!("short")),
            ("total_frames", json!(0)),
            ("clips", json!([])),
        ] {
            let mut document = manifest_document(&samples, &payload);
            document[key] = replacement;
            assert!(
                parse_manifest(document.to_string().as_bytes()).is_err(),
                "{key} should have been refused"
            );
        }
    }

    /// Each field of a clip row is checked, so a partial row cannot pass.
    #[test]
    fn a_malformed_clip_table_is_refused() {
        let (samples, payload) = material();
        for rows in [
            json!(["not an object"]),
            json!([{ "clip_id": "", "source_name": "a", "start_frame": 0, "frame_count": 4, "peak": 0.1 }]),
            json!([{ "clip_id": "000", "source_name": "", "start_frame": 0, "frame_count": 4, "peak": 0.1 }]),
            json!([{ "clip_id": "000", "source_name": "a", "start_frame": "0", "frame_count": 4, "peak": 0.1 }]),
            json!([{ "clip_id": "000", "source_name": "a", "start_frame": 0, "frame_count": 4, "peak": "x" }]),
            json!([{ "clip_id": "000", "source_name": "a", "start_frame": 8, "frame_count": 4, "peak": 0.1 }]),
            json!([{ "clip_id": "000", "source_name": "a", "start_frame": 0, "frame_count": 0, "peak": 0.1 }]),
        ] {
            let mut document = manifest_document(&samples, &payload);
            document["clips"] = rows;
            assert!(parse_manifest(document.to_string().as_bytes()).is_err());
        }
    }

    /// Two clips under one identifier would make provenance ambiguous.
    #[test]
    fn a_duplicate_clip_identifier_is_refused() {
        let (samples, payload) = material();
        let mut document = manifest_document(&samples, &payload);
        document["clips"][1]["clip_id"] = json!("000");

        assert_eq!(
            parse_manifest(document.to_string().as_bytes()),
            Err("clip identifier is not unique".to_string())
        );
    }

    /// A table covering less than the declared material leaves frames unowned.
    #[test]
    fn a_clip_table_that_stops_short_is_refused() {
        let (samples, payload) = material();
        let mut document = manifest_document(&samples, &payload);
        document["clips"] = json!([document["clips"][0]]);

        assert_eq!(
            parse_manifest(document.to_string().as_bytes()),
            Err("clip table does not cover the declared material".to_string())
        );
    }

    /// What the loader will allocate is bounded before any payload is read.
    #[test]
    fn more_material_than_the_maximum_is_refused() {
        let (samples, payload) = material();
        let mut document = manifest_document(&samples, &payload);
        let beyond = (MAX_LIBRARY_SECONDS * 48_000.0) as u64 + 1;
        document["total_frames"] = json!(beyond);
        document["clips"] = json!([
            { "clip_id": "000", "source_name": "a", "start_frame": 0,
              "frame_count": beyond, "peak": peak_of(&samples) }
        ]);
        drop(payload);

        assert_eq!(
            parse_manifest(document.to_string().as_bytes()),
            Err("library holds more material than the maximum".to_string())
        );
    }

    /// The path an operator uses: two files on disk, read back and verified, then each removed in turn.
    #[test]
    fn a_library_on_disk_round_trips() {
        let directory =
            std::env::temp_dir().join(format!("fluctara-grain-library-{}", std::process::id()));
        fs::create_dir_all(&directory).expect("directory");
        let (samples, payload) = material();
        fs::write(
            directory.join(MANIFEST_NAME),
            manifest_document(&samples, &payload).to_string(),
        )
        .expect("manifest");
        fs::write(directory.join(SAMPLES_NAME), &payload).expect("payload");

        let library = load_library(&directory).expect("library");
        assert_eq!(library.samples, samples);
        assert_eq!(library.manifest.total_frames, 600);

        fs::remove_file(directory.join(SAMPLES_NAME)).expect("remove payload");
        assert_eq!(
            load_library(&directory),
            Err("library has no payload".to_string())
        );
        fs::remove_dir_all(&directory).expect("cleanup");
        assert_eq!(
            load_library(&directory),
            Err("library has no manifest".to_string())
        );
    }

    /// Published library crest separates deterministic clip-peak crest from measured payload RMS.
    #[test]
    fn library_publishes_material_and_measured_crest_and_re_verifies_in_memory() {
        let (samples, payload) = material();
        let mut document = manifest_document(&samples, &payload);
        document["target_clip_rms"] = json!(TARGET_CLIP_RMS);
        let manifest = parse_manifest(document.to_string().as_bytes()).expect("manifest");
        assert!((manifest.target_clip_rms - TARGET_CLIP_RMS).abs() < 1e-12);
        let decoded = verify_payload(&manifest, &payload).expect("payload");
        let library = GrainLibrary {
            manifest,
            samples: decoded,
        };
        library.verify().expect("in-memory verification");

        let crest = library.crest();
        assert_eq!(crest.authority, GRAIN_LIBRARY_CREST_AUTHORITY);
        assert!((crest.target_clip_rms_linear - TARGET_CLIP_RMS).abs() < 1e-12);
        assert!((crest.material_peak_linear - peak_of(&samples)).abs() < 1e-12);
        let expected_material_crest = peak_of(&samples) / TARGET_CLIP_RMS;
        assert!((crest.material_crest_factor_linear - expected_material_crest).abs() < 1e-12);
        assert!(
            (crest.material_crest_factor_db - 20.0 * expected_material_crest.log10()).abs() < 1e-12
        );
        assert!(crest.measured_rms_linear > 0.0);
        assert!(
            (crest.measured_crest_factor_db
                - 20.0 * (peak_of(&samples) / crest.measured_rms_linear).log10())
            .abs()
                < 1e-12
        );

        let clip0_crest = library.manifest.clips[0].crest_factor_db(TARGET_CLIP_RMS);
        assert!(clip0_crest.is_finite() && clip0_crest > 0.0);
        assert_eq!(library.manifest.clips[0].crest_factor_linear(0.0), 0.0);
        assert!(library.manifest.clips[0].crest_factor_db(0.0).is_infinite());

        // Tampering an in-memory sample after load is caught by verify().
        let mut tampered = library.clone();
        tampered.samples[10] = -tampered.samples[10];
        assert_eq!(
            tampered.verify(),
            Err("library payload does not match its digest".to_string())
        );

        // Invalid target_clip_rms in manifest is rejected.
        for bad_rms in [json!(0.0), json!(-0.02), json!(1.5), json!("0.02")] {
            let mut bad_doc = manifest_document(&samples, &payload);
            bad_doc["target_clip_rms"] = bad_rms;
            assert_eq!(
                parse_manifest(bad_doc.to_string().as_bytes()),
                Err("library manifest has invalid target_clip_rms".to_string())
            );
        }
    }
}
