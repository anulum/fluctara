// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Programme Passport Contracts

//! Content-addressed programme passports and completed build manifests.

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
    Draft,
    Active,
    Withdrawn,
    Superseded,
}

/// Truthful source regeneration classification.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ReproducibilityMode {
    DeterministicRebuild,
    RetainedNondeterministicSource,
}

/// Role of one exact build asset.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ProgrammeAssetRole {
    SourceMaterial,
    CommercialAudio,
    PreviewAudio,
    PreviewVideo,
    ExplanatoryVisualisation,
    CymaticsVideo,
    Artwork,
    Thumbnail,
    Captions,
    Transcript,
    Document,
}

/// Exact-download or platform-preview delivery boundary.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DeliveryClass {
    ExactDownload,
    PlatformTranscodedPreview,
    InternalEvidence,
}

/// Declared visual purpose of one video asset.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum VisualIntent {
    None,
    DecorativeNonRhythmic,
    ExplanatoryVisualisation,
    CymaticsDemonstration,
    RhythmicVisualStimulus,
}

/// Provenance class of cymatics imagery.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CymaticsSourceClass {
    MeasuredPhysical,
    Simulated,
    ArtisticRender,
}

/// Bounded evidence-claim lifecycle snapshot.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ClaimLifecycle {
    Draft,
    Supported,
    Limited,
    Contradicted,
    Withdrawn,
    Expired,
    Cultural,
    Speculative,
    Exploratory,
    Measured,
    Analysed,
    Replicated,
    ProductSupported,
}

/// Declared downstream use of one passport claim reference.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ClaimIntendedUse {
    #[default]
    EvidenceStatement,
    ProductClaim,
    HealthRecommendation,
}

/// Commercial-use conclusion for one rights record.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RightsStatus {
    ConcludedCommercialUse,
    Restricted,
    Expired,
    Missing,
}

/// Result of one programme release-policy gate.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum BuildGateStatus {
    Pass,
    Fail,
    Blocked,
    NotApplicableWithProof,
}

/// Exact protocol package and compilation-result identity.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProtocolBuildReference {
    pub package_id: String,
    pub package_version: String,
    pub package_sha256: String,
    pub compilation_inputs_sha256: String,
    pub ir_sha256: String,
}

/// Named deterministic seed.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SeedRecord {
    pub seed_id: String,
    pub algorithm: String,
    pub value: u64,
}

/// Hash-bound calibration assumption.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CalibrationAssumption {
    pub calibration_id: String,
    pub quantity_id: String,
    pub unit_ucum: String,
    pub authority: String,
    pub evidence_sha256: String,
}

/// Immutable source custody mapped to one passport asset.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SourceRecord {
    pub source_id: String,
    pub asset_id: String,
    pub source_class: String,
    pub provenance_sha256: String,
    pub licence_evidence_sha256: String,
    pub retained: bool,
}

/// Declarative build identity without an executable command.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BuildRecipe {
    pub builder_id: String,
    pub builder_version: String,
    pub repository_commit: String,
    pub repository_tree: String,
    pub dependency_lock_sha256: String,
    pub environment_sha256: String,
    pub configuration_sha256: String,
    #[serde(default)]
    pub seeds: Vec<SeedRecord>,
    #[serde(default)]
    pub calibrations: Vec<CalibrationAssumption>,
}

/// Exact evidence-graph claim-state snapshot.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ClaimStateReference {
    pub claim_id: String,
    pub status: ClaimLifecycle,
    pub evidence_graph_id: String,
    pub evidence_graph_revision: u64,
    pub evidence_graph_sha256: String,
    pub claim_object_sha256: String,
    pub expires_at: Option<String>,
    #[serde(default)]
    pub intended_use: ClaimIntendedUse,
    #[serde(default)]
    pub claim_lifecycle_revision: Option<u64>,
    #[serde(default)]
    pub claim_lifecycle_sha256: Option<String>,
    #[serde(default)]
    pub claim_lifecycle_mac: Option<String>,
}

/// Exact qualification-claim snapshot.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct QualificationStateReference {
    pub qualification_id: String,
    pub version: u64,
    pub status: QualificationStatus,
    pub claim_sha256: String,
    pub expires_at: Option<String>,
    #[serde(default)]
    pub limitations: Vec<String>,
}

/// Exact rights evidence and bounded customer-use conclusion.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RightsReference {
    pub rights_id: String,
    pub status: RightsStatus,
    pub evidence_sha256: String,
    pub territories: Vec<String>,
    pub customer_use_policy_sha256: String,
    pub expires_at: Option<String>,
}

/// Exact safety or release-policy evidence artifact.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SafetyEvidenceReference {
    pub policy_id: String,
    pub policy_version: String,
    pub evidence_sha256: String,
    pub rule_ids: Vec<String>,
}

/// One expected source, deliverable or presentation artifact.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProgrammeBuildAsset {
    pub asset_id: String,
    pub role: ProgrammeAssetRole,
    pub filename: String,
    pub media_type: String,
    pub artifact_sha256: String,
    pub byte_length: u64,
    pub delivery_class: DeliveryClass,
    #[serde(default)]
    pub source_asset_ids: Vec<String>,
    pub rights_ids: Vec<String>,
    pub codec: Option<String>,
    pub container: Option<String>,
    pub sample_rate_hz: Option<u64>,
    pub bit_depth: Option<u64>,
    pub frame_count: Option<u64>,
    pub duration_ns: Option<u64>,
    #[serde(default)]
    pub channel_order: Vec<String>,
    pub pixel_width: Option<u64>,
    pub pixel_height: Option<u64>,
    pub frame_rate_numerator: Option<u64>,
    pub frame_rate_denominator: Option<u64>,
    #[serde(default)]
    pub publication_targets: Vec<String>,
    pub visual_intent: VisualIntent,
    pub visual_dose_receipt_sha256: Option<String>,
    pub static_alternative_asset_id: Option<String>,
    pub cymatics_source_class: Option<CymaticsSourceClass>,
    pub spoken_content: bool,
    pub caption_asset_id: Option<String>,
    pub transcript_asset_id: Option<String>,
    pub release_id: Option<String>,
}

