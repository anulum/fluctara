// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Governed procedural soundscape library

//! Versioned provenance and deterministic builds for procedural ambience.
//!
//! Every active v1 source is repository-owned and explicitly labelled
//! procedural/synthetic. The library makes no field-recording, natural-capture,
//! audibility, comfort, non-interference, safety, or therapeutic claim.

use std::collections::HashSet;

use serde::{Deserialize, Serialize};

use crate::soundscape::{
    EnvironmentalKind, PROCEDURAL_SOURCE_VERSION, canonical_sha256, render_environmental,
    samples_sha256,
};

/// Versioned catalogue contract.
pub const SOUNDSCAPE_LIBRARY_SCHEMA: &str = "fluctara.soundscape-library.v1";
/// Versioned bounded build request.
pub const SOUNDSCAPE_BUILD_SCHEMA: &str = "fluctara.soundscape-build.v1";
/// Versioned Rust render manifest.
pub const SOUNDSCAPE_BUILD_MANIFEST_SCHEMA: &str = "fluctara.soundscape-build-manifest.v1";
/// Immutable first-party catalogue release.
pub const SOUNDSCAPE_LIBRARY_VERSION: &str = "2026.07.30";
/// Active source release.
pub const ACTIVE_SOURCE_VERSION: &str = "1.0.0";
/// Extended 8-hour procedural source release for continuous long-horizon sessions.
pub const EXTENDED_SOURCE_VERSION: &str = "1.1.0";
/// Approved 8-hour continuous timeline window in seconds for extended releases.
pub const EXTENDED_USE_WINDOW_SECONDS: u32 = 28_800;

const MAX_BUILD_SAMPLES: usize = 2_000_000;
const MAX_IDENTIFIER_BYTES: usize = 128;
const APPROVED_USE_WINDOW_SECONDS: u32 = 1_800;
const REPETITION_BLOCK_SECONDS: u32 = 1;
const MAX_GENTLE_ADJACENT_DELTA_LINEAR: f64 = 0.5;

/// Truthful source category for this first library.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SoundscapeSourceClass {
    /// Repository-owned synthetic procedural material, without a natural-capture claim.
    ProceduralSynthetic,
}

/// Source-version availability state.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SoundscapeLifecycle {
    /// Exact release admitted by the builder.
    Active,
    /// Retained historical release that cannot produce a new accepted build.
    Withdrawn,
    /// Retained release replaced by another; lookup still requires the exact version.
    Superseded,
}

/// First-party rights and capture provenance.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SoundscapeProvenance {
    /// Declared creator of the repository-owned procedural source.
    pub creator: String,
    /// Declared repository licence basis; not proof of rights in arbitrary supplied material.
    pub rights_basis: String,
    /// Explicit procedural/synthetic category for this catalogue.
    pub source_class: SoundscapeSourceClass,
    /// Whether third-party assets are declared; false for first-party catalogue records.
    pub third_party_assets: bool,
    /// Whether natural capture is declared; false for this procedural catalogue.
    pub field_recording: bool,
    /// Optional declared capture location; absent for procedural synthesis.
    pub capture_location: Option<String>,
    /// Optional declared capture equipment; absent for procedural synthesis.
    pub microphone: Option<String>,
    /// Description of how material was made; procedural records declare capture inapplicable.
    pub recording_context: String,
}

/// Explicit semantic and transient exclusions.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SoundscapeSafetyLabels {
    /// Declared sudden-thunder content flag; default catalogue excludes it.
    pub sudden_thunder: bool,
    /// Declared alarm content flag; default catalogue excludes it.
    pub alarms: bool,
    /// Declared voice content flag; default catalogue excludes it.
    pub voices: bool,
    /// Declared wildlife-distress content flag; default catalogue excludes it.
    pub wildlife_distress: bool,
    /// Declared startling-event content flag; not a listener-response measurement.
    pub startling_events: bool,
    /// Declared continuous or bounded micro-transient construction profile.
    pub transient_profile: String,
}

/// Accessibility-facing content labels.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SoundscapeAccessibility {
    /// Declared speech content flag, false in the initial catalogue.
    pub contains_speech: bool,
    /// Declared music content flag, false in the initial catalogue.
    pub contains_music: bool,
    /// Declared distress-cue content flag; not an individual response guarantee.
    pub contains_distress_cues: bool,
    /// Human-readable procedural texture description.
    pub texture: String,
    /// Descriptive optional-use label, not a therapeutic recommendation.
    pub suggested_use: String,
}

