// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Qualification Registry Contracts

//! Versioned device, measure, actuator, and setup qualification contracts.
//!
//! A discovered or connected device is not qualified. Qualification applies
//! only to the exact hardware, software, site, protocol, measure, and actuator
//! tuple carried by a claim, with immutable evidence and status history.

use std::collections::HashSet;

use serde::{Deserialize, Serialize};
use thiserror::Error;

/// Qualification claim schema identifier.
pub const QUALIFICATION_CLAIM_SCHEMA_V1: &str = "fluctara.qualification-claim.v1";
/// Qualification audit-event schema identifier.
pub const QUALIFICATION_AUDIT_SCHEMA_V1: &str = "fluctara.qualification-audit.v1";

/// Structural qualification contract failure.
#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum QualificationError {
    /// A schema identifier does not match the supported version.
    #[error("unsupported qualification schema: {0}")]
    UnsupportedSchema(String),
    /// A cross-reference or bounded-vocabulary invariant failed.
    #[error("invalid qualification contract: {0}")]
    Invalid(String),
}

/// Lifecycle status of one exact qualification tuple.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum QualificationStatus {
    /// Claim prepared without a completed qualification decision.
    Draft,
    /// Claim awaiting review of the exact target/evidence tuple.
    UnderReview,
    /// A qualification decision is recorded for this exact tuple; connectivity alone cannot
    /// establish it.
    Qualified,
    /// Qualification recorded with explicit limitations.
    Limited,
    /// Previously admitted use is temporarily suspended.
    Suspended,
    /// Qualification request was rejected.
    Rejected,
    /// Previously granted qualification was withdrawn.
    Revoked,
    /// Recorded qualification validity has elapsed.
    Expired,
}

/// Purpose of a retained evidence artifact.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceKind {
    /// Artifact documenting calibration of the target.
    Calibration,
    /// Retained data used in evaluating the target.
    Dataset,
    /// Artifact checking implementation against its declared specification.
    Verification,
    /// Artifact assessing the target against its intended use.
    Validation,
    /// Retained unfavorable outcome rather than omitted evidence.
    NegativeResult,
    /// Negative evidence carrying an explicit adverse-event severity.
    AdverseEvent,
    /// Positive evidence resolving one or more other retained evidence IDs.
    CorrectiveAction,
}

/// Direction of one evidence result.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceResult {
    /// The producer reports a favorable result; not an independent validation verdict.
    Positive,
    /// The producer reports an unfavorable result.
    Negative,
    /// The evidence does not establish a positive or negative result.
    Inconclusive,
}

/// Bounded adverse-event severity.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum AdverseSeverity {
    /// Adverse severity has not been specified.
    Unspecified,
    /// Producer-assigned mild adverse-event category.
    Mild,
    /// Producer-assigned moderate adverse-event category.
    Moderate,
    /// Producer-assigned severe adverse-event category.
    Severe,
    /// Producer indicates that urgent help is suggested; not an automated diagnosis.
    UrgentHelpSuggested,
}

/// Detached Ed25519 provenance metadata intended to bind an artifact digest.
///
/// Structural validation checks algorithm/digest metadata; it does not verify
/// signature bytes, decode the public key or establish signer trust.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DetachedSignature {
    /// Declared signature algorithm; claim validation accepts only ed25519.
    pub algorithm: String,
    /// Identifier for resolving the signing key; this crate does not perform key lookup.
    pub key_id: String,
    /// Base64 public-key metadata; this structural validator does not decode or verify it.
    pub public_key_b64: String,
    /// Base64 detached signature metadata; cryptographic verification is external to this crate.
    pub signature_b64: String,
    /// Lowercase 64-hex artifact digest bound by signature metadata.
    pub signed_sha256: String,
}

/// Exact hardware, software, site, protocol, and signal/output tuple.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct QualificationTarget {
    /// Nonblank identifier of the exact hardware device.
    pub device_id: String,
    /// Nonblank exact firmware version covered by the claim.
    pub firmware_version: String,
    /// Nonblank operating-system identity covered by the claim.
    pub operating_system: String,
    /// Nonblank exact operating-system version covered by the claim.
    pub operating_system_version: String,
    /// Nonblank application identity covered by the claim.
    pub application_id: String,
    /// Nonblank exact application version covered by the claim.
    pub application_version: String,
    /// Nonempty ascending, duplicate-free site identifiers; individual text is not separately
    /// validated.
    pub site_ids: Vec<String>,
    /// Nonblank identifier of the protocol covered by the claim.
    pub protocol_id: String,
    /// Nonblank exact protocol version covered by the claim.
    pub protocol_version: String,
    #[serde(default)]
    /// Ascending, duplicate-free measurement identifiers; at least one measure or actuator is
    /// required.
    pub measure_ids: Vec<String>,
    #[serde(default)]
    /// Ascending, duplicate-free actuator identifiers; at least one measure or actuator is
    /// required.
    pub actuator_ids: Vec<String>,
}

