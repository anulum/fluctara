// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Capability Discovery Contracts

//! Versioned device-capability discovery and negotiation wire contracts.
//!
//! These records describe observed runtime capabilities. A catalogue or
//! marketing model name never supplies capability authority, and an unknown
//! device's actuator can only be represented as unqualified output.

use std::collections::{HashMap, HashSet};

use serde::{Deserialize, Serialize};
use thiserror::Error;

use crate::actuation::{LimitCertainty, QualificationState};

/// Descriptor schema identifier.
pub const CAPABILITY_DESCRIPTOR_SCHEMA_V1: &str = "fluctara.capability-descriptor.v1";
/// Discovery-event schema identifier.
pub const CAPABILITY_EVENT_SCHEMA_V1: &str = "fluctara.capability-event.v1";
/// Negotiation-request schema identifier.
pub const CAPABILITY_NEGOTIATION_REQUEST_SCHEMA_V1: &str =
    "fluctara.capability-negotiation-request.v1";
/// Negotiation-result schema identifier.
pub const CAPABILITY_NEGOTIATION_RESULT_SCHEMA_V1: &str =
    "fluctara.capability-negotiation-result.v1";

/// Capability validation failure.
#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum CapabilityError {
    /// A schema identifier does not match the expected v1 contract.
    #[error("unsupported capability schema: {0}")]
    UnsupportedSchema(String),
    /// A structural or cross-reference invariant failed.
    #[error("invalid capability contract: {0}")]
    Invalid(String),
}

/// Direction of one capability channel.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CapabilityRole {
    /// Channel supplies acquired input rather than actuator output.
    Sensor,
    /// Channel exposes output; unknown-device actuators must remain unqualified.
    Actuator,
}

/// Authority that supplied an observation.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DiscoveryAuthority {
    /// Producer declares an actual measurement as the discovery source.
    Measured,
    /// Capability was reported by the device.
    DeviceReported,
    /// Capability was reported by an adapter.
    AdapterReported,
    /// Capability originates from retained replay data.
    Replay,
    /// Capability originates from simulation.
    Simulated,
    /// No capability observation authority is available.
    Unavailable,
}

/// Current device availability.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DeviceCapabilityState {
    /// Device is declared available; descriptor validation requires channels and available
    /// authority.
    Present,
    /// Device is declared partially available; descriptor validation still requires observed
    /// channels.
    Degraded,
    /// Availability is affected by lost permission.
    PermissionLost,
    /// Observed firmware differs from the expected state.
    FirmwareDrift,
    /// Device is declared disconnected.
    Disconnected,
    /// Device availability is unknown or unavailable.
    Unavailable,
}

/// Runtime permission state.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PermissionState {
    /// Runtime permission is recorded as granted.
    Granted,
    /// Runtime permission is recorded as denied.
    Denied,
    /// Permission requires a user prompt before use.
    PromptRequired,
    /// Permission information is unavailable.
    Unavailable,
}

/// Calibration state.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CalibrationState {
    /// Producer declares calibration current; negotiation can require this state.
    Current,
    /// Producer declares calibration expired.
    Expired,
    /// No calibration record is supplied.
    Missing,
    /// Calibration is declared inapplicable to this channel.
    NotApplicable,
    /// Calibration state is unknown.
    Unknown,
}

/// Runtime transport kind.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TransportKind {
    /// Universal Serial Bus transport.
    Usb,
    /// Serial-port transport.
    Serial,
    /// Bluetooth Low Energy transport.
    Ble,
    /// Wi-Fi transport.
    Wifi,
    /// API exposed locally on the host.
    LocalApi,
    /// Remote cloud API transport.
    CloudApi,
    /// File-backed transport.
    File,
    /// Retained-data replay transport.
    Replay,
    /// Synthetic data transport.
    Synthetic,
    /// Transport outside the listed categories.
    Other,
}

