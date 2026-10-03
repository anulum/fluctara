// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Adapter Replay Conformance Contract

//! Deterministic adapter replay-conformance suites and hash-bound receipts.
//!
//! Passing this contract establishes replay conformance only. It cannot qualify
//! a physical device, firmware, operating system, site, calibration, actuator,
//! protocol, safety state, scientific measure, or human effect.

use std::collections::{BTreeMap, HashSet};

use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use thiserror::Error;

use crate::capability::{
    CAPABILITY_EVENT_SCHEMA_V1, CapabilityDescriptor, DiscoveryAuthority, DiscoveryEvent,
    DiscoveryEventType,
};
use crate::delivery::DeliveryReceipt;
use crate::frame::FrameEnvelope;

/// Canonical version-one schema identifier for conformance suite.
pub const CONFORMANCE_SUITE_SCHEMA_V1: &str = "fluctara.adapter-conformance-suite.v1";
/// Canonical version-one schema identifier for conformance receipt.
pub const CONFORMANCE_RECEIPT_SCHEMA_V1: &str = "fluctara.adapter-conformance-receipt.v1";
/// Qualification boundary identifier for replay qualification.
pub const REPLAY_QUALIFICATION_BOUNDARY: &str =
    "replay_conformance_only_not_hardware_qualification";

const MAX_FRAMES: usize = 4_096;
const MAX_EVENTS: usize = 256;
const MAX_RECEIPTS: usize = 256;
const MAX_FINDINGS: usize = 256;
const ZERO_DIGEST: &str = "sha256:0000000000000000000000000000000000000000000000000000000000000000";