/// Immutable positive, negative, adverse, or corrective artifact.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct QualificationEvidence {
    /// Nonblank evidence identifier, unique within its claim.
    pub evidence_id: String,
    /// Evidence purpose, which constrains result, severity and corrective references.
    pub kind: EvidenceKind,
    /// Reported result category; adverse events require Negative and corrective actions require
    /// Positive.
    pub result: EvidenceResult,
    /// Lowercase 64-hex digest of the retained artifact; content is not recomputed here.
    pub artifact_sha256: String,
    /// Producer-supplied observation time string; this validator does not parse dates.
    pub observed_at: String,
    /// Optional producer-supplied expiry string; None declares no endpoint, not perpetual
    /// qualification.
    pub expires_at: Option<String>,
    /// Optional dataset reference associated with this evidence.
    pub dataset_id: Option<String>,
    /// Optional calibration reference associated with this evidence.
    pub calibration_id: Option<String>,
    /// Required for adverse events; permitted on corrective actions; rejected on other kinds.
    pub severity: Option<AdverseSeverity>,
    #[serde(default)]
    /// Ascending unique IDs of retained evidence; no self-reference and every ID must exist in the
    /// claim.
    pub resolves_evidence_ids: Vec<String>,
    /// Optional signature metadata bound to the artifact digest; no cryptographic proof is
    /// evaluated here.
    pub signature: Option<DetachedSignature>,
    /// Optional provenance URI; this crate neither fetches nor validates the destination.
    pub source_uri: Option<String>,
    /// Optional producer annotation preserved with the evidence.
    pub notes: Option<String>,
}

/// One immutable owner-scoped qualification version.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct QualificationClaim {
    /// Exact QUALIFICATION_CLAIM_SCHEMA_V1 wire identifier.
    pub schema: String,
    /// Nonblank identifier of the qualification series.
    pub qualification_id: String,
    /// Positive version number of this immutable claim.
    pub version: u64,
    /// Exact hardware/software/site/protocol/measurement/actuation tuple; no discovery shortcut.
    pub target: QualificationTarget,
    /// Declared lifecycle decision; structural validity alone does not confer qualification.
    pub status: QualificationStatus,
    #[serde(default)]
    /// Retained artifacts with unique identifiers and valid corrective references.
    pub evidence: Vec<QualificationEvidence>,
    #[serde(default)]
    /// Strictly ascending, duplicate-free limitation strings; individual strings are not
    /// interpreted.
    pub limitations: Vec<String>,
    /// Optional producer-supplied expiry string; None declares no endpoint, not perpetual
    /// qualification.
    pub expires_at: Option<String>,
    /// Producer-supplied creation time; chronological validity is not checked.
    pub created_at: String,
    /// Nonblank identifier of the claim operator.
    pub operator_id: String,
    /// Optional lowercase 64-hex prior-claim digest; linkage is not fetched or recomputed.
    pub previous_claim_sha256: Option<String>,
    /// Declared lowercase 64-hex claim digest; this validator checks format, not content equality.
    pub claim_sha256: String,
}

/// Append-only hash-chained operator event.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct QualificationAuditEvent {
    /// Qualification audit-event wire identifier; the type itself has no validation method.
    pub schema: String,
    /// Identifier of the append-only audit event.
    pub event_id: String,
    /// Nonblank identifier of the qualification series.
    pub qualification_id: String,
    /// Qualification version to which the operator action refers.
    pub claim_version: u64,
    /// Identifier of the operator who recorded the audit action.
    pub operator_id: String,
    /// Producer-defined operator action label.
    pub action: String,
    /// Previous status when known; None means no prior status is recorded.
    pub from_status: Option<QualificationStatus>,
    /// Lifecycle status recorded by this event.
    pub to_status: QualificationStatus,
    /// Producer-defined reason for the status action.
    pub reason_code: String,
    #[serde(default)]
    /// Evidence identifiers associated with the action; defaults to an empty list.
    pub evidence_ids: Vec<String>,
    /// Producer-supplied event time string.
    pub occurred_at: String,
    /// Optional digest reference to the preceding audit event.
    pub previous_event_sha256: Option<String>,
    /// Declared event digest; this record type does not itself verify the hash chain.
    pub event_sha256: String,
}

fn is_sha256(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
}

fn nonempty(value: &str) -> bool {
    !value.trim().is_empty()
}

fn unique_sorted(values: &[String]) -> bool {
    values.windows(2).all(|pair| pair[0] < pair[1])
}