/// Scalar wire representation.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SampleType {
    /// Single-precision floating sample representation.
    Float32,
    /// Double-precision floating sample representation.
    Float64,
    /// Signed 16-bit sample representation.
    Int16,
    /// Signed 24-bit sample representation.
    Int24,
    /// Signed 32-bit sample representation.
    Int32,
    /// Unsigned 8-bit sample representation.
    Uint8,
    /// Boolean sample representation.
    Boolean,
    /// Event-oriented sample representation.
    Event,
    /// Structured sample representation.
    Structured,
}

/// Binary byte order.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ByteOrder {
    /// Least significant byte first.
    LittleEndian,
    /// Most significant byte first.
    BigEndian,
    /// Byte ordering does not apply to the declared format.
    NotApplicable,
}

/// Clock-alignment mechanism.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ClockSynchronization {
    /// Precision Time Protocol synchronization is declared.
    Ptp,
    /// Network Time Protocol synchronization is declared.
    Ntp,
    /// Clock is declared aligned to the host.
    HostAligned,
    /// Device-local monotonic clock with no implicit host alignment.
    DeviceMonotonic,
    /// Clock is explicitly declared unsynchronized.
    Unsynchronized,
    /// Synchronization mechanism is unknown.
    Unknown,
}

/// Discovery transition kind.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DiscoveryEventType {
    /// Device was newly discovered with a descriptor transition.
    HotPlugged,
    /// A runtime permission-loss transition was recorded.
    PermissionLost,
    /// A firmware-drift transition was recorded.
    FirmwareDrift,
    /// A disconnect transition was recorded.
    Disconnected,
    /// Device reappeared with a descriptor transition.
    Reconnected,
}

/// Runtime identity, separate from optional marketing metadata.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DeviceIdentity {
    /// Runtime identity that must equal the containing descriptor_id.
    pub runtime_device_id: String,
    /// Optional reported manufacturer; marketing metadata supplies no capability authority.
    pub manufacturer: Option<String>,
    /// Optional reported model name; does not qualify a device.
    pub model_name: Option<String>,
    /// Optional reported hardware revision.
    pub hardware_revision: Option<String>,
    /// Optional reported firmware version; lifecycle/qualification resolution is external.
    pub firmware_version: Option<String>,
    /// Optional reported application version.
    pub application_version: Option<String>,
    /// Optional catalogue label, separate from observed runtime identity.
    pub catalogue_type: Option<String>,
    /// True when identity is not qualified; actuator channels must then be UnqualifiedOutput.
    pub unknown_device: bool,
}

/// Supported rate interval.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RateRange {
    /// Finite positive lower rate bound in samples or updates per second.
    pub minimum_hz: f64,
    /// Finite upper rate bound in samples or updates per second, no smaller than minimum.
    pub maximum_hz: f64,
    /// Optional preferred rate; comparisons check bounds but do not independently reject NaN.
    pub preferred_hz: Option<f64>,
    #[serde(default)]
    /// Reported discrete rates considered by negotiation; individual entries are not validated by
    /// descriptor.validate.
    pub supported_hz: Vec<f64>,
}

/// One concrete channel wire format.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DataFormat {
    /// Declared wire-format identifier used for exact negotiation matching.
    pub format_id: String,
    /// Reported media-type label; format details are not decoded by descriptor validation.
    pub media_type: String,
    /// Declared scalar/event representation.
    pub sample_type: SampleType,
    /// Declared channel count in this format; no positivity check is applied by descriptor
    /// validation.
    pub channel_count: u32,
    /// Declared binary ordering; not inferred from the transport.
    pub byte_order: ByteOrder,
    /// Optional declared data layout string.
    pub layout: Option<String>,
}

/// Observed timestamp source and error ceiling.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ClockDescriptor {
    /// Declared clock identifier; resolution and clock provenance are external.
    pub clock_id: String,
    /// Declared clock-domain label; this descriptor is not the scientific-time domain registry.
    pub domain: String,
    /// Declared clock-alignment mechanism.
    pub synchronization: ClockSynchronization,
    /// Reported clock resolution in nanoseconds.
    pub resolution_ns: u64,
    /// Reported maximum clock error in nanoseconds, compared with the negotiation requirement.
    pub maximum_error_ns: u64,
    /// Reported signed clock-rate drift in parts per million; descriptor validation does not bound
    /// it.
    pub drift_ppm: f64,
    /// Declared producer authority for this observation; not independent qualification.
    pub authority: DiscoveryAuthority,
}

