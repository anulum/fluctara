// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Protocol Package Contracts

//! Versioned, content-addressed protocol package and compilation contracts.
//!
//! A package contains a validated intervention-IR template. Adaptation rules
//! can change only named scalar segment targets inside existing safety limits;
//! they cannot alter routes, policies, limits, topology, fallback, or stop
//! behavior. Runtime capability and qualification remain separate inputs.

use std::collections::HashSet;

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use thiserror::Error;

use crate::actuation::{DeliveryMode, InterventionIr};
use crate::capability::CapabilityDescriptor;
use crate::qualification::{DetachedSignature, QualificationClaim};

/// Legacy protocol package schema identifier.
pub const PROTOCOL_PACKAGE_SCHEMA_V0: &str = "fluctara.protocol-package.v0";
/// Current protocol package schema identifier.
pub const PROTOCOL_PACKAGE_SCHEMA_V1: &str = "fluctara.protocol-package.v1";
/// Complete compilation request schema identifier.
pub const PROTOCOL_COMPILATION_REQUEST_SCHEMA_V1: &str = "fluctara.protocol-compilation-request.v1";
/// Deterministic compilation result schema identifier.
pub const PROTOCOL_COMPILATION_RESULT_SCHEMA_V1: &str = "fluctara.protocol-compilation-result.v1";

const MAX_GOALS: usize = 32;
const MAX_INPUTS: usize = 128;
const MAX_MEASURES: usize = 128;
const MAX_ADAPTATIONS: usize = 256;
const MAX_ASSETS: usize = 256;
const MAX_BINDINGS: usize = 256;
const MAX_PROPOSALS: usize = 256;
const MAX_CHANNELS: usize = 256;
const MAX_SEGMENTS: usize = 4_096;

/// Structural or content-identity failure at the package boundary.
#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum ProtocolPackageError {
    /// A schema identifier does not match the requested operation.
    #[error("unsupported protocol package schema: {0}")]
    UnsupportedSchema(String),
    /// A bounded package invariant failed.
    #[error("invalid protocol package: {0}")]
    Invalid(String),
    /// Canonical JSON serialization failed.
    #[error("protocol package serialization failed")]
    Serialization,
}

/// Strongest evidence vocabulary a package may support.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceCeiling {
    Exploratory,
    Feasibility,
    WellnessSupport,
    ClinicalResearch,
}

/// Provenance of a bounded scalar proposal.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ProposalSource {
    Profile,
    Context,
    Operator,
    Generative,
}

/// Content-addressed package asset.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProtocolAsset {
    pub asset_id: String,
    pub media_type: String,
    pub sha256: String,
    pub size_bytes: u64,
}

/// Named scalar target admitted by the deterministic compiler.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct AdaptationRule {
    pub adaptation_id: String,
    pub channel_id: String,
    pub segment_id: String,
    pub quantity_id: String,
    pub unit_ucum: String,
    pub minimum: f64,
    pub maximum: f64,
}

/// Fail-closed behavior when compilation cannot proceed.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FallbackMode {
    Reject,
}

/// Package fallback policy.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FallbackPolicy {
    pub mode: FallbackMode,
    pub reason_code: String,
}

/// Mandatory stop behavior inherited by every compilation.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct StopPolicy {
    pub stop_together: bool,
    pub maximum_latency_ns: u64,
    pub acknowledgement_required: bool,
    pub on_acknowledgement_timeout: String,
}

/// Exact IR-channel to discovered-capability binding.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CapabilityBinding {
    pub ir_channel_id: String,
    pub capability_channel_id: String,
}

/// Exact runtime and qualification compatibility requirements.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProtocolCompatibility {
    pub device_id: String,
    pub descriptor_revision: u64,
    pub firmware_version: String,
    pub application_id: String,
    pub application_version: String,
    pub operating_system: String,
    pub operating_system_version: String,
    #[serde(default)]
    pub allow_limited_qualification: bool,
    pub bindings: Vec<CapabilityBinding>,
}

/// Reproducible compiler identity and resource ceilings.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProtocolCompilerConfig {
    pub compiler_id: String,
    pub compiler_version: String,
    pub canonicalization: String,
    pub max_channels: usize,
    pub max_segments: usize,
    pub max_assets: usize,
    pub max_proposals: usize,
}

