// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Intervention Evidence Graph Contract

//! Immutable intervention evidence graph revisions without causal inference.
//!
//! Graphs retain exact object versions, explicit absence, withdrawal, support,
//! contradiction, correction lineage, and a fixed non-causal conclusion. They
//! contain only pseudonymous subject references; raw identity mapping and
//! owner-scoped persistence remain Python evidence-authority responsibilities.

use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};
use thiserror::Error;

/// Current wire schema identifier.
pub const EVIDENCE_GRAPH_SCHEMA_V1: &str = "fluctara.evidence-graph.v1";

const MAX_OBJECTS: usize = 256;
const MAX_RELATIONS: usize = 512;
const MAX_METADATA_ITEMS: usize = 16;
const MAX_SAFE_INTEGER: i64 = 9_007_199_254_740_991;

/// Contract validation failure.
#[derive(Debug, Error, PartialEq, Eq)]
pub enum EvidenceGraphError {
    /// One graph invariant was violated.
    #[error("{0}")]
    Invalid(String),
    /// Canonical JSON encoding failed.
    #[error("canonical evidence graph encoding failed: {0}")]
    Serialization(String),
}

/// Typed authority referenced by one graph revision.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceObjectKind {
    Profile,
    Context,
    Programme,
    ProtocolPackage,
    CompilerRun,
    SetupQualification,
    DeliveryReceipt,
    Measure,
    Outcome,
    AdverseEvent,
    Consent,
    ClaimState,
}

/// Availability state retained without deleting inconvenient evidence.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceObjectState {
    Present,
    Missing,
    Withdrawn,
}

/// Non-causal relationship between exact evidence objects.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceRelationType {
    ProfileDescribesSubject,
    ContextAppliesTo,
    ProgrammeUsesPackage,
    CompilerConsumed,
    SetupQualified,
    ReceiptDelivered,
    MeasureObservedDuring,
    OutcomeReportedFor,
    AdverseEventReportedFor,
    ConsentAuthorizes,
    SupportsClaim,
    ContradictsClaim,
}

/// Bounded scalar metadata value.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(untagged)]
pub enum EvidenceMetadataValue {
    Bool(bool),
    Integer(i64),
    Text(String),
}

/// One exact versioned object reference.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EvidenceObject {
    pub object_id: String,
    pub kind: EvidenceObjectKind,
    pub version: String,
    pub state: EvidenceObjectState,
    pub digest: Option<String>,
    pub recorded_at: String,
    #[serde(default)]
    pub metadata: BTreeMap<String, EvidenceMetadataValue>,
}

impl EvidenceObject {
    /// Validate availability, digest, timestamp, and privacy-bounded metadata.
    pub fn validate(&self) -> Result<(), EvidenceGraphError> {
        validate_identifier(&self.object_id, "object_id")?;
        validate_identifier(&self.version, "object version")?;
        validate_recorded_at(&self.recorded_at)?;
        if (self.digest.is_none()) != (self.state == EvidenceObjectState::Missing) {
            return invalid("missing objects omit digest; present or withdrawn objects require it");
        }
        if let Some(digest) = &self.digest {
            validate_digest(digest)?;
        }
        if self.metadata.len() > MAX_METADATA_ITEMS {
            return invalid("evidence metadata exceeds 16 items");
        }
        for (key, value) in &self.metadata {
            validate_metadata_key(key)?;
            if forbidden_metadata_key(key) {
                return invalid("identifying, secret or waveform metadata key is forbidden");
            }
            match value {
                EvidenceMetadataValue::Integer(integer)
                    if !(-MAX_SAFE_INTEGER..=MAX_SAFE_INTEGER).contains(integer) =>
                {
                    return invalid("metadata integer exceeds the interoperable safe range");
                }
                EvidenceMetadataValue::Text(text) => {
                    validate_text(text, 256, "metadata text")?;
                }
                EvidenceMetadataValue::Bool(_) | EvidenceMetadataValue::Integer(_) => {}
            }
        }
        Ok(())
    }
}