/// Delivery or health telemetry exposed by a channel.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TelemetryDescriptor {
    /// Telemetry identifier matched by required_telemetry_ids.
    pub telemetry_id: String,
    /// Declared physical/telemetry quantity name.
    pub quantity: String,
    /// Declared unit string; unit syntax and physical compatibility are external.
    pub unit: String,
    /// True when telemetry is reported available; required telemetry must have this flag.
    pub available: bool,
    /// Declared producer authority for this observation; not independent qualification.
    pub authority: DiscoveryAuthority,
    /// Optional reported telemetry update-rate interval.
    pub rate: Option<RateRange>,
}

/// Calibration provenance.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CalibrationDescriptor {
    /// Reported calibration state; negotiation may require Current.
    pub state: CalibrationState,
    /// Optional calibration record identifier.
    pub calibration_id: Option<String>,
    /// Optional declared calibration observation time in nanoseconds; clock basis is external.
    pub observed_at_ns: Option<u64>,
    /// Optional declared calibration expiry time in nanoseconds; expiry is not computed by this
    /// validator.
    pub expires_at_ns: Option<u64>,
    /// Declared producer authority for this observation; not independent qualification.
    pub authority: DiscoveryAuthority,
    /// Optional provenance reference; referenced evidence is not resolved here.
    pub source_ref: Option<String>,
}

/// Physical quantity bound and certainty.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PhysicalLimit {
    /// Declared identifier for this physical quantity bound.
    pub limit_id: String,
    /// Declared physical/telemetry quantity name.
    pub quantity: String,
    /// Declared unit string; unit syntax and physical compatibility are external.
    pub unit: String,
    /// Optional reported physical lower bound; None preserves an unknown lower endpoint.
    pub minimum: Option<f64>,
    /// Optional reported physical upper bound; None preserves an unknown upper endpoint.
    pub maximum: Option<f64>,
    /// Declared certainty of the bound; not inferred from the reported scalar.
    pub certainty: LimitCertainty,
    /// Optional provenance reference; referenced evidence is not resolved here.
    pub source_ref: Option<String>,
}

/// Runtime permission needed by channels.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PermissionDescriptor {
    /// Nonempty identifier unique within the descriptor permission list.
    pub permission_id: String,
    /// Reported runtime permission state used by negotiation.
    pub state: PermissionState,
    /// Declared permission scope; the crate does not grant permissions.
    pub scope: String,
    /// Declared observation time in nanoseconds; the containing producer supplies the clock basis.
    pub observed_at_ns: u64,
}

/// Observed device transport.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TransportDescriptor {
    /// Nonempty transport identifier unique within the descriptor.
    pub transport_id: String,
    /// Reported transport kind used for requirement matching.
    pub kind: TransportKind,
    /// Reported transport protocol name/version.
    pub protocol: String,
    /// Whether bidirectional communication is reported.
    pub bidirectional: bool,
    /// Whether encryption is reported; this flag does not verify encryption.
    pub encrypted: bool,
    /// Declared producer authority for this observation; not independent qualification.
    pub authority: DiscoveryAuthority,
}

/// Named bounded capability reduction.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DegradedMode {
    /// Nonempty degraded-mode identifier unique within the descriptor.
    pub mode_id: String,
    /// Reported reason for a capability reduction or lifecycle transition.
    pub reason: String,
    #[serde(default)]
    /// Channel references validated to exist; this list is not applied by the negotiate helper.
    pub disabled_channel_ids: Vec<String>,
    /// Optional declared degraded-rate ceiling; the negotiate helper does not apply it.
    pub maximum_rate_hz: Option<f64>,
}