/// Shared body of legacy and current package versions.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProtocolPackageBody {
    pub package_id: String,
    pub version: String,
    pub goals: Vec<String>,
    #[serde(default)]
    pub input_ids: Vec<String>,
    #[serde(default)]
    pub measure_ids: Vec<String>,
    pub ir_template: InterventionIr,
    #[serde(default)]
    pub allowed_adaptations: Vec<AdaptationRule>,
    pub fallback: FallbackPolicy,
    pub stop: StopPolicy,
    #[serde(default)]
    pub assets: Vec<ProtocolAsset>,
    pub evidence_ceiling: EvidenceCeiling,
    pub compatibility: ProtocolCompatibility,
    pub compiler: ProtocolCompilerConfig,
}

/// Unsigned legacy package accepted only by the migration boundary.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct LegacyProtocolPackageV0 {
    #[serde(rename = "schema")]
    pub schema_id: String,
    #[serde(flatten)]
    pub body: ProtocolPackageBody,
}

/// Content-addressed current protocol package.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProtocolPackageV1 {
    #[serde(rename = "schema")]
    pub schema_id: String,
    #[serde(flatten)]
    pub body: ProtocolPackageBody,
    pub package_sha256: String,
    pub signature: Option<DetachedSignature>,
}

/// One scalar proposal for a predeclared adaptation.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct AdaptationProposal {
    pub adaptation_id: String,
    pub value: f64,
    pub source: ProposalSource,
}

/// Complete deterministic compiler input.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProtocolCompilationRequest {
    #[serde(rename = "schema")]
    pub schema_id: String,
    pub package: ProtocolPackageV1,
    pub profile_sha256: String,
    pub context_sha256: String,
    pub compile_at: String,
    pub capability: CapabilityDescriptor,
    pub qualification: QualificationClaim,
    #[serde(default)]
    pub proposals: Vec<AdaptationProposal>,
}

/// Auditable scalar change applied without changing constraints.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct AppliedAdaptation {
    pub adaptation_id: String,
    pub source: ProposalSource,
    pub previous_value: f64,
    pub applied_value: f64,
}

/// Deterministic compiled IR and exact input/output digests.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProtocolCompilationResult {
    #[serde(rename = "schema")]
    pub schema_id: String,
    pub package_sha256: String,
    pub inputs_sha256: String,
    pub ir_sha256: String,
    #[serde(default)]
    pub applied_adaptations: Vec<AppliedAdaptation>,
    pub ir: InterventionIr,
}

impl ProtocolPackageBody {
    fn validate(&self) -> Result<(), ProtocolPackageError> {
        if !nonempty(&self.package_id)
            || !nonempty(&self.version)
            || self.goals.is_empty()
            || self.goals.len() > MAX_GOALS
            || self.input_ids.len() > MAX_INPUTS
            || self.measure_ids.len() > MAX_MEASURES
            || !unique_sorted(&self.goals)
            || !unique_sorted(&self.input_ids)
            || !unique_sorted(&self.measure_ids)
        {
            return invalid("package identity and identifier tuples are invalid");
        }
        self.ir_template
            .validate()
            .map_err(|error| ProtocolPackageError::Invalid(error.to_string()))?;
        self.validate_compiler_resources()?;
        self.validate_assets()?;
        self.validate_bindings()?;
        self.validate_adaptations()?;
        if !nonempty(&self.fallback.reason_code)
            || !self.stop.stop_together
            || self.stop.maximum_latency_ns == 0
            || !self.stop.acknowledgement_required
            || self.stop.on_acknowledgement_timeout != "quarantine"
        {
            return invalid("fallback and stop policies must fail closed");
        }
        Ok(())
    }

