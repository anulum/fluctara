// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Programme Passport Contracts

//! Content-addressed programme passports and completed build manifests.
//!
//! These are declarative build records, not publication or empirical approval.
//! Validators check selected linkage, lifecycle, metadata and digest invariants.
//! Referenced bytes, licences, safety evidence, lifecycle MACs and signatures
//! require their own authority checks; this crate does not read files or verify
//! cryptographic signatures. Many nested snapshots have no standalone validator.

use std::collections::{BTreeMap, BTreeSet};

use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use thiserror::Error;

use crate::qualification::{DetachedSignature, QualificationStatus};

/// Programme passport schema identifier.
pub const PROGRAMME_PASSPORT_SCHEMA_V1: &str = "fluctara.programme-passport.v1";
/// Completed programme build-manifest schema identifier.
pub const PROGRAMME_BUILD_MANIFEST_SCHEMA_V1: &str = "fluctara.programme-build-manifest.v1";
/// Public-safe passport projection schema identifier.
pub const PROGRAMME_PASSPORT_PUBLIC_SCHEMA_V1: &str = "fluctara.programme-passport-public.v1";
/// Reproducibility receipt schema identifier.
pub const REPRODUCIBILITY_RECEIPT_SCHEMA_V1: &str = "fluctara.programme-reproducibility-receipt.v1";
/// Candidate-only state of every v1 build manifest.
pub const BUILD_STATE: &str = "candidate_not_published";
/// Narrow authority retained by every v1 build manifest.
pub const BUILD_AUTHORITY: &str = "build evidence only; not publication, sale, calibrated \
platform delivery, hearing safety, visual safety, efficacy, certification, or regulatory approval";
/// Narrow authority retained by every public-safe projection.
pub const PUBLIC_AUTHORITY: &str =
    "public-safe build facts only; not publication, safety, efficacy, or certification";

/// Build-critical release-policy gates required to pass.
pub const REQUIRED_BUILD_GATE_IDS: [&str; 16] = [
    "CHN-001", "CHN-002", "COD-001", "COD-002", "EVD-003", "LIC-001", "LIC-002", "MST-001",
    "MST-002", "MST-003", "PAS-001", "PAS-002", "PAS-003", "PAS-004", "SEC-001", "SEC-004",
];

/// Closed contract validation or digest failure.
#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum ProgrammePassportError {
    /// A schema selector is unsupported.
    #[error("unsupported programme passport schema: {0}")]
    UnsupportedSchema(String),
    /// A structural or semantic invariant failed.
    #[error("invalid programme passport contract: {0}")]
    Invalid(String),
    /// Canonical JSON serialization failed.
    #[error("programme passport serialization failed")]
    Serialization,
}

/// Catalogue lifecycle snapshot for one exact version.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ProgrammeLifecycleSnapshot {
    /// Catalogue version is a draft.
    Draft,
    /// Catalogue version is declared active; a build manifest remains candidate-only.
    Active,
    /// Catalogue version was withdrawn.
    Withdrawn,
    /// Catalogue version records a superseding lineage digest.
    Superseded,
}

/// Truthful source regeneration classification.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ReproducibilityMode {
    /// Reproduction requires equal primary and confirmation inventories.
    DeterministicRebuild,
    /// Regeneration is nondeterministic; original source custody is retained instead of claiming an
    /// identical rebuild.
    RetainedNondeterministicSource,
}

/// Role of one exact build asset.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ProgrammeAssetRole {
    /// Retained source input used to produce deliverables.
    SourceMaterial,
    /// Exact-download audio asset requiring release identity and concluded commercial rights.
    CommercialAudio,
    /// Audio preview with declared codec, sample rate, duration and channel metadata.
    PreviewAudio,
    /// Video preview with declared codec, dimensions, frame rate and visual purpose.
    PreviewVideo,
    /// Video explaining content with an explicit visual purpose.
    ExplanatoryVisualisation,
    /// Video with explicit cymatics provenance and CymaticsDemonstration visual intent.
    CymaticsVideo,
    /// Static artwork; may serve as a rhythmic-visual alternative.
    Artwork,
    /// Thumbnail image associated with the build.
    Thumbnail,
    /// Caption asset referenced by spoken-content accessibility links.
    Captions,
    /// Transcript asset referenced by spoken-content accessibility links.
    Transcript,
    /// Supporting document asset.
    Document,
}

/// Exact-download or platform-preview delivery boundary.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DeliveryClass {
    /// Declared exact downloadable bytes; not calibrated platform playback.
    ExactDownload,
    /// Platform may transcode the preview; original-byte fidelity is not promised.
    PlatformTranscodedPreview,
    /// Internal evidence asset omitted by the public projection helper.
    InternalEvidence,
}

/// Declared visual purpose of one video asset.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum VisualIntent {
    /// No visual purpose is declared; not admitted for the video roles requiring a visual intent.
    None,
    /// Visual is declared decorative and nonrhythmic.
    DecorativeNonRhythmic,
    /// Visual is declared explanatory rather than qualified rhythmic stimulation.
    ExplanatoryVisualisation,
    /// Visual is declared a cymatics demonstration with an explicit provenance class.
    CymaticsDemonstration,
    /// Rhythmic visual asset requiring declared dose evidence and a linked static alternative.
    RhythmicVisualStimulus,
}

/// Provenance class of cymatics imagery.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CymaticsSourceClass {
    /// Cymatics imagery is declared physically measured; evidence verification remains external.
    MeasuredPhysical,
    /// Cymatics imagery is declared simulated.
    Simulated,
    /// Cymatics imagery is declared an artistic render.
    ArtisticRender,
}

/// Bounded evidence-claim lifecycle snapshot.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ClaimLifecycle {
    /// Claim exists as a draft, without a supported product-use conclusion.
    Draft,
    /// Evidence support is recorded; not the ProductSupported state required for product claims.
    Supported,
    /// Claim is recorded with limited support.
    Limited,
    /// Contradictory evidence is retained for the claim.
    Contradicted,
    /// Claim has been withdrawn.
    Withdrawn,
    /// Claim validity is recorded as expired.
    Expired,
    /// Claim is classified as cultural interpretation.
    Cultural,
    /// Claim is classified as speculation.
    Speculative,
    /// Claim is classified as exploratory.
    Exploratory,
    /// Claim is classified as measured evidence; not automatically product-supported.
    Measured,
    /// Claim is classified as analysed evidence.
    Analysed,
    /// Claim is classified as replicated evidence; admission remains separate.
    Replicated,
    /// Recorded lifecycle state required, together with a complete receipt reference, for
    /// ProductClaim use.
    ProductSupported,
}

