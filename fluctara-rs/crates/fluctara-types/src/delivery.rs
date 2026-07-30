// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Delivery Receipt Contract

//! Versioned delivery and synchronisation evidence.
//!
//! Receipts distinguish declared control-plane checkpoints, observed executor
//! or device facts, and explicit evidence unavailability. Validation does not
//! turn successful parsing into proof of physical output, device qualification,
//! human effect, efficacy, causation, clinical evidence, or release authority.
//! Raw waveform and secret-bearing fields are deliberately absent.

use std::collections::{BTreeMap, BTreeSet};

use serde::{Deserialize, Serialize};
use thiserror::Error;

use crate::time::{TimeContractError, TimePoint};

/// Wire identifier for the first delivery receipt contract.
pub const DELIVERY_RECEIPT_SCHEMA_V1: &str = "fluctara.delivery-receipt.v1";
/// Largest exact JSON integer shared with browser consumers.
pub const MAX_WIRE_INTEGER: u64 = 9_007_199_254_740_991;
/// Maximum channels represented by one receipt.
pub const MAX_CHANNELS: usize = 256;
/// Maximum events represented by one receipt payload.
pub const MAX_EVENTS: usize = 4_096;
/// Maximum safe metadata entries on one event.
pub const MAX_METADATA_ITEMS: usize = 16;

const MAX_ID_LEN: usize = 128;
const MAX_TEXT_LEN: usize = 256;
const FORBIDDEN_METADATA_FRAGMENTS: [&str; 9] = [
    "authorization",
    "cookie",
    "credential",
    "password",
    "sample",
    "secret",
    "signal",
    "token",
    "waveform",
];

/// Validation failures for delivery receipt records.
#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum DeliveryContractError {
    #[error("invalid delivery receipt schema")]
    InvalidSchema,
    #[error("{field} must be non-empty, control-free, and at most {max} characters")]
    InvalidText { field: &'static str, max: usize },
    #[error("invalid intervention digest")]
    InvalidDigest,
    #[error("invalid scientific time: {0}")]
    InvalidTime(#[from] TimeContractError),
    #[error("{field} exceeds maximum {max}")]
    TooMany { field: &'static str, max: usize },
    #[error("{field} must not be empty")]
    Empty { field: &'static str },
    #[error("{field} exceeds the cross-runtime exact-integer maximum")]
    WireIntegerTooLarge { field: &'static str },
    #[error("duplicate identifier in {field}")]
    DuplicateIdentifier { field: &'static str },
    #[error("event channel does not resolve in receipt")]
    UnresolvedChannel,
    #[error("invalid evidence authority for checkpoint")]
    InvalidAuthority,
    #[error("unavailable evidence must be reasoned and value-free")]
    InvalidUnavailableEvidence,
    #[error("incident checkpoint requires a reason code")]
    MissingReason,
    #[error("checkpoint quantity does not match checkpoint")]
    InvalidCheckpointQuantity,
    #[error("invalid clock-alignment evidence")]
    InvalidClockAlignment,
    #[error("metadata contains a forbidden key or value")]
    InvalidMetadata,
}

/// Delivery checkpoint expected across compiler, scheduler and execution paths.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DeliveryCheckpoint {
    Requested,
    Compiled,
    Scheduled,
    Acknowledged,
    Delivered,
    Measured,
    Dropped,
    Clipped,
    Delayed,
    Stopped,
}

/// Whether checkpoint evidence is declared, observed or unavailable.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceAvailability {
    Declared,
    Observed,
    Unavailable,
}

/// Authority that supplied one checkpoint record.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ObservationLayer {
    Compiler,
    Scheduler,
    Executor,
    DeviceTelemetry,
    HostObserver,
}

/// Relationship between observation time and experiment time.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ClockAlignmentState {
    Aligned,
    Unaligned,
    Unavailable,
}

/// Clock alignment evidence that never rewrites source time.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ClockAlignment {
    pub state: ClockAlignmentState,
    pub correction_ref: Option<String>,
    pub residual_uncertainty_ns: u64,
}