    fn validate_compiler_resources(&self) -> Result<(), ProtocolPackageError> {
        let config = &self.compiler;
        let segment_count: usize = self
            .ir_template
            .channels
            .iter()
            .map(|channel| channel.segments.len())
            .sum();
        if !nonempty(&config.compiler_id)
            || !nonempty(&config.compiler_version)
            || config.canonicalization != "json-sorted-utf8"
            || config.max_channels == 0
            || config.max_channels > MAX_CHANNELS
            || config.max_segments == 0
            || config.max_segments > MAX_SEGMENTS
            || config.max_assets > MAX_ASSETS
            || config.max_proposals > MAX_PROPOSALS
            || self.ir_template.channels.len() > config.max_channels
            || segment_count > config.max_segments
            || self.assets.len() > config.max_assets
        {
            return invalid("compiler identity or resource ceilings are invalid");
        }
        Ok(())
    }

    fn validate_assets(&self) -> Result<(), ProtocolPackageError> {
        if self.assets.len() > MAX_ASSETS
            || !unique(self.assets.iter().map(|asset| asset.asset_id.as_str()))
            || self.assets.iter().any(|asset| {
                !nonempty(&asset.asset_id)
                    || !nonempty(&asset.media_type)
                    || !is_sha256(&asset.sha256)
            })
        {
            return invalid("assets require unique ids and lowercase SHA-256 digests");
        }
        Ok(())
    }

    fn validate_bindings(&self) -> Result<(), ProtocolPackageError> {
        let compatibility = &self.compatibility;
        let required = [
            &compatibility.device_id,
            &compatibility.firmware_version,
            &compatibility.application_id,
            &compatibility.application_version,
            &compatibility.operating_system,
            &compatibility.operating_system_version,
        ];
        if compatibility.descriptor_revision == 0
            || compatibility.bindings.len() > MAX_BINDINGS
            || required.iter().any(|value| !nonempty(value))
            || !unique(
                compatibility
                    .bindings
                    .iter()
                    .map(|binding| binding.ir_channel_id.as_str()),
            )
            || !unique(
                compatibility
                    .bindings
                    .iter()
                    .map(|binding| binding.capability_channel_id.as_str()),
            )
        {
            return invalid("compatibility requirements or bindings are invalid");
        }
        let live: HashSet<&str> = self
            .ir_template
            .channels
            .iter()
            .filter(|channel| channel.delivery_mode == DeliveryMode::LiveOutput)
            .map(|channel| channel.channel_id.as_str())
            .collect();
        let bound: HashSet<&str> = compatibility
            .bindings
            .iter()
            .map(|binding| binding.ir_channel_id.as_str())
            .collect();
        if live != bound {
            return invalid("bindings must cover every live IR channel exactly");
        }
        Ok(())
    }

    fn validate_adaptations(&self) -> Result<(), ProtocolPackageError> {
        if self.allowed_adaptations.len() > MAX_ADAPTATIONS
            || !unique(
                self.allowed_adaptations
                    .iter()
                    .map(|rule| rule.adaptation_id.as_str()),
            )
        {
            return invalid("adaptation ids must be unique and bounded");
        }
        for rule in &self.allowed_adaptations {
            if !rule.minimum.is_finite() || !rule.maximum.is_finite() || rule.maximum < rule.minimum
            {
                return invalid("adaptation bounds must be finite and ordered");
            }
            let Some(channel) = self
                .ir_template
                .channels
                .iter()
                .find(|channel| channel.channel_id == rule.channel_id)
            else {
                return invalid("adaptation references an unknown channel");
            };
            let Some(segment) = channel
                .segments
                .iter()
                .find(|segment| segment.segment_id == rule.segment_id)
            else {
                return invalid("adaptation references an unknown segment");
            };
            let matches_segment = segment.quantity_id == rule.quantity_id
                && segment.target.unit_ucum == rule.unit_ucum;
            let bounded = channel.limits.iter().any(|limit| {
                limit.quantity_id == rule.quantity_id
                    && limit.unit_ucum == rule.unit_ucum
                    && limit.minimum.is_none_or(|minimum| rule.minimum >= minimum)
                    && limit.maximum.is_none_or(|maximum| rule.maximum <= maximum)
            });
            if !matches_segment || !bounded {
                return invalid("adaptation must match a segment inside one safety limit");
            }
        }
        Ok(())
    }
}

impl LegacyProtocolPackageV0 {
    /// Validate the legacy package body before deterministic migration.
    pub fn validate(&self) -> Result<(), ProtocolPackageError> {
        if self.schema_id != PROTOCOL_PACKAGE_SCHEMA_V0 {
            return Err(ProtocolPackageError::UnsupportedSchema(
                self.schema_id.clone(),
            ));
        }
        self.body.validate()
    }
}