/// One immutable source version in the catalogue.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SoundscapeSourceVersion {
    /// Versioned catalogue-record schema identifier.
    pub schema_version: String,
    /// Exact catalogue release containing this source record.
    pub library_version: String,
    /// Stable ASCII source identifier, distinct from its release version.
    pub source_id: String,
    /// Exact source release; lookup does not silently follow successors.
    pub version: String,
    /// Availability status; only Active records may build PCM.
    pub lifecycle: SoundscapeLifecycle,
    /// Optional previous release of this same source.
    pub supersedes: Option<String>,
    /// Optional successor release; retained history is not automatically redirected.
    pub superseded_by: Option<String>,
    /// Procedural environmental texture algorithm selected by this source.
    pub kind: EnvironmentalKind,
    /// Human-readable title explicitly identifying procedural material.
    pub title: String,
    /// Declared first-party creation and rights metadata.
    pub provenance: SoundscapeProvenance,
    /// Exact deterministic procedural generator identifier.
    pub generator_algorithm: String,
    /// Pinned pseudorandom construction seed.
    pub seed: u64,
    /// Declared construction/edit history, not observed post-render mutations.
    pub edits: Vec<String>,
    /// Number of source PCM channels; current procedural sources are mono.
    pub source_channels: u8,
    /// Declared lower supported build clock in frames per second.
    pub minimum_sample_rate_hz: u32,
    /// Declared upper supported build clock in frames per second.
    pub maximum_sample_rate_hz: u32,
    /// Maximum absolute source timeline extent admitted by builds, in seconds.
    pub approved_use_window_seconds: u32,
    /// Optional loop start; absent for absolute-frame procedural continuation.
    pub loop_start_frame: Option<u64>,
    /// Optional exclusive loop end; absent for current sources.
    pub loop_end_frame: Option<u64>,
    /// Description of continuation rather than repeated-file playback.
    pub loop_strategy: String,
    /// Declared semantic/transient exclusions; not exposure or device qualification.
    pub safety: SoundscapeSafetyLabels,
    /// Declared content labels and texture description.
    pub accessibility: SoundscapeAccessibility,
    /// Declared export format identifiers; this kernel returns PCM and encodes none.
    pub codec_variants: Vec<String>,
    /// Canonical source-record SHA-256 with this digest field cleared.
    pub source_record_sha256: String,
}

/// Exact absolute-frame request for one source build.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SoundscapeBuildRequest {
    /// Expected bounded build schema from [`SOUNDSCAPE_BUILD_SCHEMA`].
    pub schema_version: String,
    /// Exact ASCII source identifier to resolve.
    pub source_id: String,
    /// Exact source release to resolve; must be Active for a build.
    pub source_version: String,
    /// Output PCM clock in frames per second, admitted in 8,000..=192,000.
    pub sample_rate_hz: u32,
    /// Absolute first frame in the pinned source timeline.
    pub start_frame: u64,
    /// Positive requested span, at most 2,000,000 mono frames.
    pub frame_count: usize,
}

/// Exact block-identity observation, not a perceptual audibility claim.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RepetitionObservation {
    /// One-second block length in frames at the requested clock.
    pub block_frames: usize,
    /// Count of complete one-second blocks; a fractional tail is excluded.
    pub complete_blocks_observed: usize,
    /// Count of later duplicate blocks after their first occurrence, not all pair combinations.
    pub repeated_block_pairs: usize,
    /// True when no duplicate complete block was found; fewer than two blocks are uninformative.
    pub passed: bool,
    /// Statement limiting the result to exact block identity, without perceptual meaning.
    pub authority: String,
}