/// Discovered sensor or actuator channel.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CapabilityChannel {
    /// Nonempty channel identifier unique within the descriptor.
    pub channel_id: String,
    /// Whether the channel supplies sensor input or actuator output.
    pub role: CapabilityRole,
    /// Declared modality identifier matched exactly against consumer requirements.
    pub modality_id: String,
    /// Nonempty declared placement list; negotiation accepts any overlap with required sites.
    pub site_ids: Vec<String>,
    /// Reported channel rate interval checked for finite positive ordered endpoints.
    pub rate: RateRange,
    /// Nonempty reported format list; negotiation matches format_id only.
    pub formats: Vec<DataFormat>,
    /// Reported timestamp source/error values; qualification remains separate.
    pub clock: ClockDescriptor,
    /// References resolving to descriptor transports; negotiation requires an eligible transport.
    pub transport_ids: Vec<String>,
    #[serde(default)]
    /// References resolving to descriptor permissions; all required permissions must be Granted.
    pub permission_ids: Vec<String>,
    #[serde(default)]
    /// Reported telemetry entries available for exact ID/available matching.
    pub telemetry: Vec<TelemetryDescriptor>,
    /// Reported calibration state/provenance; no calibration artifact verification occurs here.
    pub calibration: CalibrationDescriptor,
    #[serde(default)]
    /// Reported physical limits; descriptor validation does not validate individual bounds.
    pub limits: Vec<PhysicalLimit>,
    /// Declared actuation qualification state; unknown-device actuators must remain
    /// UnqualifiedOutput.
    pub qualification_state: QualificationState,
    #[serde(default)]
    /// References resolving to declared degraded modes.
    pub degraded_mode_ids: Vec<String>,
}

/// Versioned snapshot of one device's runtime capabilities.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CapabilityDescriptor {
    #[serde(rename = "schema")]
    /// Exact CAPABILITY_DESCRIPTOR_SCHEMA_V1 identifier, serialized as schema.
    pub schema_id: String,
    /// Runtime device identity, required to equal identity.runtime_device_id.
    pub descriptor_id: String,
    /// Positive descriptor revision; negotiation binds to this exact value.
    pub revision: u64,
    /// Declared observation time in nanoseconds; the containing producer supplies the clock basis.
    pub observed_at_ns: u64,
    /// Observed runtime identity plus optional marketing metadata.
    pub identity: DeviceIdentity,
    /// Declared device availability; available states require observed channels.
    pub state: DeviceCapabilityState,
    /// Declared producer authority for this observation; not independent qualification.
    pub authority: DiscoveryAuthority,
    #[serde(default)]
    /// Permission records with nonempty unique IDs.
    pub permissions: Vec<PermissionDescriptor>,
    #[serde(default)]
    /// Transport records with nonempty unique IDs.
    pub transports: Vec<TransportDescriptor>,
    #[serde(default)]
    /// Channel records with nonempty unique IDs and resolvable descriptor references.
    pub channels: Vec<CapabilityChannel>,
    #[serde(default)]
    /// Named reductions with unique IDs and resolvable disabled-channel references.
    pub degraded_modes: Vec<DegradedMode>,
}