/// Immutable semantic identity of one exact programme build recipe.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProgrammePassportV1 {
    #[serde(rename = "schema")]
    pub schema_id: String,
    pub passport_id: String,
    pub programme_id: String,
    pub programme_version: String,
    pub catalogue_content_sha256: String,
    pub lifecycle: ProgrammeLifecycleSnapshot,
    pub supersedes_passport_sha256: Option<String>,
    pub reproducibility_mode: ReproducibilityMode,
    pub nondeterminism_reason: Option<String>,
    pub protocol: ProtocolBuildReference,
    pub recipe: BuildRecipe,
    pub sources: Vec<SourceRecord>,
    pub mastering_plan_sha256: String,
    pub quality_profile_sha256: String,
    pub release_policy_sha256: String,
    pub assets: Vec<ProgrammeBuildAsset>,
    pub claim_states: Vec<ClaimStateReference>,
    pub qualifications: Vec<QualificationStateReference>,
    pub rights: Vec<RightsReference>,
    pub safety_evidence: Vec<SafetyEvidenceReference>,
    pub accessibility_statement_sha256: String,
    pub support_policy_sha256: String,
    pub rollback_policy_sha256: String,
    #[serde(default)]
    pub limitations: Vec<String>,
    pub passport_sha256: String,
    pub signature: Option<DetachedSignature>,
}

/// Observed bytes for one expected passport asset.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BuildOutput {
    pub asset_id: String,
    pub filename: String,
    pub artifact_sha256: String,
    pub byte_length: u64,
}

/// Observed deterministic rebuild or retained-source custody evidence.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReproducibilityReceipt {
    #[serde(rename = "schema")]
    pub schema_id: String,
    pub mode: ReproducibilityMode,
    pub primary_inventory_sha256: String,
    pub confirmation_inventory_sha256: Option<String>,
    #[serde(default)]
    pub retained_source_ids: Vec<String>,
    pub receipt_sha256: String,
}

/// Verified commercial-audio release receipt stored with the build.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReleaseEvidenceReference {
    pub asset_id: String,
    pub release_id: String,
    pub passport_sha256: String,
    pub receipt_filename: String,
    pub release_receipt_sha256: String,
}

/// Hash-bound result of one release-policy gate.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BuildGateResult {
    pub gate_id: String,
    pub status: BuildGateStatus,
    pub evidence_sha256: Option<String>,
    pub reason_code: Option<String>,
}

/// Public-safe exact asset facts and platform limitation.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PublicProgrammeAsset {
    pub asset_id: String,
    pub role: ProgrammeAssetRole,
    pub filename: String,
    pub media_type: String,
    pub artifact_sha256: String,
    pub byte_length: u64,
    pub delivery_class: DeliveryClass,
    pub codec: Option<String>,
    pub container: Option<String>,
    pub duration_ns: Option<u64>,
    #[serde(default)]
    pub channel_order: Vec<String>,
    #[serde(default)]
    pub publication_targets: Vec<String>,
    pub visual_intent: VisualIntent,
    pub cymatics_source_class: Option<CymaticsSourceClass>,
    pub platform_boundary: String,
}

/// Public-safe claim status.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PublicClaimState {
    pub claim_id: String,
    pub status: ClaimLifecycle,
    pub expires_at: Option<String>,
    #[serde(default)]
    pub intended_use: ClaimIntendedUse,
}

/// Public-safe qualification status.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PublicQualificationState {
    pub qualification_id: String,
    pub version: u64,
    pub status: QualificationStatus,
    pub expires_at: Option<String>,
    #[serde(default)]
    pub limitations: Vec<String>,
}

/// Derived publication-safe projection.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProgrammePassportPublicV1 {
    #[serde(rename = "schema")]
    pub schema_id: String,
    pub programme_id: String,
    pub programme_version: String,
    pub lifecycle: ProgrammeLifecycleSnapshot,
    pub passport_sha256: String,
    pub supersedes_passport_sha256: Option<String>,
    pub assets: Vec<PublicProgrammeAsset>,
    pub claim_states: Vec<PublicClaimState>,
    pub qualifications: Vec<PublicQualificationState>,
    #[serde(default)]
    pub limitations: Vec<String>,
    pub authority: String,
    pub public_projection_sha256: String,
}

/// Completed build envelope binding passport, receipts and exact bytes.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProgrammeBuildManifestV1 {
    #[serde(rename = "schema")]
    pub schema_id: String,
    pub build_id: String,
    pub build_state: String,
    pub built_at: String,
    pub passport: ProgrammePassportV1,
    pub outputs: Vec<BuildOutput>,
    pub reproducibility: ReproducibilityReceipt,
    pub release_evidence: Vec<ReleaseEvidenceReference>,
    pub gate_results: Vec<BuildGateResult>,
    pub public_projection: ProgrammePassportPublicV1,
    pub previous_build_manifest_sha256: Option<String>,
    pub authority: String,
    pub build_manifest_sha256: String,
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
    /// Validate every passport invariant and its canonical digest.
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
    /// Validate the complete build envelope and every semantic link.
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

/// Derive the public-safe projection from a verified passport.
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
    Ok(format!("{:x}", Sha256::digest(bytes)))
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