/// One explicit non-causal relationship between graph objects.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EvidenceRelation {
    pub relation_id: String,
    pub source_object_id: String,
    pub target_object_id: String,
    pub relation_type: EvidenceRelationType,
}

impl EvidenceRelation {
    /// Validate relation identity and reject self-links.
    pub fn validate(&self) -> Result<(), EvidenceGraphError> {
        validate_identifier(&self.relation_id, "relation_id")?;
        validate_identifier(&self.source_object_id, "source_object_id")?;
        validate_identifier(&self.target_object_id, "target_object_id")?;
        if self.source_object_id == self.target_object_id {
            return invalid("evidence relation cannot target its source");
        }
        Ok(())
    }
}

/// One immutable complete graph revision.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EvidenceGraphRevision {
    #[serde(rename = "schema")]
    pub schema_id: String,
    pub graph_id: String,
    pub revision: u32,
    pub subject_ref: String,
    pub purpose_id: String,
    pub recorded_at: String,
    pub previous_revision_digest: Option<String>,
    pub correction_reason: Option<String>,
    pub causal_conclusion: String,
    pub objects: Vec<EvidenceObject>,
    #[serde(default)]
    pub relations: Vec<EvidenceRelation>,
}

impl EvidenceGraphRevision {
    /// Validate structural, correction, reference, and causal boundaries.
    pub fn validate(&self) -> Result<(), EvidenceGraphError> {
        if self.schema_id != EVIDENCE_GRAPH_SCHEMA_V1 {
            return invalid("unsupported evidence graph schema");
        }
        validate_identifier(&self.graph_id, "graph_id")?;
        validate_subject_ref(&self.subject_ref)?;
        validate_identifier(&self.purpose_id, "purpose_id")?;
        validate_recorded_at(&self.recorded_at)?;
        if self.revision == 0 || self.revision > i32::MAX as u32 {
            return invalid("revision must be between 1 and 2147483647");
        }
        if self.causal_conclusion != "not_inferred" {
            return invalid("causal_conclusion must remain not_inferred");
        }
        if self.revision == 1 {
            if self.previous_revision_digest.is_some() || self.correction_reason.is_some() {
                return invalid("revision one cannot declare correction lineage");
            }
        } else {
            match (&self.previous_revision_digest, &self.correction_reason) {
                (Some(digest), Some(reason)) => {
                    validate_digest(digest)?;
                    validate_identifier(reason, "correction_reason")?;
                }
                _ => return invalid("corrected revisions require previous digest and reason"),
            }
        }
        if self.objects.is_empty() || self.objects.len() > MAX_OBJECTS {
            return invalid("evidence graph requires between 1 and 256 objects");
        }
        if self.relations.len() > MAX_RELATIONS {
            return invalid("evidence graph exceeds 512 relations");
        }
        let mut object_ids = BTreeSet::new();
        for object in &self.objects {
            object.validate()?;
            if !object_ids.insert(object.object_id.as_str()) {
                return invalid("evidence object IDs must be unique");
            }
        }
        let mut relation_ids = BTreeSet::new();
        for relation in &self.relations {
            relation.validate()?;
            if !relation_ids.insert(relation.relation_id.as_str()) {
                return invalid("evidence relation IDs must be unique");
            }
            if !object_ids.contains(relation.source_object_id.as_str())
                || !object_ids.contains(relation.target_object_id.as_str())
            {
                return invalid("evidence relation endpoint does not resolve");
            }
        }
        Ok(())
    }

