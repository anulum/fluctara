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
    Draft,
    UnderReview,
    Qualified,
    Limited,
    Suspended,
    Rejected,
    Revoked,
    Expired,
}

/// Purpose of a retained evidence artifact.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceKind {
    Calibration,
    Dataset,
    Verification,
    Validation,
    NegativeResult,
    AdverseEvent,
    CorrectiveAction,
}

/// Direction of one evidence result.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceResult {
    Positive,
    Negative,
    Inconclusive,
}

/// Bounded adverse-event severity.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum AdverseSeverity {
    Unspecified,
    Mild,
    Moderate,
    Severe,
    UrgentHelpSuggested,
}

/// Detached Ed25519 provenance proof over an artifact digest.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DetachedSignature {
    pub algorithm: String,
    pub key_id: String,
    pub public_key_b64: String,
    pub signature_b64: String,
    pub signed_sha256: String,
}

/// Exact hardware, software, site, protocol, and signal/output tuple.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct QualificationTarget {
    pub device_id: String,
    pub firmware_version: String,
    pub operating_system: String,
    pub operating_system_version: String,
    pub application_id: String,
    pub application_version: String,
    pub site_ids: Vec<String>,
    pub protocol_id: String,
    pub protocol_version: String,
    #[serde(default)]
    pub measure_ids: Vec<String>,
    #[serde(default)]
    pub actuator_ids: Vec<String>,
}

/// Immutable positive, negative, adverse, or corrective artifact.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct QualificationEvidence {
    pub evidence_id: String,
    pub kind: EvidenceKind,
    pub result: EvidenceResult,
    pub artifact_sha256: String,
    pub observed_at: String,
    pub expires_at: Option<String>,
    pub dataset_id: Option<String>,
    pub calibration_id: Option<String>,
    pub severity: Option<AdverseSeverity>,
    #[serde(default)]
    pub resolves_evidence_ids: Vec<String>,
    pub signature: Option<DetachedSignature>,
    pub source_uri: Option<String>,
    pub notes: Option<String>,
}

/// One immutable owner-scoped qualification version.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct QualificationClaim {
    pub schema: String,
    pub qualification_id: String,
    pub version: u64,
    pub target: QualificationTarget,
    pub status: QualificationStatus,
    #[serde(default)]
    pub evidence: Vec<QualificationEvidence>,
    #[serde(default)]
    pub limitations: Vec<String>,
    pub expires_at: Option<String>,
    pub created_at: String,
    pub operator_id: String,
    pub previous_claim_sha256: Option<String>,
    pub claim_sha256: String,
}

/// Append-only hash-chained operator event.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct QualificationAuditEvent {
    pub schema: String,
    pub event_id: String,
    pub qualification_id: String,
    pub claim_version: u64,
    pub operator_id: String,
    pub action: String,
    pub from_status: Option<QualificationStatus>,
    pub to_status: QualificationStatus,
    pub reason_code: String,
    #[serde(default)]
    pub evidence_ids: Vec<String>,
    pub occurred_at: String,
    pub previous_event_sha256: Option<String>,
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
    fn connected_is_not_a_qualification_status() {
        let result = serde_json::from_str::<QualificationStatus>("\"connected\"");
        assert!(result.is_err());
    }
}
