// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Smartwatch Edge Sync Contracts

//! Versioned smartwatch edge-node, feasibility, replay, and receipt contracts.
//!
//! These types record documented platform constraints and deterministic replay.
//! They do not establish provider entitlement, background guarantees, uniform
//! raw access, exact-device compatibility, or hardware qualification.

use std::collections::{BTreeMap, HashSet};

use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use thiserror::Error;

/// Canonical version-one schema identifier for edge sync suite.
pub const EDGE_SYNC_SUITE_SCHEMA_V1: &str = "fluctara.edge-sync-suite.v1";
/// Canonical version-one schema identifier for edge sync receipt.
pub const EDGE_SYNC_RECEIPT_SCHEMA_V1: &str = "fluctara.edge-sync-receipt.v1";
/// Qualification boundary identifier for edge sync qualification.
pub const EDGE_SYNC_QUALIFICATION_BOUNDARY: &str = "documented_architecture_and_replay_only";

const MAX_WIRE_INTEGER: u64 = 9_007_199_254_740_991;
const MAX_EVENTS: usize = 4_096;
const MAX_RECORD_IDS: usize = 4_096;
const MAX_TEXT_ITEMS: usize = 32;
const ZERO_DIGEST: &str = "sha256:0000000000000000000000000000000000000000000000000000000000000000";
const REQUIRED_PLATFORM_IDS: [&str; 7] = [
    "apple_watch",
    "wear_os",
    "samsung_health",
    "garmin_connect",
    "fitbit_web",
    "oura_cloud",
    "polar_accesslink",
];