/// Declared downstream use of one passport claim reference.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ClaimIntendedUse {
    #[default]
    /// Default use is an evidence statement with no product recommendation.
    EvidenceStatement,
    /// Use as a product claim requires ProductSupported and a complete lifecycle receipt reference.
    ProductClaim,
    /// Outside current passport intended use; passport.validate rejects it.
    HealthRecommendation,
}

/// Commercial-use conclusion for one rights record.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RightsStatus {
    /// Rights record declares concluded commercial use; underlying rights evidence is external.
    ConcludedCommercialUse,
    /// Rights record declares restricted use.
    Restricted,
    /// Rights record declares expired use rights.
    Expired,
    /// Rights evidence is missing.
    Missing,
}

/// Result of one programme release-policy gate.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum BuildGateStatus {
    /// Gate is declared passing; all required build gates must carry this status.
    Pass,
    /// Gate is declared failing.
    Fail,
    /// Gate cannot yet be concluded.
    Blocked,
    /// Gate is declared inapplicable with proof; cannot replace Pass for a required build gate.
    NotApplicableWithProof,
}

/// Exact protocol package and compilation-result identity.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProtocolBuildReference {
    /// Declared protocol-package identity.
    pub package_id: String,
    /// Declared exact protocol-package version.
    pub package_version: String,
    /// Declared unprefixed lowercase SHA-256 package reference; referenced content is external.
    pub package_sha256: String,
    /// Declared digest reference for the exact compilation inputs.
    pub compilation_inputs_sha256: String,
    /// Declared digest reference for the compiled intervention IR.
    pub ir_sha256: String,
}

/// Named deterministic seed.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SeedRecord {
    /// Declared identity of a deterministic seed.
    pub seed_id: String,
    /// Declared seed-generating or seed-consuming algorithm name.
    pub algorithm: String,
    /// Unsigned seed value retained exactly with the recipe.
    pub value: u64,
}

/// Hash-bound calibration assumption.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CalibrationAssumption {
    /// Declared calibration identity; this snapshot does not resolve qualification.
    pub calibration_id: String,
    /// Declared calibrated quantity identifier.
    pub quantity_id: String,
    /// Declared unit label; unit grammar is not checked by the passport validator.
    pub unit_ucum: String,
    /// Declared calibration authority; no independent calibration decision is made here.
    pub authority: String,
    /// Declared evidence digest reference; the referenced artifact is not fetched.
    pub evidence_sha256: String,
}

/// Immutable source custody mapped to one passport asset.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SourceRecord {
    /// Declared retained-source identity.
    pub source_id: String,
    /// Declared asset identity used for build/output/source correspondence.
    pub asset_id: String,
    /// Declared source provenance category.
    pub source_class: String,
    /// Declared source-provenance evidence reference.
    pub provenance_sha256: String,
    /// Declared source-licence evidence reference.
    pub licence_evidence_sha256: String,
    /// Whether original source custody is declared retained; nondeterministic passports require at
    /// least one true value.
    pub retained: bool,
}

/// Declarative build identity without an executable command.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BuildRecipe {
    /// Declared builder identity; this recipe contains no executable command.
    pub builder_id: String,
    /// Declared exact builder version.
    pub builder_version: String,
    /// Declared source commit identity used by the build.
    pub repository_commit: String,
    /// Declared source-tree identity used by the build.
    pub repository_tree: String,
    /// Declared dependency-lock digest reference.
    pub dependency_lock_sha256: String,
    /// Declared build-environment digest reference.
    pub environment_sha256: String,
    /// Declared build-configuration digest reference.
    pub configuration_sha256: String,
    #[serde(default)]
    /// Named unsigned seed values retained with the recipe; this validator does not replay
    /// generation.
    pub seeds: Vec<SeedRecord>,
    #[serde(default)]
    /// Declared calibration assumptions and evidence references.
    pub calibrations: Vec<CalibrationAssumption>,
}

/// Exact evidence-graph claim-state snapshot.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ClaimStateReference {
    /// Declared claim identity retained in exact and public lifecycle snapshots.
    pub claim_id: String,
    /// Declared claim lifecycle state; ProductClaim requires ProductSupported.
    pub status: ClaimLifecycle,
    /// Declared source evidence-graph identity.
    pub evidence_graph_id: String,
    /// Declared exact evidence-graph revision.
    pub evidence_graph_revision: u64,
    /// Declared exact evidence-graph digest reference.
    pub evidence_graph_sha256: String,
    /// Declared claim-state object digest reference.
    pub claim_object_sha256: String,
    /// Optional declared expiry time string; elapsed validity is a consumer responsibility.
    pub expires_at: Option<String>,
    #[serde(default)]
    /// Declared evidence/product/health use; health recommendation is rejected by passport
    /// validation.
    pub intended_use: ClaimIntendedUse,
    #[serde(default)]
    /// Optional lifecycle receipt revision; revision, digest and MAC must be supplied together.
    pub claim_lifecycle_revision: Option<u64>,
    #[serde(default)]
    /// Optional lifecycle receipt digest; required with revision and MAC for a product claim.
    pub claim_lifecycle_sha256: Option<String>,
    #[serde(default)]
    /// Optional lifecycle MAC reference; presence is checked, while MAC verification is external.
    pub claim_lifecycle_mac: Option<String>,
}

/// Exact qualification-claim snapshot.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct QualificationStateReference {
    /// Declared exact qualification-series identity.
    pub qualification_id: String,
    /// Declared exact qualification version.
    pub version: u64,
    /// Declared qualification lifecycle snapshot; status admission is external.
    pub status: QualificationStatus,
    /// Declared exact qualification-claim digest reference.
    pub claim_sha256: String,
    /// Optional declared expiry time string; elapsed validity is a consumer responsibility.
    pub expires_at: Option<String>,
    #[serde(default)]
    /// Declared limitations retained in the passport/public/build evidence; entries are not
    /// interpreted here.
    pub limitations: Vec<String>,
}