    /// Derive absence, withdrawal, and unresolved claim contradiction.
    pub fn summary(&self) -> Result<EvidenceGraphSummary, EvidenceGraphError> {
        self.validate()?;
        let mut missing = Vec::new();
        let mut withdrawn = Vec::new();
        let mut claim_ids = BTreeSet::new();
        for object in &self.objects {
            match object.state {
                EvidenceObjectState::Missing => missing.push(object.object_id.clone()),
                EvidenceObjectState::Withdrawn => withdrawn.push(object.object_id.clone()),
                EvidenceObjectState::Present => {}
            }
            if object.kind == EvidenceObjectKind::ClaimState {
                claim_ids.insert(object.object_id.as_str());
            }
        }
        let supports: BTreeSet<&str> = self
            .relations
            .iter()
            .filter(|relation| relation.relation_type == EvidenceRelationType::SupportsClaim)
            .map(|relation| relation.target_object_id.as_str())
            .collect();
        let contradicts: BTreeSet<&str> = self
            .relations
            .iter()
            .filter(|relation| relation.relation_type == EvidenceRelationType::ContradictsClaim)
            .map(|relation| relation.target_object_id.as_str())
            .collect();
        missing.sort();
        withdrawn.sort();
        let contradictory_claim_ids = supports
            .intersection(&contradicts)
            .filter(|object_id| claim_ids.contains(**object_id))
            .map(|object_id| (*object_id).to_owned())
            .collect();
        Ok(EvidenceGraphSummary {
            graph_id: self.graph_id.clone(),
            revision: self.revision,
            causal_conclusion: "not_inferred".to_owned(),
            missing_object_ids: missing,
            withdrawn_object_ids: withdrawn,
            contradictory_claim_ids,
        })
    }
}

/// Derived graph state that preserves absence and contradiction.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EvidenceGraphSummary {
    pub graph_id: String,
    pub revision: u32,
    pub causal_conclusion: String,
    pub missing_object_ids: Vec<String>,
    pub withdrawn_object_ids: Vec<String>,
    pub contradictory_claim_ids: Vec<String>,
}

/// Return stable recursively sorted compact JSON.
pub fn canonical_evidence_graph_json(
    graph: &EvidenceGraphRevision,
) -> Result<String, EvidenceGraphError> {
    graph.validate()?;
    let value = serde_json::to_value(graph)
        .map_err(|error| EvidenceGraphError::Serialization(error.to_string()))?;
    serde_json::to_string(&sort_json(value))
        .map_err(|error| EvidenceGraphError::Serialization(error.to_string()))
}

/// Return the canonical revision SHA-256 identifier.
pub fn evidence_graph_digest(graph: &EvidenceGraphRevision) -> Result<String, EvidenceGraphError> {
    let canonical = canonical_evidence_graph_json(graph)?;
    Ok(format!(
        "sha256:{}",
        hex::encode(Sha256::digest(canonical.as_bytes()))
    ))
}

fn sort_json(value: Value) -> Value {
    match value {
        Value::Object(map) => {
            let sorted: BTreeMap<String, Value> = map
                .into_iter()
                .map(|(key, value)| (key, sort_json(value)))
                .collect();
            Value::Object(sorted.into_iter().collect())
        }
        Value::Array(values) => Value::Array(values.into_iter().map(sort_json).collect()),
        scalar => scalar,
    }
}

fn validate_identifier(value: &str, field: &str) -> Result<(), EvidenceGraphError> {
    validate_text(value, 128, field)
}

fn validate_text(value: &str, maximum: usize, field: &str) -> Result<(), EvidenceGraphError> {
    if value.is_empty()
        || value.chars().count() > maximum
        || value.chars().any(|character| character.is_control())
    {
        return invalid(format!("{field} must be bounded non-control text"));
    }
    Ok(())
}

fn validate_digest(value: &str) -> Result<(), EvidenceGraphError> {
    let suffix = value.strip_prefix("sha256:").unwrap_or_default();
    if suffix.len() != 64
        || !suffix
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
    {
        return invalid("digest must be lowercase sha256");
    }
    Ok(())
}

fn validate_subject_ref(value: &str) -> Result<(), EvidenceGraphError> {
    let suffix = value.strip_prefix("subject:").unwrap_or_default();
    if suffix.len() != 32
        || !suffix
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
    {
        return invalid("subject_ref must be a 128-bit lowercase pseudonym");
    }
    Ok(())
}

