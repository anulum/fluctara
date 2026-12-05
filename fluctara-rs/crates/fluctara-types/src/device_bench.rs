// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Device Bench Contract
//! Device bench session captures and evaluated bench records.
//!
//! Mirrors `fluctara.contracts.device_bench`: the same fields, bounds, derived
//! check outcomes and record verdict, and the same canonical digests. A
//! synthetic capture never yields a passing verdict. Signature validation is
//! structural (algorithm and digest binding), as in [`crate::qualification`];
//! cryptographic verification and signer trust are external to this crate.

use std::collections::{BTreeMap, HashSet};

use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use thiserror::Error;

use crate::qualification::DetachedSignature;

/// Canonical version-one schema identifier for a device session capture.
pub const DEVICE_SESSION_CAPTURE_SCHEMA_V1: &str = "fluctara.device-session-capture.v1";
/// Canonical version-one schema identifier for a device bench record.
pub const DEVICE_BENCH_RECORD_SCHEMA_V1: &str = "fluctara.device-bench-record.v1";
/// Canonical version-one schema identifier for a device unit inventory entry.
pub const DEVICE_UNIT_INVENTORY_SCHEMA_V1: &str = "fluctara.device-unit-inventory.v1";
/// Largest integer every producer (browser, Python, Rust) serialises exactly: 2**53 - 1.
pub const MAX_WIRE_INTEGER: u64 = 9_007_199_254_740_991;

const MAX_PACKETS: usize = 2_000_000;
const MAX_PAYLOAD_B64_CHARS: usize = 65_536;
const MAX_LIFECYCLE_EVENTS: usize = 1_024;
const MAX_DECODED_FRAMES: usize = 2_000_000;
const MAX_CHECKS: usize = 128;
const MAX_LIMITATIONS: usize = 32;
const MAX_SCALE_EXPONENT: i32 = 18;
const ZERO_DIGEST: &str = "sha256:0000000000000000000000000000000000000000000000000000000000000000";