/// Exact rights evidence and bounded customer-use conclusion.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RightsReference {
    /// Declared rights-record identity resolved by asset rights references.
    pub rights_id: String,
    /// Declared use-rights status; CommercialAudio needs at least one ConcludedCommercialUse
    /// reference.
    pub status: RightsStatus,
    /// Declared evidence digest reference; the referenced artifact is not fetched.
    pub evidence_sha256: String,
    /// Declared territories covered by the rights conclusion.
    pub territories: Vec<String>,
    /// Declared digest reference for permitted customer use.
    pub customer_use_policy_sha256: String,
    /// Optional declared expiry time string; elapsed validity is a consumer responsibility.
    pub expires_at: Option<String>,
}

/// Exact safety or release-policy evidence artifact.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SafetyEvidenceReference {
    /// Declared safety/release-policy identity.
    pub policy_id: String,
    /// Declared exact safety/release-policy version.
    pub policy_version: String,
    /// Declared evidence digest reference; the referenced artifact is not fetched.
    pub evidence_sha256: String,
    /// Declared policy-rule references; evidence resolution remains external.
    pub rule_ids: Vec<String>,
}

/// One expected source, deliverable or presentation artifact.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProgrammeBuildAsset {
    /// Declared asset identity used for build/output/source correspondence.
    pub asset_id: String,
    /// Declared asset purpose controlling metadata, release, cymatics and accessibility
    /// requirements.
    pub role: ProgrammeAssetRole,
    /// Nonempty relative path without slash-delimited empty, dot or parent components; no file
    /// access occurs here.
    pub filename: String,
    /// Declared media-type string; asset content is not decoded here.
    pub media_type: String,
    /// Lowercase 64-hex expected asset digest, without a prefix; bytes are not recomputed here.
    pub artifact_sha256: String,
    /// Positive expected byte count; completed outputs must match exactly.
    pub byte_length: u64,
    /// Declared exact download, transcoded preview or internal evidence boundary.
    pub delivery_class: DeliveryClass,
    #[serde(default)]
    /// References resolving to passport assets; no underlying file is opened.
    pub source_asset_ids: Vec<String>,
    /// Strictly ascending distinct rights references resolving within the passport; empty is
    /// structurally allowed except CommercialAudio needs concluded rights.
    pub rights_ids: Vec<String>,
    /// Optional codec label, required for commercial/preview audio and the declared video roles.
    pub codec: Option<String>,
    /// Optional container label, required for audio/video roles.
    pub container: Option<String>,
    /// Declared samples per second, present for audio roles; positivity is not checked by this
    /// validator.
    pub sample_rate_hz: Option<u64>,
    /// Optional declared audio bits per sample.
    pub bit_depth: Option<u64>,
    /// Declared audio frame count, present for audio roles; positivity is not checked here.
    pub frame_count: Option<u64>,
    /// Optional declared duration in nanoseconds, required for audio/video roles.
    pub duration_ns: Option<u64>,
    #[serde(default)]
    /// Declared audio channel order, nonempty for audio roles.
    pub channel_order: Vec<String>,
    /// Declared video width in pixels, present for video roles; positivity is not checked here.
    pub pixel_width: Option<u64>,
    /// Declared video height in pixels, present for video roles; positivity is not checked here.
    pub pixel_height: Option<u64>,
    /// Declared video frame-rate numerator, present for video roles.
    pub frame_rate_numerator: Option<u64>,
    /// Declared video frame-rate divisor, present for video roles; nonzero is not checked here.
    pub frame_rate_denominator: Option<u64>,
    #[serde(default)]
    /// Declared destinations; youtube requires a PlatformTranscodedPreview video. No publication is
    /// performed.
    pub publication_targets: Vec<String>,
    /// Declared visual purpose; rhythmic and cymatics roles require additional evidence links.
    pub visual_intent: VisualIntent,
    /// Present exactly for RhythmicVisualStimulus; dose qualification/content is external.
    pub visual_dose_receipt_sha256: Option<String>,
    /// Required for rhythmic visuals and must resolve to an Artwork asset when supplied.
    pub static_alternative_asset_id: Option<String>,
    /// Explicit provenance class required for CymaticsVideo.
    pub cymatics_source_class: Option<CymaticsSourceClass>,
    /// True exactly when both caption and transcript references are present.
    pub spoken_content: bool,
    /// Optional reference resolving to a Captions asset; required with transcript for
    /// spoken_content.
    pub caption_asset_id: Option<String>,
    /// Optional reference resolving to a Transcript asset; required with captions for
    /// spoken_content.
    pub transcript_asset_id: Option<String>,
    /// Present exactly for CommercialAudio, whose delivery class must be ExactDownload.
    pub release_id: Option<String>,
}

/// Immutable semantic identity of one exact programme build recipe.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProgrammePassportV1 {
    #[serde(rename = "schema")]
    /// Exact PROGRAMME_PASSPORT_SCHEMA_V1 identifier, serialized as schema.
    pub schema_id: String,
    /// Declared immutable passport identity.
    pub passport_id: String,
    /// Declared catalogue programme identity.
    pub programme_id: String,
    /// Declared exact catalogue programme version.
    pub programme_version: String,
    /// Lowercase 64-hex catalogue-content digest reference; content is not fetched.
    pub catalogue_content_sha256: String,
    /// Declared catalogue lifecycle snapshot.
    pub lifecycle: ProgrammeLifecycleSnapshot,
    /// Present exactly when lifecycle is Superseded; lineage content is resolved externally.
    pub supersedes_passport_sha256: Option<String>,
    /// Declared deterministic-rebuild or retained-source proof strategy.
    pub reproducibility_mode: ReproducibilityMode,
    /// Absent for deterministic rebuild; present for retained nondeterministic source.
    pub nondeterminism_reason: Option<String>,
    /// Declared exact package and compilation identities.
    pub protocol: ProtocolBuildReference,
    /// Declarative builder/environment/configuration/seed/calibration snapshot.
    pub recipe: BuildRecipe,
    /// Nonempty source-custody records, each resolving to a passport asset.
    pub sources: Vec<SourceRecord>,
    /// Declared mastering-plan digest reference.
    pub mastering_plan_sha256: String,
    /// Declared quality-profile digest reference.
    pub quality_profile_sha256: String,
    /// Declared release-policy digest reference.
    pub release_policy_sha256: String,
    /// Nonempty expected assets with ascending unique IDs and unique normalized filenames.
    pub assets: Vec<ProgrammeBuildAsset>,
    /// Nonempty exact claim snapshots; use and lifecycle-receipt presence constraints are checked.
    pub claim_states: Vec<ClaimStateReference>,
    /// Nonempty exact qualification snapshots; external admission verifies actual claims.
    pub qualifications: Vec<QualificationStateReference>,
    /// Nonempty rights snapshots used to resolve asset references.
    pub rights: Vec<RightsReference>,
    /// Nonempty safety/release evidence references; underlying artifacts are external.
    pub safety_evidence: Vec<SafetyEvidenceReference>,
    /// Declared accessibility-statement evidence reference.
    pub accessibility_statement_sha256: String,
    /// Declared customer-support policy reference.
    pub support_policy_sha256: String,
    /// Declared rollback-policy evidence reference.
    pub rollback_policy_sha256: String,
    #[serde(default)]
    /// Declared limitations retained in the passport/public/build evidence; entries are not
    /// interpreted here.
    pub limitations: Vec<String>,
    /// Canonical lowercase SHA-256 recomputed without schema, passport_sha256 and signature.
    pub passport_sha256: String,
    /// Optional detached signature metadata bound to the computed digest; cryptographic
    /// verification is external.
    pub signature: Option<DetachedSignature>,
}