fn validate_recorded_at(value: &str) -> Result<(), EvidenceGraphError> {
    let bytes = value.as_bytes();
    let timezone_start = if bytes.last() == Some(&b'Z') {
        bytes.len().checked_sub(1)
    } else if bytes.len() >= 6
        && matches!(bytes[bytes.len() - 6], b'+' | b'-')
        && bytes[bytes.len() - 3] == b':'
        && bytes[bytes.len() - 5..bytes.len() - 3]
            .iter()
            .chain(&bytes[bytes.len() - 2..])
            .all(u8::is_ascii_digit)
    {
        Some(bytes.len() - 6)
    } else {
        None
    };
    let Some(timezone_start) = timezone_start else {
        return invalid("recorded_at must be an RFC 3339 timestamp");
    };
    let datetime = &bytes[..timezone_start];
    let fixed_positions = [(4, b'-'), (7, b'-'), (10, b'T'), (13, b':'), (16, b':')];
    let fixed_valid = datetime.len() >= 19
        && fixed_positions
            .iter()
            .all(|(index, expected)| datetime.get(*index) == Some(expected))
        && datetime.iter().enumerate().take(19).all(|(index, byte)| {
            fixed_positions.iter().any(|(fixed, _)| *fixed == index) || byte.is_ascii_digit()
        });
    let fraction_valid = datetime.len() == 19
        || (21..=26).contains(&datetime.len())
            && datetime[19] == b'.'
            && datetime[20..].iter().all(u8::is_ascii_digit);
    if !fixed_valid || !fraction_valid {
        return invalid("recorded_at must be an RFC 3339 timestamp");
    }
    Ok(())
}

fn validate_metadata_key(value: &str) -> Result<(), EvidenceGraphError> {
    if value.is_empty()
        || value.len() > 64
        || !value.as_bytes()[0].is_ascii_lowercase()
        || !value
            .bytes()
            .all(|byte| byte.is_ascii_lowercase() || byte.is_ascii_digit() || byte == b'_')
    {
        return invalid("metadata key is invalid");
    }
    Ok(())
}

fn forbidden_metadata_key(value: &str) -> bool {
    const FORBIDDEN: [&str; 12] = [
        "authorization",
        "cookie",
        "credential",
        "email",
        "name",
        "password",
        "phone",
        "sample",
        "secret",
        "subject",
        "token",
        "waveform",
    ];
    FORBIDDEN.iter().any(|fragment| value.contains(fragment))
}