#[derive(Debug, Clone, PartialEq, Eq, Error)]
/// Validation failures for device bench contracts.
pub enum DeviceBenchError {
    #[error("unsupported device bench schema: {0}")]
    /// The record names an unsupported schema.
    UnsupportedSchema(String),
    #[error("invalid device bench contract: {0}")]
    /// A bound, order, derivation or digest invariant failed.
    Invalid(String),
    #[error("device bench serialization failed: {0}")]
    /// JSON representation needed for canonicalisation failed.
    Serialization(String),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Which bench tier produced the evidence.
pub enum EvidenceTier {
    /// Built-in test signal or physical phantom; no person involved.
    SignalPath,
    /// Worn by a consenting operator; raw capture stays in private custody.
    OnBody,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Whether a capture came from a live unit or was built as a test fixture.
pub enum CaptureAuthority {
    /// Recorded from a physical unit.
    LiveHardware,
    /// Built synthetically; never hardware evidence.
    SyntheticFixture,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// How captured packet payloads are encoded.
pub enum PayloadEncoding {
    /// Raw transport bytes (Bluetooth notifications, serial chunks).
    TransportBytes,
    /// BrainFlow board rows, row-major little-endian float64.
    BrainflowRowsF64le,
    /// Lab Streaming Layer chunks, little-endian float64.
    LslChunkF64le,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Connection lifecycle event observed by the capturing host.
pub enum LifecycleKind {
    /// The unit connected.
    Connected,
    /// The unit disconnected.
    Disconnected,
    /// The unit reconnected after a disconnect.
    Reconnected,
    /// The host lost permission to the unit.
    PermissionLost,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Comparison between a measured value and its cited limit.
pub enum Comparator {
    /// Equal to the limit.
    Eq,
    /// At most the limit.
    Le,
    /// Below the limit.
    Lt,
    /// At least the limit.
    Ge,
    /// Above the limit.
    Gt,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Derived result of one bench check.
pub enum CheckOutcome {
    /// The measurement satisfies its cited threshold.
    Pass,
    /// The measurement violates its cited threshold.
    Fail,
    /// No cited threshold exists yet; the value is recorded only.
    MeasuredOnly,
    /// The check applies but could not be measured from this capture.
    NotMeasured,
    /// The check does not apply to this capture.
    NotApplicable,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Derived result of one bench record.
pub enum BenchVerdict {
    /// Live unit, every required check passed and the replay passed.
    Pass,
    /// The replay or a required check failed.
    Fail,
    /// Synthetic capture, an unsourced required check, or no required check.
    Incomplete,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Exact unit, transport path, firmware and host software under test.
pub struct BenchTarget {
    /// Catalogue device type identifier.
    pub device_type: String,
    /// Catalogue transport identifier.
    pub transport: String,
    /// Adapter identifier.
    pub adapter_id: String,
    /// Adapter version.
    pub adapter_version: String,
    /// Digest of the unit serial; the raw serial is never recorded.
    pub unit_serial_sha256: String,
    /// Firmware version read from the unit.
    pub firmware_version: String,
    #[serde(default)]
    /// Hardware revision, when the protocol exposes one.
    pub hardware_revision: Option<String>,
    /// Host operating-system identifier.
    pub host_os: String,
    /// Host operating-system version.
    pub host_os_version: String,
    /// Runtime identifier (browser engine, BrainFlow, LSL).
    pub runtime_id: String,
    /// Runtime version.
    pub runtime_version: String,
    /// Application version.
    pub application_version: String,
    /// Bench site identifier.
    pub site_id: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// One transport payload in arrival order.
pub struct CapturedPacket {
    /// Zero-based contiguous position.
    pub index: u64,
    /// Nanoseconds on the host monotonic clock since the capture started.
    pub host_receive_ns: u64,
    /// Transport channel (characteristic, serial port, BrainFlow preset).
    pub channel: String,
    /// Canonical padded base64 of the payload bytes.
    pub payload_b64: String,
    #[serde(default)]
    /// The unit's own sequence counter or timestamp, when its protocol has one.
    pub device_counter: Option<u64>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// One connection lifecycle event on the capture's host clock.
pub struct LifecycleEvent {
    /// Event kind.
    pub event: LifecycleKind,
    /// Nanoseconds on the host monotonic clock since the capture started.
    pub host_receive_ns: u64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// The recorded session of one unit, sealed by its canonical digest.
pub struct DeviceSessionCapture {
    /// Exact [`DEVICE_SESSION_CAPTURE_SCHEMA_V1`] identifier.
    pub schema: String,
    /// Capture identifier.
    pub capture_id: String,
    /// Exact unit and software under test.
    pub target: BenchTarget,
    /// Evidence tier.
    pub tier: EvidenceTier,
    /// Live or synthetic origin.
    pub authority: CaptureAuthority,
    #[serde(default)]
    /// Private custody reference; required for on-body evidence, refused otherwise.
    pub raw_custody_ref: Option<String>,
    /// Procedure the capture followed.
    pub procedure_id: String,
    /// Procedure revision.
    pub procedure_version: u32,
    /// Capture start, UTC microseconds since the Unix epoch.
    pub started_at_utc_us: u64,
    /// Host clock domain identifier.
    pub host_clock_domain: String,
    /// Payload encoding of every packet.
    pub payload_encoding: PayloadEncoding,
    /// Packets in arrival order; at least one.
    pub packets: Vec<CapturedPacket>,
    #[serde(default)]
    /// Lifecycle events in time order.
    pub lifecycle: Vec<LifecycleEvent>,
    #[serde(default)]
    /// Digests of the frames the live adapter produced, for replay comparison.
    pub decoded_frame_sha256: Vec<String>,
    /// Canonical digest with this field zeroed.
    pub capture_sha256: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// An integer measurement `value * 10^scale_exponent` in `unit_ucum`.
pub struct MeasuredValue {
    /// Integer value within the wire bound.
    pub value: i64,
    /// Decimal scale exponent in -18..=18.
    pub scale_exponent: i32,
    /// UCUM unit code.
    pub unit_ucum: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// A limit taken from a cited primary source, in the measurement's scale.
pub struct CitedThreshold {
    /// Comparison against the limit.
    pub comparator: Comparator,
    /// Integer limit within the wire bound.
    pub limit: i64,
    /// Decimal scale exponent; must equal the measurement's.
    pub scale_exponent: i32,
    /// Identifier of the cited source.
    pub source_id: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// One check result whose outcome is derived from its measurement.
pub struct BenchCheck {
    /// Check identifier, unique within a record.
    pub check_id: String,
    /// Whether the verdict depends on this check.
    pub required: bool,
    #[serde(default)]
    /// Measurement; absent only for a not-applicable check.
    pub measured: Option<MeasuredValue>,
    #[serde(default)]
    /// Cited threshold; absent when no source exists yet.
    pub threshold: Option<CitedThreshold>,
    /// Outcome derived from the measurement and threshold.
    pub outcome: CheckOutcome,
    /// Human-readable detail.
    pub detail: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// The evaluated bench result for one capture, sealed by its canonical digest.
pub struct DeviceBenchRecord {
    /// Exact [`DEVICE_BENCH_RECORD_SCHEMA_V1`] identifier.
    pub schema: String,
    /// Record identifier.
    pub record_id: String,
    /// Exact unit and software under test.
    pub target: BenchTarget,
    /// Evidence tier.
    pub tier: EvidenceTier,
    /// Origin of the evaluated capture.
    pub capture_authority: CaptureAuthority,
    /// Procedure the evaluation applied.
    pub procedure_id: String,
    /// Procedure revision.
    pub procedure_version: u32,
    /// Digest of the evaluated capture.
    pub capture_sha256: String,
    /// Capture duration in nanoseconds.
    pub capture_duration_ns: u64,
    /// Evaluator version.
    pub evaluator_version: String,
    /// Identifier of the acceptance policy the thresholds come from.
    pub acceptance_policy_id: String,
    /// Revision of that acceptance policy.
    pub acceptance_policy_version: u32,
    /// Evaluation time, UTC microseconds since the Unix epoch.
    pub evaluated_at_utc_us: u64,
    /// Evaluated checks, 1 to 128 with unique identifiers.
    pub checks: Vec<BenchCheck>,
    /// Digest of the replay conformance receipt; `None` when no replay exists yet.
    pub replay_receipt_sha256: Option<String>,
    /// Whether the replay conformance receipt passed; `None` together with the digest.
    pub replay_passed: Option<bool>,
    /// Verdict derived from authority, checks and replay.
    pub verdict: BenchVerdict,
    /// Stated limitations, 1 to 32 unique entries.
    pub limitations: Vec<String>,
    /// Operator identifier.
    pub operator_id: String,
    #[serde(default)]
    /// Detached signature over `record_sha256`; excluded from the digest.
    pub signature: Option<DetachedSignature>,
    /// Canonical digest with this field zeroed and the signature removed.
    pub record_sha256: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// How a bench unit was obtained.
pub enum UnitAcquisition {
    /// Lent by its manufacturer or owner.
    Loan,
    /// Bought.
    Purchase,
    /// Given.
    Donation,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// One physical unit received for the bench, sealed by its canonical digest.
pub struct DeviceUnitInventory {
    /// Exact [`DEVICE_UNIT_INVENTORY_SCHEMA_V1`] identifier.
    pub schema: String,
    /// Inventory entry identifier.
    pub entry_id: String,
    /// Catalogue device type identifier.
    pub device_type: String,
    /// Digest of the unit serial; the raw serial is never recorded.
    pub unit_serial_sha256: String,
    /// Receipt date, ISO `YYYY-MM-DD`.
    pub received_on: String,
    /// How the unit was obtained.
    pub acquisition: UnitAcquisition,
    /// Who supplied the unit.
    pub supplier: String,
    /// Canonical digest with this field zeroed.
    pub entry_sha256: String,
}

impl DeviceUnitInventory {
    /// Validate identifiers, the serial digest, the calendar date, then the seal.
    pub fn validate(&self) -> Result<(), DeviceBenchError> {
        if self.schema != DEVICE_UNIT_INVENTORY_SCHEMA_V1 {
            return Err(DeviceBenchError::UnsupportedSchema(self.schema.clone()));
        }
        validate_id(&self.entry_id, "entry_id")?;
        validate_id(&self.device_type, "device_type")?;
        validate_digest(&self.unit_serial_sha256)?;
        validate_label(&self.supplier, "supplier")?;
        if !is_calendar_date(&self.received_on) {
            return invalid("received_on must be a calendar date");
        }
        if self.entry_sha256 != device_unit_inventory_digest(self)? {
            return invalid("inventory digest is invalid");
        }
        Ok(())
    }
}

impl DeviceSessionCapture {
    /// Validate bounds, custody, packet and lifecycle order, then the seal.
    pub fn validate(&self) -> Result<(), DeviceBenchError> {
        if self.schema != DEVICE_SESSION_CAPTURE_SCHEMA_V1 {
            return Err(DeviceBenchError::UnsupportedSchema(self.schema.clone()));
        }
        validate_id(&self.capture_id, "capture_id")?;
        self.target.validate()?;
        validate_id(&self.procedure_id, "procedure_id")?;
        validate_id(&self.host_clock_domain, "host_clock_domain")?;
        validate_revision(self.procedure_version)?;
        validate_count(self.started_at_utc_us, "started_at_utc_us")?;
        match (self.tier, &self.raw_custody_ref) {
            (EvidenceTier::OnBody, None) => {
                return invalid("on_body evidence requires raw_custody_ref");
            }
            (EvidenceTier::SignalPath, Some(_)) => {
                return invalid("raw_custody_ref is only valid for on_body evidence");
            }
            (_, Some(reference)) => validate_id(reference, "raw_custody_ref")?,
            (_, None) => {}
        }
        if self.packets.is_empty() || self.packets.len() > MAX_PACKETS {
            return invalid("capture requires at least one packet and at most the packet bound");
        }
        if self.lifecycle.len() > MAX_LIFECYCLE_EVENTS
            || self.decoded_frame_sha256.len() > MAX_DECODED_FRAMES
        {
            return invalid("lifecycle or decoded frame list exceeds its bound");
        }
        for (position, packet) in self.packets.iter().enumerate() {
            if usize::try_from(packet.index).ok() != Some(position) {
                return invalid("packet indices must be contiguous from zero");
            }
            packet.validate()?;
        }
        if self
            .packets
            .windows(2)
            .any(|pair| pair[1].host_receive_ns < pair[0].host_receive_ns)
        {
            return invalid("packet host receive times must not decrease");
        }
        for event in &self.lifecycle {
            validate_count(event.host_receive_ns, "host_receive_ns")?;
        }
        if self
            .lifecycle
            .windows(2)
            .any(|pair| pair[1].host_receive_ns < pair[0].host_receive_ns)
        {
            return invalid("lifecycle times must not decrease");
        }
        for digest in &self.decoded_frame_sha256 {
            validate_digest(digest)?;
        }
        if self.capture_sha256 != device_session_capture_digest(self)? {
            return invalid("capture digest is invalid");
        }
        Ok(())
    }
}

impl BenchTarget {
    /// Validate every identifier, version and the serial digest.
    pub fn validate(&self) -> Result<(), DeviceBenchError> {
        for (value, field) in [
            (&self.device_type, "device_type"),
            (&self.transport, "transport"),
            (&self.adapter_id, "adapter_id"),
            (&self.host_os, "host_os"),
            (&self.runtime_id, "runtime_id"),
            (&self.site_id, "site_id"),
        ] {
            validate_id(value, field)?;
        }
        for (value, field) in [
            (&self.adapter_version, "adapter_version"),
            (&self.firmware_version, "firmware_version"),
            (&self.host_os_version, "host_os_version"),
            (&self.runtime_version, "runtime_version"),
            (&self.application_version, "application_version"),
        ] {
            validate_version(value, field)?;
        }
        if let Some(revision) = &self.hardware_revision {
            validate_version(revision, "hardware_revision")?;
        }
        validate_digest(&self.unit_serial_sha256)
    }
}

impl CapturedPacket {
    /// Validate bounds and the canonical base64 payload.
    pub fn validate(&self) -> Result<(), DeviceBenchError> {
        validate_count(self.index, "index")?;
        validate_count(self.host_receive_ns, "host_receive_ns")?;
        validate_id(&self.channel, "channel")?;
        if let Some(counter) = self.device_counter {
            validate_count(counter, "device_counter")?;
        }
        if self.payload_b64.len() > MAX_PAYLOAD_B64_CHARS || !is_canonical_base64(&self.payload_b64)
        {
            return invalid("payload_b64 must be strict base64");
        }
        Ok(())
    }
}

impl BenchCheck {
    /// Validate bounds and refuse an outcome its measurement does not produce.
    pub fn validate(&self) -> Result<(), DeviceBenchError> {
        validate_id(&self.check_id, "check_id")?;
        validate_label(&self.detail, "detail")?;
        if self.outcome == CheckOutcome::NotApplicable {
            if self.required {
                return invalid("not_applicable checks cannot be required");
            }
            if self.measured.is_some() || self.threshold.is_some() {
                return invalid("not_applicable checks carry no measurement or threshold");
            }
            return Ok(());
        }
        if self.outcome == CheckOutcome::NotMeasured {
            if self.measured.is_some() {
                return invalid("not_measured checks carry no measurement");
            }
            return self
                .threshold
                .as_ref()
                .map_or(Ok(()), CitedThreshold::validate);
        }
        let measured = self
            .measured
            .as_ref()
            .ok_or_else(|| invalid_value("measured value is required for an applicable check"))?;
        measured.validate()?;
        if let Some(threshold) = &self.threshold {
            threshold.validate()?;
            if threshold.scale_exponent != measured.scale_exponent {
                return invalid("threshold scale must match the measured scale");
            }
        }
        if self.outcome != derive_check_outcome(measured, self.threshold.as_ref()) {
            return invalid("check outcome disagrees with its measurement");
        }
        Ok(())
    }
}

impl MeasuredValue {
    /// Validate the value, scale and unit bounds.
    pub fn validate(&self) -> Result<(), DeviceBenchError> {
        validate_signed(self.value, "value")?;
        validate_scale(self.scale_exponent)?;
        if self.unit_ucum.is_empty()
            || self.unit_ucum.len() > 64
            || !self
                .unit_ucum
                .bytes()
                .all(|byte| (0x21..=0x7e).contains(&byte))
        {
            return invalid("unit_ucum must be printable ASCII without spaces");
        }
        Ok(())
    }
}

impl CitedThreshold {
    /// Validate the limit, scale and source identifier.
    pub fn validate(&self) -> Result<(), DeviceBenchError> {
        validate_signed(self.limit, "limit")?;
        validate_scale(self.scale_exponent)?;
        validate_id(&self.source_id, "source_id")
    }
}

impl DeviceBenchRecord {
    /// Validate bounds, derived outcomes and verdict, signature binding, then the seal.
    pub fn validate(&self) -> Result<(), DeviceBenchError> {
        if self.schema != DEVICE_BENCH_RECORD_SCHEMA_V1 {
            return Err(DeviceBenchError::UnsupportedSchema(self.schema.clone()));
        }
        validate_id(&self.record_id, "record_id")?;
        self.target.validate()?;
        validate_id(&self.procedure_id, "procedure_id")?;
        validate_id(&self.operator_id, "operator_id")?;
        validate_revision(self.procedure_version)?;
        validate_version(&self.evaluator_version, "evaluator_version")?;
        validate_id(&self.acceptance_policy_id, "acceptance_policy_id")?;
        validate_revision(self.acceptance_policy_version)?;
        validate_digest(&self.capture_sha256)?;
        match (&self.replay_receipt_sha256, self.replay_passed) {
            (Some(receipt), Some(_)) => validate_digest(receipt)?,
            (None, None) => {}
            _ => return invalid("replay receipt and result must be both present or both absent"),
        }
        validate_count(self.capture_duration_ns, "capture_duration_ns")?;
        validate_count(self.evaluated_at_utc_us, "evaluated_at_utc_us")?;
        if self.checks.is_empty() || self.checks.len() > MAX_CHECKS {
            return invalid("record requires 1 to 128 checks");
        }
        let mut check_ids = HashSet::new();
        for check in &self.checks {
            check.validate()?;
            if !check_ids.insert(check.check_id.as_str()) {
                return invalid("check ids must be unique");
            }
        }
        if self.limitations.is_empty() || self.limitations.len() > MAX_LIMITATIONS {
            return invalid("record requires 1 to 32 limitations");
        }
        let mut limitations = HashSet::new();
        for limitation in &self.limitations {
            validate_label(limitation, "limitation")?;
            if !limitations.insert(limitation.as_str()) {
                return invalid("limitations must be unique");
            }
        }
        if self.verdict != derive_verdict(self.capture_authority, &self.checks, self.replay_passed)
        {
            return invalid("record verdict disagrees with its checks");
        }
        if let Some(signature) = &self.signature
            && (signature.algorithm != "ed25519"
                || Some(signature.signed_sha256.as_str())
                    != self.record_sha256.strip_prefix("sha256:"))
        {
            return invalid("signature must cover record_sha256");
        }
        if self.record_sha256 != device_bench_record_digest(self)? {
            return invalid("record digest is invalid");
        }
        Ok(())
    }
}

/// Return the outcome a measurement and an optional cited threshold produce.
pub fn derive_check_outcome(
    measured: &MeasuredValue,
    threshold: Option<&CitedThreshold>,
) -> CheckOutcome {
    let Some(threshold) = threshold else {
        return CheckOutcome::MeasuredOnly;
    };
    let (value, limit) = (measured.value, threshold.limit);
    let satisfied = match threshold.comparator {
        Comparator::Eq => value == limit,
        Comparator::Le => value <= limit,
        Comparator::Lt => value < limit,
        Comparator::Ge => value >= limit,
        Comparator::Gt => value > limit,
    };
    if satisfied {
        CheckOutcome::Pass
    } else {
        CheckOutcome::Fail
    }
}

/// Return the verdict a record's authority, checks and replay result produce.
pub fn derive_verdict(
    authority: CaptureAuthority,
    checks: &[BenchCheck],
    replay_passed: Option<bool>,
) -> BenchVerdict {
    let mut required = checks.iter().filter(|check| check.required).peekable();
    let has_required = required.peek().is_some();
    let outcomes: Vec<CheckOutcome> = required.map(|check| check.outcome).collect();
    if replay_passed == Some(false) || outcomes.contains(&CheckOutcome::Fail) {
        return BenchVerdict::Fail;
    }
    if replay_passed.is_none()
        || authority == CaptureAuthority::SyntheticFixture
        || !has_required
        || outcomes.contains(&CheckOutcome::MeasuredOnly)
        || outcomes.contains(&CheckOutcome::NotMeasured)
    {
        return BenchVerdict::Incomplete;
    }
    BenchVerdict::Pass
}

/// Compute the canonical digest of a capture with its seal zeroed.
pub fn device_session_capture_digest(
    capture: &DeviceSessionCapture,
) -> Result<String, DeviceBenchError> {
    let mut unsigned = capture.clone();
    unsigned.capture_sha256 = ZERO_DIGEST.to_owned();
    Ok(digest(&canonical_json(&unsigned)?))
}

/// Compute the canonical digest of a record with its seal zeroed and signature removed.
pub fn device_bench_record_digest(record: &DeviceBenchRecord) -> Result<String, DeviceBenchError> {
    let mut unsigned = record.clone();
    unsigned.record_sha256 = ZERO_DIGEST.to_owned();
    unsigned.signature = None;
    Ok(digest(&canonical_json(&unsigned)?))
}

/// Compute the canonical digest of an inventory entry with its seal zeroed.
pub fn device_unit_inventory_digest(
    entry: &DeviceUnitInventory,
) -> Result<String, DeviceBenchError> {
    let mut unsealed = entry.clone();
    unsealed.entry_sha256 = ZERO_DIGEST.to_owned();
    Ok(digest(&canonical_json(&unsealed)?))
}

/// Return whether `value` is an ISO `YYYY-MM-DD` date that exists in the calendar.
fn is_calendar_date(value: &str) -> bool {
    let bytes = value.as_bytes();
    if bytes.len() != 10 || bytes[4] != b'-' || bytes[7] != b'-' {
        return false;
    }
    let number = |range: std::ops::Range<usize>| -> Option<u32> {
        let text = value.get(range)?;
        if text.bytes().all(|byte| byte.is_ascii_digit()) {
            text.parse().ok()
        } else {
            None
        }
    };
    let (Some(year), Some(month), Some(day)) = (number(0..4), number(5..7), number(8..10)) else {
        return false;
    };
    let leap = (year % 4 == 0 && year % 100 != 0) || year % 400 == 0;
    let days = match month {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 if leap => 29,
        2 => 28,
        _ => return false,
    };
    (1..=days).contains(&day)
}

/// Return the recursively sorted compact JSON of a capture, record or inventory entry.
pub fn canonical_device_bench_json<T: Serialize>(value: &T) -> Result<String, DeviceBenchError> {
    canonical_json(value)
}

fn canonical_json<T: Serialize>(value: &T) -> Result<String, DeviceBenchError> {
    let value = serde_json::to_value(value)
        .map_err(|error| DeviceBenchError::Serialization(error.to_string()))?;
    serde_json::to_string(&sort_json(value))
        .map_err(|error| DeviceBenchError::Serialization(error.to_string()))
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

/// Return whether `value` is canonical padded standard base64.
///
/// Canonical means the encoding a conforming encoder would produce for the
/// decoded bytes: padded to a multiple of four, and the unused low bits of the
/// last significant character are zero.
fn is_canonical_base64(value: &str) -> bool {
    const ALPHABET: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let bytes = value.as_bytes();
    if !bytes.len().is_multiple_of(4) {
        return false;
    }
    let padding = bytes.iter().rev().take_while(|&&byte| byte == b'=').count();
    if padding > 2 {
        return false;
    }
    let body = &bytes[..bytes.len() - padding];
    let Some(sextets) = body
        .iter()
        .map(|byte| ALPHABET.iter().position(|candidate| candidate == byte))
        .collect::<Option<Vec<usize>>>()
    else {
        return false;
    };
    match (padding, sextets.last()) {
        (1, Some(last)) => last & 0b11 == 0,
        (2, Some(last)) => last & 0b1111 == 0,
        _ => true,
    }
}

fn validate_id(value: &str, field: &str) -> Result<(), DeviceBenchError> {
    let mut bytes = value.bytes();
    let valid = value.len() <= 128
        && bytes
            .next()
            .is_some_and(|first| first.is_ascii_lowercase() || first.is_ascii_digit())
        && bytes.all(|byte| {
            byte.is_ascii_lowercase() || byte.is_ascii_digit() || b"_.:/+-".contains(&byte)
        });
    if !valid {
        return invalid(format!("{field} must be a lowercase identifier"));
    }
    Ok(())
}

fn validate_version(value: &str, field: &str) -> Result<(), DeviceBenchError> {
    let mut bytes = value.bytes();
    let valid = value.len() <= 64
        && bytes
            .next()
            .is_some_and(|first| first.is_ascii_alphanumeric())
        && bytes.all(|byte| byte.is_ascii_alphanumeric() || b"._+-".contains(&byte));
    if !valid {
        return invalid(format!("{field} must be a version string"));
    }
    Ok(())
}

fn validate_label(value: &str, field: &str) -> Result<(), DeviceBenchError> {
    if value.is_empty() || value.chars().count() > 512 || value.chars().any(char::is_control) {
        return invalid(format!("{field} must be bounded non-control text"));
    }
    Ok(())
}

fn validate_digest(value: &str) -> Result<(), DeviceBenchError> {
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

fn validate_count(value: u64, field: &str) -> Result<(), DeviceBenchError> {
    if value > MAX_WIRE_INTEGER {
        return invalid(format!("{field} exceeds the wire integer bound"));
    }
    Ok(())
}

fn validate_signed(value: i64, field: &str) -> Result<(), DeviceBenchError> {
    if value.unsigned_abs() > MAX_WIRE_INTEGER {
        return invalid(format!("{field} exceeds the wire integer bound"));
    }
    Ok(())
}

fn validate_scale(value: i32) -> Result<(), DeviceBenchError> {
    if !(-MAX_SCALE_EXPONENT..=MAX_SCALE_EXPONENT).contains(&value) {
        return invalid("scale_exponent must be within -18..=18");
    }
    Ok(())
}

fn validate_revision(value: u32) -> Result<(), DeviceBenchError> {
    if value == 0 || value > i32::MAX.unsigned_abs() {
        return invalid("procedure_version must be a positive revision");
    }
    Ok(())
}

fn invalid<T>(message: impl Into<String>) -> Result<T, DeviceBenchError> {
    Err(DeviceBenchError::Invalid(message.into()))
}

fn invalid_value(message: impl Into<String>) -> DeviceBenchError {
    DeviceBenchError::Invalid(message.into())
}

#[cfg(test)]
mod tests {
    use super::*;

    const CAPTURE_DIGEST: &str =
        "sha256:c7d9ead07a2817d920d6e437ce5f75288f6b0738fac953c97283eeca792d0ab3";
    const RECORD_DIGEST: &str =
        "sha256:8eb3feea8231da17b5c711e824c5e34c2382797e784ff0e36fd81599395b7760";

    fn capture() -> DeviceSessionCapture {
        serde_json::from_str(include_str!(
            "../../../../tests/fixtures/device_session_capture_v1.json"
        ))
        .expect("shared capture fixture")
    }

    fn record() -> DeviceBenchRecord {
        serde_json::from_str(include_str!(
            "../../../../tests/fixtures/device_bench_record_v1.json"
        ))
        .expect("shared record fixture")
    }

    fn resealed(mut record: DeviceBenchRecord) -> DeviceBenchRecord {
        record.record_sha256 = device_bench_record_digest(&record).expect("record digest");
        record
    }

    fn invalid_message(result: Result<(), DeviceBenchError>) -> String {
        match result {
            Err(DeviceBenchError::Invalid(message)) => message,
            other => panic!("expected an invalid contract, got {other:?}"),
        }
    }

    #[test]
    fn shared_capture_validates_with_the_python_digest() {
        let capture = capture();
        capture.validate().expect("valid shared capture");
        assert_eq!(capture.capture_sha256, CAPTURE_DIGEST);
        assert_eq!(
            device_session_capture_digest(&capture).expect("capture digest"),
            CAPTURE_DIGEST
        );
        let canonical = canonical_device_bench_json(&capture).expect("canonical capture");
        let decoded: DeviceSessionCapture =
            serde_json::from_str(&canonical).expect("canonical capture decodes");
        assert_eq!(decoded, capture);
    }

    #[test]
    fn shared_record_validates_with_the_python_digest() {
        let record = record();
        record.validate().expect("valid shared record");
        assert_eq!(record.record_sha256, RECORD_DIGEST);
        assert_eq!(
            device_bench_record_digest(&record).expect("record digest"),
            RECORD_DIGEST
        );
        assert_eq!(record.capture_sha256, CAPTURE_DIGEST);
    }

    #[test]
    fn tampered_capture_payload_fails_the_seal() {
        let mut capture = capture();
        capture.packets[1].payload_b64 = "AAAA".into();
        assert_eq!(
            invalid_message(capture.validate()),
            "capture digest is invalid"
        );
    }

    #[test]
    fn non_canonical_base64_is_refused() {
        let mut capture = capture();
        // "QR==" decodes to one byte, but its canonical encoding is "QQ==".
        capture.packets[0].payload_b64 = "QR==".into();
        assert_eq!(
            invalid_message(capture.validate()),
            "payload_b64 must be strict base64"
        );
        assert!(is_canonical_base64("QQ=="));
        assert!(is_canonical_base64(""));
        assert!(!is_canonical_base64("QQ="));
        assert!(!is_canonical_base64("Q==="));
        assert!(!is_canonical_base64("QQ!="));
        assert!(!is_canonical_base64("QUJ="));
        assert!(is_canonical_base64("QUI="));
    }

    #[test]
    fn on_body_evidence_requires_private_custody() {
        let mut capture = capture();
        capture.tier = EvidenceTier::OnBody;
        assert_eq!(
            invalid_message(capture.validate()),
            "on_body evidence requires raw_custody_ref"
        );
    }

    #[test]
    fn synthetic_capture_can_never_pass() {
        let mut record = record();
        record.checks[1].threshold = Some(CitedThreshold {
            comparator: Comparator::Le,
            limit: 50_000,
            scale_exponent: -9,
            source_id: "ti.ads1299.datasheet".into(),
        });
        record.checks[1].outcome = CheckOutcome::Pass;
        record.verdict = BenchVerdict::Pass;
        let synthetic = resealed(record.clone());
        assert_eq!(
            invalid_message(synthetic.validate()),
            "record verdict disagrees with its checks"
        );
        record.capture_authority = CaptureAuthority::LiveHardware;
        resealed(record)
            .validate()
            .expect("live sourced all-pass record");
    }

    #[test]
    fn hand_set_check_outcome_is_refused() {
        let mut record = record();
        record.checks[0].outcome = CheckOutcome::Fail;
        record.verdict = BenchVerdict::Fail;
        assert_eq!(
            invalid_message(resealed(record).validate()),
            "check outcome disagrees with its measurement"
        );
    }

    #[test]
    fn failed_replay_fails_the_record() {
        let mut record = record();
        record.replay_passed = Some(false);
        assert_eq!(
            invalid_message(resealed(record.clone()).validate()),
            "record verdict disagrees with its checks"
        );
        record.verdict = BenchVerdict::Fail;
        resealed(record)
            .validate()
            .expect("failed replay yields fail");
    }

    #[test]
    fn unavailable_replay_keeps_the_record_incomplete() {
        let mut record = record();
        record.replay_receipt_sha256 = None;
        record.replay_passed = None;
        resealed(record.clone())
            .validate()
            .expect("fixture verdict is already incomplete");
        record.replay_passed = Some(true);
        assert_eq!(
            invalid_message(resealed(record).validate()),
            "replay receipt and result must be both present or both absent"
        );
    }

    #[test]
    fn not_measured_checks_carry_no_measurement() {
        let mut record = record();
        record.checks[1].outcome = CheckOutcome::NotMeasured;
        assert_eq!(
            invalid_message(resealed(record.clone()).validate()),
            "not_measured checks carry no measurement"
        );
        record.checks[1].measured = None;
        resealed(record)
            .validate()
            .expect("an unmeasured required check keeps the record incomplete");
    }

    #[test]
    fn signature_must_bind_the_record_digest() {
        let mut record = record();
        record.signature = Some(DetachedSignature {
            algorithm: "ed25519".into(),
            key_id: "bench.operator.fixture.key".into(),
            public_key_b64: "A".repeat(43) + "=",
            signature_b64: "A".repeat(86) + "==",
            signed_sha256: "0".repeat(64),
        });
        assert_eq!(
            invalid_message(record.validate()),
            "signature must cover record_sha256"
        );
        if let Some(signature) = record.signature.as_mut() {
            signature.signed_sha256 = RECORD_DIGEST.trim_start_matches("sha256:").into();
        }
        record.validate().expect("signature excluded from the seal");
    }

    const INVENTORY_DIGEST: &str =
        "sha256:582647238df0117f97a61d0aa13397cf59e098aa94ec39bc775545f3ea18c375";

    fn inventory() -> DeviceUnitInventory {
        serde_json::from_str(include_str!(
            "../../../../tests/fixtures/device_unit_inventory_v1.json"
        ))
        .expect("shared inventory fixture")
    }

    #[test]
    fn shared_inventory_validates_with_the_python_digest() {
        let entry = inventory();
        entry.validate().expect("valid shared inventory");
        assert_eq!(entry.entry_sha256, INVENTORY_DIGEST);
        assert_eq!(
            device_unit_inventory_digest(&entry).expect("inventory digest"),
            INVENTORY_DIGEST
        );
    }

    #[test]
    fn inventory_dates_must_exist_in_the_calendar() {
        assert!(is_calendar_date("2024-02-29"));
        assert!(is_calendar_date("2000-02-29"));
        assert!(!is_calendar_date("1900-02-29"));
        assert!(!is_calendar_date("2026-02-30"));
        assert!(!is_calendar_date("2026-13-01"));
        assert!(!is_calendar_date("2026-12-1a"));
        assert!(!is_calendar_date("03.12.2026"));
        let mut entry = inventory();
        entry.received_on = "2026-02-30".into();
        entry.entry_sha256 = device_unit_inventory_digest(&entry).expect("digest");
        assert_eq!(
            invalid_message(entry.validate()),
            "received_on must be a calendar date"
        );
    }

    #[test]
    fn tampered_inventory_fails_the_seal() {
        let mut entry = inventory();
        entry.supplier = "Someone else.".into();
        assert_eq!(
            invalid_message(entry.validate()),
            "inventory digest is invalid"
        );
    }

    #[test]
    fn a_required_check_without_a_cited_limit_keeps_a_live_record_incomplete() {
        let checks = record().checks;
        assert!(checks[1].required);
        assert_eq!(checks[1].outcome, CheckOutcome::MeasuredOnly);
        let live = CaptureAuthority::LiveHardware;
        assert_eq!(
            derive_verdict(live, &checks[..1], Some(true)),
            BenchVerdict::Pass
        );
        assert_eq!(
            derive_verdict(live, &checks[..2], Some(true)),
            BenchVerdict::Incomplete
        );
    }

    #[test]
    fn a_record_with_no_required_check_stays_incomplete() {
        let mut informational = record().checks[0].clone();
        informational.required = false;
        assert_eq!(informational.outcome, CheckOutcome::Pass);
        let live = CaptureAuthority::LiveHardware;
        assert_eq!(
            derive_verdict(live, &[informational], Some(true)),
            BenchVerdict::Incomplete
        );
        assert_eq!(
            derive_verdict(live, &[], Some(true)),
            BenchVerdict::Incomplete
        );
    }

    #[test]
    fn unknown_schema_fails_closed() {
        let mut record = record();
        record.schema = "fluctara.device-bench-record.v2".into();
        assert!(matches!(
            record.validate(),
            Err(DeviceBenchError::UnsupportedSchema(_))
        ));
    }
}