/// Observed bytes for one expected passport asset.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BuildOutput {
    /// Declared asset identity used for build/output/source correspondence.
    pub asset_id: String,
    /// Recorded output filename, required to equal the expected asset filename in a manifest.
    pub filename: String,
    /// Recorded output digest, required to equal the expected asset digest in a manifest.
    pub artifact_sha256: String,
    /// Recorded output byte count, required to equal the expected asset byte count.
    pub byte_length: u64,
}

/// Observed deterministic rebuild or retained-source custody evidence.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReproducibilityReceipt {
    #[serde(rename = "schema")]
    /// Exact REPRODUCIBILITY_RECEIPT_SCHEMA_V1 identifier, serialized as schema.
    pub schema_id: String,
    /// Declared reproducibility strategy controlling confirmation and retained-source fields.
    pub mode: ReproducibilityMode,
    /// Declared primary asset-inventory identity; external evidence supplies its observed content.
    pub primary_inventory_sha256: String,
    /// Required equal to primary for deterministic rebuild; absent for retained nondeterministic
    /// source.
    pub confirmation_inventory_sha256: Option<String>,
    #[serde(default)]
    /// Empty for deterministic rebuild; nonempty for retained-source reproduction.
    pub retained_source_ids: Vec<String>,
    /// Canonical reproducibility receipt digest computed without schema and receipt_sha256.
    pub receipt_sha256: String,
}

/// Verified commercial-audio release receipt stored with the build.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReleaseEvidenceReference {
    /// Declared asset identity used for build/output/source correspondence.
    pub asset_id: String,
    /// Release identity that must match the CommercialAudio asset.
    pub release_id: String,
    /// Passport identity that must match the enclosing manifest's passport.
    pub passport_sha256: String,
    /// Declared release-receipt location; this structural validator does not open it.
    pub receipt_filename: String,
    /// Declared release-receipt digest reference; receipt verification occurs outside this crate.
    pub release_receipt_sha256: String,
}

/// Hash-bound result of one release-policy gate.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BuildGateResult {
    /// Release-policy gate identity, unique within the manifest; all REQUIRED_BUILD_GATE_IDS must
    /// exist.
    pub gate_id: String,
    /// Declared gate result; required IDs must be Pass, with evidence validation external.
    pub status: BuildGateStatus,
    /// Optional declared supporting artifact reference; the manifest does not fetch gate evidence.
    pub evidence_sha256: Option<String>,
    /// Optional declared reason for this gate outcome.
    pub reason_code: Option<String>,
}

/// Public-safe exact asset facts and platform limitation.
///
/// A derived snapshot with no standalone validator. Public-envelope validation
/// checks its outer digest/authority; a completed manifest additionally requires
/// equality to the projection of a validated source passport.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PublicProgrammeAsset {
    /// Declared asset identity used for build/output/source correspondence.
    pub asset_id: String,
    /// Public projection of the expected asset purpose.
    pub role: ProgrammeAssetRole,
    /// Public projection of the expected relative filename.
    pub filename: String,
    /// Declared media-type string; asset content is not decoded here.
    pub media_type: String,
    /// Public projection of the exact expected artifact digest.
    pub artifact_sha256: String,
    /// Public projection of the expected byte count.
    pub byte_length: u64,
    /// Declared exact download, transcoded preview or internal evidence boundary.
    pub delivery_class: DeliveryClass,
    /// Projected optional codec label; this public snapshot has no standalone asset validator.
    pub codec: Option<String>,
    /// Projected optional container label; source-asset metadata requirements are checked on the
    /// passport.
    pub container: Option<String>,
    /// Projected optional declared duration in nanoseconds; this snapshot does not independently
    /// enforce role metadata.
    pub duration_ns: Option<u64>,
    #[serde(default)]
    /// Projected declared audio channel order; source-asset nonempty requirements are checked on
    /// the passport.
    pub channel_order: Vec<String>,
    #[serde(default)]
    /// Projected destination labels; source validation checks youtube preview compatibility, while
    /// this snapshot performs no publication.
    pub publication_targets: Vec<String>,
    /// Declared visual purpose; rhythmic and cymatics roles require additional evidence links.
    pub visual_intent: VisualIntent,
    /// Projected optional cymatics provenance class; source-role requirements are checked on the
    /// passport.
    pub cymatics_source_class: Option<CymaticsSourceClass>,
    /// Helper sets exact_bytes_or_platform_transcoded_preview_not_calibrated_delivery.
    pub platform_boundary: String,
}

/// Public-safe claim status.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PublicClaimState {
    /// Declared claim identity retained in exact and public lifecycle snapshots.
    pub claim_id: String,
    /// Public projection of the declared claim lifecycle status.
    pub status: ClaimLifecycle,
    /// Optional declared expiry time string; elapsed validity is a consumer responsibility.
    pub expires_at: Option<String>,
    #[serde(default)]
    /// Projected intended-use snapshot; validate the source passport for product/health-use
    /// constraints.
    pub intended_use: ClaimIntendedUse,
}