impl CapabilityDescriptor {
    /// Validate schema, cross-references and unknown-device qualification.
    pub fn validate(&self) -> Result<(), CapabilityError> {
        if self.schema_id != CAPABILITY_DESCRIPTOR_SCHEMA_V1 {
            return Err(CapabilityError::UnsupportedSchema(self.schema_id.clone()));
        }
        if self.revision == 0 || self.descriptor_id != self.identity.runtime_device_id {
            return Err(CapabilityError::Invalid(
                "descriptor identity or revision is invalid".into(),
            ));
        }
        let permission_ids = unique_ids(
            self.permissions
                .iter()
                .map(|item| item.permission_id.as_str()),
            "permission",
        )?;
        let transport_ids = unique_ids(
            self.transports
                .iter()
                .map(|item| item.transport_id.as_str()),
            "transport",
        )?;
        let channel_ids = unique_ids(
            self.channels.iter().map(|item| item.channel_id.as_str()),
            "channel",
        )?;
        let degraded_ids = unique_ids(
            self.degraded_modes.iter().map(|item| item.mode_id.as_str()),
            "degraded mode",
        )?;
        for channel in &self.channels {
            if channel.site_ids.is_empty() || channel.formats.is_empty() {
                return Err(CapabilityError::Invalid(
                    "channels require sites and formats".into(),
                ));
            }
            if !channel
                .permission_ids
                .iter()
                .all(|item| permission_ids.contains(item.as_str()))
                || !channel
                    .transport_ids
                    .iter()
                    .all(|item| transport_ids.contains(item.as_str()))
                || !channel
                    .degraded_mode_ids
                    .iter()
                    .all(|item| degraded_ids.contains(item.as_str()))
            {
                return Err(CapabilityError::Invalid(
                    "channel cross-reference is unresolved".into(),
                ));
            }
            if self.identity.unknown_device
                && channel.role == CapabilityRole::Actuator
                && channel.qualification_state != QualificationState::UnqualifiedOutput
            {
                return Err(CapabilityError::Invalid(
                    "unknown-device actuators must remain unqualified_output".into(),
                ));
            }
            validate_rate(&channel.rate)?;
        }
        for mode in &self.degraded_modes {
            if !mode
                .disabled_channel_ids
                .iter()
                .all(|item| channel_ids.contains(item.as_str()))
            {
                return Err(CapabilityError::Invalid(
                    "degraded mode references an unknown channel".into(),
                ));
            }
        }
        if matches!(
            self.state,
            DeviceCapabilityState::Present | DeviceCapabilityState::Degraded
        ) && (self.channels.is_empty() || self.authority == DiscoveryAuthority::Unavailable)
        {
            return Err(CapabilityError::Invalid(
                "available descriptors require observed channels".into(),
            ));
        }
        Ok(())
    }
}

/// One monotonic discovery transition.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DiscoveryEvent {
    #[serde(rename = "schema")]
    /// Discovery-event wire identifier, serialized as schema; this record has no standalone
    /// validate method.
    pub schema_id: String,
    /// Identifier of the discovery transition.
    pub event_id: String,
    /// Runtime device identity targeted by an event or negotiation.
    pub device_id: String,
    /// Declared lifecycle revision; monotonic history enforcement is external.
    pub revision: u64,
    /// Declared observation time in nanoseconds; the containing producer supplies the clock basis.
    pub observed_at_ns: u64,
    /// Kind of discovery transition being reported.
    pub event_type: DiscoveryEventType,
    /// Optional permission affected by a permission-loss event.
    pub permission_id: Option<String>,
    /// Optional firmware version reported by a drift event.
    pub firmware_version: Option<String>,
    /// Reported reason for a capability reduction or lifecycle transition.
    pub reason: Option<String>,
    /// Optional replacement capability snapshot, interpreted by the lifecycle consumer.
    pub descriptor: Option<CapabilityDescriptor>,
}

/// One consumer channel requirement.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CapabilityRequirement {
    /// Nonempty requirement identity, unique within a negotiation request.
    pub requirement_id: String,
    /// Whether the channel supplies sensor input or actuator output.
    pub role: CapabilityRole,
    /// Declared modality identifier matched exactly against consumer requirements.
    pub modality_id: String,
    /// Nonempty ordered preference list; the first matching format is selected.
    pub acceptable_format_ids: Vec<String>,
    /// Finite positive minimum rate required by the consumer.
    pub minimum_rate_hz: f64,
    /// Finite maximum required rate, no smaller than minimum_rate_hz.
    pub maximum_rate_hz: f64,
    #[serde(default)]
    /// Optional allowed sites; an empty list leaves placement unconstrained.
    pub site_ids: Vec<String>,
    #[serde(default)]
    /// Optional accepted transport categories; an empty list leaves transport kind unconstrained.
    pub transport_kinds: Vec<TransportKind>,
    #[serde(default)]
    /// Additional permissions that must resolve to Granted alongside channel permissions.
    pub required_permission_ids: Vec<String>,
    #[serde(default)]
    /// Telemetry IDs that must exist with available=true on the selected channel.
    pub required_telemetry_ids: Vec<String>,
    /// Maximum admitted reported clock error in nanoseconds.
    pub maximum_clock_error_ns: u64,
    /// True to require the selected channel's reported calibration state to be Current.
    pub require_current_calibration: bool,
    /// True to permit explicitly unqualified selections; never promotes them to qualified.
    pub allow_unqualified: bool,
}

