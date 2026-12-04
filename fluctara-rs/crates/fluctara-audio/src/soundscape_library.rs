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

use crate::grain_library::{
    GRAIN_LIBRARY_CREST_AUTHORITY, GrainLibrary, GrainLibraryCrest, MAX_ADMITTED_CREST_LINEAR,
    MAX_CLIP_PEAK, TARGET_CLIP_RMS,
};
use crate::granular::GrainSchedule;
use crate::soundscape::{
    BED_TO_CARRIER_RATIO_STEP_DB, EnvironmentalKind, EnvironmentalSource, GRANULAR_SOURCE_VERSION,
    GranularSourceSpec, PROCEDURAL_SOURCE_VERSION, REFERENCE_BED_TO_CARRIER_RATIO_DB,
    canonical_sha256, render_environmental, samples_sha256,
};

/// Versioned catalogue contract.
pub const SOUNDSCAPE_LIBRARY_SCHEMA: &str = "fluctara.soundscape-library.v1";
/// Versioned bounded build request.
pub const SOUNDSCAPE_BUILD_SCHEMA: &str = "fluctara.soundscape-build.v1";
/// Versioned Rust render manifest.
pub const SOUNDSCAPE_BUILD_MANIFEST_SCHEMA: &str = "fluctara.soundscape-build-manifest.v1";
/// Immutable first-party catalogue release.
pub const SOUNDSCAPE_LIBRARY_VERSION: &str = "2026.07.30";
/// Active procedural source release (`1.0.0`, untouched by granular catalogue additions).
pub const ACTIVE_SOURCE_VERSION: &str = "1.0.0";
/// Extended 8-hour procedural source release for continuous long-horizon sessions.
pub const EXTENDED_SOURCE_VERSION: &str = "1.1.0";
/// Granular recorded-material catalogue release (`2.0.0`, distinct from procedural `1.0.0` / `1.1.0`).
pub const GRANULAR_CATALOGUE_VERSION: &str = "2.0.0";
/// Approved 8-hour continuous timeline window in seconds for extended releases.
pub const EXTENDED_USE_WINDOW_SECONDS: u32 = 28_800;
/// Reference overlap factor for granular catalogue sources.
pub const GRANULAR_REFERENCE_OVERLAP: usize = 16;
/// Reference grain duration in milliseconds for droplet/water textures (rain, stream).
pub const GRANULAR_SHORT_GRAIN_MS: u32 = 1_200;
/// Reference grain duration in milliseconds for swell/ambient textures (forest, ocean, wind, fire, night).
pub const GRANULAR_LONG_GRAIN_MS: u32 = 1_500;

const MAX_BUILD_SAMPLES: usize = 2_000_000;
const MAX_IDENTIFIER_BYTES: usize = 128;
const APPROVED_USE_WINDOW_SECONDS: u32 = 1_800;
const REPETITION_BLOCK_SECONDS: u32 = 1;
const MAX_GENTLE_ADJACENT_DELTA_LINEAR: f64 = 0.5;

/// Truthful source category for governed soundscape records.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SoundscapeSourceClass {
    /// Repository-owned synthetic procedural material, without a natural-capture claim.
    ProceduralSynthetic,
    /// Stateless granular rendering over a pinned library of recorded field material.
    GranularRecorded,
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
    /// Catalogue entry whose algorithm and schedule are defined, awaiting a pinned licensed library.
    PendingMaterial,
}

/// Reference granular lattice parameters declared on a granular catalogue source.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct GranularScheduleProfile {
    /// Target grain duration in milliseconds (`1,200` ms rain/stream; `1,500` ms others).
    pub grain_duration_ms: u32,
    /// Simultaneous overlapping grains (`16` in the reference configuration).
    pub overlap: usize,
    /// Sample rates the granular source serves (`44,100` and `48,000` Hz).
    pub supported_sample_rates_hz: Vec<u32>,
}