/// Public-safe qualification status.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PublicQualificationState {
    /// Declared exact qualification-series identity.
    pub qualification_id: String,
    /// Declared exact qualification version.
    pub version: u64,
    /// Public projection of the declared qualification lifecycle status.
    pub status: QualificationStatus,
    /// Optional declared expiry time string; elapsed validity is a consumer responsibility.
    pub expires_at: Option<String>,
    #[serde(default)]
    /// Declared limitations retained in the passport/public/build evidence; entries are not
    /// interpreted here.
    pub limitations: Vec<String>,
}

/// Derived publication-safe projection.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProgrammePassportPublicV1 {
    #[serde(rename = "schema")]
    /// Exact PROGRAMME_PASSPORT_PUBLIC_SCHEMA_V1 identifier, serialized as schema.
    pub schema_id: String,
    /// Declared catalogue programme identity.
    pub programme_id: String,
    /// Declared exact catalogue programme version.
    pub programme_version: String,
    /// Declared catalogue lifecycle snapshot.
    pub lifecycle: ProgrammeLifecycleSnapshot,
    /// Source-passport digest reference retained in the public projection.
    pub passport_sha256: String,
    /// Projected supersession reference; lifecycle/presence consistency is checked on the source
    /// passport, not by projection.validate.
    pub supersedes_passport_sha256: Option<String>,
    /// Projected assets excluding InternalEvidence; payload files are not published by this helper.
    pub assets: Vec<PublicProgrammeAsset>,
    /// Projected claim snapshots; this projection validator checks its envelope digest/authority,
    /// not source claim-use admission.
    pub claim_states: Vec<PublicClaimState>,
    /// Projected qualification snapshots; exact claim verification is external and is not performed
    /// by projection.validate.
    pub qualifications: Vec<PublicQualificationState>,
    #[serde(default)]
    /// Declared limitations retained in the passport/public/build evidence; entries are not
    /// interpreted here.
    pub limitations: Vec<String>,
    /// Must equal PUBLIC_AUTHORITY, retaining the build-facts-only boundary.
    pub authority: String,
    /// Canonical lowercase projection digest computed without schema and public_projection_sha256.
    pub public_projection_sha256: String,
}

/// Completed build envelope binding passport, receipts and exact bytes.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProgrammeBuildManifestV1 {
    #[serde(rename = "schema")]
    /// Exact PROGRAMME_BUILD_MANIFEST_SCHEMA_V1 identifier, serialized as schema.
    pub schema_id: String,
    /// Declared completed-build identity.
    pub build_id: String,
    /// Must remain BUILD_STATE, candidate_not_published.
    pub build_state: String,
    /// Declared build completion time string; no date parsing is performed here.
    pub built_at: String,
    /// Validated passport containing all expected asset and authority groups.
    pub passport: ProgrammePassportV1,
    /// Exactly one matching output per expected asset, including filename, digest and byte count.
    pub outputs: Vec<BuildOutput>,
    /// Validated receipt with mode equal to the passport's reproduction strategy.
    pub reproducibility: ReproducibilityReceipt,
    /// Exactly one reference per CommercialAudio asset binding the declared release and passport
    /// identities.
    pub release_evidence: Vec<ReleaseEvidenceReference>,
    /// Unique gate IDs including all sixteen required IDs with Pass status; external evidence
    /// verification remains necessary.
    pub gate_results: Vec<BuildGateResult>,
    /// Validated projection required to equal project_public_passport(passport).
    pub public_projection: ProgrammePassportPublicV1,
    /// Optional prior-build digest reference; lineage content is not fetched by validation.
    pub previous_build_manifest_sha256: Option<String>,
    /// Must equal BUILD_AUTHORITY; complete build evidence grants no publication/sale/safety
    /// approval.
    pub authority: String,
    /// Canonical lowercase manifest digest recomputed without schema, build_manifest_sha256 and
    /// signature.
    pub build_manifest_sha256: String,
    /// Optional detached signature metadata bound to the computed digest; cryptographic
    /// verification is external.
    pub signature: Option<DetachedSignature>,
}

impl ProgrammeBuildAsset {
    fn validate(&self) -> Result<(), ProgrammePassportError> {
        validate_filename(&self.filename)?;
        validate_digest(&self.artifact_sha256)?;
        if self.byte_length == 0 || !ordered_unique(&self.rights_ids) {
            return invalid("asset bytes and rights must be present and ordered");
        }
        let audio = matches!(
            self.role,
            ProgrammeAssetRole::CommercialAudio | ProgrammeAssetRole::PreviewAudio
        );
        let video = matches!(
            self.role,
            ProgrammeAssetRole::PreviewVideo
                | ProgrammeAssetRole::ExplanatoryVisualisation
                | ProgrammeAssetRole::CymaticsVideo
        );
        if audio
            && (self.codec.is_none()
                || self.container.is_none()
                || self.sample_rate_hz.is_none()
                || self.frame_count.is_none()
                || self.duration_ns.is_none()
                || self.channel_order.is_empty())
        {
            return invalid("audio asset metadata is incomplete");
        }
        if video
            && (self.codec.is_none()
                || self.container.is_none()
                || self.duration_ns.is_none()
                || self.pixel_width.is_none()
                || self.pixel_height.is_none()
                || self.frame_rate_numerator.is_none()
                || self.frame_rate_denominator.is_none()
                || self.visual_intent == VisualIntent::None)
        {
            return invalid("video asset metadata is incomplete");
        }
        if self
            .publication_targets
            .iter()
            .any(|item| item == "youtube")
            && (!video || self.delivery_class != DeliveryClass::PlatformTranscodedPreview)
        {
            return invalid("YouTube target must be a platform-transcoded video preview");
        }
        if self.role == ProgrammeAssetRole::CommercialAudio
            && (self.release_id.is_none() || self.delivery_class != DeliveryClass::ExactDownload)
        {
            return invalid("commercial audio requires exact-download release evidence");
        }
        if self.role != ProgrammeAssetRole::CommercialAudio && self.release_id.is_some() {
            return invalid("release identity is reserved for commercial audio");
        }
        if self.visual_intent == VisualIntent::RhythmicVisualStimulus
            && (self.visual_dose_receipt_sha256.is_none()
                || self.static_alternative_asset_id.is_none())
        {
            return invalid("rhythmic visual stimulus lacks dose evidence or alternative");
        }
        if self.visual_intent != VisualIntent::RhythmicVisualStimulus
            && self.visual_dose_receipt_sha256.is_some()
        {
            return invalid("visual dose evidence is reserved for rhythmic stimuli");
        }
        if self.role == ProgrammeAssetRole::CymaticsVideo
            && (self.visual_intent != VisualIntent::CymaticsDemonstration
                || self.cymatics_source_class.is_none())
        {
            return invalid("cymatics video lacks exact provenance class");
        }
        if self.spoken_content
            != (self.caption_asset_id.is_some() && self.transcript_asset_id.is_some())
        {
            return invalid("spoken-content accessibility links are inconsistent");
        }
        Ok(())
    }
}