impl ProtocolPackageV1 {
    /// Validate structure, resources, content identity, and signature binding.
    pub fn validate(&self) -> Result<(), ProtocolPackageError> {
        if self.schema_id != PROTOCOL_PACKAGE_SCHEMA_V1 {
            return Err(ProtocolPackageError::UnsupportedSchema(
                self.schema_id.clone(),
            ));
        }
        self.body.validate()?;
        if self.package_sha256 != protocol_package_digest(&self.body)? {
            return invalid("package_sha256 does not authenticate the package body");
        }
        if let Some(signature) = &self.signature
            && (signature.algorithm != "ed25519"
                || signature.signed_sha256 != self.package_sha256
                || !is_sha256(&signature.signed_sha256))
        {
            return invalid("signature metadata must bind package_sha256");
        }
        Ok(())
    }
}

impl ProtocolCompilationRequest {
    /// Validate the complete deterministic input and bounded proposal set.
    pub fn validate(&self) -> Result<(), ProtocolPackageError> {
        if self.schema_id != PROTOCOL_COMPILATION_REQUEST_SCHEMA_V1 {
            return Err(ProtocolPackageError::UnsupportedSchema(
                self.schema_id.clone(),
            ));
        }
        self.package.validate()?;
        self.capability
            .validate()
            .map_err(|error| ProtocolPackageError::Invalid(error.to_string()))?;
        self.qualification
            .validate()
            .map_err(|error| ProtocolPackageError::Invalid(error.to_string()))?;
        if !is_sha256(&self.profile_sha256)
            || !is_sha256(&self.context_sha256)
            || !nonempty(&self.compile_at)
            || self.proposals.len() > self.package.body.compiler.max_proposals
            || !unique(
                self.proposals
                    .iter()
                    .map(|proposal| proposal.adaptation_id.as_str()),
            )
            || self
                .proposals
                .iter()
                .any(|proposal| !proposal.value.is_finite())
        {
            return invalid("compilation digests, time, or proposals are invalid");
        }
        Ok(())
    }

    /// Return the canonical SHA-256 identity of the complete compiler input.
    pub fn inputs_sha256(&self) -> Result<String, ProtocolPackageError> {
        canonical_digest(self)
    }
}

impl ProtocolCompilationResult {
    /// Validate result digests, schema, applied values, and output IR.
    pub fn validate(&self) -> Result<(), ProtocolPackageError> {
        if self.schema_id != PROTOCOL_COMPILATION_RESULT_SCHEMA_V1 {
            return Err(ProtocolPackageError::UnsupportedSchema(
                self.schema_id.clone(),
            ));
        }
        if !is_sha256(&self.package_sha256)
            || !is_sha256(&self.inputs_sha256)
            || !is_sha256(&self.ir_sha256)
            || self
                .applied_adaptations
                .iter()
                .any(|item| !item.previous_value.is_finite() || !item.applied_value.is_finite())
        {
            return invalid("compilation result digests or adaptations are invalid");
        }
        self.ir
            .validate()
            .map_err(|error| ProtocolPackageError::Invalid(error.to_string()))
    }
}

/// Deterministically upgrade v0 into an unsigned content-addressed v1 package.
pub fn migrate_protocol_package_v0(
    package: LegacyProtocolPackageV0,
) -> Result<ProtocolPackageV1, ProtocolPackageError> {
    package.validate()?;
    let package_sha256 = protocol_package_digest(&package.body)?;
    Ok(ProtocolPackageV1 {
        schema_id: PROTOCOL_PACKAGE_SCHEMA_V1.into(),
        body: package.body,
        package_sha256,
        signature: None,
    })
}

/// Project v1 back to its semantically equivalent unsigned legacy body.
pub fn rollback_protocol_package_v1(
    package: ProtocolPackageV1,
) -> Result<LegacyProtocolPackageV0, ProtocolPackageError> {
    package.validate()?;
    Ok(LegacyProtocolPackageV0 {
        schema_id: PROTOCOL_PACKAGE_SCHEMA_V0.into(),
        body: package.body,
    })
}