impl GranularScheduleProfile {
    /// Compute the exact grain length in frames rounded up to a whole number of hops.
    ///
    /// # Errors
    /// Rejects unsupported sample rates or invalid overlap/duration parameters.
    pub fn grain_frames_for(&self, sample_rate_hz: u32) -> Result<usize, String> {
        if !self.supported_sample_rates_hz.contains(&sample_rate_hz) {
            return Err("granular_sample_rate_not_supported".into());
        }
        if self.grain_duration_ms == 0 || self.overlap == 0 {
            return Err("invalid_granular_schedule_profile".into());
        }
        let requested = ((u64::from(self.grain_duration_ms) * u64::from(sample_rate_hz) + 500)
            / 1_000)
            .max(1) as usize;
        let hop = requested.div_ceil(self.overlap).max(1);
        let grain_frames = hop
            .checked_mul(self.overlap)
            .ok_or_else(|| "granular_schedule_overflow".to_string())?;
        GrainSchedule::new(grain_frames, self.overlap)?;
        Ok(grain_frames)
    }

    /// Return the nominal grain onset rate in hertz (`overlap / grain_seconds`).
    pub fn grain_rate_hz(&self) -> f64 {
        if self.grain_duration_ms == 0 {
            return 0.0;
        }
        self.overlap as f64 / (f64::from(self.grain_duration_ms) / 1_000.0)
    }
}

/// Published reference level, crest, and balance contract metadata for a catalogue source.
///
/// Exact integer units (`millionths`, `millidb`) keep canonical source-record hashing
/// deterministic and preserve `Eq` on [`SoundscapeSourceVersion`].
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SoundscapeLevelProfile {
    /// Declared library normalisation RMS in millionths of full scale (`20_000` = `0.02`).
    pub target_clip_rms_millionths: u32,
    /// Largest admitted clip peak in millionths of full scale (`980_000` = `0.98`).
    pub max_clip_peak_millionths: u32,
    /// Largest admitted clip crest factor in millidecibels (`33_804` ≈ `33.804` dB).
    pub max_admitted_crest_millidb: i32,
    /// Reference bed-to-carrier RMS balance target in decibels (`-13`).
    pub reference_bed_to_carrier_ratio_db: i32,
    /// Balance ladder step size in decibels (`3`).
    pub ratio_step_db: u32,
    /// Quietest balance ladder step in decibels (`-22`).
    pub ratio_min_db: i32,
    /// Loudest balance ladder step in decibels (`-7`).
    pub ratio_max_db: i32,
    /// Published library material crest in millidecibels once a verified library is bound.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub published_material_crest_millidb: Option<i32>,
    /// Pinned payload SHA-256 once a verified library is bound.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub library_samples_sha256: Option<String>,
    /// Explicit authority boundary preventing statistical crest values from replacing safety bounds.
    pub crest_authority: String,
}

impl SoundscapeLevelProfile {
    /// Return the target normalisation RMS in linear units.
    pub fn target_clip_rms_linear(&self) -> f64 {
        f64::from(self.target_clip_rms_millionths) / 1_000_000.0
    }

    /// Return the largest admitted clip peak in linear units.
    pub fn max_clip_peak_linear(&self) -> f64 {
        f64::from(self.max_clip_peak_millionths) / 1_000_000.0
    }

    /// Return the published material crest factor in decibels, if bound to a verified library.
    pub fn published_material_crest_db(&self) -> Option<f64> {
        self.published_material_crest_millidb
            .map(|millidb| f64::from(millidb) / 1_000.0)
    }
}