impl ProgrammePassportV1 {
    /// Check required groups, asset links, claim-use constraints and the canonical digest.
    ///
    /// This is a structural/content-identity check, not verification of external
    /// claims, rights, calibration, source custody or cryptographic signatures.
    pub fn validate(&self) -> Result<(), ProgrammePassportError> {
        if self.schema_id != PROGRAMME_PASSPORT_SCHEMA_V1 {
            return Err(ProgrammePassportError::UnsupportedSchema(
                self.schema_id.clone(),
            ));
        }
        validate_digest(&self.catalogue_content_sha256)?;
        validate_digest(&self.passport_sha256)?;
        if (self.lifecycle == ProgrammeLifecycleSnapshot::Superseded)
            != self.supersedes_passport_sha256.is_some()
        {
            return invalid("supersession lifecycle and digest must agree");
        }
        match self.reproducibility_mode {
            ReproducibilityMode::DeterministicRebuild if self.nondeterminism_reason.is_some() => {
                return invalid("deterministic passport declares nondeterminism");
            }
            ReproducibilityMode::RetainedNondeterministicSource
                if self.nondeterminism_reason.is_none()
                    || !self.sources.iter().any(|item| item.retained) =>
            {
                return invalid("non-deterministic passport lacks retained source evidence");
            }
            _ => {}
        }
        if self.assets.is_empty()
            || self.sources.is_empty()
            || self.claim_states.is_empty()
            || self.qualifications.is_empty()
            || self.rights.is_empty()
            || self.safety_evidence.is_empty()
        {
            return invalid("passport authority groups cannot be empty");
        }
        let asset_ids = ordered_ids(self.assets.iter().map(|item| item.asset_id.as_str()))?;
        let filenames: BTreeSet<_> = self.assets.iter().map(|item| &item.filename).collect();
        if filenames.len() != self.assets.len() {
            return invalid("asset filenames must be unique");
        }
        let rights_ids: BTreeSet<_> = self
            .rights
            .iter()
            .map(|item| item.rights_id.as_str())
            .collect();
        let commercial_rights: BTreeSet<_> = self
            .rights
            .iter()
            .filter(|item| item.status == RightsStatus::ConcludedCommercialUse)
            .map(|item| item.rights_id.as_str())
            .collect();
        for asset in &self.assets {
            asset.validate()?;
            if asset
                .source_asset_ids
                .iter()
                .any(|item| !asset_ids.contains(item.as_str()))
                || asset
                    .rights_ids
                    .iter()
                    .any(|item| !rights_ids.contains(item.as_str()))
            {
                return invalid("asset lineage or rights reference does not resolve");
            }
            if asset.role == ProgrammeAssetRole::CommercialAudio
                && !asset
                    .rights_ids
                    .iter()
                    .any(|item| commercial_rights.contains(item.as_str()))
            {
                return invalid("commercial audio lacks concluded commercial rights");
            }
            validate_accessibility_link(asset, &self.assets)?;
        }
        if self
            .sources
            .iter()
            .any(|item| !asset_ids.contains(item.asset_id.as_str()))
        {
            return invalid("source record does not resolve to an asset");
        }
        for claim in &self.claim_states {
            let receipt_fields = [
                claim.claim_lifecycle_revision.is_some(),
                claim.claim_lifecycle_sha256.is_some(),
                claim.claim_lifecycle_mac.is_some(),
            ];
            if receipt_fields.iter().any(|present| *present)
                != receipt_fields.iter().all(|present| *present)
            {
                return invalid("claim lifecycle receipt is incomplete");
            }
            if claim.intended_use == ClaimIntendedUse::HealthRecommendation {
                return invalid("health recommendations are outside current intended use");
            }
            if claim.intended_use == ClaimIntendedUse::ProductClaim
                && (claim.status != ClaimLifecycle::ProductSupported
                    || !receipt_fields.iter().all(|present| *present))
            {
                return invalid("product claims lack product-supported lifecycle authority");
            }
        }
        let expected = programme_passport_digest(self)?;
        if self.passport_sha256 != expected
            || self
                .signature
                .as_ref()
                .is_some_and(|signature| signature.signed_sha256 != expected)
        {
            return invalid("passport digest or signature binding is invalid");
        }
        Ok(())
    }
}

impl ReproducibilityReceipt {
    /// Validate mode semantics and the canonical receipt digest.
    pub fn validate(&self) -> Result<(), ProgrammePassportError> {
        if self.schema_id != REPRODUCIBILITY_RECEIPT_SCHEMA_V1 {
            return Err(ProgrammePassportError::UnsupportedSchema(
                self.schema_id.clone(),
            ));
        }
        match self.mode {
            ReproducibilityMode::DeterministicRebuild
                if self.confirmation_inventory_sha256.as_ref()
                    != Some(&self.primary_inventory_sha256)
                    || !self.retained_source_ids.is_empty() =>
            {
                return invalid("deterministic receipt requires identical dual inventories");
            }
            ReproducibilityMode::RetainedNondeterministicSource
                if self.confirmation_inventory_sha256.is_some()
                    || self.retained_source_ids.is_empty() =>
            {
                return invalid("retained-source receipt has inconsistent evidence");
            }
            _ => {}
        }
        if self.receipt_sha256 != reproducibility_receipt_digest(self)? {
            return invalid("reproducibility receipt digest mismatch");
        }
        Ok(())
    }
}