fn invalid<T>(message: impl Into<String>) -> Result<T, EvidenceGraphError> {
    Err(EvidenceGraphError::Invalid(message.into()))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn digest(character: char) -> String {
        format!("sha256:{}", character.to_string().repeat(64))
    }

    fn object(
        object_id: &str,
        kind: EvidenceObjectKind,
        state: EvidenceObjectState,
    ) -> EvidenceObject {
        EvidenceObject {
            object_id: object_id.to_owned(),
            kind,
            version: "v1".to_owned(),
            state,
            digest: (state != EvidenceObjectState::Missing).then(|| digest('a')),
            recorded_at: "2026-07-30T20:00:00+00:00".to_owned(),
            metadata: BTreeMap::new(),
        }
    }

    fn graph() -> EvidenceGraphRevision {
        EvidenceGraphRevision {
            schema_id: EVIDENCE_GRAPH_SCHEMA_V1.to_owned(),
            graph_id: "graph-1".to_owned(),
            revision: 1,
            subject_ref: "subject:0123456789abcdef0123456789abcdef".to_owned(),
            purpose_id: "self-regulation-session".to_owned(),
            recorded_at: "2026-07-30T20:00:00+00:00".to_owned(),
            previous_revision_digest: None,
            correction_reason: None,
            causal_conclusion: "not_inferred".to_owned(),
            objects: vec![
                object(
                    "receipt",
                    EvidenceObjectKind::DeliveryReceipt,
                    EvidenceObjectState::Present,
                ),
                object(
                    "claim",
                    EvidenceObjectKind::ClaimState,
                    EvidenceObjectState::Present,
                ),
                object(
                    "measure",
                    EvidenceObjectKind::Measure,
                    EvidenceObjectState::Missing,
                ),
            ],
            relations: vec![
                EvidenceRelation {
                    relation_id: "supports".to_owned(),
                    source_object_id: "receipt".to_owned(),
                    target_object_id: "claim".to_owned(),
                    relation_type: EvidenceRelationType::SupportsClaim,
                },
                EvidenceRelation {
                    relation_id: "contradicts".to_owned(),
                    source_object_id: "measure".to_owned(),
                    target_object_id: "claim".to_owned(),
                    relation_type: EvidenceRelationType::ContradictsClaim,
                },
            ],
        }
    }

    #[test]
    fn graph_preserves_missing_and_contradictory_evidence() {
        let graph = graph();
        graph.validate().unwrap();
        let summary = graph.summary().unwrap();
        assert_eq!(summary.missing_object_ids, vec!["measure"]);
        assert_eq!(summary.contradictory_claim_ids, vec!["claim"]);
        assert_eq!(summary.causal_conclusion, "not_inferred");
    }

    #[test]
    fn correction_requires_exact_lineage() {
        let mut graph = graph();
        graph.revision = 2;
        assert!(graph.validate().is_err());
        graph.previous_revision_digest = Some(digest('b'));
        graph.correction_reason = Some("corrected-source-version".to_owned());
        assert!(graph.validate().is_ok());
    }

    #[test]
    fn graph_rejects_unresolved_and_identifying_metadata() {
        let mut graph = graph();
        graph.relations[0].target_object_id = "absent".to_owned();
        assert!(graph.validate().is_err());
        graph = self::graph();
        graph.objects[0].metadata.insert(
            "subject_name".to_owned(),
            EvidenceMetadataValue::Text("forbidden".to_owned()),
        );
        assert!(graph.validate().is_err());
    }

    #[test]
    fn metadata_integer_matches_python_and_json_schema_safe_range() {
        let mut graph = graph();
        graph.objects[0].metadata.insert(
            "sequence".to_owned(),
            EvidenceMetadataValue::Integer(MAX_SAFE_INTEGER),
        );
        assert!(graph.validate().is_ok());
        graph.objects[0].metadata.insert(
            "sequence".to_owned(),
            EvidenceMetadataValue::Integer(MAX_SAFE_INTEGER + 1),
        );
        assert!(graph.validate().is_err());
    }

    #[test]
    fn revision_and_timestamp_match_python_and_json_schema_bounds() {
        let mut graph = graph();
        graph.revision = i32::MAX as u32 + 1;
        assert!(graph.validate().is_err());
        graph = self::graph();
        graph.recorded_at = "2026-07-30Tnot-a-time+00:00".to_owned();
        assert!(graph.validate().is_err());
        graph = self::graph();
        graph.recorded_at = "2026-07-30T20:00:00.123456Z".to_owned();
        assert!(graph.validate().is_ok());
    }

    #[test]
    fn canonical_digest_is_stable() {
        let graph = graph();
        let first = evidence_graph_digest(&graph).unwrap();
        let second = evidence_graph_digest(&graph).unwrap();
        assert_eq!(first, second);
        assert!(first.starts_with("sha256:"));
    }

    #[test]
    fn shared_fixture_matches_python_digest_and_summary() {
        let fixture: Value = serde_json::from_str(include_str!(
            "../../../../tests/fixtures/evidence_graph_v1_examples.json"
        ))
        .unwrap();
        let graph: EvidenceGraphRevision =
            serde_json::from_value(fixture["graph"].clone()).unwrap();
        assert_eq!(
            evidence_graph_digest(&graph).unwrap(),
            fixture["revision_digest"].as_str().unwrap()
        );
        assert_eq!(
            serde_json::to_value(graph.summary().unwrap()).unwrap(),
            fixture["summary"]
        );
    }
}