/// Hash-bound Rust evidence for one build.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SoundscapeBuildManifest {
    /// Versioned build-manifest schema identifier.
    pub schema_version: String,
    /// Exact catalogue release used for lookup and provenance.
    pub library_version: String,
    /// Resolved immutable source-version record and its declared metadata.
    pub source: SoundscapeSourceVersion,
    /// Canonical SHA-256 of the complete build request.
    pub request_sha256: String,
    /// SHA-256 of frame-count prefix plus mono little-endian f32 bits, even when PCM is withheld.
    pub source_pcm_sha256: String,
    /// Rendered clock in frames per second.
    pub sample_rate_hz: u32,
    /// Absolute first rendered source frame.
    pub start_frame: u64,
    /// Requested/rendered frame count, even when the outcome withholds samples.
    pub frame_count: usize,
    /// Frame count divided by sample rate, in seconds.
    pub duration_seconds: f64,
    /// Source channel count; current renderer returns one mono channel.
    pub channel_count: u8,
    /// Largest absolute neighbouring-sample difference in linear full-scale units.
    pub maximum_adjacent_delta_linear: f64,
    /// Bounded exact one-second-block duplicate observation for this span.
    pub repetition: RepetitionObservation,
    /// Detected exact-repetition, adjacent-delta or declared-content-exclusion failures.
    pub violations: Vec<String>,
    /// True exactly when no build-policy violation was recorded.
    pub passed: bool,
    /// Statement limiting the manifest to objective procedural build evidence.
    pub authority: String,
    /// Canonical manifest SHA-256 with this digest field cleared.
    pub manifest_sha256: String,
}

/// Successful or rejected build. Rejected builds never expose PCM.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SoundscapeBuildOutcome {
    /// Rendered mono f32 PCM when the build passes; otherwise an empty vector.
    pub samples: Vec<f32>,
    /// Build observations retained even when policy rejects and withholds PCM.
    pub manifest: SoundscapeBuildManifest,
}

const ACTIVE_SOURCE_SPECS: [(EnvironmentalKind, &str, &str, u64, &str, &str); 7] = [
    (
        EnvironmentalKind::Rain,
        "procedural-gentle-rain",
        "Gentle procedural rain",
        0xA11C_E001,
        "soft broadband droplets",
        "steady masking",
    ),
    (
        EnvironmentalKind::Forest,
        "procedural-gentle-forest",
        "Gentle procedural forest texture",
        0xA11C_E002,
        "soft airy texture",
        "low-distraction ambience",
    ),
    (
        EnvironmentalKind::Stream,
        "procedural-gentle-stream",
        "Gentle procedural stream",
        0xA11C_E003,
        "smooth water-like texture",
        "steady masking",
    ),
    (
        EnvironmentalKind::Ocean,
        "procedural-gentle-ocean",
        "Gentle procedural ocean swell",
        0xA11C_E004,
        "slow broadband swell",
        "low-distraction ambience",
    ),
    (
        EnvironmentalKind::Wind,
        "procedural-gentle-wind",
        "Gentle procedural wind",
        0xA11C_E005,
        "slow airy movement",
        "steady masking",
    ),
    (
        EnvironmentalKind::Fire,
        "procedural-gentle-fire",
        "Gentle procedural hearth texture",
        0xA11C_E006,
        "bounded micro-transients",
        "optional ambience",
    ),
    (
        EnvironmentalKind::Night,
        "procedural-gentle-night",
        "Gentle procedural night texture",
        0xA11C_E007,
        "soft high-frequency texture",
        "optional ambience",
    ),
];

/// Return every source version, including withdrawn history.
/// The initial catalogue has seven active texture records and one withdrawn
/// rain record. Metadata describes construction and rights, not runtime playback
/// admission, licensing of supplied recordings, comfort or clinical effects.
///
/// # Errors
/// Propagates canonical source-record serialization failures.
pub fn soundscape_catalogue() -> Result<Vec<SoundscapeSourceVersion>, String> {
    let mut records = vec![source_record(
        EnvironmentalKind::Rain,
        "procedural-gentle-rain",
        "Gentle procedural rain",
        0xA11C_E001,
        SoundscapeLifecycle::Withdrawn,
        "0.9.0",
        None,
        Some(ACTIVE_SOURCE_VERSION),
    )?];
    records.extend(
        ACTIVE_SOURCE_SPECS
            .into_iter()
            .map(|(kind, id, title, seed, texture, use_label)| {
                active_source_record(kind, id, title, seed, texture, use_label)
            })
            .collect::<Result<Vec<_>, _>>()?,
    );
    Ok(records)
}

