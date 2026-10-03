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
    /// Suite or receipt carries an unsupported edge-sync wire schema.
    UnsupportedSchema(String),
    #[error("invalid edge-sync contract: {0}")]
    /// A replay boundary, identity, order, clock, buffer or digest invariant failed.
    Invalid(String),
    #[error("edge-sync serialization failed: {0}")]
    /// Canonical JSON representation failed.
    Serialization(String),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Supported edge integration modes.
pub enum IntegrationMode {
    /// Direct live integration mode is declared; this contract does not grant live access.
    DirectLive,
    /// Integration through the platform's retained health/data store.
    PlatformStore,
    /// Integration through a vendor cloud service.
    VendorCloud,
    /// Integration through imported files.
    FileImport,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Availability state of an edge integration mode.
pub enum ModeAvailability {
    /// Architecture is described by retained sources; not proof of working provider access.
    Documented,
    /// Mode depends on explicit prerequisites.
    Conditional,
    /// Mode is declared unavailable.
    Unavailable,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Background-execution policy advertised by an edge node.
pub enum BackgroundPolicy {
    /// Execution requires a foreground application.
    ForegroundOnly,
    /// Execution is tied to an explicit user session.
    UserSession,
    /// Execution depends on runtime permission.
    PermissionGated,
    /// Execution scheduling is controlled by the provider.
    ProviderManaged,
    /// Background policy does not apply to this mode.
    NotApplicable,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Lifecycle state of an edge node.
pub enum EdgeNodeState {
    /// Node has no active readiness or synchronization state.
    Idle,
    /// Node is reported ready for the admitted replay workflow.
    Ready,
    /// Node is buffering records locally.
    Buffering,
    /// Node is offline.
    Offline,
    /// Node awaits a phone/relay path.
    RelayPending,
    /// Node is synchronizing retained records.
    Syncing,
    /// Node has lost a required permission.
    PermissionLost,
    /// Node operates with reduced declared capability.
    Degraded,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Mutation represented by an edge synchronization record.
pub enum RecordOperation {
    /// Record inserts or replaces a versioned source observation.
    Upsert,
    /// Record represents deletion without losing its version lineage.
    Delete,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Authority responsible for timestamps in an edge record.
pub enum ClockAuthority {
    /// Clock mapping is declared measured; fit verification remains external.
    Measured,
    /// Clock mapping is declared by the provider.
    ProviderReported,
    /// Clock mapping belongs to retained replay evidence.
    Replay,
    /// Clock mapping is unknown; offset/drift must be absent and uncertainty maximally unbounded.
    Unknown,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Lifecycle events emitted by the edge synchronization protocol.
pub enum EdgeEventKind {
    /// Replay event records permission being granted.
    GrantPermission,
    /// Replay event records permission being revoked.
    RevokePermission,
    /// Replay event records connection of the edge node.
    Connect,
    /// Replay event records disconnection of the edge node.
    Disconnect,
    /// Replay event carries exactly one record to ingest.
    Ingest,
    /// Replay event requests relay of retained records.
    BeginRelay,
    /// Replay event carries nonempty record IDs and a cursor acknowledgment.
    Acknowledge,
    /// Replay event requests cursor reset.
    ResetCursor,
    /// Replay event expires retained buffer contents.
    ExpireBuffer,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Result of replaying an edge record.
pub enum ReplayOutcome {
    /// Replay reports a granted permission.
    PermissionGranted,
    /// Replay reports a revoked permission.
    PermissionRevoked,
    /// Replay reports a connected node.
    Connected,
    /// Replay reports a disconnected node.
    Disconnected,
    /// Ingested record was retained in the local buffer.
    Buffered,
    /// Ingested record was retained while offline.
    BufferedOffline,
    /// Previously processed record was ignored as a duplicate.
    DuplicateIgnored,
    /// Corrected source-record version was retained.
    CorrectionBuffered,
    /// Replay detected a changed source-clock incarnation.
    ClockEpochChanged,
    /// Operation rejected because permission was unavailable.
    RejectedPermission,
    /// Record rejected for out-of-order source sequence.
    RejectedReorder,
    /// Record rejected for a stale revision.
    RejectedStaleRevision,
    /// Record rejected because buffer capacity was exhausted.
    RejectedCapacity,
    /// Acknowledgment rejected for invalid scope or cursor.
    RejectedAcknowledgement,
    /// Relay of buffered records began.
    RelayStarted,
    /// Retained records were acknowledged.
    Acknowledged,
    /// Cursor reset is required before synchronization can continue.
    CursorResetRequired,
    /// Retention expiry removed buffered record payloads in replay.
    BufferExpired,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Feasibility evidence for one edge integration mode.
pub struct ModeFeasibility {
    /// Integration mode described by feasibility or a synchronization cursor.
    pub mode: IntegrationMode,
    /// Declared feasibility status; no current provider entitlement is inferred.
    pub availability: ModeAvailability,
    /// One to 32 nonempty prerequisite strings, each at most 512 non-control characters.
    pub requirements: Vec<String>,
    /// One to 32 nonempty limitation strings, each at most 512 non-control characters.
    pub limitations: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Platform-level feasibility evidence for edge synchronization.
pub struct PlatformFeasibility {
    /// Bounded lowercase ASCII platform-family identifier.
    pub platform_id: String,
    /// Source-snapshot date in YYYY-MM-DD shape; calendar validity is not parsed.
    pub as_of_date: String,
    /// One to 16 distinct declared HTTPS URLs without fragments; source authority/content is not
    /// fetched.
    pub official_sources: Vec<String>,
    /// Exactly four distinct integration modes, each retaining prerequisites and limitations.
    pub modes: Vec<ModeFeasibility>,
    /// Declared emulator availability at the recorded source date.
    pub emulator_available: bool,
    /// Must be false; architecture/replay evidence cannot establish uniform raw access.
    pub uniform_raw_access: bool,
    /// Must be false; platform or node architecture cannot qualify hardware.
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
    /// Bounded lowercase ASCII edge-node identity.
    pub node_id: String,
    /// Bounded lowercase ASCII platform-family identifier.
    pub platform_id: String,
    /// Runtime version of 1–96 non-control characters.
    pub runtime_version: String,
    /// Application version of 1–96 non-control characters.
    pub application_version: String,
    /// One to four distinct modes advertised by this node.
    pub supported_modes: Vec<IntegrationMode>,
    /// One to 32 distinct bounded lowercase permission identifiers.
    pub permission_ids: Vec<String>,
    /// Declared execution policy; not a guarantee of actual scheduling.
    pub background_policy: BackgroundPolicy,
    /// Whether a companion-phone relay is declared necessary.
    pub phone_relay_required: bool,
    /// Positive local buffer capacity no greater than 4096 records.
    pub buffer_capacity_records: u32,
    /// Positive declared retention interval in nanoseconds, bounded by MAX_WIRE_INTEGER.
    pub buffer_retention_ns: u64,
    /// One to 32 bounded implementation constraints preserved with the node.
    pub constraints: Vec<String>,
    /// Must be false; platform or node architecture cannot qualify hardware.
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
    /// Bounded lowercase identifier of the source clock domain.
    pub source_domain: String,
    /// Bounded lowercase source-clock incarnation identifier.
    pub source_epoch: String,
    /// Bounded lowercase identifier of the authority clock domain.
    pub target_domain: String,
    /// Signed source-to-target offset in nanoseconds, absolute value bounded by MAX_WIRE_INTEGER;
    /// absent for Unknown.
    pub offset_ns: Option<i64>,
    /// Signed rate correction in ±1000000000 parts per billion; absent for Unknown.
    pub drift_ppb: Option<i64>,
    /// Declared uncertainty in nanoseconds; Unknown requires MAX_WIRE_INTEGER exactly.
    pub uncertainty_ns: u64,
    /// Declared timestamp authority controlling unknown vs observed mapping fields.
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
    /// Bounded lowercase cursor identifier.
    pub cursor_id: String,
    /// Integration mode described by feasibility or a synchronization cursor.
    pub mode: IntegrationMode,
    /// sha256:-prefixed lowercase 64-hex reference for the synchronization position.
    pub position_sha256: String,
    /// Positive cursor incarnation used to distinguish resets.
    pub generation: u32,
    /// Declared cursor issue time in nanoseconds, bounded by MAX_WIRE_INTEGER.
    pub issued_at_ns: u64,
    /// Optional expiry in the same time basis, strictly later than issue and within the wire bound.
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
    /// Bounded lowercase immutable mutation-record identifier.
    pub record_id: String,
    /// Bounded lowercase source-stream identifier.
    pub stream_id: String,
    /// Bounded lowercase identity of the logical source observation being versioned.
    pub source_record_id: String,
    /// Positive source-record revision.
    pub revision: u32,
    /// Absent for revision 1; otherwise exactly revision minus one.
    pub supersedes_revision: Option<u32>,
    /// Declared upsert/delete mutation preserving source-record lineage.
    pub operation: RecordOperation,
    /// Bounded lowercase payload contract identifier.
    pub payload_schema: String,
    /// sha256:-prefixed lowercase 64-hex payload reference; content is not fetched.
    pub payload_sha256: String,
    /// Uncorrected source-clock ticks no greater than MAX_WIRE_INTEGER.
    pub source_ticks: u64,
    /// Source-stream ordinal no greater than MAX_WIRE_INTEGER.
    pub source_sequence: u64,
    /// Explicit validated source-to-authority mapping, preserving unknown time.
    pub clock: ClockMapping,
    /// Declared record observation time in nanoseconds; cannot follow its ingest event.
    pub observed_at_ns: u64,
    /// Must be true for this replay contract; measured-device authority is not admitted.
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
    /// Bounded lowercase event identifier, unique within a suite.
    pub event_id: String,
    /// Positive event ordinal, exactly its one-based suite position and at most 4096.
    pub sequence: u32,
    /// Lifecycle event controlling which optional payload fields may be present.
    pub kind: EdgeEventKind,
    /// Event time in nanoseconds, wire-bounded and nondecreasing across the suite.
    pub occurred_at_ns: u64,
    /// Present only for GrantPermission/RevokePermission and resolves to a node permission.
    pub permission_id: Option<String>,
    /// Present exactly for Ingest; nested record must remain simulated and structurally valid.
    pub record: Option<EdgeRecord>,
    #[serde(default)]
    /// Nonempty only for Acknowledge; up to 4096 bounded record references.
    pub record_ids: Vec<String>,
    /// Present exactly for Acknowledge; its mode must be advertised by the node.
    pub cursor: Option<SyncCursor>,
    /// Declared replay outcome used for finding comparison.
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
    /// Exact EDGE_SYNC_SUITE_SCHEMA_V1 identifier.
    pub schema: String,
    /// Bounded lowercase replay-suite identity.
    pub suite_id: String,
    /// Positive replay-suite version.
    pub suite_version: u32,
    /// Must remain replay for suites and receipts; no actual-device authority is established.
    pub authority: String,
    /// Must retain EDGE_SYNC_QUALIFICATION_BOUNDARY.
    pub qualification_boundary: String,
    /// Declared edge-node architecture whose constraints/buffer bounds are validated.
    pub node: EdgeNodeDescriptor,
    /// Exactly the seven required platform families, with unique IDs and source/feasibility
    /// boundaries.
    pub platforms: Vec<PlatformFeasibility>,
    /// One to 4096 validated lifecycle events with unique IDs, consecutive sequence and
    /// nondecreasing time.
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
    /// Bounded lowercase event identifier, unique within a suite.
    pub event_id: String,
    /// Positive ordinal of the reported event; receipt validation does not resolve suite position.
    pub sequence: u32,
    /// Declared replay outcome used for finding comparison.
    pub expected_outcome: ReplayOutcome,
    /// Recorded replay response compared with expected_outcome.
    pub observed_outcome: ReplayOutcome,
    /// Reported node state after the event; receipt validation does not simulate the transition.
    pub resulting_state: EdgeNodeState,
    /// Must equal expected_outcome == observed_outcome.
    pub passed: bool,
    /// Nonempty finding detail of at most 512 non-control characters.
    pub detail: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Immutable receipt for an edge synchronization conformance run.
pub struct EdgeSyncReceipt {
    /// Exact EDGE_SYNC_RECEIPT_SCHEMA_V1 identifier.
    pub schema: String,
    /// Bounded lowercase receipt identity.
    pub receipt_id: String,
    /// Bounded lowercase replay-suite identity.
    pub suite_id: String,
    /// Must remain replay for suites and receipts; no actual-device authority is established.
    pub authority: String,
    /// Must retain EDGE_SYNC_QUALIFICATION_BOUNDARY.
    pub qualification_boundary: String,
    /// sha256:-prefixed suite digest reference; resolved input equality is external.
    pub suite_sha256: String,
    /// sha256:-prefixed declared platform-matrix digest reference.
    pub platform_matrix_sha256: String,
    /// One to 4096 validated findings whose pass bits determine overall passed.
    pub findings: Vec<EdgeSyncFinding>,
    /// Reported final node state; not independently replayed by receipt.validate.
    pub final_state: EdgeNodeState,
    /// Up to 4096 unique bounded identifiers retained in the final replay buffer.
    pub buffered_record_ids: Vec<String>,
    /// Optional sha256:-prefixed final cursor reference.
    pub cursor_position_sha256: Option<String>,
    /// Reported accepted-record count no greater than MAX_WIRE_INTEGER.
    pub accepted_records: u64,
    /// Reported duplicate-record count no greater than MAX_WIRE_INTEGER.
    pub duplicate_records: u64,
    /// Reported corrected-record count no greater than MAX_WIRE_INTEGER.
    pub corrected_records: u64,
    /// Reported rejected-record count no greater than MAX_WIRE_INTEGER.
    pub rejected_records: u64,
    /// Reported expired-record count no greater than MAX_WIRE_INTEGER.
    pub expired_records: u64,
    /// Must equal the conjunction of every retained finding's pass bit.
    pub passed: bool,
    /// One to 32 nonempty limitation strings, each at most 512 non-control characters.
    pub limitations: Vec<String>,
    /// Canonical receipt digest recomputed with its own field replaced by the zero digest.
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