impl ProgrammePassportPublicV1 {
    /// Validate the public-safe projection digest and authority boundary.
    pub fn validate(&self) -> Result<(), ProgrammePassportError> {
        if self.schema_id != PROGRAMME_PASSPORT_PUBLIC_SCHEMA_V1 {
            return Err(ProgrammePassportError::UnsupportedSchema(
                self.schema_id.clone(),
            ));
        }
        if self.authority != PUBLIC_AUTHORITY
            || self.public_projection_sha256 != public_projection_digest(self)?
        {
            return invalid("public projection authority or digest mismatch");
        }
        Ok(())
    }
}

impl ProgrammeBuildManifestV1 {
    /// Check candidate-only authority, nested records, exact outputs and required gates.
    ///
    /// Output metadata must match expected assets; the validator does not read
    /// bytes, replay builds or verify the external evidence behind gate Pass labels.
    pub fn validate(&self) -> Result<(), ProgrammePassportError> {
        if self.schema_id != PROGRAMME_BUILD_MANIFEST_SCHEMA_V1 {
            return Err(ProgrammePassportError::UnsupportedSchema(
                self.schema_id.clone(),
            ));
        }
        self.passport.validate()?;
        self.reproducibility.validate()?;
        self.public_projection.validate()?;
        if self.build_state != BUILD_STATE || self.authority != BUILD_AUTHORITY {
            return invalid("build state or authority boundary is invalid");
        }
        if self.reproducibility.mode != self.passport.reproducibility_mode
            || self.public_projection != project_public_passport(&self.passport)?
        {
            return invalid("manifest reproducibility or public projection link is invalid");
        }
        let assets: BTreeMap<_, _> = self
            .passport
            .assets
            .iter()
            .map(|item| (item.asset_id.as_str(), item))
            .collect();
        if assets.len() != self.outputs.len() || !outputs_are_exact(&self.outputs, &assets) {
            return invalid("manifest outputs do not cover passport assets exactly");
        }
        let required_release: BTreeSet<_> = self
            .passport
            .assets
            .iter()
            .filter(|item| item.role == ProgrammeAssetRole::CommercialAudio)
            .map(|item| item.asset_id.as_str())
            .collect();
        let observed_release: BTreeSet<_> = self
            .release_evidence
            .iter()
            .map(|item| item.asset_id.as_str())
            .collect();
        if required_release != observed_release
            || observed_release.len() != self.release_evidence.len()
        {
            return invalid("commercial release evidence is incomplete or duplicated");
        }
        for evidence in &self.release_evidence {
            let asset = assets[evidence.asset_id.as_str()];
            if evidence.passport_sha256 != self.passport.passport_sha256
                || Some(&evidence.release_id) != asset.release_id.as_ref()
            {
                return invalid("release evidence does not bind passport and asset");
            }
        }
        let gates: BTreeMap<_, _> = self
            .gate_results
            .iter()
            .map(|item| (item.gate_id.as_str(), item.status))
            .collect();
        if gates.len() != self.gate_results.len()
            || REQUIRED_BUILD_GATE_IDS
                .iter()
                .any(|gate| gates.get(gate) != Some(&BuildGateStatus::Pass))
        {
            return invalid("required build gates are missing or non-passing");
        }
        let expected = programme_build_manifest_digest(self)?;
        if self.build_manifest_sha256 != expected
            || self
                .signature
                .as_ref()
                .is_some_and(|signature| signature.signed_sha256 != expected)
        {
            return invalid("build manifest digest or signature binding is invalid");
        }
        Ok(())
    }
}

/// Derive a bounded public projection from the supplied passport.
///
/// Omits InternalEvidence assets and exact evidence/recipe details, and sets
/// PUBLIC_AUTHORITY. It does not call passport.validate or publish anything;
/// validate the source before treating the projection as verified build facts.
///
/// ```
/// use fluctara_types::programme_passport::{
///     ProgrammePassportV1, ProgrammePassportPublicV1, project_public_passport, PUBLIC_AUTHORITY,
/// };
///
/// let json = include_str!(concat!(env!("CARGO_MANIFEST_DIR"),
///     "/../../../tests/fixtures/programme_passport_v1_examples.json"));
/// let fixture: serde_json::Value = serde_json::from_str(json)?;
/// let passport: ProgrammePassportV1 = serde_json::from_value(fixture["passport"].clone())?;
/// passport.validate()?;
/// let public: ProgrammePassportPublicV1 = project_public_passport(&passport)?;
/// public.validate()?;
/// assert_eq!(public.authority, PUBLIC_AUTHORITY);
/// # Ok::<(), Box<dyn std::error::Error>>(())
/// ```
pub fn project_public_passport(
    passport: &ProgrammePassportV1,
) -> Result<ProgrammePassportPublicV1, ProgrammePassportError> {
    let assets = passport
        .assets
        .iter()
        .filter(|item| item.delivery_class != DeliveryClass::InternalEvidence)
        .map(|item| PublicProgrammeAsset {
            asset_id: item.asset_id.clone(),
            role: item.role,
            filename: item.filename.clone(),
            media_type: item.media_type.clone(),
            artifact_sha256: item.artifact_sha256.clone(),
            byte_length: item.byte_length,
            delivery_class: item.delivery_class,
            codec: item.codec.clone(),
            container: item.container.clone(),
            duration_ns: item.duration_ns,
            channel_order: item.channel_order.clone(),
            publication_targets: item.publication_targets.clone(),
            visual_intent: item.visual_intent,
            cymatics_source_class: item.cymatics_source_class,
            platform_boundary: "exact_bytes_or_platform_transcoded_preview_not_calibrated_delivery"
                .into(),
        })
        .collect();
    let claim_states = passport
        .claim_states
        .iter()
        .map(|item| PublicClaimState {
            claim_id: item.claim_id.clone(),
            status: item.status,
            expires_at: item.expires_at.clone(),
            intended_use: item.intended_use,
        })
        .collect();
    let qualifications = passport
        .qualifications
        .iter()
        .map(|item| PublicQualificationState {
            qualification_id: item.qualification_id.clone(),
            version: item.version,
            status: item.status,
            expires_at: item.expires_at.clone(),
            limitations: item.limitations.clone(),
        })
        .collect();
    let mut projection = ProgrammePassportPublicV1 {
        schema_id: PROGRAMME_PASSPORT_PUBLIC_SCHEMA_V1.into(),
        programme_id: passport.programme_id.clone(),
        programme_version: passport.programme_version.clone(),
        lifecycle: passport.lifecycle,
        passport_sha256: passport.passport_sha256.clone(),
        supersedes_passport_sha256: passport.supersedes_passport_sha256.clone(),
        assets,
        claim_states,
        qualifications,
        limitations: passport.limitations.clone(),
        authority: PUBLIC_AUTHORITY.into(),
        public_projection_sha256: String::new(),
    };
    projection.public_projection_sha256 = public_projection_digest(&projection)?;
    Ok(projection)
}