/// Return the seven 8-hour (`28,800 s`) procedural source records (`1.1.0`).
///
/// Extended releases retain the same deterministic procedural generators and
/// seeds as `1.0.0` while admitting continuous absolute-frame rendering across
/// up to eight hours without looping or reseeding.
///
/// # Errors
/// Propagates canonical source-record serialization failures.
pub fn extended_soundscape_catalogue() -> Result<Vec<SoundscapeSourceVersion>, String> {
    ACTIVE_SOURCE_SPECS
        .into_iter()
        .map(|(kind, id, title, seed, texture, use_label)| {
            let mut record = active_source_record(kind, id, title, seed, texture, use_label)?;
            record.version = EXTENDED_SOURCE_VERSION.into();
            record.supersedes = Some(ACTIVE_SOURCE_VERSION.into());
            record.approved_use_window_seconds = EXTENDED_USE_WINDOW_SECONDS;
            record.source_record_sha256.clear();
            record.source_record_sha256 = source_record_digest(&record)?;
            Ok(record)
        })
        .collect()
}

/// Return one exact source version without silently following supersession.
/// Lookup may return a withdrawn release for inspection; it does not grant build
/// permission. Identifiers allow ASCII alphanumeric, hyphen, underscore and dot.
///
/// # Errors
/// Rejects empty/over 128-byte/invalid identifiers, unknown exact pairs, or
/// catalogue serialization failures.
pub fn get_soundscape_source(
    source_id: &str,
    version: &str,
) -> Result<SoundscapeSourceVersion, String> {
    validate_identifier("source_id", source_id)?;
    validate_identifier("source_version", version)?;
    if version == EXTENDED_SOURCE_VERSION {
        return extended_soundscape_catalogue()?
            .into_iter()
            .find(|record| record.source_id == source_id && record.version == version)
            .ok_or_else(|| "soundscape_source_version_not_found".to_string());
    }
    soundscape_catalogue()?
        .into_iter()
        .find(|record| record.source_id == source_id && record.version == version)
        .ok_or_else(|| "soundscape_source_version_not_found".to_string())
}