/// Return the canonical SHA-256 identity of one package body.
pub fn protocol_package_digest(body: &ProtocolPackageBody) -> Result<String, ProtocolPackageError> {
    canonical_digest(body)
}

fn canonical_digest<T: Serialize>(value: &T) -> Result<String, ProtocolPackageError> {
    let canonical_value =
        serde_json::to_value(value).map_err(|_| ProtocolPackageError::Serialization)?;
    let bytes =
        serde_json::to_vec(&canonical_value).map_err(|_| ProtocolPackageError::Serialization)?;
    Ok(format!("{:x}", Sha256::digest(bytes)))
}

fn invalid<T>(message: &str) -> Result<T, ProtocolPackageError> {
    Err(ProtocolPackageError::Invalid(message.into()))
}

fn nonempty(value: &str) -> bool {
    !value.trim().is_empty()
}

fn is_sha256(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
}

fn unique_sorted(values: &[String]) -> bool {
    values.windows(2).all(|pair| pair[0] < pair[1])
}

fn unique<'a>(mut values: impl Iterator<Item = &'a str>) -> bool {
    let mut seen = HashSet::new();
    values.all(|value| seen.insert(value))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture() -> serde_json::Value {
        serde_json::from_str(include_str!(
            "../../../../tests/fixtures/protocol_package_v1_examples.json"
        ))
        .unwrap()
    }

    #[test]
    fn shared_fixture_matches_content_identity_and_migration() {
        let fixture = fixture();
        let package: ProtocolPackageV1 =
            serde_json::from_value(fixture["package_v1"].clone()).unwrap();
        package.validate().unwrap();
        assert_eq!(
            protocol_package_digest(&package.body).unwrap(),
            "88e7bd723bbbd29b5dee4fc4bcad6077f44a9ce79a374f226d1f8a10c3f21708"
        );

        let legacy: LegacyProtocolPackageV0 =
            serde_json::from_value(fixture["legacy_v0"].clone()).unwrap();
        let migrated = migrate_protocol_package_v0(legacy.clone()).unwrap();
        assert_eq!(migrated, package);
        assert_eq!(rollback_protocol_package_v1(migrated).unwrap(), legacy);
    }

    #[test]
    fn request_digest_is_stable_and_resource_guards_fail_closed() {
        let fixture = fixture();
        let mut request = fixture["request"].clone();
        request["package"] = fixture["package_v1"].clone();
        request["capability"] = fixture["capability"].clone();
        request["qualification"] = fixture["qualification"].clone();
        let request: ProtocolCompilationRequest = serde_json::from_value(request).unwrap();
        request.validate().unwrap();
        assert_eq!(
            request.inputs_sha256().unwrap(),
            "6d5c0f50a9fd89fbb0cbb1f7632d5dd6da8c9f9333ad85e596fe9b6273d63091"
        );

        let mut unsafe_package: ProtocolPackageV1 =
            serde_json::from_value(fixture["package_v1"].clone()).unwrap();
        unsafe_package.body.allowed_adaptations[0].maximum = 0.05;
        assert!(unsafe_package.validate().is_err());
    }

    #[test]
    fn generative_is_only_proposal_provenance() {
        let source: ProposalSource = serde_json::from_str("\"generative\"").unwrap();
        assert_eq!(source, ProposalSource::Generative);
        assert!(serde_json::from_str::<ProposalSource>("\"replace_constraints\"").is_err());
    }

    #[test]
    fn non_actuating_artifact_requires_no_capability_binding() {
        let mut fixture = fixture()["legacy_v0"].clone();
        let channel = &mut fixture["ir_template"]["channels"][0];
        channel["delivery_mode"] = serde_json::json!("non_actuating_artifact");
        channel["qualification_state"] = serde_json::json!("unqualified_output");
        channel["route"] = serde_json::Value::Null;
        channel["command_ttl_ns"] = serde_json::Value::Null;
        fixture["compatibility"]["bindings"] = serde_json::json!([]);
        let legacy: LegacyProtocolPackageV0 = serde_json::from_value(fixture).unwrap();
        let package = migrate_protocol_package_v0(legacy).unwrap();
        package.validate().unwrap();
        assert!(package.body.compatibility.bindings.is_empty());
    }
}