/// Request to bind requirements to one exact descriptor revision.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CapabilityNegotiationRequest {
    #[serde(rename = "schema")]
    /// Exact CAPABILITY_NEGOTIATION_REQUEST_SCHEMA_V1 identifier, serialized as schema.
    pub schema_id: String,
    /// Caller-supplied negotiation request identity.
    pub request_id: String,
    /// Runtime device identity targeted by an event or negotiation.
    pub device_id: String,
    /// Exact target descriptor revision used to reject stale/different snapshots.
    pub descriptor_revision: u64,
    /// False clears every selection if any requirement fails; true retains independently successful
    /// selections.
    pub allow_partial: bool,
    /// Nonempty list of uniquely identified, finite-rate requirements.
    pub requirements: Vec<CapabilityRequirement>,
}

/// Deterministic mutually supported selection.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CapabilitySelection {
    /// Nonempty requirement identity, unique within a negotiation request.
    pub requirement_id: String,
    /// Declared selected channel identifier; negotiate returns it from a validated descriptor,
    /// while this record has no standalone validator.
    pub channel_id: String,
    /// Selected declared format identifier, chosen in requirement preference order.
    pub format_id: String,
    /// Selected rate: greatest in-range discrete rate, then preferred rate, otherwise the interval
    /// minimum.
    pub rate_hz: f64,
    /// First eligible transport in the selected channel's declared transport order.
    pub transport_id: String,
    /// Required telemetry IDs copied from the matched requirement.
    pub telemetry_ids: Vec<String>,
    /// True for unknown device identity or UnqualifiedOutput; preserved rather than silently
    /// qualified.
    pub unqualified: bool,
}

/// Explicitly rejected requirement.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RejectedCapability {
    /// Nonempty requirement identity, unique within a negotiation request.
    pub requirement_id: String,
    /// Stable rejection category such as unsupported_contract or partial_not_allowed.
    pub reason_code: String,
    /// Explanation of why the requirement was rejected.
    pub detail: String,
}

/// Persistable negotiation result.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CapabilityNegotiationResult {
    #[serde(rename = "schema")]
    /// Negotiation-result wire identifier, serialized as schema; validation is a consumer
    /// responsibility.
    pub schema_id: String,
    /// Persisted negotiation result identity.
    pub negotiation_id: String,
    /// Caller-supplied negotiation request identity.
    pub request_id: String,
    /// Runtime device identity targeted by an event or negotiation.
    pub device_id: String,
    /// Runtime device identity, required to equal identity.runtime_device_id.
    pub descriptor_id: String,
    /// Exact target descriptor revision used to reject stale/different snapshots.
    pub descriptor_revision: u64,
    /// Declared digest reference for the exact descriptor snapshot.
    pub descriptor_sha256: String,
    /// Declared negotiation time in nanoseconds; clock basis is external.
    pub negotiated_at_ns: u64,
    /// Producer-declared completeness of all requirement bindings.
    pub complete: bool,
    /// Recorded mutually supported bindings; this result container does not execute them.
    pub selections: Vec<CapabilitySelection>,
    /// Explicit rejected requirements retained alongside selections.
    pub rejections: Vec<RejectedCapability>,
}

fn unique_ids<'a>(
    values: impl Iterator<Item = &'a str>,
    label: &str,
) -> Result<HashSet<&'a str>, CapabilityError> {
    let mut result = HashSet::new();
    for value in values {
        if value.is_empty() || !result.insert(value) {
            return Err(CapabilityError::Invalid(format!(
                "{label} identifiers must be non-empty and unique"
            )));
        }
    }
    Ok(result)
}

fn validate_rate(rate: &RateRange) -> Result<(), CapabilityError> {
    if !rate.minimum_hz.is_finite()
        || !rate.maximum_hz.is_finite()
        || rate.minimum_hz <= 0.0
        || rate.maximum_hz < rate.minimum_hz
        || rate
            .preferred_hz
            .is_some_and(|value| value < rate.minimum_hz || value > rate.maximum_hz)
    {
        return Err(CapabilityError::Invalid("rate range is invalid".into()));
    }
    Ok(())
}