impl ClockAlignment {
    fn validate(&self) -> Result<(), DeliveryContractError> {
        if self.correction_ref.is_some() != (self.state == ClockAlignmentState::Aligned) {
            return Err(DeliveryContractError::InvalidClockAlignment);
        }
        if let Some(reference) = &self.correction_ref {
            validate_id("correction_ref", reference)?;
        }
        validate_wire("clock residual uncertainty", self.residual_uncertainty_ns)
    }
}

/// Bounded privacy-safe metadata value.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(untagged)]
pub enum MetadataValue {
    Boolean(bool),
    Integer(i64),
    Text(String),
}

/// One immutable per-channel delivery checkpoint.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DeliveryEvent {
    pub event_id: String,
    pub idempotency_key: String,
    pub channel_id: String,
    pub device_ref: Option<String>,
    pub checkpoint: DeliveryCheckpoint,
    pub availability: EvidenceAvailability,
    pub observation_layer: ObservationLayer,
    pub observed_at: TimePoint,
    pub clock_alignment: ClockAlignment,
    pub reason_code: Option<String>,
    pub delay_ns: Option<u64>,
    pub clipped_samples: Option<u64>,
    pub delivery_fraction: Option<f64>,
    #[serde(default)]
    pub metadata: BTreeMap<String, MetadataValue>,
}

impl DeliveryEvent {
    /// Validate evidence authority, quantities, time and privacy bounds.
    pub fn validate(&self) -> Result<(), DeliveryContractError> {
        validate_id("event_id", &self.event_id)?;
        validate_id("idempotency_key", &self.idempotency_key)?;
        validate_id("channel_id", &self.channel_id)?;
        if let Some(device_ref) = &self.device_ref {
            validate_id("device_ref", device_ref)?;
        }
        if let Some(reason) = &self.reason_code {
            validate_id("reason_code", reason)?;
        }
        self.observed_at.validate_shape()?;
        validate_wire("time ticks", self.observed_at.ticks)?;
        validate_wire("time uncertainty", self.observed_at.uncertainty_ns)?;
        if let Some(sequence) = self.observed_at.sequence {
            validate_wire("time sequence", sequence)?;
        }
        self.clock_alignment.validate()?;

        if self.availability == EvidenceAvailability::Declared {
            let expected = match self.checkpoint {
                DeliveryCheckpoint::Requested | DeliveryCheckpoint::Compiled => {
                    ObservationLayer::Compiler
                }
                DeliveryCheckpoint::Scheduled => ObservationLayer::Scheduler,
                _ => return Err(DeliveryContractError::InvalidAuthority),
            };
            if self.observation_layer != expected {
                return Err(DeliveryContractError::InvalidAuthority);
            }
        }
        if self.availability == EvidenceAvailability::Observed {
            if self.checkpoint == DeliveryCheckpoint::Measured
                && self.observation_layer != ObservationLayer::DeviceTelemetry
            {
                return Err(DeliveryContractError::InvalidAuthority);
            }
            if self.checkpoint == DeliveryCheckpoint::Delivered
                && !matches!(
                    self.observation_layer,
                    ObservationLayer::Executor | ObservationLayer::DeviceTelemetry
                )
            {
                return Err(DeliveryContractError::InvalidAuthority);
            }
        }
        if self.availability == EvidenceAvailability::Unavailable
            && (self.reason_code.is_none()
                || self.delay_ns.is_some()
                || self.clipped_samples.is_some()
                || self.delivery_fraction.is_some())
        {
            return Err(DeliveryContractError::InvalidUnavailableEvidence);
        }
        if matches!(
            self.checkpoint,
            DeliveryCheckpoint::Dropped
                | DeliveryCheckpoint::Clipped
                | DeliveryCheckpoint::Delayed
                | DeliveryCheckpoint::Stopped
        ) && self.reason_code.is_none()
        {
            return Err(DeliveryContractError::MissingReason);
        }
        if self.delay_ns.is_some() != (self.checkpoint == DeliveryCheckpoint::Delayed)
            || self.clipped_samples.is_some() != (self.checkpoint == DeliveryCheckpoint::Clipped)
            || (self.delivery_fraction.is_some()
                && !matches!(
                    self.checkpoint,
                    DeliveryCheckpoint::Delivered | DeliveryCheckpoint::Measured
                ))
        {
            return Err(DeliveryContractError::InvalidCheckpointQuantity);
        }
        if let Some(delay) = self.delay_ns {
            validate_wire("delay_ns", delay)?;
        }
        if let Some(samples) = self.clipped_samples {
            validate_wire("clipped_samples", samples)?;
        }
        if self
            .delivery_fraction
            .is_some_and(|value| !value.is_finite() || !(0.0..=1.0).contains(&value))
        {
            return Err(DeliveryContractError::InvalidCheckpointQuantity);
        }
        validate_metadata(&self.metadata)
    }
}