#[derive(Debug, Clone, PartialEq, Eq, Error)]
/// Validation failures for adapter conformance contracts.
pub enum ConformanceError {
    #[error("unsupported conformance schema: {0}")]
    /// Suite or receipt carries an unsupported conformance schema.
    UnsupportedSchema(String),
    #[error("invalid conformance contract: {0}")]
    /// Replay authority, bounds, references or result/digest consistency failed.
    Invalid(String),
    #[error("conformance serialization failed: {0}")]
    /// JSON representation needed for canonicalization failed.
    Serialization(String),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Pathological adapter behaviours exercised by the conformance suite.
pub enum PathologyKind {
    /// Scenario exercises rejection or detection of malformed adapter payload.
    CorruptPayload,
    /// Scenario exercises declared sample-rate drift.
    RateDrift,
    /// Scenario exercises missing stream sequence data.
    Gap,
    /// Scenario exercises arrival outside sequence order.
    Reorder,
    /// Scenario exercises a new clock epoch after reset.
    ClockReset,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Expected acceptance or rejection for a conformance pathology.
pub enum ExpectedOutcome {
    /// Expected/observed outcome is rejection of the pathological input.
    Rejected,
    /// Expected/observed outcome is explicit detection of the pathology.
    Detected,
    /// Pathology is accepted only with an explicit recorded interpretation.
    AcceptedExplicit,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// One pathology case and its required adapter outcome.
pub struct PathologyExpectation {
    /// Bounded scenario identifier; suite expectations require uniqueness.
    pub scenario_id: String,
    /// Pathological behavior exercised by this scenario.
    pub pathology: PathologyKind,
    /// Declared adapter response to the scenario.
    pub expected_outcome: ExpectedOutcome,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Versioned set of adapter conformance expectations.
pub struct AdapterConformanceSuite {
    /// Exact CONFORMANCE_SUITE_SCHEMA_V1 identifier.
    pub schema: String,
    /// Suite identifier of 1–128 non-control characters.
    pub suite_id: String,
    /// Positive revision of the replay suite.
    pub suite_version: u32,
    /// Must be replay; cannot represent hardware qualification.
    pub authority: String,
    /// Adapter identifier of 1–128 non-control characters.
    pub adapter_id: String,
    /// Adapter version of 1–128 non-control characters.
    pub adapter_version: String,
    /// Valid capability descriptor with Replay discovery authority.
    pub capability: CapabilityDescriptor,
    #[serde(default)]
    /// Up to 4096 simulated signal frames; non-signal or measured-device frames are rejected.
    pub frames: Vec<FrameEnvelope>,
    #[serde(default)]
    /// Up to 256 descriptor/device lifecycle events resolving to this capability identity.
    pub lifecycle_events: Vec<DiscoveryEvent>,
    #[serde(default)]
    /// Up to 256 structurally valid delivery receipts; at least one receipt or frame is required.
    pub delivery_receipts: Vec<DeliveryReceipt>,
    /// Up to 256 unique scenarios and pathology kinds; signal suites require all five kinds,
    /// receipt-only suites none.
    pub expectations: Vec<PathologyExpectation>,
}

impl AdapterConformanceSuite {
    /// Validate this contract value against its structural and semantic invariants.
    pub fn validate(&self) -> Result<(), ConformanceError> {
        if self.schema != CONFORMANCE_SUITE_SCHEMA_V1 {
            return Err(ConformanceError::UnsupportedSchema(self.schema.clone()));
        }
        validate_id(&self.suite_id, "suite_id")?;
        validate_id(&self.adapter_id, "adapter_id")?;
        validate_id(&self.adapter_version, "adapter_version")?;
        if self.suite_version == 0 || self.authority != "replay" {
            return invalid("suite version and replay authority are required");
        }
        self.capability
            .validate()
            .map_err(|error| invalid_value(format!("invalid capability: {error}")))?;
        if self.capability.authority != DiscoveryAuthority::Replay {
            return invalid("conformance capability authority must be replay");
        }
        if self.frames.is_empty() && self.delivery_receipts.is_empty() {
            return invalid("suite requires frames or delivery receipts");
        }
        if self.frames.len() > MAX_FRAMES
            || self.lifecycle_events.len() > MAX_EVENTS
            || self.delivery_receipts.len() > MAX_RECEIPTS
            || self.expectations.len() > MAX_FINDINGS
        {
            return invalid("suite component count exceeds its bound");
        }
        for frame in &self.frames {
            frame
                .validate()
                .map_err(|error| invalid_value(format!("invalid frame: {error}")))?;
            match frame {
                FrameEnvelope::Signal(signal) if signal.header.source.simulated => {}
                FrameEnvelope::Signal(_) => {
                    return invalid("conformance frames must remain simulated replay");
                }
                _ => return invalid("conformance frames must be signal frames"),
            }
        }
        for event in &self.lifecycle_events {
            validate_lifecycle_event(event)?;
            if event.device_id != self.capability.descriptor_id {
                return invalid("lifecycle event device does not match capability");
            }
        }
        for receipt in &self.delivery_receipts {
            receipt
                .validate()
                .map_err(|error| invalid_value(format!("invalid delivery receipt: {error}")))?;
        }
        let mut scenario_ids = HashSet::new();
        let mut pathologies = HashSet::new();
        for expectation in &self.expectations {
            validate_id(&expectation.scenario_id, "scenario_id")?;
            if !scenario_ids.insert(expectation.scenario_id.as_str())
                || !pathologies.insert(expectation.pathology)
            {
                return invalid("pathology scenarios and kinds must be unique");
            }
        }
        let required_pathologies = HashSet::from([
            PathologyKind::CorruptPayload,
            PathologyKind::RateDrift,
            PathologyKind::Gap,
            PathologyKind::Reorder,
            PathologyKind::ClockReset,
        ]);
        if !self.frames.is_empty() && pathologies != required_pathologies {
            return invalid("suite must declare every required pathology");
        }
        if self.frames.is_empty() && !pathologies.is_empty() {
            return invalid("receipt-only suites cannot declare signal pathologies");
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Observed result for one conformance pathology.
pub struct ConformanceFinding {
    /// Bounded scenario identifier; suite expectations require uniqueness.
    pub scenario_id: String,
    /// Pathological behavior exercised by this scenario.
    pub pathology: PathologyKind,
    /// Declared adapter response to the scenario.
    pub expected_outcome: ExpectedOutcome,
    /// Recorded adapter response; equality with expected_outcome determines passed.
    pub observed_outcome: ExpectedOutcome,
    /// Must equal whether expected_outcome and observed_outcome match.
    pub passed: bool,
    /// Nonempty finding description of at most 512 non-control characters.
    pub detail: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Observed adapter lifecycle behaviour during conformance testing.
pub struct LifecycleFinding {
    /// Identifier of the lifecycle transition being reported.
    pub event_id: String,
    /// Capability revision recorded after the transition.
    pub revision: u32,
    /// Recorded lifecycle state label; the receipt validator does not interpret this string.
    pub resulting_state: String,
    /// Producer-reported lifecycle result included in the receipt-wide conjunction.
    pub passed: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Immutable result of executing an adapter conformance suite.
pub struct AdapterConformanceReceipt {
    /// Exact CONFORMANCE_RECEIPT_SCHEMA_V1 identifier.
    pub schema: String,
    /// Receipt identifier of 1–128 non-control characters.
    pub receipt_id: String,
    /// Suite identifier of 1–128 non-control characters.
    pub suite_id: String,
    /// Must be replay; cannot represent hardware qualification.
    pub authority: String,
    /// Must retain REPLAY_QUALIFICATION_BOUNDARY; replay never becomes hardware qualification.
    pub qualification_boundary: String,
    /// Declared sha256:-prefixed suite digest; suite resolution is external.
    pub suite_sha256: String,
    /// Declared sha256:-prefixed capability digest; descriptor resolution is external.
    pub capability_sha256: String,
    /// Up to 4096 sha256:-prefixed frame digest references.
    pub frame_sha256: Vec<String>,
    /// Up to 256 sha256:-prefixed delivery-receipt digest references.
    pub delivery_receipt_sha256: Vec<String>,
    /// Up to 256 recorded lifecycle results included in overall pass computation.
    pub lifecycle: Vec<LifecycleFinding>,
    /// Up to 256 pathology results with bounded detail and consistent per-finding pass bits.
    pub findings: Vec<ConformanceFinding>,
    /// Must equal the conjunction of all lifecycle and pathology pass bits, including empty-list
    /// truth.
    pub passed: bool,
    /// At least one limitation must remain recorded; entries are not individually interpreted here.
    pub limitations: Vec<String>,
    /// Canonical receipt digest computed with its own field replaced by the zero digest.
    pub receipt_sha256: String,
}

impl AdapterConformanceReceipt {
    /// Validate this contract value against its structural and semantic invariants.
    pub fn validate(&self) -> Result<(), ConformanceError> {
        if self.schema != CONFORMANCE_RECEIPT_SCHEMA_V1 {
            return Err(ConformanceError::UnsupportedSchema(self.schema.clone()));
        }
        validate_id(&self.receipt_id, "receipt_id")?;
        validate_id(&self.suite_id, "suite_id")?;
        if self.authority != "replay"
            || self.qualification_boundary != REPLAY_QUALIFICATION_BOUNDARY
        {
            return invalid("receipt must retain the replay-only qualification boundary");
        }
        for digest in std::iter::once(&self.suite_sha256)
            .chain(std::iter::once(&self.capability_sha256))
            .chain(self.frame_sha256.iter())
            .chain(self.delivery_receipt_sha256.iter())
            .chain(std::iter::once(&self.receipt_sha256))
        {
            validate_digest(digest)?;
        }
        if self.frame_sha256.len() > MAX_FRAMES
            || self.delivery_receipt_sha256.len() > MAX_RECEIPTS
            || self.lifecycle.len() > MAX_EVENTS
            || self.findings.len() > MAX_FINDINGS
            || self.limitations.is_empty()
        {
            return invalid("receipt component count is invalid");
        }
        for finding in &self.findings {
            validate_id(&finding.scenario_id, "scenario_id")?;
            validate_text(&finding.detail, 512, "finding detail")?;
            if finding.passed != (finding.expected_outcome == finding.observed_outcome) {
                return invalid("finding pass bit disagrees with outcomes");
            }
        }
        let expected_pass = self.lifecycle.iter().all(|finding| finding.passed)
            && self.findings.iter().all(|finding| finding.passed);
        if self.passed != expected_pass {
            return invalid("receipt pass bit disagrees with findings");
        }
        if self.receipt_sha256 != conformance_receipt_digest(self)? {
            return invalid("conformance receipt digest is invalid");
        }
        Ok(())
    }
}

/// Serialize conformance suite canonically.
pub fn canonical_conformance_suite_json(
    suite: &AdapterConformanceSuite,
) -> Result<String, ConformanceError> {
    suite.validate()?;
    canonical_json(suite)
}

/// Compute the canonical digest for conformance suite.
pub fn conformance_suite_digest(
    suite: &AdapterConformanceSuite,
) -> Result<String, ConformanceError> {
    Ok(digest(&canonical_conformance_suite_json(suite)?))
}

/// Compute the canonical digest for conformance receipt.
pub fn conformance_receipt_digest(
    receipt: &AdapterConformanceReceipt,
) -> Result<String, ConformanceError> {
    let mut unsigned = receipt.clone();
    unsigned.receipt_sha256 = ZERO_DIGEST.to_owned();
    Ok(digest(&canonical_json(&unsigned)?))
}

fn canonical_json<T: Serialize>(value: &T) -> Result<String, ConformanceError> {
    let value = serde_json::to_value(value)
        .map_err(|error| ConformanceError::Serialization(error.to_string()))?;
    serde_json::to_string(&sort_json(value))
        .map_err(|error| ConformanceError::Serialization(error.to_string()))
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

fn digest(value: &str) -> String {
    format!("sha256:{}", hex::encode(Sha256::digest(value.as_bytes())))
}

fn validate_id(value: &str, field: &str) -> Result<(), ConformanceError> {
    validate_text(value, 128, field)
}

fn validate_text(value: &str, maximum: usize, field: &str) -> Result<(), ConformanceError> {
    if value.is_empty() || value.chars().count() > maximum || value.chars().any(char::is_control) {
        return invalid(format!("{field} must be bounded non-control text"));
    }
    Ok(())
}

fn validate_digest(value: &str) -> Result<(), ConformanceError> {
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

fn validate_lifecycle_event(event: &DiscoveryEvent) -> Result<(), ConformanceError> {
    if event.schema_id != CAPABILITY_EVENT_SCHEMA_V1 || event.revision == 0 {
        return invalid("lifecycle event schema and revision are invalid");
    }
    validate_id(&event.event_id, "event_id")?;
    validate_id(&event.device_id, "device_id")?;
    match event.event_type {
        DiscoveryEventType::HotPlugged | DiscoveryEventType::Reconnected => {
            let descriptor = event
                .descriptor
                .as_ref()
                .ok_or_else(|| invalid_value("descriptor transition requires descriptor"))?;
            descriptor
                .validate()
                .map_err(|error| invalid_value(format!("invalid event descriptor: {error}")))?;
            if descriptor.descriptor_id != event.device_id || descriptor.revision != event.revision
            {
                return invalid("event descriptor identity or revision does not match");
            }
        }
        DiscoveryEventType::PermissionLost if event.permission_id.is_none() => {
            return invalid("permission_lost requires permission_id");
        }
        DiscoveryEventType::FirmwareDrift if event.firmware_version.is_none() => {
            return invalid("firmware_drift requires firmware_version");
        }
        DiscoveryEventType::Disconnected if event.reason.is_none() => {
            return invalid("disconnected requires reason");
        }
        _ if event.descriptor.is_some() => {
            return invalid("non-descriptor transition cannot carry descriptor");
        }
        _ => {}
    }
    Ok(())
}

fn invalid<T>(message: impl Into<String>) -> Result<T, ConformanceError> {
    Err(ConformanceError::Invalid(message.into()))
}

fn invalid_value(message: impl Into<String>) -> ConformanceError {
    ConformanceError::Invalid(message.into())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn suite() -> AdapterConformanceSuite {
        serde_json::from_str(include_str!(
            "../../../../tests/fixtures/conformance_suite_v1.json"
        ))
        .expect("shared conformance fixture")
    }

    #[test]
    fn shared_python_suite_validates_and_round_trips() {
        let suite = suite();
        suite.validate().expect("valid shared suite");
        let canonical = canonical_conformance_suite_json(&suite).expect("canonical suite");
        let decoded: AdapterConformanceSuite =
            serde_json::from_str(&canonical).expect("canonical suite decodes");
        assert_eq!(decoded, suite);
    }

    #[test]
    fn shared_suite_digest_is_stable() {
        assert_eq!(
            conformance_suite_digest(&suite()).expect("suite digest"),
            "sha256:a007a9007ad8defae4543e4df83e285f6f478a7edc769a471d20b4d80afcdaa7"
        );
    }

    #[test]
    fn replay_authority_cannot_be_promoted_to_hardware_qualification() {
        let mut suite = suite();
        suite.authority = "hardware_qualified".into();
        assert!(matches!(
            suite.validate(),
            Err(ConformanceError::Invalid(message)) if message.contains("replay authority")
        ));
    }
}