/// Return the canonical passport-body SHA-256 without auth wrappers.
pub fn programme_passport_digest(
    value: &ProgrammePassportV1,
) -> Result<String, ProgrammePassportError> {
    digest_without_keys(value, &["schema", "passport_sha256", "signature"])
}

/// Return the canonical reproducibility-receipt SHA-256.
pub fn reproducibility_receipt_digest(
    value: &ReproducibilityReceipt,
) -> Result<String, ProgrammePassportError> {
    digest_without_keys(value, &["schema", "receipt_sha256"])
}

/// Return the canonical public-projection SHA-256.
pub fn public_projection_digest(
    value: &ProgrammePassportPublicV1,
) -> Result<String, ProgrammePassportError> {
    digest_without_keys(value, &["schema", "public_projection_sha256"])
}

/// Return the canonical completed-manifest SHA-256 without auth wrappers.
pub fn programme_build_manifest_digest(
    value: &ProgrammeBuildManifestV1,
) -> Result<String, ProgrammePassportError> {
    digest_without_keys(value, &["schema", "build_manifest_sha256", "signature"])
}

fn outputs_are_exact(
    outputs: &[BuildOutput],
    assets: &BTreeMap<&str, &ProgrammeBuildAsset>,
) -> bool {
    let mut seen = BTreeSet::new();
    outputs.iter().all(|output| {
        let Some(asset) = assets.get(output.asset_id.as_str()) else {
            return false;
        };
        seen.insert(output.asset_id.as_str())
            && output.filename == asset.filename
            && output.artifact_sha256 == asset.artifact_sha256
            && output.byte_length == asset.byte_length
    }) && seen.len() == assets.len()
}

fn validate_accessibility_link(
    asset: &ProgrammeBuildAsset,
    assets: &[ProgrammeBuildAsset],
) -> Result<(), ProgrammePassportError> {
    for (target, role) in [
        (
            asset.static_alternative_asset_id.as_ref(),
            ProgrammeAssetRole::Artwork,
        ),
        (
            asset.caption_asset_id.as_ref(),
            ProgrammeAssetRole::Captions,
        ),
        (
            asset.transcript_asset_id.as_ref(),
            ProgrammeAssetRole::Transcript,
        ),
    ] {
        if target.is_some_and(|id| {
            !assets
                .iter()
                .any(|candidate| candidate.asset_id == *id && candidate.role == role)
        }) {
            return invalid("audiovisual accessibility link has the wrong role");
        }
    }
    Ok(())
}

fn ordered_ids<'a>(
    values: impl Iterator<Item = &'a str>,
) -> Result<BTreeSet<&'a str>, ProgrammePassportError> {
    let collected: Vec<_> = values.collect();
    if !collected.windows(2).all(|pair| pair[0] < pair[1]) {
        return invalid("asset identifiers must be unique and ascending");
    }
    Ok(collected.into_iter().collect())
}

fn ordered_unique(values: &[String]) -> bool {
    values.windows(2).all(|pair| pair[0] < pair[1])
}

fn validate_filename(value: &str) -> Result<(), ProgrammePassportError> {
    if value.is_empty()
        || value.starts_with('/')
        || value.starts_with("./")
        || value
            .split('/')
            .any(|part| part.is_empty() || part == "." || part == "..")
    {
        return invalid("artifact filename is not a safe normalized relative path");
    }
    Ok(())
}

fn validate_digest(value: &str) -> Result<(), ProgrammePassportError> {
    if value.len() != 64
        || !value
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
    {
        return invalid("expected a lowercase SHA-256 digest");
    }
    Ok(())
}

fn digest_without_keys<T: Serialize>(
    value: &T,
    excluded: &[&str],
) -> Result<String, ProgrammePassportError> {
    let mut value =
        serde_json::to_value(value).map_err(|_| ProgrammePassportError::Serialization)?;
    let Value::Object(ref mut object) = value else {
        return Err(ProgrammePassportError::Serialization);
    };
    for key in excluded {
        object.remove(*key);
    }
    let canonical = canonical_value(value);
    let bytes =
        serde_json::to_vec(&canonical).map_err(|_| ProgrammePassportError::Serialization)?;
    Ok(hex::encode(Sha256::digest(bytes)))
}

fn canonical_value(value: Value) -> Value {
    match value {
        Value::Object(object) => {
            let ordered: BTreeMap<_, _> = object
                .into_iter()
                .map(|(key, value)| (key, canonical_value(value)))
                .collect();
            Value::Object(ordered.into_iter().collect())
        }
        Value::Array(values) => Value::Array(values.into_iter().map(canonical_value).collect()),
        other => other,
    }
}

fn invalid<T>(message: &str) -> Result<T, ProgrammePassportError> {
    Err(ProgrammePassportError::Invalid(message.into()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shared_python_fixture_validates_and_detects_tamper() {
        let fixture =
            include_str!("../../../../tests/fixtures/programme_passport_v1_examples.json");
        let value: Value = serde_json::from_str(fixture).expect("fixture JSON");
        let passport: ProgrammePassportV1 =
            serde_json::from_value(value["passport"].clone()).expect("passport fixture");
        let receipt: ReproducibilityReceipt =
            serde_json::from_value(value["reproducibility"].clone()).expect("receipt fixture");
        let projection: ProgrammePassportPublicV1 =
            serde_json::from_value(value["public_projection"].clone()).expect("projection fixture");
        let manifest: ProgrammeBuildManifestV1 =
            serde_json::from_value(value["manifest"].clone()).expect("manifest fixture");
        passport.validate().expect("valid passport");
        receipt.validate().expect("valid reproducibility receipt");
        projection.validate().expect("valid public projection");
        manifest.validate().expect("valid manifest");
        assert_eq!(project_public_passport(&passport).unwrap(), projection);

        let mut tampered = passport;
        tampered.assets[0].byte_length += 1;
        assert!(tampered.validate().is_err());
    }
}