/// Verified granular catalogue record bound to one in-memory [`GrainLibrary`].
#[derive(Debug, Clone, PartialEq)]
pub struct BoundGranularSource {
    /// Catalogue source identity with published material crest and library digest populated.
    pub record: SoundscapeSourceVersion,
    /// Mixer-ready [`EnvironmentalSource`] referencing the verified library digest and schedule.
    pub mixer_source: EnvironmentalSource,
    /// Published material and measured crest summary from the verified library.
    pub crest: GrainLibraryCrest,
    /// Sample rate bound from the verified library.
    pub sample_rate_hz: u32,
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
    /// Reference granular lattice schedule; present only on granular catalogue entries.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub granular_schedule: Option<GranularScheduleProfile>,
    /// Published reference level, crest, and ratio balance metadata; present on granular entries.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub level_profile: Option<SoundscapeLevelProfile>,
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

const GRANULAR_SOURCE_SPECS: [(EnvironmentalKind, &str, &str, u64, u32, &str, &str); 7] = [
    (
        EnvironmentalKind::Rain,
        "granular-gentle-rain",
        "Gentle granular rain",
        0x6A4A_0001,
        GRANULAR_SHORT_GRAIN_MS,
        "recorded rain droplets on fixed grain lattice",
        "steady masking",
    ),
    (
        EnvironmentalKind::Forest,
        "granular-gentle-forest",
        "Gentle granular forest ambience",
        0x6A4A_0002,
        GRANULAR_LONG_GRAIN_MS,
        "recorded forest canopy texture on fixed grain lattice",
        "low-distraction ambience",
    ),
    (
        EnvironmentalKind::Stream,
        "granular-gentle-stream",
        "Gentle granular stream",
        0x6A4A_0003,
        GRANULAR_SHORT_GRAIN_MS,
        "recorded stream flow on fixed grain lattice",
        "steady masking",
    ),
    (
        EnvironmentalKind::Ocean,
        "granular-gentle-ocean",
        "Gentle granular ocean swell",
        0x6A4A_0004,
        GRANULAR_LONG_GRAIN_MS,
        "recorded ocean swell on fixed grain lattice",
        "low-distraction ambience",
    ),
    (
        EnvironmentalKind::Wind,
        "granular-gentle-wind",
        "Gentle granular wind",
        0x6A4A_0005,
        GRANULAR_LONG_GRAIN_MS,
        "recorded wind ambience on fixed grain lattice",
        "steady masking",
    ),
    (
        EnvironmentalKind::Fire,
        "granular-gentle-fire",
        "Gentle granular hearth",
        0x6A4A_0006,
        GRANULAR_LONG_GRAIN_MS,
        "recorded hearth texture on fixed grain lattice",
        "optional ambience",
    ),
    (
        EnvironmentalKind::Night,
        "granular-gentle-night",
        "Gentle granular night ambience",
        0x6A4A_0007,
        GRANULAR_LONG_GRAIN_MS,
        "recorded night ambience on fixed grain lattice",
        "optional ambience",
    ),
];

/// Return the seven granular catalogue source records (`2.0.0`).
///
/// Granular records leave procedural `0.9.0`, `1.0.0`, and `1.1.0` entries untouched.
/// Every record starts in [`SoundscapeLifecycle::PendingMaterial`] so production
/// builders and HTTP transport fail closed until licensed, owner-auditioned grain
/// libraries are pinned to each texture.
///
/// # Errors
/// Propagates canonical source-record serialization failures.
pub fn granular_soundscape_catalogue() -> Result<Vec<SoundscapeSourceVersion>, String> {
    let max_admitted_crest_millidb =
        (20.0 * MAX_ADMITTED_CREST_LINEAR.log10() * 1_000.0).round() as i32;
    GRANULAR_SOURCE_SPECS
        .into_iter()
        .map(
            |(kind, id, title, seed, grain_ms, texture, suggested_use)| {
                let mut record = SoundscapeSourceVersion {
                    schema_version: SOUNDSCAPE_LIBRARY_SCHEMA.into(),
                    library_version: SOUNDSCAPE_LIBRARY_VERSION.into(),
                    source_id: id.into(),
                    version: GRANULAR_CATALOGUE_VERSION.into(),
                    lifecycle: SoundscapeLifecycle::PendingMaterial,
                    supersedes: None,
                    superseded_by: None,
                    kind,
                    title: title.into(),
                    provenance: SoundscapeProvenance {
                        creator: "FLUCTARA stateless granular ambient engine".into(),
                        rights_basis: "pending_owner_approved_cc0_or_public_domain_library".into(),
                        source_class: SoundscapeSourceClass::GranularRecorded,
                        third_party_assets: true,
                        field_recording: true,
                        capture_location: None,
                        microphone: None,
                        recording_context:
                            "stateless_granular_overlap_over_pinned_field_recording_library_pending_material"
                                .into(),
                    },
                    generator_algorithm: GRANULAR_SOURCE_VERSION.into(),
                    seed,
                    edits: vec![
                        "clip_rms_normalised_to_0_02_linear".into(),
                        "stateless_sine_window_overlap_16".into(),
                        "no_post_render_limiter".into(),
                    ],
                    source_channels: 1,
                    minimum_sample_rate_hz: 44_100,
                    maximum_sample_rate_hz: 48_000,
                    approved_use_window_seconds: APPROVED_USE_WINDOW_SECONDS,
                    loop_start_frame: None,
                    loop_end_frame: None,
                    loop_strategy: "absolute_frame_grain_lattice_without_loop".into(),
                    safety: SoundscapeSafetyLabels {
                        sudden_thunder: false,
                        alarms: false,
                        voices: false,
                        wildlife_distress: false,
                        startling_events: false,
                        transient_profile: if kind == EnvironmentalKind::Fire {
                            "recorded_hearth_micro_transients_capped_by_clip_crest"
                        } else {
                            "recorded_ambience_capped_by_clip_crest"
                        }
                        .into(),
                    },
                    accessibility: SoundscapeAccessibility {
                        contains_speech: false,
                        contains_music: false,
                        contains_distress_cues: false,
                        texture: texture.into(),
                        suggested_use: suggested_use.into(),
                    },
                    codec_variants: vec![
                        "wav_pcm_s16le".into(),
                        "wav_pcm_s24le".into(),
                        "wav_ieee_float32le".into(),
                    ],
                    granular_schedule: Some(GranularScheduleProfile {
                        grain_duration_ms: grain_ms,
                        overlap: GRANULAR_REFERENCE_OVERLAP,
                        supported_sample_rates_hz: vec![44_100, 48_000],
                    }),
                    level_profile: Some(SoundscapeLevelProfile {
                        target_clip_rms_millionths: (TARGET_CLIP_RMS * 1_000_000.0).round() as u32,
                        max_clip_peak_millionths: (MAX_CLIP_PEAK * 1_000_000.0).round() as u32,
                        max_admitted_crest_millidb,
                        reference_bed_to_carrier_ratio_db: REFERENCE_BED_TO_CARRIER_RATIO_DB as i32,
                        ratio_step_db: BED_TO_CARRIER_RATIO_STEP_DB as u32,
                        ratio_min_db: -22,
                        ratio_max_db: -7,
                        published_material_crest_millidb: None,
                        library_samples_sha256: None,
                        crest_authority:
                            "pending_verified_material_library_not_session_peak_bound".into(),
                    }),
                    source_record_sha256: String::new(),
                };
                record.source_record_sha256 = source_record_digest(&record)?;
                Ok(record)
            },
        )
        .collect()
}

/// Bind a granular catalogue record to one verified in-memory [`GrainLibrary`].
///
/// Re-verifies the library payload, computes the exact hop-aligned grain length for
/// the library's sample rate, publishes the library's material crest on the returned
/// record copy, and builds the mixer-ready [`EnvironmentalSource`]. Does not alter
/// the immutable catalogue or change `lifecycle`.
///
/// # Errors
/// Rejects non-granular records, invalid libraries, unsupported sample rates, or
/// libraries whose clips are all shorter than one scheduled grain.
pub fn bind_granular_catalogue_source(
    record: &SoundscapeSourceVersion,
    library: &GrainLibrary,
) -> Result<BoundGranularSource, String> {
    if record.provenance.source_class != SoundscapeSourceClass::GranularRecorded
        || record.generator_algorithm != GRANULAR_SOURCE_VERSION
    {
        return Err("catalogue_record_is_not_granular".into());
    }
    library
        .verify()
        .map_err(|err| format!("granular_library_invalid:{err}"))?;
    let schedule_profile = record
        .granular_schedule
        .as_ref()
        .ok_or_else(|| "granular_schedule_profile_missing".to_string())?;
    let sample_rate_hz = library.manifest.sample_rate_hz;
    let grain_frames = schedule_profile.grain_frames_for(sample_rate_hz)?;
    let extents = library.extents();
    crate::granular::admissible_offsets(&extents, grain_frames)
        .map_err(|err| format!("granular_library_too_short:{err}"))?;
    let crest = library.crest();
    let mut bound_record = record.clone();
    if let Some(level) = bound_record.level_profile.as_mut() {
        level.target_clip_rms_millionths =
            (crest.target_clip_rms_linear * 1_000_000.0).round() as u32;
        level.published_material_crest_millidb =
            Some((crest.material_crest_factor_db * 1_000.0).round() as i32);
        level.library_samples_sha256 = Some(library.manifest.samples_sha256.clone());
        level.crest_authority = GRAIN_LIBRARY_CREST_AUTHORITY.into();
    }
    bound_record.source_record_sha256.clear();
    bound_record.source_record_sha256 = source_record_digest(&bound_record)?;
    let mixer_source = EnvironmentalSource {
        kind: record.kind,
        source_id: record.source_id.clone(),
        source_version: GRANULAR_SOURCE_VERSION.into(),
        seed: record.seed,
        granular: Some(GranularSourceSpec {
            library_id: library.manifest.library_id.clone(),
            library_version: library.manifest.library_version.clone(),
            library_samples_sha256: library.manifest.samples_sha256.clone(),
            grain_frames,
            overlap: schedule_profile.overlap,
        }),
    };
    Ok(BoundGranularSource {
        record: bound_record,
        mixer_source,
        crest,
        sample_rate_hz,
    })
}

/// Return one exact source version without silently following supersession.
/// Lookup may return a withdrawn or pending-material release for inspection; it does not grant build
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
    if version == GRANULAR_CATALOGUE_VERSION {
        return granular_soundscape_catalogue()?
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
        granular_schedule: None,
        level_profile: None,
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

    #[test]
    fn granular_catalogue_entries_leave_1_0_0_untouched_and_fail_closed_until_material_is_active() {
        // 0.9.0 and 1.0.0 procedural catalogue stays exact 8 items, untouched.
        let procedural = soundscape_catalogue().unwrap();
        assert_eq!(procedural.len(), 8);
        assert!(
            procedural
                .iter()
                .all(|r| r.granular_schedule.is_none() && r.level_profile.is_none())
        );

        let granular = granular_soundscape_catalogue().unwrap();
        assert_eq!(granular.len(), 7);
        for record in &granular {
            assert_eq!(record.version, GRANULAR_CATALOGUE_VERSION);
            assert_eq!(record.lifecycle, SoundscapeLifecycle::PendingMaterial);
            assert_eq!(
                record.provenance.source_class,
                SoundscapeSourceClass::GranularRecorded
            );
            assert!(record.provenance.field_recording);
            assert_eq!(record.generator_algorithm, GRANULAR_SOURCE_VERSION);
            let schedule = record.granular_schedule.as_ref().expect("schedule");
            assert_eq!(schedule.overlap, GRANULAR_REFERENCE_OVERLAP);
            assert!(schedule.grain_rate_hz() < crate::granular::ROUGHNESS_BAND_HZ.0);
            let frames_48k = schedule.grain_frames_for(48_000).expect("48k frames");
            assert_eq!(frames_48k % GRANULAR_REFERENCE_OVERLAP, 0);
            let level = record.level_profile.as_ref().expect("level profile");
            assert_eq!(level.reference_bed_to_carrier_ratio_db, -13);
            assert_eq!(level.published_material_crest_millidb, None);
            assert_eq!(level.library_samples_sha256, None);
            assert!((level.target_clip_rms_linear() - TARGET_CLIP_RMS).abs() < 1e-12);
            assert!((level.max_clip_peak_linear() - MAX_CLIP_PEAK).abs() < 1e-12);
            assert_eq!(
                get_soundscape_source(&record.source_id, GRANULAR_CATALOGUE_VERSION).unwrap(),
                *record
            );
        }

        // Procedural asset builder refuses pending_material granular sources fail-closed.
        let build_req = SoundscapeBuildRequest {
            schema_version: SOUNDSCAPE_BUILD_SCHEMA.into(),
            source_id: "granular-gentle-rain".into(),
            source_version: GRANULAR_CATALOGUE_VERSION.into(),
            sample_rate_hz: 48_000,
            start_frame: 0,
            frame_count: 48_000,
        };
        assert_eq!(
            build_procedural_soundscape_asset(&build_req).unwrap_err(),
            "soundscape_source_version_not_active:pendingmaterial"
        );

        // Binding a verified grain library publishes material crest without mutating lifecycle.
        let samples: Vec<f32> = (0..64_000)
            .map(|i| (0.02 * 2.0_f64.sqrt() * (i as f64 * 0.05).sin()) as f32)
            .collect();
        let payload: Vec<u8> = samples.iter().flat_map(|s| s.to_le_bytes()).collect();
        let digest = {
            use sha2::{Digest, Sha256};
            let mut h = Sha256::new();
            h.update(&payload);
            hex::encode(h.finalize())
        };
        let peak = f64::from(samples.iter().fold(0.0_f32, |a, s| a.max(s.abs())));
        let lib = GrainLibrary {
            manifest: crate::grain_library::GrainLibraryManifest {
                library_id: "rain-window".into(),
                library_version: "2026.12.03".into(),
                sample_rate_hz: 48_000,
                target_clip_rms: TARGET_CLIP_RMS,
                samples_sha256: digest.clone(),
                total_frames: samples.len(),
                clips: vec![crate::grain_library::GrainClipRecord {
                    clip_id: "000".into(),
                    source_name: "rain.wav".into(),
                    extent: crate::granular::GrainClipExtent {
                        start_frame: 0,
                        frame_count: samples.len(),
                    },
                    peak,
                }],
            },
            samples,
        };
        let rain_record = get_soundscape_source("granular-gentle-rain", GRANULAR_CATALOGUE_VERSION)
            .expect("rain record");
        let bound = bind_granular_catalogue_source(&rain_record, &lib).expect("bind");
        assert_eq!(bound.record.lifecycle, SoundscapeLifecycle::PendingMaterial);
        let bound_level = bound.record.level_profile.as_ref().unwrap();
        assert_eq!(
            bound_level.library_samples_sha256.as_deref(),
            Some(digest.as_str())
        );
        assert!(bound_level.published_material_crest_db().unwrap() > 2.5);
        assert_eq!(bound.mixer_source.source_version, GRANULAR_SOURCE_VERSION);
        assert_eq!(
            bound.mixer_source.granular.as_ref().unwrap().grain_frames,
            57_600
        );

        // Procedural catalogue records cannot be bound as granular.
        let proc_rain = get_soundscape_source("procedural-gentle-rain", ACTIVE_SOURCE_VERSION)
            .expect("proc rain");
        assert_eq!(
            bind_granular_catalogue_source(&proc_rain, &lib).unwrap_err(),
            "catalogue_record_is_not_granular"
        );
    }
}