/// Render and hash one active source version.
///
/// Requests use an absolute frame span within the source's 1,800-second window.
/// Checked build-policy failure returns `Ok` with `manifest.passed == false`
/// and an empty sample vector. A passing build reports deterministic mono PCM,
/// adjacent-sample delta and exact one-second-block repetition, with no listening
/// or whole-session carrier-preservation claim.
///
/// # Errors
/// Rejects unsupported schema, malformed/unknown identifiers, inactive releases,
/// rates outside 8,000..=192,000 Hz, counts outside 1..=2,000,000, overflowing
/// absolute spans, spans past the use window, or canonical serialization failure.
///
/// # Example
/// ```
/// use fluctara_audio::{ACTIVE_SOURCE_VERSION, SOUNDSCAPE_BUILD_SCHEMA,
///     SoundscapeBuildRequest, build_procedural_soundscape_asset,
///     verify_soundscape_build_manifest};
/// let request = SoundscapeBuildRequest {
///     schema_version: SOUNDSCAPE_BUILD_SCHEMA.into(),
///     source_id: "procedural-gentle-rain".into(),
///     source_version: ACTIVE_SOURCE_VERSION.into(),
///     sample_rate_hz: 8_000, start_frame: 0, frame_count: 16_000,
/// };
/// let outcome = build_procedural_soundscape_asset(&request)?;
/// assert!(outcome.manifest.passed);
/// assert!(verify_soundscape_build_manifest(&outcome.manifest));
/// assert_eq!(outcome.samples, build_procedural_soundscape_asset(&request)?.samples);
/// let withdrawn = SoundscapeBuildRequest { source_version: "0.9.0".into(), ..request };
/// assert!(build_procedural_soundscape_asset(&withdrawn).is_err());
/// # Ok::<(), String>(())
/// ```
pub fn build_procedural_soundscape_asset(
    request: &SoundscapeBuildRequest,
) -> Result<SoundscapeBuildOutcome, String> {
    validate_build_request(request)?;
    let source = get_soundscape_source(&request.source_id, &request.source_version)?;
    if source.lifecycle != SoundscapeLifecycle::Active {
        return Err(format!(
            "soundscape_source_version_not_active:{:?}",
            source.lifecycle
        )
        .to_ascii_lowercase());
    }
    let approved_frames =
        u64::from(source.approved_use_window_seconds) * u64::from(request.sample_rate_hz);
    let end_frame = request
        .start_frame
        .checked_add(request.frame_count as u64)
        .ok_or_else(|| "soundscape_render_interval_overflow".to_string())?;
    if end_frame > approved_frames {
        return Err("soundscape_render_exceeds_approved_use_window".into());
    }

    let samples = render_environmental(
        source.kind,
        request.sample_rate_hz,
        request.start_frame,
        request.frame_count,
        source.seed,
    );
    let maximum_adjacent_delta_linear = samples
        .windows(2)
        .map(|pair| (f64::from(pair[1]) - f64::from(pair[0])).abs())
        .fold(0.0, f64::max);
    let repetition = observe_exact_repetition(&samples, request.sample_rate_hz);
    let mut violations = Vec::new();
    if !repetition.passed {
        violations.push("exact_pcm_block_repetition_detected".into());
    }
    if maximum_adjacent_delta_linear > MAX_GENTLE_ADJACENT_DELTA_LINEAR {
        violations.push("adjacent_delta_exceeds_gentle_profile".into());
    }
    if source.safety.sudden_thunder
        || source.safety.alarms
        || source.safety.voices
        || source.safety.wildlife_distress
        || source.safety.startling_events
    {
        violations.push("default_semantic_or_startle_exclusion_failed".into());
    }
    let passed = violations.is_empty();
    let request_sha256 = canonical_sha256(request)?;
    let mut manifest = SoundscapeBuildManifest {
        schema_version: SOUNDSCAPE_BUILD_MANIFEST_SCHEMA.into(),
        library_version: SOUNDSCAPE_LIBRARY_VERSION.into(),
        source,
        request_sha256,
        source_pcm_sha256: samples_sha256(&samples),
        sample_rate_hz: request.sample_rate_hz,
        start_frame: request.start_frame,
        frame_count: request.frame_count,
        duration_seconds: request.frame_count as f64 / f64::from(request.sample_rate_hz),
        channel_count: 1,
        maximum_adjacent_delta_linear,
        repetition,
        violations,
        passed,
        authority: "objective_procedural_build_evidence_not_perceptual_or_impact_evidence".into(),
        manifest_sha256: String::new(),
    };
    manifest.manifest_sha256 = manifest_digest(&manifest)?;
    Ok(SoundscapeBuildOutcome {
        samples: if passed { samples } else { Vec::new() },
        manifest,
    })
}

/// Verify the canonical digest and decision invariants of a build manifest.
/// Checks supported schema/library, pass/violation consistency and the required
/// procedural provenance flags. It does not compare external PCM, recompute
/// the embedded source-record digest, authenticate an issuer, or grant admission.
pub fn verify_soundscape_build_manifest(manifest: &SoundscapeBuildManifest) -> bool {
    manifest.schema_version == SOUNDSCAPE_BUILD_MANIFEST_SCHEMA
        && manifest.library_version == SOUNDSCAPE_LIBRARY_VERSION
        && manifest.passed == manifest.violations.is_empty()
        && manifest.source.provenance.source_class == SoundscapeSourceClass::ProceduralSynthetic
        && !manifest.source.provenance.field_recording
        && !manifest.source.provenance.third_party_assets
        && manifest_digest(manifest).is_ok_and(|digest| digest == manifest.manifest_sha256)
}

fn active_source_record(
    kind: EnvironmentalKind,
    source_id: &str,
    title: &str,
    seed: u64,
    texture: &str,
    suggested_use: &str,
) -> Result<SoundscapeSourceVersion, String> {
    let mut record = source_record(
        kind,
        source_id,
        title,
        seed,
        SoundscapeLifecycle::Active,
        ACTIVE_SOURCE_VERSION,
        Some("0.9.0"),
        None,
    )?;
    if kind != EnvironmentalKind::Rain {
        record.supersedes = None;
    }
    record.accessibility.texture = texture.into();
    record.accessibility.suggested_use = suggested_use.into();
    record.safety.transient_profile = if kind == EnvironmentalKind::Fire {
        "bounded_gentle_micro_transients"
    } else {
        "continuous_low_delta_texture"
    }
    .into();
    record.source_record_sha256.clear();
    record.source_record_sha256 = source_record_digest(&record)?;
    Ok(record)
}