impl QualificationClaim {
    /// Validate structural, provenance, and evidence cross-reference invariants.
    pub fn validate(&self) -> Result<(), QualificationError> {
        if self.schema != QUALIFICATION_CLAIM_SCHEMA_V1 {
            return Err(QualificationError::UnsupportedSchema(self.schema.clone()));
        }
        if self.version == 0 || !nonempty(&self.qualification_id) || !nonempty(&self.operator_id) {
            return Err(QualificationError::Invalid(
                "claim id, operator id, and positive version are required".into(),
            ));
        }
        if !is_sha256(&self.claim_sha256)
            || self
                .previous_claim_sha256
                .as_ref()
                .is_some_and(|digest| !is_sha256(digest))
        {
            return Err(QualificationError::Invalid(
                "claim digests must be lowercase SHA-256".into(),
            ));
        }
        self.target.validate()?;
        if !unique_sorted(&self.limitations) {
            return Err(QualificationError::Invalid(
                "limitations must be unique and ascending".into(),
            ));
        }
        let mut evidence_ids = HashSet::new();
        for evidence in &self.evidence {
            evidence.validate()?;
            if !evidence_ids.insert(&evidence.evidence_id) {
                return Err(QualificationError::Invalid(
                    "evidence ids must be unique".into(),
                ));
            }
        }
        for evidence in &self.evidence {
            if evidence
                .resolves_evidence_ids
                .iter()
                .any(|evidence_id| !evidence_ids.contains(evidence_id))
            {
                return Err(QualificationError::Invalid(
                    "corrective evidence references unknown evidence".into(),
                ));
            }
        }
        Ok(())
    }
}

impl QualificationTarget {
    fn validate(&self) -> Result<(), QualificationError> {
        let required = [
            &self.device_id,
            &self.firmware_version,
            &self.operating_system,
            &self.operating_system_version,
            &self.application_id,
            &self.application_version,
            &self.protocol_id,
            &self.protocol_version,
        ];
        if required.iter().any(|value| !nonempty(value))
            || self.site_ids.is_empty()
            || (self.measure_ids.is_empty() && self.actuator_ids.is_empty())
        {
            return Err(QualificationError::Invalid(
                "exact target tuple is incomplete".into(),
            ));
        }
        if !unique_sorted(&self.site_ids)
            || !unique_sorted(&self.measure_ids)
            || !unique_sorted(&self.actuator_ids)
        {
            return Err(QualificationError::Invalid(
                "target identifier tuples must be unique and ascending".into(),
            ));
        }
        Ok(())
    }
}

impl QualificationEvidence {
    fn validate(&self) -> Result<(), QualificationError> {
        if !nonempty(&self.evidence_id) || !is_sha256(&self.artifact_sha256) {
            return Err(QualificationError::Invalid(
                "evidence id and SHA-256 artifact digest are required".into(),
            ));
        }
        if !unique_sorted(&self.resolves_evidence_ids)
            || self
                .resolves_evidence_ids
                .iter()
                .any(|evidence_id| evidence_id == &self.evidence_id)
        {
            return Err(QualificationError::Invalid(
                "evidence resolutions must be unique and cannot self-reference".into(),
            ));
        }
        if let Some(signature) = &self.signature
            && (signature.algorithm != "ed25519"
                || signature.signed_sha256 != self.artifact_sha256
                || !is_sha256(&signature.signed_sha256))
        {
            return Err(QualificationError::Invalid(
                "signature metadata must bind the artifact digest".into(),
            ));
        }
        match self.kind {
            EvidenceKind::AdverseEvent
                if self.result != EvidenceResult::Negative || self.severity.is_none() =>
            {
                Err(QualificationError::Invalid(
                    "adverse evidence requires negative result and severity".into(),
                ))
            }
            EvidenceKind::CorrectiveAction
                if self.result != EvidenceResult::Positive
                    || self.resolves_evidence_ids.is_empty() =>
            {
                Err(QualificationError::Invalid(
                    "corrective evidence requires a positive resolved-evidence list".into(),
                ))
            }
            EvidenceKind::AdverseEvent | EvidenceKind::CorrectiveAction => Ok(()),
            _ if self.severity.is_some() || !self.resolves_evidence_ids.is_empty() => {
                Err(QualificationError::Invalid(
                    "severity and resolutions are restricted to their evidence kinds".into(),
                ))
            }
            _ => Ok(()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shared_fixture_is_a_valid_claim() {
        let fixture: serde_json::Value = serde_json::from_str(include_str!(
            "../../../../tests/fixtures/qualification_claim_v1_examples.json"
        ))
        .unwrap();
        let claim: QualificationClaim =
            serde_json::from_value(fixture["draft_claim"].clone()).unwrap();
        claim.validate().unwrap();
        assert_eq!(claim.status, QualificationStatus::Draft);
        assert_eq!(claim.target.device_id, "device.alpha");
    }

    #[test]
    fn whitespace_only_target_version_is_an_incomplete_tuple() {
        let fixture: serde_json::Value = serde_json::from_str(include_str!(
            "../../../../tests/fixtures/qualification_claim_v1_examples.json"
        ))
        .unwrap();
        for field in [
            "firmware_version",
            "operating_system_version",
            "application_version",
            "protocol_version",
        ] {
            let mut value = fixture["draft_claim"].clone();
            value["target"][field] = serde_json::Value::String(" \t".into());
            let claim: QualificationClaim = serde_json::from_value(value).unwrap();
            assert!(matches!(
                claim.validate(),
                Err(QualificationError::Invalid(message)) if message == "exact target tuple is incomplete"
            ));
        }
    }

    #[test]
    fn connected_is_not_a_qualification_status() {
        let result = serde_json::from_str::<QualificationStatus>("\"connected\"");
        assert!(result.is_err());
    }
}