/// Complete canonical receipt payload before storage integrity annotations.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DeliveryReceipt {
    #[serde(rename = "schema")]
    pub schema_id: String,
    pub receipt_id: String,
    pub ir_id: String,
    pub ir_digest: String,
    pub expected_channel_ids: Vec<String>,
    #[serde(default)]
    pub events: Vec<DeliveryEvent>,
}

impl DeliveryReceipt {
    /// Validate schema, identifiers, channel references and every event.
    pub fn validate(&self) -> Result<(), DeliveryContractError> {
        if self.schema_id != DELIVERY_RECEIPT_SCHEMA_V1 {
            return Err(DeliveryContractError::InvalidSchema);
        }
        validate_id("receipt_id", &self.receipt_id)?;
        validate_id("ir_id", &self.ir_id)?;
        validate_digest(&self.ir_digest)?;
        if self.expected_channel_ids.is_empty() {
            return Err(DeliveryContractError::Empty {
                field: "expected_channel_ids",
            });
        }
        bound(
            "expected_channel_ids",
            self.expected_channel_ids.len(),
            MAX_CHANNELS,
        )?;
        bound("events", self.events.len(), MAX_EVENTS)?;
        let channels = unique("expected_channel_ids", &self.expected_channel_ids)?;
        let mut event_ids = BTreeSet::new();
        let mut idempotency_keys = BTreeSet::new();
        for event in &self.events {
            event.validate()?;
            if !channels.contains(event.channel_id.as_str()) {
                return Err(DeliveryContractError::UnresolvedChannel);
            }
            if !event_ids.insert(event.event_id.as_str()) {
                return Err(DeliveryContractError::DuplicateIdentifier { field: "event_id" });
            }
            if !idempotency_keys.insert(event.idempotency_key.as_str()) {
                return Err(DeliveryContractError::DuplicateIdentifier {
                    field: "event idempotency_key",
                });
            }
        }
        Ok(())
    }
}

fn validate_metadata(
    metadata: &BTreeMap<String, MetadataValue>,
) -> Result<(), DeliveryContractError> {
    bound("metadata", metadata.len(), MAX_METADATA_ITEMS)?;
    for (key, value) in metadata {
        let valid_key = key.len() <= 64
            && key.bytes().enumerate().all(|(index, byte)| {
                byte.is_ascii_lowercase()
                    || (index > 0 && byte.is_ascii_digit())
                    || (index > 0 && byte == b'_')
            });
        if !valid_key {
            return Err(DeliveryContractError::InvalidMetadata);
        }
        let lowered = key.to_lowercase();
        if FORBIDDEN_METADATA_FRAGMENTS
            .iter()
            .any(|fragment| lowered.contains(fragment))
        {
            return Err(DeliveryContractError::InvalidMetadata);
        }
        match value {
            MetadataValue::Text(text) => validate_text("metadata value", text, MAX_TEXT_LEN)
                .map_err(|_| DeliveryContractError::InvalidMetadata)?,
            MetadataValue::Integer(value) if value.unsigned_abs() > MAX_WIRE_INTEGER => {
                return Err(DeliveryContractError::InvalidMetadata);
            }
            MetadataValue::Boolean(_) | MetadataValue::Integer(_) => {}
        }
    }
    Ok(())
}