#[allow(clippy::too_many_arguments)]
fn source_record(
    kind: EnvironmentalKind,
    source_id: &str,
    title: &str,
    seed: u64,
    lifecycle: SoundscapeLifecycle,
    version: &str,
    supersedes: Option<&str>,
    superseded_by: Option<&str>,
) -> Result<SoundscapeSourceVersion, String> {
    let mut record = SoundscapeSourceVersion {
        schema_version: SOUNDSCAPE_LIBRARY_SCHEMA.into(),
        library_version: SOUNDSCAPE_LIBRARY_VERSION.into(),
        source_id: source_id.into(),
        version: version.into(),
        lifecycle,
        supersedes: supersedes.map(str::to_string),
        superseded_by: superseded_by.map(str::to_string),
        kind,
        title: title.into(),
        provenance: SoundscapeProvenance {
            creator: "FLUCTARA repository procedural audio engine".into(),
            rights_basis: "repository_owned_agpl_3_or_later_or_commercial".into(),
            source_class: SoundscapeSourceClass::ProceduralSynthetic,
            third_party_assets: false,
            field_recording: false,
            capture_location: None,
            microphone: None,
            recording_context: "not_applicable_procedural_synthesis".into(),
        },
        generator_algorithm: PROCEDURAL_SOURCE_VERSION.into(),
        seed,
        edits: vec![
            "deterministic_procedural_synthesis".into(),
            "no_post_render_edit".into(),
        ],
        source_channels: 1,
        minimum_sample_rate_hz: 8_000,
        maximum_sample_rate_hz: 192_000,
        approved_use_window_seconds: APPROVED_USE_WINDOW_SECONDS,
        loop_start_frame: None,
        loop_end_frame: None,
        loop_strategy: "absolute_frame_continuation_without_loop".into(),
        safety: SoundscapeSafetyLabels {
            sudden_thunder: false,
            alarms: false,
            voices: false,
            wildlife_distress: false,
            startling_events: false,
            transient_profile: "continuous_low_delta_texture".into(),
        },
        accessibility: SoundscapeAccessibility {
            contains_speech: false,
            contains_music: false,
            contains_distress_cues: false,
            texture: "procedural broadband texture".into(),
            suggested_use: "optional low-level environmental layer".into(),
        },
        codec_variants: vec![
            "wav_pcm_s16le".into(),
            "wav_pcm_s24le".into(),
            "wav_ieee_float32le".into(),
        ],
        source_record_sha256: String::new(),
    };
    record.source_record_sha256 = source_record_digest(&record)?;
    Ok(record)
}

fn observe_exact_repetition(samples: &[f32], sample_rate_hz: u32) -> RepetitionObservation {
    let block_frames = sample_rate_hz as usize * REPETITION_BLOCK_SECONDS as usize;
    let complete_blocks_observed = samples.len() / block_frames;
    let mut hashes = HashSet::with_capacity(complete_blocks_observed);
    let repeated_block_pairs = samples
        .chunks_exact(block_frames)
        .map(samples_sha256)
        .filter(|digest| !hashes.insert(digest.clone()))
        .count();
    RepetitionObservation {
        block_frames,
        complete_blocks_observed,
        repeated_block_pairs,
        passed: repeated_block_pairs == 0,
        authority: "exact_one_second_pcm_block_identity_only_not_audible_repetition".into(),
    }
}

fn validate_build_request(request: &SoundscapeBuildRequest) -> Result<(), String> {
    if request.schema_version != SOUNDSCAPE_BUILD_SCHEMA {
        return Err(format!(
            "unsupported_soundscape_build_schema:{}",
            request.schema_version
        ));
    }
    validate_identifier("source_id", &request.source_id)?;
    validate_identifier("source_version", &request.source_version)?;
    if !(8_000..=192_000).contains(&request.sample_rate_hz) {
        return Err("soundscape_sample_rate_out_of_range".into());
    }
    if request.frame_count == 0 || request.frame_count > MAX_BUILD_SAMPLES {
        return Err("soundscape_frame_count_out_of_range".into());
    }
    request
        .start_frame
        .checked_add(request.frame_count as u64)
        .ok_or_else(|| "soundscape_render_interval_overflow".to_string())?;
    Ok(())
}

