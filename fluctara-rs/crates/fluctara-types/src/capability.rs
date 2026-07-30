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
    Sensor,
    Actuator,
}

/// Authority that supplied an observation.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DiscoveryAuthority {
    Measured,
    DeviceReported,
    AdapterReported,
    Replay,
    Simulated,
    Unavailable,
}

/// Current device availability.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DeviceCapabilityState {
    Present,
    Degraded,
    PermissionLost,
    FirmwareDrift,
    Disconnected,
    Unavailable,
}

/// Runtime permission state.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PermissionState {
    Granted,
    Denied,
    PromptRequired,
    Unavailable,
}

/// Calibration state.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CalibrationState {
    Current,
    Expired,
    Missing,
    NotApplicable,
    Unknown,
}

/// Runtime transport kind.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TransportKind {
    Usb,
    Serial,
    Ble,
    Wifi,
    LocalApi,
    CloudApi,
    File,
    Replay,
    Synthetic,
    Other,
}

/// Scalar wire representation.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SampleType {
    Float32,
    Float64,
    Int16,
    Int24,
    Int32,
    Uint8,
    Boolean,
    Event,
    Structured,
}

/// Binary byte order.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ByteOrder {
    LittleEndian,
    BigEndian,
    NotApplicable,
}

/// Clock-alignment mechanism.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ClockSynchronization {
    Ptp,
    Ntp,
    HostAligned,
    DeviceMonotonic,
    Unsynchronized,
    Unknown,
}

/// Discovery transition kind.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DiscoveryEventType {
    HotPlugged,
    PermissionLost,
    FirmwareDrift,
    Disconnected,
    Reconnected,
}

/// Runtime identity, separate from optional marketing metadata.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DeviceIdentity {
    pub runtime_device_id: String,
    pub manufacturer: Option<String>,
    pub model_name: Option<String>,
    pub hardware_revision: Option<String>,
    pub firmware_version: Option<String>,
    pub application_version: Option<String>,
    pub catalogue_type: Option<String>,
    pub unknown_device: bool,
}

/// Supported rate interval.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RateRange {
    pub minimum_hz: f64,
    pub maximum_hz: f64,
    pub preferred_hz: Option<f64>,
    #[serde(default)]
    pub supported_hz: Vec<f64>,
}

/// One concrete channel wire format.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DataFormat {
    pub format_id: String,
    pub media_type: String,
    pub sample_type: SampleType,
    pub channel_count: u32,
    pub byte_order: ByteOrder,
    pub layout: Option<String>,
}

/// Observed timestamp source and error ceiling.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ClockDescriptor {
    pub clock_id: String,
    pub domain: String,
    pub synchronization: ClockSynchronization,
    pub resolution_ns: u64,
    pub maximum_error_ns: u64,
    pub drift_ppm: f64,
    pub authority: DiscoveryAuthority,
}

/// Delivery or health telemetry exposed by a channel.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TelemetryDescriptor {
    pub telemetry_id: String,
    pub quantity: String,
    pub unit: String,
    pub available: bool,
    pub authority: DiscoveryAuthority,
    pub rate: Option<RateRange>,
}

/// Calibration provenance.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CalibrationDescriptor {
    pub state: CalibrationState,
    pub calibration_id: Option<String>,
    pub observed_at_ns: Option<u64>,
    pub expires_at_ns: Option<u64>,
    pub authority: DiscoveryAuthority,
    pub source_ref: Option<String>,
}

/// Physical quantity bound and certainty.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PhysicalLimit {
    pub limit_id: String,
    pub quantity: String,
    pub unit: String,
    pub minimum: Option<f64>,
    pub maximum: Option<f64>,
    pub certainty: LimitCertainty,
    pub source_ref: Option<String>,
}

/// Runtime permission needed by channels.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PermissionDescriptor {
    pub permission_id: String,
    pub state: PermissionState,
    pub scope: String,
    pub observed_at_ns: u64,
}

/// Observed device transport.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TransportDescriptor {
    pub transport_id: String,
    pub kind: TransportKind,
    pub protocol: String,
    pub bidirectional: bool,
    pub encrypted: bool,
    pub authority: DiscoveryAuthority,
}

