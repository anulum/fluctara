// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Privacy-Sovereign Edge Runtime Contracts

//! Cross-runtime package-update and selective-disclosure records.
//!
//! These records carry value-free event headers and explicitly projected fields.
//! Raw signal custody, encryption keys, attestation verification, and I/O remain
//! inside the approved edge client. Validation never widens data purpose or
//! establishes hardware qualification.

use std::collections::{BTreeMap, HashSet};

use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest as ShaDigest, Sha256};
use thiserror::Error;

use crate::protocol_package::ProtocolPackageV1;

/// Canonical package-update schema identifier.
pub const EDGE_PACKAGE_UPDATE_SCHEMA_V1: &str = "fluctara.edge-package-update.v1";
/// Canonical selective-disclosure batch schema identifier.
pub const EDGE_SYNC_BATCH_SCHEMA_V1: &str = "fluctara.edge-runtime-sync-batch.v1";
/// Canonical selective-disclosure acknowledgement schema identifier.
pub const EDGE_SYNC_ACK_SCHEMA_V1: &str = "fluctara.edge-runtime-sync-ack.v1";

const MAX_DISCLOSURE_ITEMS: usize = 512;
const MAX_DISCLOSURE_FIELDS: usize = 8;

#[derive(Debug, Clone, PartialEq, Eq, Error)]
/// Validation failures emitted at the edge-runtime interchange boundary.
pub enum EdgeRuntimeContractError {
    #[error("unsupported edge-runtime schema: {0}")]
    UnsupportedSchema(String),
    #[error("invalid edge-runtime contract: {0}")]
    Invalid(String),
    #[error("edge-runtime serialization failed")]
    Serialization,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Strength of caller-verified runtime evidence.
pub enum AttestationLevel {
    None,
    HostVerified,
    PlatformVerified,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Encrypted local event categories eligible for selective disclosure.
pub enum RuntimeEventKind {
    PackageInstalled,
    ProtocolCompiled,
    RegulationDerived,
    OutputStopped,
    PayloadsDeleted,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Non-raw event fields an owner may disclose.
pub enum DisclosureField {
    EventKind,
    PackageSha256,
    ResultSha256,
    StopReason,
    DeletionReceipt,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Signed monotonic package update accepted by an edge client.
pub struct EdgePackageUpdate {
    #[serde(rename = "schema")]
    pub schema_id: String,
    pub update_id: String,
    pub release_sequence: u32,
    pub package: ProtocolPackageV1,
    pub previous_package_sha256: Option<String>,
    pub issued_at: String,
    pub expires_at: String,
    pub required_attestation: AttestationLevel,
    pub update_sha256: String,
}

impl EdgePackageUpdate {
    /// Validate schema, package identity, monotonic linkage, and canonical digest.
    pub fn validate(&self) -> Result<(), EdgeRuntimeContractError> {
        require_schema(&self.schema_id, EDGE_PACKAGE_UPDATE_SCHEMA_V1)?;
        self.package
            .validate()
            .map_err(|error| EdgeRuntimeContractError::Invalid(error.to_string()))?;
        if !identifier(&self.update_id)
            || self.release_sequence == 0
            || self.package.signature.is_none()
            || self.issued_at.trim().is_empty()
            || self.expires_at.trim().is_empty()
            || (self.release_sequence == 1 && self.previous_package_sha256.is_some())
            || (self.release_sequence > 1
                && self
                    .previous_package_sha256
                    .as_ref()
                    .is_none_or(|value| !digest(value)))
            || self.update_sha256 != digest_without(self, "update_sha256")?
        {
            return invalid("package update identity, linkage, or digest is invalid");
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Value-free identity and chain metadata for one encrypted event.
pub struct EdgeEventHeader {
    pub event_id: String,
    pub sequence: u64,
    pub kind: RuntimeEventKind,
    pub created_at: String,
    pub payload_sha256: String,
    pub previous_event_sha256: Option<String>,
    pub event_sha256: String,
    #[serde(default)]
    pub acknowledged: bool,
    #[serde(default)]
    pub payload_deleted: bool,
}

impl EdgeEventHeader {
    fn validate(&self) -> Result<(), EdgeRuntimeContractError> {
        if !identifier(&self.event_id)
            || self.sequence == 0
            || self.created_at.trim().is_empty()
            || !digest(&self.payload_sha256)
            || !digest(&self.event_sha256)
            || self
                .previous_event_sha256
                .as_ref()
                .is_some_and(|value| !digest(value))
        {
            return invalid("event header identity or digest is invalid");
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// One owner-approved projection of an encrypted local event.
pub struct EdgeDisclosureItem {
    pub header: EdgeEventHeader,
    pub fields: BTreeMap<DisclosureField, String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Hash-bound selective-disclosure batch offered to a server.
pub struct EdgeSyncBatch {
    #[serde(rename = "schema")]
    pub schema_id: String,
    pub batch_id: String,
    pub runtime_id: String,
    pub policy_id: String,
    pub purpose_id: String,
    pub generated_at: String,
    pub items: Vec<EdgeDisclosureItem>,
    pub head_event_sha256: String,
    pub batch_sha256: String,
}

impl EdgeSyncBatch {
    /// Validate scope, ordering, bounds, chain head, and canonical digest.
    pub fn validate(&self) -> Result<(), EdgeRuntimeContractError> {
        require_schema(&self.schema_id, EDGE_SYNC_BATCH_SCHEMA_V1)?;
        if !identifier(&self.batch_id)
            || !identifier(&self.runtime_id)
            || !identifier(&self.policy_id)
            || !identifier(&self.purpose_id)
            || self.generated_at.trim().is_empty()
            || self.items.is_empty()
            || self.items.len() > MAX_DISCLOSURE_ITEMS
        {
            return invalid("sync batch identity or item count is invalid");
        }
        let mut ids = HashSet::new();
        let mut prior_sequence = 0;
        for item in &self.items {
            item.header.validate()?;
            if item.fields.len() > MAX_DISCLOSURE_FIELDS
                || item.header.sequence <= prior_sequence
                || !ids.insert(item.header.event_id.as_str())
            {
                return invalid("sync batch events must be bounded, unique, and ascending");
            }
            prior_sequence = item.header.sequence;
        }
        if self.head_event_sha256 != self.items.last().unwrap().header.event_sha256
            || self.batch_sha256 != digest_without(self, "batch_sha256")?
        {
            return invalid("sync batch head or digest is invalid");
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Exact server acknowledgement for every event in one disclosure batch.
pub struct EdgeSyncAcknowledgement {
    #[serde(rename = "schema")]
    pub schema_id: String,
    pub acknowledgement_id: String,
    pub batch_sha256: String,
    pub acknowledged_event_ids: Vec<String>,
    pub received_at: String,
    pub receipt_sha256: String,
}

impl EdgeSyncAcknowledgement {
    /// Validate identifiers, bounded exact scope, and canonical receipt digest.
    pub fn validate(&self) -> Result<(), EdgeRuntimeContractError> {
        require_schema(&self.schema_id, EDGE_SYNC_ACK_SCHEMA_V1)?;
        if !identifier(&self.acknowledgement_id)
            || !digest(&self.batch_sha256)
            || self.received_at.trim().is_empty()
            || self.acknowledged_event_ids.is_empty()
            || self.acknowledged_event_ids.len() > MAX_DISCLOSURE_ITEMS
            || !self
                .acknowledged_event_ids
                .windows(2)
                .all(|pair| pair[0] < pair[1])
            || self
                .acknowledged_event_ids
                .iter()
                .any(|value| !identifier(value))
            || self.receipt_sha256 != digest_without(self, "receipt_sha256")?
        {
            return invalid("sync acknowledgement identity, scope, or digest is invalid");
        }
        Ok(())
    }
}

fn digest_without<T: Serialize>(
    value: &T,
    omitted: &str,
) -> Result<String, EdgeRuntimeContractError> {
    let mut payload =
        serde_json::to_value(value).map_err(|_| EdgeRuntimeContractError::Serialization)?;
    let Value::Object(ref mut object) = payload else {
        return Err(EdgeRuntimeContractError::Serialization);
    };
    object.remove(omitted);
    let bytes =
        serde_json::to_vec(&payload).map_err(|_| EdgeRuntimeContractError::Serialization)?;
    Ok(format!("{:x}", Sha256::digest(bytes)))
}

fn require_schema(actual: &str, expected: &str) -> Result<(), EdgeRuntimeContractError> {
    if actual != expected {
        return Err(EdgeRuntimeContractError::UnsupportedSchema(actual.into()));
    }
    Ok(())
}

fn identifier(value: &str) -> bool {
    (1..=128).contains(&value.len())
        && value.bytes().enumerate().all(|(index, byte)| {
            byte.is_ascii_lowercase()
                || byte.is_ascii_digit()
                || (index > 0 && b"._:/+-".contains(&byte))
        })
}

fn digest(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
}

fn invalid<T>(message: &str) -> Result<T, EdgeRuntimeContractError> {
    Err(EdgeRuntimeContractError::Invalid(message.into()))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture() -> Value {
        serde_json::from_str(include_str!(
            "../../../../tests/fixtures/edge_runtime_v1_examples.json"
        ))
        .unwrap()
    }

    #[test]
    fn shared_fixture_validates_and_hashes_across_runtimes() {
        let fixture = fixture();
        let update: EdgePackageUpdate =
            serde_json::from_value(fixture["package_update"].clone()).unwrap();
        let batch: EdgeSyncBatch = serde_json::from_value(fixture["sync_batch"].clone()).unwrap();
        let ack: EdgeSyncAcknowledgement =
            serde_json::from_value(fixture["sync_acknowledgement"].clone()).unwrap();
        update.validate().unwrap();
        batch.validate().unwrap();
        ack.validate().unwrap();
    }

    #[test]
    fn tampered_digest_and_expanded_scope_fail_closed() {
        let fixture = fixture();
        let mut batch: EdgeSyncBatch =
            serde_json::from_value(fixture["sync_batch"].clone()).unwrap();
        batch.items[0].header.payload_sha256 = "f".repeat(64);
        assert!(batch.validate().is_err());

        let mut ack: EdgeSyncAcknowledgement =
            serde_json::from_value(fixture["sync_acknowledgement"].clone()).unwrap();
        ack.acknowledged_event_ids.push("evt-extra".into());
        assert!(ack.validate().is_err());
    }
}