impl CapabilityNegotiationRequest {
    /// Validate request identity, bounds and requirement uniqueness.
    pub fn validate(&self) -> Result<(), CapabilityError> {
        if self.schema_id != CAPABILITY_NEGOTIATION_REQUEST_SCHEMA_V1 {
            return Err(CapabilityError::UnsupportedSchema(self.schema_id.clone()));
        }
        if self.requirements.is_empty() {
            return Err(CapabilityError::Invalid(
                "negotiation requires at least one requirement".into(),
            ));
        }
        unique_ids(
            self.requirements
                .iter()
                .map(|item| item.requirement_id.as_str()),
            "requirement",
        )?;
        for requirement in &self.requirements {
            if requirement.acceptable_format_ids.is_empty()
                || !requirement.minimum_rate_hz.is_finite()
                || !requirement.maximum_rate_hz.is_finite()
                || requirement.minimum_rate_hz <= 0.0
                || requirement.maximum_rate_hz < requirement.minimum_rate_hz
            {
                return Err(CapabilityError::Invalid(
                    "requirement rate or formats are invalid".into(),
                ));
            }
        }
        Ok(())
    }

    /// Select channels deterministically using the declared descriptor fields.
    ///
    /// Validates request/descriptor and requires exact device/revision identity.
    /// Candidates are ordered by channel ID; format uses requirement order,
    /// transport uses channel order, and rate uses discrete/preferred/minimum
    /// priority. Returns selections and explicit rejections, clearing selections
    /// if partial admission is forbidden. This helper does not open transports,
    /// apply degraded modes, enforce device lifecycle state or verify calibration.
    pub fn negotiate(
        &self,
        descriptor: &CapabilityDescriptor,
    ) -> Result<(Vec<CapabilitySelection>, Vec<RejectedCapability>), CapabilityError> {
        self.validate()?;
        descriptor.validate()?;
        if self.device_id != descriptor.descriptor_id
            || self.descriptor_revision != descriptor.revision
        {
            return Err(CapabilityError::Invalid(
                "request does not target this descriptor revision".into(),
            ));
        }
        let transports: HashMap<&str, &TransportDescriptor> = descriptor
            .transports
            .iter()
            .map(|item| (item.transport_id.as_str(), item))
            .collect();
        let permissions: HashMap<&str, PermissionState> = descriptor
            .permissions
            .iter()
            .map(|item| (item.permission_id.as_str(), item.state))
            .collect();
        let mut selections = Vec::new();
        let mut rejections = Vec::new();
        for requirement in &self.requirements {
            let mut candidates: Vec<&CapabilityChannel> = descriptor
                .channels
                .iter()
                .filter(|channel| {
                    channel.role == requirement.role
                        && channel.modality_id == requirement.modality_id
                })
                .collect();
            candidates.sort_by_key(|channel| channel.channel_id.as_str());
            let selected = candidates.into_iter().find_map(|channel| {
                select_channel(descriptor, channel, requirement, &transports, &permissions)
            });
            match selected {
                Some(selection) => selections.push(selection),
                None => rejections.push(RejectedCapability {
                    requirement_id: requirement.requirement_id.clone(),
                    reason_code: "unsupported_contract".into(),
                    detail: "no channel satisfies every requested capability".into(),
                }),
            }
        }
        if !self.allow_partial && !rejections.is_empty() {
            selections.clear();
            let rejected: HashSet<String> = rejections
                .iter()
                .map(|item| item.requirement_id.clone())
                .collect();
            for requirement in &self.requirements {
                if !rejected.contains(&requirement.requirement_id) {
                    rejections.push(RejectedCapability {
                        requirement_id: requirement.requirement_id.clone(),
                        reason_code: "partial_not_allowed".into(),
                        detail: "another requirement failed atomic negotiation".into(),
                    });
                }
            }
        }
        Ok((selections, rejections))
    }
}