#[derive(Debug, Clone, PartialEq, Eq, Error)]
/// Validation failures emitted by the edge sync contract.
pub enum EdgeSyncError {
    #[error("unsupported edge-sync schema: {0}")]
    UnsupportedSchema(String),
    #[error("invalid edge-sync contract: {0}")]
    Invalid(String),
    #[error("edge-sync serialization failed: {0}")]
    Serialization(String),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Supported edge integration modes.
pub enum IntegrationMode {
    DirectLive,
    PlatformStore,
    VendorCloud,
    FileImport,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Availability state of an edge integration mode.
pub enum ModeAvailability {
    Documented,
    Conditional,
    Unavailable,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Background-execution policy advertised by an edge node.
pub enum BackgroundPolicy {
    ForegroundOnly,
    UserSession,
    PermissionGated,
    ProviderManaged,
    NotApplicable,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Lifecycle state of an edge node.
pub enum EdgeNodeState {
    Idle,
    Ready,
    Buffering,
    Offline,
    RelayPending,
    Syncing,
    PermissionLost,
    Degraded,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Mutation represented by an edge synchronization record.
pub enum RecordOperation {
    Upsert,
    Delete,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Authority responsible for timestamps in an edge record.
pub enum ClockAuthority {
    Measured,
    ProviderReported,
    Replay,
    Unknown,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Lifecycle events emitted by the edge synchronization protocol.
pub enum EdgeEventKind {
    GrantPermission,
    RevokePermission,
    Connect,
    Disconnect,
    Ingest,
    BeginRelay,
    Acknowledge,
    ResetCursor,
    ExpireBuffer,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Result of replaying an edge record.
pub enum ReplayOutcome {
    PermissionGranted,
    PermissionRevoked,
    Connected,
    Disconnected,
    Buffered,
    BufferedOffline,
    DuplicateIgnored,
    CorrectionBuffered,
    ClockEpochChanged,
    RejectedPermission,
    RejectedReorder,
    RejectedStaleRevision,
    RejectedCapacity,
    RejectedAcknowledgement,
    RelayStarted,
    Acknowledged,
    CursorResetRequired,
    BufferExpired,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Feasibility evidence for one edge integration mode.
pub struct ModeFeasibility {
    pub mode: IntegrationMode,
    pub availability: ModeAvailability,
    pub requirements: Vec<String>,
    pub limitations: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Platform-level feasibility evidence for edge synchronization.
pub struct PlatformFeasibility {
    pub platform_id: String,
    pub as_of_date: String,
    pub official_sources: Vec<String>,
    pub modes: Vec<ModeFeasibility>,
    pub emulator_available: bool,
    pub uniform_raw_access: bool,
    pub exact_hardware_qualified: bool,
}

impl PlatformFeasibility {
    fn validate(&self) -> Result<(), EdgeSyncError> {
        validate_identifier(&self.platform_id, "platform_id")?;
        validate_date(&self.as_of_date)?;
        if self.official_sources.is_empty() || self.official_sources.len() > 16 {
            return invalid("platform official source count is invalid");
        }
        let mut sources = HashSet::new();
        for source in &self.official_sources {
            if !source.starts_with("https://")
                || source.contains('#')
                || !sources.insert(source.as_str())
            {
                return invalid("official sources must be unique credential-free HTTPS URLs");
            }
        }
        if self.modes.len() != 4 {
            return invalid("platform feasibility must declare four integration modes");
        }
        let mut modes = HashSet::new();
        for mode in &self.modes {
            if !modes.insert(mode.mode) {
                return invalid("platform integration modes must be unique");
            }
            validate_text_items(&mode.requirements, "mode requirements")?;
            validate_text_items(&mode.limitations, "mode limitations")?;
        }
        if self.uniform_raw_access || self.exact_hardware_qualified {
            return invalid("platform evidence cannot claim uniform raw access or qualification");
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Capabilities and constraints advertised by an edge node.
pub struct EdgeNodeDescriptor {
    pub node_id: String,
    pub platform_id: String,
    pub runtime_version: String,
    pub application_version: String,
    pub supported_modes: Vec<IntegrationMode>,
    pub permission_ids: Vec<String>,
    pub background_policy: BackgroundPolicy,
    pub phone_relay_required: bool,
    pub buffer_capacity_records: u32,
    pub buffer_retention_ns: u64,
    pub constraints: Vec<String>,
    pub exact_hardware_qualified: bool,
}

impl EdgeNodeDescriptor {
    fn validate(&self) -> Result<(), EdgeSyncError> {
        validate_identifier(&self.node_id, "node_id")?;
        validate_identifier(&self.platform_id, "platform_id")?;
        validate_text(&self.runtime_version, 96, "runtime_version")?;
        validate_text(&self.application_version, 96, "application_version")?;
        if self.supported_modes.is_empty()
            || self.supported_modes.len() > 4
            || self.supported_modes.iter().collect::<HashSet<_>>().len()
                != self.supported_modes.len()
        {
            return invalid("edge-node supported modes are invalid");
        }
        if self.permission_ids.is_empty()
            || self.permission_ids.len() > 32
            || self.permission_ids.iter().collect::<HashSet<_>>().len() != self.permission_ids.len()
        {
            return invalid("edge-node permission IDs are invalid");
        }
        for permission_id in &self.permission_ids {
            validate_identifier(permission_id, "permission_id")?;
        }
        if self.buffer_capacity_records == 0
            || usize::try_from(self.buffer_capacity_records).unwrap_or(usize::MAX) > MAX_RECORD_IDS
            || self.buffer_retention_ns == 0
            || self.buffer_retention_ns > MAX_WIRE_INTEGER
        {
            return invalid("edge-node buffer bounds are invalid");
        }
        validate_text_items(&self.constraints, "node constraints")?;
        if self.exact_hardware_qualified {
            return invalid("edge-node descriptor cannot qualify hardware");
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Mapping between edge and authority clocks.
pub struct ClockMapping {
    pub source_domain: String,
    pub source_epoch: String,
    pub target_domain: String,
    pub offset_ns: Option<i64>,
    pub drift_ppb: Option<i64>,
    pub uncertainty_ns: u64,
    pub authority: ClockAuthority,
}

impl ClockMapping {
    fn validate(&self) -> Result<(), EdgeSyncError> {
        validate_identifier(&self.source_domain, "source_domain")?;
        validate_identifier(&self.source_epoch, "source_epoch")?;
        validate_identifier(&self.target_domain, "target_domain")?;
        if self.uncertainty_ns > MAX_WIRE_INTEGER {
            return invalid("clock uncertainty exceeds cross-runtime bound");
        }
        if matches!(self.authority, ClockAuthority::Unknown) {
            if self.offset_ns.is_some()
                || self.drift_ppb.is_some()
                || self.uncertainty_ns != MAX_WIRE_INTEGER
            {
                return invalid("unknown clock mapping must remain unbounded");
            }
        } else if self.offset_ns.is_none() || self.drift_ppb.is_none() {
            return invalid("observed clock mapping requires offset and drift");
        }
        if self
            .offset_ns
            .is_some_and(|value| value.unsigned_abs() > MAX_WIRE_INTEGER)
            || self
                .drift_ppb
                .is_some_and(|value| !(-1_000_000_000..=1_000_000_000).contains(&value))
        {
            return invalid("clock correction exceeds its bound");
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Durable cursor delimiting synchronized edge history.
pub struct SyncCursor {
    pub cursor_id: String,
    pub mode: IntegrationMode,
    pub position_sha256: String,
    pub generation: u32,
    pub issued_at_ns: u64,
    pub expires_at_ns: Option<u64>,
}

impl SyncCursor {
    fn validate(&self) -> Result<(), EdgeSyncError> {
        validate_identifier(&self.cursor_id, "cursor_id")?;
        validate_digest(&self.position_sha256)?;
        if self.generation == 0
            || self.issued_at_ns > MAX_WIRE_INTEGER
            || self
                .expires_at_ns
                .is_some_and(|value| value > MAX_WIRE_INTEGER || value <= self.issued_at_ns)
        {
            return invalid("sync cursor generation or expiry is invalid");
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Canonical mutation record exchanged by edge synchronization peers.
pub struct EdgeRecord {
    pub record_id: String,
    pub stream_id: String,
    pub source_record_id: String,
    pub revision: u32,
    pub supersedes_revision: Option<u32>,
    pub operation: RecordOperation,
    pub payload_schema: String,
    pub payload_sha256: String,
    pub source_ticks: u64,
    pub source_sequence: u64,
    pub clock: ClockMapping,
    pub observed_at_ns: u64,
    pub simulated: bool,
}

impl EdgeRecord {
    fn validate(&self) -> Result<(), EdgeSyncError> {
        validate_identifier(&self.record_id, "record_id")?;
        validate_identifier(&self.stream_id, "stream_id")?;
        validate_identifier(&self.source_record_id, "source_record_id")?;
        validate_identifier(&self.payload_schema, "payload_schema")?;
        validate_digest(&self.payload_sha256)?;
        self.clock.validate()?;
        if self.revision == 0
            || self.source_ticks > MAX_WIRE_INTEGER
            || self.source_sequence > MAX_WIRE_INTEGER
            || self.observed_at_ns > MAX_WIRE_INTEGER
            || !self.simulated
        {
            return invalid("edge record bounds or replay authority are invalid");
        }
        if (self.revision == 1 && self.supersedes_revision.is_some())
            || (self.revision > 1 && self.supersedes_revision != Some(self.revision - 1))
        {
            return invalid("edge record correction lineage is invalid");
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Canonical lifecycle event for an edge synchronization session.
pub struct EdgeSyncEvent {
    pub event_id: String,
    pub sequence: u32,
    pub kind: EdgeEventKind,
    pub occurred_at_ns: u64,
    pub permission_id: Option<String>,
    pub record: Option<EdgeRecord>,
    #[serde(default)]
    pub record_ids: Vec<String>,
    pub cursor: Option<SyncCursor>,
    pub expected_outcome: ReplayOutcome,
}

impl EdgeSyncEvent {
    fn validate(&self) -> Result<(), EdgeSyncError> {
        validate_identifier(&self.event_id, "event_id")?;
        if self.sequence == 0
            || usize::try_from(self.sequence).unwrap_or(usize::MAX) > MAX_EVENTS
            || self.occurred_at_ns > MAX_WIRE_INTEGER
            || self.record_ids.len() > MAX_RECORD_IDS
        {
            return invalid("edge-sync event bounds are invalid");
        }
        let permission_event = matches!(
            self.kind,
            EdgeEventKind::GrantPermission | EdgeEventKind::RevokePermission
        );
        if permission_event != self.permission_id.is_some()
            || matches!(self.kind, EdgeEventKind::Ingest) != self.record.is_some()
        {
            return invalid("edge-sync event payload is invalid");
        }
        let acknowledgement = matches!(self.kind, EdgeEventKind::Acknowledge);
        if acknowledgement == self.record_ids.is_empty() || acknowledgement != self.cursor.is_some()
        {
            return invalid("edge-sync acknowledgement payload is invalid");
        }
        if let Some(permission_id) = &self.permission_id {
            validate_identifier(permission_id, "permission_id")?;
        }
        if let Some(record) = &self.record {
            record.validate()?;
            if record.observed_at_ns > self.occurred_at_ns {
                return invalid("record observation cannot follow ingest event");
            }
        }
        for record_id in &self.record_ids {
            validate_identifier(record_id, "acknowledged record_id")?;
        }
        if let Some(cursor) = &self.cursor {
            cursor.validate()?;
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Versioned edge synchronization conformance suite.
pub struct EdgeSyncSuite {
    pub schema: String,
    pub suite_id: String,
    pub suite_version: u32,
    pub authority: String,
    pub qualification_boundary: String,
    pub node: EdgeNodeDescriptor,
    pub platforms: Vec<PlatformFeasibility>,
    pub events: Vec<EdgeSyncEvent>,
}

impl EdgeSyncSuite {
    /// Validate this contract value against its structural and semantic invariants.
    pub fn validate(&self) -> Result<(), EdgeSyncError> {
        if self.schema != EDGE_SYNC_SUITE_SCHEMA_V1 {
            return Err(EdgeSyncError::UnsupportedSchema(self.schema.clone()));
        }
        validate_identifier(&self.suite_id, "suite_id")?;
        if self.suite_version == 0
            || self.authority != "replay"
            || self.qualification_boundary != EDGE_SYNC_QUALIFICATION_BOUNDARY
        {
            return invalid("suite must retain replay authority and qualification boundary");
        }
        self.node.validate()?;
        if self.platforms.len() != REQUIRED_PLATFORM_IDS.len()
            || self.events.is_empty()
            || self.events.len() > MAX_EVENTS
        {
            return invalid("suite platform or event count is invalid");
        }
        let mut platform_ids = HashSet::new();
        for platform in &self.platforms {
            platform.validate()?;
            if !platform_ids.insert(platform.platform_id.as_str()) {
                return invalid("platform IDs must be unique");
            }
        }
        if platform_ids != REQUIRED_PLATFORM_IDS.into_iter().collect()
            || !platform_ids.contains(self.node.platform_id.as_str())
        {
            return invalid("suite required platform families are incomplete");
        }
        let mut event_ids = HashSet::new();
        let permissions: HashSet<&str> = self
            .node
            .permission_ids
            .iter()
            .map(String::as_str)
            .collect();
        let supported_modes: HashSet<IntegrationMode> =
            self.node.supported_modes.iter().copied().collect();
        let mut prior_time = 0;
        for (index, event) in self.events.iter().enumerate() {
            event.validate()?;
            if !event_ids.insert(event.event_id.as_str())
                || usize::try_from(event.sequence).unwrap_or(usize::MAX) != index + 1
                || event.occurred_at_ns < prior_time
            {
                return invalid("event identity, sequence or time is not monotonic");
            }
            if event
                .permission_id
                .as_deref()
                .is_some_and(|permission| !permissions.contains(permission))
                || event
                    .cursor
                    .as_ref()
                    .is_some_and(|cursor| !supported_modes.contains(&cursor.mode))
            {
                return invalid("event payload does not resolve in edge-node descriptor");
            }
            prior_time = event.occurred_at_ns;
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Observed result for one edge synchronization check.
pub struct EdgeSyncFinding {
    pub event_id: String,
    pub sequence: u32,
    pub expected_outcome: ReplayOutcome,
    pub observed_outcome: ReplayOutcome,
    pub resulting_state: EdgeNodeState,
    pub passed: bool,
    pub detail: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Immutable receipt for an edge synchronization conformance run.
pub struct EdgeSyncReceipt {
    pub schema: String,
    pub receipt_id: String,
    pub suite_id: String,
    pub authority: String,
    pub qualification_boundary: String,
    pub suite_sha256: String,
    pub platform_matrix_sha256: String,
    pub findings: Vec<EdgeSyncFinding>,
    pub final_state: EdgeNodeState,
    pub buffered_record_ids: Vec<String>,
    pub cursor_position_sha256: Option<String>,
    pub accepted_records: u64,
    pub duplicate_records: u64,
    pub corrected_records: u64,
    pub rejected_records: u64,
    pub expired_records: u64,
    pub passed: bool,
    pub limitations: Vec<String>,
    pub receipt_sha256: String,
}

impl EdgeSyncReceipt {
    /// Validate this contract value against its structural and semantic invariants.
    pub fn validate(&self) -> Result<(), EdgeSyncError> {
        if self.schema != EDGE_SYNC_RECEIPT_SCHEMA_V1 {
            return Err(EdgeSyncError::UnsupportedSchema(self.schema.clone()));
        }
        validate_identifier(&self.receipt_id, "receipt_id")?;
        validate_identifier(&self.suite_id, "suite_id")?;
        if self.authority != "replay"
            || self.qualification_boundary != EDGE_SYNC_QUALIFICATION_BOUNDARY
            || self.findings.is_empty()
            || self.findings.len() > MAX_EVENTS
            || self.buffered_record_ids.len() > MAX_RECORD_IDS
        {
            return invalid("receipt authority or component count is invalid");
        }
        validate_digest(&self.suite_sha256)?;
        validate_digest(&self.platform_matrix_sha256)?;
        validate_digest(&self.receipt_sha256)?;
        if let Some(cursor) = &self.cursor_position_sha256 {
            validate_digest(cursor)?;
        }
        if self
            .buffered_record_ids
            .iter()
            .collect::<HashSet<_>>()
            .len()
            != self.buffered_record_ids.len()
        {
            return invalid("buffered record IDs must be unique");
        }
        for record_id in &self.buffered_record_ids {
            validate_identifier(record_id, "buffered record_id")?;
        }
        for finding in &self.findings {
            validate_identifier(&finding.event_id, "finding event_id")?;
            validate_text(&finding.detail, 512, "finding detail")?;
            if finding.sequence == 0
                || finding.passed != (finding.expected_outcome == finding.observed_outcome)
            {
                return invalid("finding sequence or pass bit is invalid");
            }
        }
        let counts = [
            self.accepted_records,
            self.duplicate_records,
            self.corrected_records,
            self.rejected_records,
            self.expired_records,
        ];
        if counts.into_iter().any(|count| count > MAX_WIRE_INTEGER)
            || self.passed != self.findings.iter().all(|finding| finding.passed)
        {
            return invalid("receipt counts or pass bit are invalid");
        }
        validate_text_items(&self.limitations, "receipt limitations")?;
        if self.receipt_sha256 != edge_sync_receipt_digest(self)? {
            return invalid("edge-sync receipt digest is invalid");
        }
        Ok(())
    }
}

/// Serialize edge sync suite canonically.
pub fn canonical_edge_sync_suite_json(suite: &EdgeSyncSuite) -> Result<String, EdgeSyncError> {
    suite.validate()?;
    canonical_json(suite)
}

/// Compute the canonical digest for edge sync suite.
pub fn edge_sync_suite_digest(suite: &EdgeSyncSuite) -> Result<String, EdgeSyncError> {
    Ok(digest(&canonical_edge_sync_suite_json(suite)?))
}

/// Compute the canonical digest for edge sync receipt.
pub fn edge_sync_receipt_digest(receipt: &EdgeSyncReceipt) -> Result<String, EdgeSyncError> {
    let mut unsigned = receipt.clone();
    unsigned.receipt_sha256 = ZERO_DIGEST.to_owned();
    Ok(digest(&canonical_json(&unsigned)?))
}

fn canonical_json<T: Serialize>(value: &T) -> Result<String, EdgeSyncError> {
    let value = serde_json::to_value(value)
        .map_err(|error| EdgeSyncError::Serialization(error.to_string()))?;
    serde_json::to_string(&sort_json(value))
        .map_err(|error| EdgeSyncError::Serialization(error.to_string()))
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

fn validate_identifier(value: &str, field: &str) -> Result<(), EdgeSyncError> {
    if value.is_empty()
        || value.chars().count() > 128
        || !value
            .bytes()
            .next()
            .is_some_and(|byte| byte.is_ascii_lowercase() || byte.is_ascii_digit())
        || !value.bytes().all(|byte| {
            byte.is_ascii_lowercase()
                || byte.is_ascii_digit()
                || matches!(byte, b'.' | b'_' | b':' | b'/' | b'+' | b'-')
        })
    {
        return invalid(format!("{field} must be a bounded lowercase identifier"));
    }
    Ok(())
}

fn validate_text(value: &str, maximum: usize, field: &str) -> Result<(), EdgeSyncError> {
    if value.is_empty() || value.chars().count() > maximum || value.chars().any(char::is_control) {
        return invalid(format!("{field} must be bounded non-control text"));
    }
    Ok(())
}

fn validate_text_items(values: &[String], field: &str) -> Result<(), EdgeSyncError> {
    if values.is_empty() || values.len() > MAX_TEXT_ITEMS {
        return invalid(format!("{field} count is invalid"));
    }
    for value in values {
        validate_text(value, 512, field)?;
    }
    Ok(())
}

fn validate_digest(value: &str) -> Result<(), EdgeSyncError> {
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

fn validate_date(value: &str) -> Result<(), EdgeSyncError> {
    let bytes = value.as_bytes();
    if bytes.len() != 10
        || bytes[4] != b'-'
        || bytes[7] != b'-'
        || bytes
            .iter()
            .enumerate()
            .any(|(index, byte)| !matches!(index, 4 | 7) && !byte.is_ascii_digit())
    {
        return invalid("platform as-of date must use YYYY-MM-DD");
    }
    Ok(())
}

fn invalid<T>(message: impl Into<String>) -> Result<T, EdgeSyncError> {
    Err(EdgeSyncError::Invalid(message.into()))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn suite() -> EdgeSyncSuite {
        serde_json::from_str(include_str!(
            "../../../../tests/fixtures/edge_sync_suite_v1.json"
        ))
        .expect("shared edge-sync fixture")
    }

    #[test]
    fn shared_python_suite_validates_and_round_trips() {
        let suite = suite();
        suite.validate().expect("valid shared edge-sync suite");
        let canonical = canonical_edge_sync_suite_json(&suite).expect("canonical suite");
        let decoded: EdgeSyncSuite =
            serde_json::from_str(&canonical).expect("canonical suite decodes");
        assert_eq!(decoded, suite);
    }

    #[test]
    fn shared_suite_digest_is_stable() {
        assert_eq!(
            edge_sync_suite_digest(&suite()).expect("suite digest"),
            "sha256:96ce2ccb7f5ebd853c3aee63d0573bb23662e046a39b2d8695ff86a3f9944b63"
        );
    }

    #[test]
    fn platform_evidence_cannot_claim_qualification_or_uniform_raw_access() {
        let mut qualified_suite = suite();
        qualified_suite.platforms[0].exact_hardware_qualified = true;
        assert!(matches!(
            qualified_suite.validate(),
            Err(EdgeSyncError::Invalid(message)) if message.contains("qualification")
        ));

        let mut uniform_suite = suite();
        uniform_suite.platforms[0].uniform_raw_access = true;
        assert!(matches!(
            uniform_suite.validate(),
            Err(EdgeSyncError::Invalid(message)) if message.contains("uniform raw access")
        ));
    }
}