fn validate_identifier(field: &str, value: &str) -> Result<(), String> {
    if value.is_empty()
        || value.len() > MAX_IDENTIFIER_BYTES
        || !value
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_' | b'.'))
    {
        return Err(format!("invalid_{field}"));
    }
    Ok(())
}

fn source_record_digest(record: &SoundscapeSourceVersion) -> Result<String, String> {
    let mut unsigned = record.clone();
    unsigned.source_record_sha256.clear();
    canonical_sha256(&unsigned)
}

fn manifest_digest(manifest: &SoundscapeBuildManifest) -> Result<String, String> {
    let mut unsigned = manifest.clone();
    unsigned.manifest_sha256.clear();
    canonical_sha256(&unsigned)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn request(source_id: &str, version: &str, start_frame: u64) -> SoundscapeBuildRequest {
        SoundscapeBuildRequest {
            schema_version: SOUNDSCAPE_BUILD_SCHEMA.into(),
            source_id: source_id.into(),
            source_version: version.into(),
            sample_rate_hz: 8_000,
            start_frame,
            frame_count: 16_000,
        }
    }

    #[test]
    fn catalogue_has_seven_active_procedural_sources_and_withdrawn_history() {
        let catalogue = soundscape_catalogue().unwrap();
        assert_eq!(
            catalogue
                .iter()
                .filter(|source| source.lifecycle == SoundscapeLifecycle::Active)
                .count(),
            7
        );
        assert_eq!(
            catalogue
                .iter()
                .filter(|source| source.lifecycle == SoundscapeLifecycle::Withdrawn)
                .count(),
            1
        );
        assert!(catalogue.iter().all(|source| {
            source.provenance.source_class == SoundscapeSourceClass::ProceduralSynthetic
                && !source.provenance.field_recording
                && !source.provenance.third_party_assets
                && source.loop_start_frame.is_none()
                && source.loop_end_frame.is_none()
                && !source.safety.voices
        }));
    }

    #[test]
    fn every_active_source_builds_deterministically_without_exact_block_repetition() {
        for source in soundscape_catalogue()
            .unwrap()
            .into_iter()
            .filter(|source| source.lifecycle == SoundscapeLifecycle::Active)
        {
            let request = request(&source.source_id, &source.version, 0);
            let first = build_procedural_soundscape_asset(&request).unwrap();
            let second = build_procedural_soundscape_asset(&request).unwrap();
            assert!(first.manifest.passed, "{}", source.source_id);
            assert_eq!(first.samples, second.samples);
            assert_eq!(first.manifest, second.manifest);
            assert_eq!(first.manifest.repetition.complete_blocks_observed, 2);
            assert_eq!(first.manifest.repetition.repeated_block_pairs, 0);
            assert!(verify_soundscape_build_manifest(&first.manifest));
        }
    }

    #[test]
    fn absolute_frame_chunks_equal_whole_build() {
        let whole = build_procedural_soundscape_asset(&SoundscapeBuildRequest {
            frame_count: 16_000,
            ..request("procedural-gentle-stream", ACTIVE_SOURCE_VERSION, 0)
        })
        .unwrap();
        let first = build_procedural_soundscape_asset(&SoundscapeBuildRequest {
            frame_count: 7_321,
            ..request("procedural-gentle-stream", ACTIVE_SOURCE_VERSION, 0)
        })
        .unwrap();
        let second = build_procedural_soundscape_asset(&SoundscapeBuildRequest {
            frame_count: 8_679,
            ..request("procedural-gentle-stream", ACTIVE_SOURCE_VERSION, 7_321)
        })
        .unwrap();
        let joined = [first.samples, second.samples].concat();
        assert_eq!(whole.samples, joined);
    }

    #[test]
    fn withdrawn_unknown_and_oversized_builds_fail_closed() {
        let withdrawn = request("procedural-gentle-rain", "0.9.0", 0);
        assert!(
            build_procedural_soundscape_asset(&withdrawn)
                .unwrap_err()
                .starts_with("soundscape_source_version_not_active")
        );
        let unknown = request("procedural-gentle-thunder", ACTIVE_SOURCE_VERSION, 0);
        assert_eq!(
            build_procedural_soundscape_asset(&unknown).unwrap_err(),
            "soundscape_source_version_not_found"
        );
        let oversized = SoundscapeBuildRequest {
            frame_count: MAX_BUILD_SAMPLES + 1,
            ..request("procedural-gentle-rain", ACTIVE_SOURCE_VERSION, 0)
        };
        assert_eq!(
            build_procedural_soundscape_asset(&oversized).unwrap_err(),
            "soundscape_frame_count_out_of_range"
        );
    }

    #[test]
    fn modified_manifest_fails_verification() {
        let mut outcome = build_procedural_soundscape_asset(&request(
            "procedural-gentle-wind",
            ACTIVE_SOURCE_VERSION,
            0,
        ))
        .unwrap();
        outcome.manifest.source.provenance.field_recording = true;
        assert!(!verify_soundscape_build_manifest(&outcome.manifest));
    }

    #[test]
    fn shared_fixture_matches_rust_catalogue_and_build_hashes() {
        let fixture: serde_json::Value = serde_json::from_str(include_str!(
            "../../../../tests/fixtures/soundscape_library_v1_examples.json"
        ))
        .unwrap();
        let expected_catalogue = fixture["catalogue"].as_array().unwrap();
        let catalogue = soundscape_catalogue().unwrap();
        assert_eq!(catalogue.len(), expected_catalogue.len());
        for (record, expected) in catalogue.iter().zip(expected_catalogue) {
            assert_eq!(record.source_id, expected["source_id"].as_str().unwrap());
            assert_eq!(record.version, expected["version"].as_str().unwrap());
            assert_eq!(record.seed, expected["seed"].as_u64().unwrap());
        }

        let example = &fixture["build_example"];
        let request_value = &example["request"];
        let request = SoundscapeBuildRequest {
            schema_version: request_value["schema_version"].as_str().unwrap().into(),
            source_id: request_value["source_id"].as_str().unwrap().into(),
            source_version: request_value["source_version"].as_str().unwrap().into(),
            sample_rate_hz: request_value["sample_rate_hz"].as_u64().unwrap() as u32,
            start_frame: request_value["start_frame"].as_u64().unwrap(),
            frame_count: request_value["frame_count"].as_u64().unwrap() as usize,
        };
        let outcome = build_procedural_soundscape_asset(&request).unwrap();
        assert_eq!(
            outcome.manifest.source.source_record_sha256,
            example["source_record_sha256"].as_str().unwrap()
        );
        assert_eq!(
            outcome.manifest.request_sha256,
            example["request_sha256"].as_str().unwrap()
        );
        assert_eq!(
            outcome.manifest.source_pcm_sha256,
            example["source_pcm_sha256"].as_str().unwrap()
        );
        assert_eq!(
            outcome.manifest.manifest_sha256,
            example["manifest_sha256"].as_str().unwrap()
        );
    }

    #[test]
    fn extended_release_admits_eight_hour_horizon_and_rejects_overflow() {
        let extended = extended_soundscape_catalogue().unwrap();
        assert_eq!(extended.len(), 7);
        assert!(extended.iter().all(|record| {
            record.version == EXTENDED_SOURCE_VERSION
                && record.approved_use_window_seconds == EXTENDED_USE_WINDOW_SECONDS
                && record.supersedes.as_deref() == Some(ACTIVE_SOURCE_VERSION)
        }));

        let sample_rate_hz = 48_000_u32;
        let tail_start = u64::from(EXTENDED_USE_WINDOW_SECONDS - 2) * u64::from(sample_rate_hz);
        let tail_request = SoundscapeBuildRequest {
            schema_version: SOUNDSCAPE_BUILD_SCHEMA.into(),
            source_id: "procedural-gentle-ocean".into(),
            source_version: EXTENDED_SOURCE_VERSION.into(),
            sample_rate_hz,
            start_frame: tail_start,
            frame_count: 2 * sample_rate_hz as usize,
        };
        let tail = build_procedural_soundscape_asset(&tail_request).unwrap();
        assert!(tail.manifest.passed);
        assert!(verify_soundscape_build_manifest(&tail.manifest));

        let past_end = SoundscapeBuildRequest {
            start_frame: tail_start + 1,
            ..tail_request
        };
        assert_eq!(
            build_procedural_soundscape_asset(&past_end).unwrap_err(),
            "soundscape_render_exceeds_approved_use_window"
        );
    }
}