/// Named bounded capability reduction.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DegradedMode {
    pub mode_id: String,
    pub reason: String,
    #[serde(default)]
    pub disabled_channel_ids: Vec<String>,
    pub maximum_rate_hz: Option<f64>,
}

/// Discovered sensor or actuator channel.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CapabilityChannel {
    pub channel_id: String,
    pub role: CapabilityRole,
    pub modality_id: String,
    pub site_ids: Vec<String>,
    pub rate: RateRange,
    pub formats: Vec<DataFormat>,
    pub clock: ClockDescriptor,
    pub transport_ids: Vec<String>,
    #[serde(default)]
    pub permission_ids: Vec<String>,
    #[serde(default)]
    pub telemetry: Vec<TelemetryDescriptor>,
    pub calibration: CalibrationDescriptor,
    #[serde(default)]
    pub limits: Vec<PhysicalLimit>,
    pub qualification_state: QualificationState,
    #[serde(default)]
    pub degraded_mode_ids: Vec<String>,
}

/// Versioned snapshot of one device's runtime capabilities.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CapabilityDescriptor {
    #[serde(rename = "schema")]
    pub schema_id: String,
    pub descriptor_id: String,
    pub revision: u64,
    pub observed_at_ns: u64,
    pub identity: DeviceIdentity,
    pub state: DeviceCapabilityState,
    pub authority: DiscoveryAuthority,
    #[serde(default)]
    pub permissions: Vec<PermissionDescriptor>,
    #[serde(default)]
    pub transports: Vec<TransportDescriptor>,
    #[serde(default)]
    pub channels: Vec<CapabilityChannel>,
    #[serde(default)]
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
    pub schema_id: String,
    pub event_id: String,
    pub device_id: String,
    pub revision: u64,
    pub observed_at_ns: u64,
    pub event_type: DiscoveryEventType,
    pub permission_id: Option<String>,
    pub firmware_version: Option<String>,
    pub reason: Option<String>,
    pub descriptor: Option<CapabilityDescriptor>,
}

/// One consumer channel requirement.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CapabilityRequirement {
    pub requirement_id: String,
    pub role: CapabilityRole,
    pub modality_id: String,
    pub acceptable_format_ids: Vec<String>,
    pub minimum_rate_hz: f64,
    pub maximum_rate_hz: f64,
    #[serde(default)]
    pub site_ids: Vec<String>,
    #[serde(default)]
    pub transport_kinds: Vec<TransportKind>,
    #[serde(default)]
    pub required_permission_ids: Vec<String>,
    #[serde(default)]
    pub required_telemetry_ids: Vec<String>,
    pub maximum_clock_error_ns: u64,
    pub require_current_calibration: bool,
    pub allow_unqualified: bool,
}

/// Request to bind requirements to one exact descriptor revision.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CapabilityNegotiationRequest {
    #[serde(rename = "schema")]
    pub schema_id: String,
    pub request_id: String,
    pub device_id: String,
    pub descriptor_revision: u64,
    pub allow_partial: bool,
    pub requirements: Vec<CapabilityRequirement>,
}

/// Deterministic mutually supported selection.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CapabilitySelection {
    pub requirement_id: String,
    pub channel_id: String,
    pub format_id: String,
    pub rate_hz: f64,
    pub transport_id: String,
    pub telemetry_ids: Vec<String>,
    pub unqualified: bool,
}

/// Explicitly rejected requirement.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RejectedCapability {
    pub requirement_id: String,
    pub reason_code: String,
    pub detail: String,
}

/// Persistable negotiation result.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CapabilityNegotiationResult {
    #[serde(rename = "schema")]
    pub schema_id: String,
    pub negotiation_id: String,
    pub request_id: String,
    pub device_id: String,
    pub descriptor_id: String,
    pub descriptor_revision: u64,
    pub descriptor_sha256: String,
    pub negotiated_at_ns: u64,
    pub complete: bool,
    pub selections: Vec<CapabilitySelection>,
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

    /// Select channels deterministically using observed capability fields only.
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