fn validate_digest(value: &str) -> Result<(), DeliveryContractError> {
    let valid = value.len() == 71
        && value.starts_with("sha256:")
        && value[7..]
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte));
    if valid {
        Ok(())
    } else {
        Err(DeliveryContractError::InvalidDigest)
    }
}

fn validate_wire(field: &'static str, value: u64) -> Result<(), DeliveryContractError> {
    if value > MAX_WIRE_INTEGER {
        Err(DeliveryContractError::WireIntegerTooLarge { field })
    } else {
        Ok(())
    }
}

fn bound(field: &'static str, actual: usize, max: usize) -> Result<(), DeliveryContractError> {
    if actual > max {
        Err(DeliveryContractError::TooMany { field, max })
    } else {
        Ok(())
    }
}

fn validate_id(field: &'static str, value: &str) -> Result<(), DeliveryContractError> {
    validate_text(field, value, MAX_ID_LEN)
}

fn validate_text(
    field: &'static str,
    value: &str,
    max: usize,
) -> Result<(), DeliveryContractError> {
    if value.is_empty() || value.chars().count() > max || value.chars().any(char::is_control) {
        Err(DeliveryContractError::InvalidText { field, max })
    } else {
        Ok(())
    }
}

fn unique<'a>(
    field: &'static str,
    values: &'a [String],
) -> Result<BTreeSet<&'a str>, DeliveryContractError> {
    let mut seen = BTreeSet::new();
    for value in values {
        validate_id(field, value)?;
        if !seen.insert(value.as_str()) {
            return Err(DeliveryContractError::DuplicateIdentifier { field });
        }
    }
    Ok(seen)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture() -> DeliveryReceipt {
        serde_json::from_str(include_str!(
            "../../../../tests/fixtures/delivery_receipt_v1_examples.json"
        ))
        .unwrap()
    }

    #[test]
    fn shared_fixture_validates_and_round_trips() {
        let receipt = fixture();
        receipt.validate().unwrap();
        let encoded = serde_json::to_string(&receipt).unwrap();
        let decoded: DeliveryReceipt = serde_json::from_str(&encoded).unwrap();
        assert_eq!(decoded, receipt);
    }

    #[test]
    fn unavailable_evidence_never_carries_observed_values() {
        let mut receipt = fixture();
        let unavailable = receipt
            .events
            .iter_mut()
            .find(|event| event.availability == EvidenceAvailability::Unavailable)
            .unwrap();
        unavailable.delivery_fraction = Some(1.0);
        assert_eq!(
            receipt.validate(),
            Err(DeliveryContractError::InvalidUnavailableEvidence)
        );
    }

    #[test]
    fn measured_evidence_requires_device_telemetry() {
        let mut receipt = fixture();
        let unavailable = receipt
            .events
            .iter_mut()
            .find(|event| event.checkpoint == DeliveryCheckpoint::Measured)
            .unwrap();
        unavailable.availability = EvidenceAvailability::Observed;
        unavailable.observation_layer = ObservationLayer::Executor;
        unavailable.reason_code = None;
        assert_eq!(
            receipt.validate(),
            Err(DeliveryContractError::InvalidAuthority)
        );
    }

    #[test]
    fn waveform_or_secret_metadata_fails_closed() {
        let mut receipt = fixture();
        receipt.events[0]
            .metadata
            .insert("waveform_samples".into(), MetadataValue::Integer(1));
        assert_eq!(
            receipt.validate(),
            Err(DeliveryContractError::InvalidMetadata)
        );
    }
}