fn select_channel(
    descriptor: &CapabilityDescriptor,
    channel: &CapabilityChannel,
    requirement: &CapabilityRequirement,
    transports: &HashMap<&str, &TransportDescriptor>,
    permissions: &HashMap<&str, PermissionState>,
) -> Option<CapabilitySelection> {
    let format_id = requirement.acceptable_format_ids.iter().find(|candidate| {
        channel
            .formats
            .iter()
            .any(|item| item.format_id == **candidate)
    })?;
    let minimum = channel.rate.minimum_hz.max(requirement.minimum_rate_hz);
    let maximum = channel.rate.maximum_hz.min(requirement.maximum_rate_hz);
    if maximum < minimum
        || channel.clock.maximum_error_ns > requirement.maximum_clock_error_ns
        || (requirement.require_current_calibration
            && channel.calibration.state != CalibrationState::Current)
        || (!requirement.site_ids.is_empty()
            && !channel
                .site_ids
                .iter()
                .any(|site| requirement.site_ids.contains(site)))
        || !requirement.required_telemetry_ids.iter().all(|id| {
            channel
                .telemetry
                .iter()
                .any(|item| item.telemetry_id == *id && item.available)
        })
    {
        return None;
    }
    let required_permissions = channel
        .permission_ids
        .iter()
        .chain(requirement.required_permission_ids.iter());
    if !required_permissions
        .into_iter()
        .all(|id| permissions.get(id.as_str()) == Some(&PermissionState::Granted))
    {
        return None;
    }
    let transport_id = channel.transport_ids.iter().find(|id| {
        transports.get(id.as_str()).is_some_and(|transport| {
            requirement.transport_kinds.is_empty()
                || requirement.transport_kinds.contains(&transport.kind)
        })
    })?;
    let unqualified = descriptor.identity.unknown_device
        || channel.qualification_state == QualificationState::UnqualifiedOutput;
    if unqualified && !requirement.allow_unqualified {
        return None;
    }
    let rate_hz = channel
        .rate
        .supported_hz
        .iter()
        .copied()
        .filter(|value| *value >= minimum && *value <= maximum)
        .max_by(f64::total_cmp)
        .or_else(|| {
            channel
                .rate
                .preferred_hz
                .filter(|value| *value >= minimum && *value <= maximum)
        })
        .unwrap_or(minimum);
    Some(CapabilitySelection {
        requirement_id: requirement.requirement_id.clone(),
        channel_id: channel.channel_id.clone(),
        format_id: format_id.clone(),
        rate_hz,
        transport_id: transport_id.clone(),
        telemetry_ids: requirement.required_telemetry_ids.clone(),
        unqualified,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn examples() -> serde_json::Value {
        serde_json::from_str(include_str!(
            "../../../../tests/fixtures/capability_descriptor_v1_examples.json"
        ))
        .expect("fixture JSON")
    }

    #[test]
    fn python_fixture_validates_in_rust() {
        let descriptor: CapabilityDescriptor =
            serde_json::from_value(examples()["known"].clone()).expect("known descriptor");
        descriptor.validate().expect("valid descriptor");
        assert!(descriptor.observed_at_ns > 9_007_199_254_740_991);
    }

    #[test]
    fn complete_fixture_negotiates_the_same_channel_and_rate() {
        let fixture = examples();
        let descriptor: CapabilityDescriptor =
            serde_json::from_value(fixture["known"].clone()).expect("known descriptor");
        let request: CapabilityNegotiationRequest =
            serde_json::from_value(fixture["requests"]["complete"].clone())
                .expect("complete request");
        let (selections, rejections) = request.negotiate(&descriptor).expect("negotiate");
        assert!(rejections.is_empty());
        assert_eq!(selections[0].channel_id, "eeg.raw");
        assert_eq!(selections[0].rate_hz, 256.0);
    }

    #[test]
    fn marketing_name_cannot_qualify_unknown_output() {
        let mut descriptor: CapabilityDescriptor =
            serde_json::from_value(examples()["unknown"].clone()).expect("unknown descriptor");
        descriptor.channels[0].qualification_state = QualificationState::QualifiedOutput;
        assert!(matches!(
            descriptor.validate(),
            Err(CapabilityError::Invalid(message))
                if message.contains("unknown-device actuators")
        ));
    }
}
