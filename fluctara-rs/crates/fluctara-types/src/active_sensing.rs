// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Active-Sensing Contracts

//! Versioned composition contracts for sensing that emits physical energy.
//!
//! These records bind existing actuation, measurement, capability,
//! qualification, authorization, and delivery evidence. Structural validity
//! does not establish physical qualification, human safety, efficacy,
//! deployment, publication, or release readiness.

use std::collections::{BTreeMap, BTreeSet};

use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest as _, Sha256};
use thiserror::Error;

use crate::frame::AuthorizationReference;
use crate::time::TimePoint;

/// Wire identifier for an active-sensing composition plan.
pub const ACTIVE_SENSING_PLAN_SCHEMA_V1: &str = "fluctara.active-sensing-plan.v1";
/// Wire identifier for a deterministic admission result.
pub const ACTIVE_SENSING_ADMISSION_RESULT_SCHEMA_V1: &str =
    "fluctara.active-sensing-admission-result.v1";
/// Wire identifier for delivery and frame evidence composition.
pub const ACTIVE_SENSING_OBSERVATION_SCHEMA_V1: &str = "fluctara.active-sensing-observation.v1";

const MAX_WIRE_INTEGER: u64 = 9_007_199_254_740_991;
const MAX_BINDINGS: usize = 64;
const MAX_WINDOWS: usize = 256;
const MAX_RULES: usize = 4_096;
const MAX_EVIDENCE: usize = 4_096;

/// Structural active-sensing contract failure.
#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum ActiveSensingContractError {
    /// The schema discriminator is not the supported v1 identifier.
    #[error("unsupported active-sensing schema")]
    InvalidSchema,
    /// A bounded identifier or digest is malformed.
    #[error("invalid active-sensing field: {0}")]
    InvalidField(&'static str),
    /// A collection is empty or exceeds its public bound.
    #[error("invalid active-sensing collection: {0}")]
    InvalidCollection(&'static str),
    /// A collection is not unique and ascending.
    #[error("active-sensing collection must be unique and ascending: {0}")]
    InvalidOrder(&'static str),
    /// A local reference does not resolve.
    #[error("unresolved active-sensing reference: {0}")]
    UnresolvedReference(&'static str),
    /// Mutually exclusive outcome or evidence fields disagree.
    #[error("invalid active-sensing state: {0}")]
    InvalidState(&'static str),
    /// Canonical JSON serialization failed.
    #[error("active-sensing serialization failed: {0}")]
    Serialization(String),
}

/// Fail-closed behavior when active emission is not admitted.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FallbackMode {
    Reject,
    PassiveMeasurementOnly,
}

/// Outcome of deterministic active-sensing admission.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum AdmissionStatus {
    Accepted,
    Rejected,
}

/// Authority state for active-emission evidence.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceAvailability {
    Declared,
    Observed,
    Unavailable,
}

/// Attribution ceiling for acquired frames.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum MeasurementAttribution {
    ActiveEmissionObserved,
    Unattributed,
    Unavailable,
}

/// Exact software platform bound by qualification.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PlatformIdentity {
    pub operating_system: String,
    pub operating_system_version: String,
    pub application_id: String,
    pub application_version: String,
}

/// Immutable qualification claim identity expected at admission.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct QualificationReference {
    pub qualification_id: String,
    pub version: u64,
    pub claim_sha256: String,
    #[serde(default)]
    pub allow_limited: bool,
}

/// Emitter, receiver, and optional cross-talk calibration references.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CalibrationReferences {
    pub emitter: String,
    pub receiver: String,
    pub crosstalk: Option<String>,
}

/// One active-emission and acquisition binding.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ActiveSensingBinding {
    pub binding_id: String,
    pub active_channel_id: String,
    pub emitter_capability_channel_id: String,
    pub receiver_capability_channel_id: String,
    pub measure_id: String,
    pub actuator_id: String,
    pub calibrations: CalibrationReferences,
    pub maximum_clock_error_ns: u64,
}

/// Acquisition interval relative to intervention start.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct AcquisitionWindow {
    pub window_id: String,
    pub binding_id: String,
    pub input_stream_id: String,
    pub offset_ns: u64,
    pub duration_ns: u64,
    #[serde(default)]
    pub blanking_ns: u64,
    #[serde(default)]
    pub recovery_ns: u64,
    pub clock_domain_id: String,
}

/// Duty, instantaneous command, and exposure ceiling.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EmissionBudget {
    pub binding_id: String,
    pub quantity_id: String,
    pub unit_ucum: String,
    pub duty_window_ns: u64,
    pub maximum_on_time_ns: u64,
    pub maximum_instantaneous: f64,
    pub exposure_quantity_id: String,
    pub exposure_unit_ucum: String,
    pub planned_exposure: f64,
    pub maximum_exposure: f64,
    pub exposure_calculation_sha256: String,
}

/// Decision for an active and concurrent channel pair.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct InterferenceRule {
    pub active_channel_id: String,
    pub concurrent_channel_id: String,
    pub allowed: bool,
    pub calibration_ref: Option<String>,
}

/// Bound local stop behavior for active emission.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ActiveStopPolicy {
    pub maximum_latency_ns: u64,
    pub acknowledgement_required: bool,
    pub on_acknowledgement_timeout: String,
    pub on_permission_loss: String,
    pub on_disconnect: String,
    pub on_stale_qualification: String,
}

/// Immutable active-emission and acquisition composition plan.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ActiveSensingPlan {
    #[serde(rename = "schema")]
    pub schema_id: String,
    pub plan_id: String,
    pub protocol_id: String,
    pub protocol_version: String,
    pub ir_id: String,
    pub ir_sha256: String,
    pub capability_descriptor_id: String,
    pub capability_revision: u64,
    pub platform: PlatformIdentity,
    pub qualification: QualificationReference,
    pub authorization_refs: Vec<AuthorizationReference>,
    pub consent_revision: String,
    pub bindings: Vec<ActiveSensingBinding>,
    pub acquisition_windows: Vec<AcquisitionWindow>,
    pub budgets: Vec<EmissionBudget>,
    #[serde(default)]
    pub interference_rules: Vec<InterferenceRule>,
    pub stop_policy: ActiveStopPolicy,
    pub fallback_mode: FallbackMode,
    pub evidence_ceiling: String,
}

/// One deterministic reason preventing active emission.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct AdmissionRejection {
    pub reason_code: String,
    pub subject_id: String,
    pub detail: String,
}

/// Closed accepted or rejected admission result.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ActiveSensingAdmissionResult {
    #[serde(rename = "schema")]
    pub schema_id: String,
    pub status: AdmissionStatus,
    pub plan_id: String,
    pub plan_sha256: String,
    pub admission_id: Option<String>,
    #[serde(default)]
    pub accepted_binding_ids: Vec<String>,
    #[serde(default)]
    pub rejections: Vec<AdmissionRejection>,
    pub fallback_mode: FallbackMode,
}

/// Observed, declared, or unavailable evidence for one active channel.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EmissionChannelEvidence {
    pub channel_id: String,
    pub availability: EvidenceAvailability,
    #[serde(default)]
    pub delivery_event_ids: Vec<String>,
    pub reason_code: Option<String>,
}

/// Digest and scientific-time window for one acquired frame.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct AcquiredFrameEvidence {
    pub frame_id: String,
    pub frame_sha256: String,
    pub stream_id: String,
    pub binding_id: String,
    pub window_start: TimePoint,
    pub window_end: TimePoint,
}

/// Composition of admission, delivery, and acquired-frame evidence.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ActiveSensingObservation {
    #[serde(rename = "schema")]
    pub schema_id: String,
    pub observation_id: String,
    pub admission_id: String,
    pub admission_sha256: String,
    pub plan_id: String,
    pub plan_sha256: String,
    pub delivery_receipt_id: String,
    pub delivery_receipt_sha256: String,
    pub channel_evidence: Vec<EmissionChannelEvidence>,
    #[serde(default)]
    pub frame_evidence: Vec<AcquiredFrameEvidence>,
    pub measurement_attribution: MeasurementAttribution,
    pub fallback_applied: bool,
    pub fallback_mode: Option<FallbackMode>,
    pub stop_reason: Option<String>,
}

impl ActiveSensingPlan {
    /// Validate bounded local identities and composition references.
    pub fn validate(&self) -> Result<(), ActiveSensingContractError> {
        if self.schema_id != ACTIVE_SENSING_PLAN_SCHEMA_V1 {
            return Err(ActiveSensingContractError::InvalidSchema);
        }
        for value in [
            &self.plan_id,
            &self.protocol_id,
            &self.ir_id,
            &self.capability_descriptor_id,
            &self.consent_revision,
            &self.evidence_ceiling,
        ] {
            validate_id(value)?;
        }
        validate_digest(&self.ir_sha256, true)?;
        validate_digest(&self.qualification.claim_sha256, false)?;
        if self.capability_revision == 0
            || self.capability_revision > MAX_WIRE_INTEGER
            || self.qualification.version == 0
            || self.qualification.version > MAX_WIRE_INTEGER
        {
            return Err(ActiveSensingContractError::InvalidField("revision"));
        }
        validate_count(&self.bindings, 1, MAX_BINDINGS, "bindings")?;
        validate_count(
            &self.acquisition_windows,
            1,
            MAX_WINDOWS,
            "acquisition_windows",
        )?;
        validate_count(&self.budgets, 1, MAX_BINDINGS, "budgets")?;
        validate_count(&self.authorization_refs, 1, 32, "authorization_refs")?;
        validate_count(&self.interference_rules, 0, MAX_RULES, "interference_rules")?;

        let binding_ids: Vec<&str> = self
            .bindings
            .iter()
            .map(|item| item.binding_id.as_str())
            .collect();
        require_sorted(&binding_ids, "bindings")?;
        let binding_set: BTreeSet<&str> = binding_ids.iter().copied().collect();
        let window_ids: Vec<&str> = self
            .acquisition_windows
            .iter()
            .map(|item| item.window_id.as_str())
            .collect();
        require_sorted(&window_ids, "acquisition_windows")?;
        let budget_ids: Vec<&str> = self
            .budgets
            .iter()
            .map(|item| item.binding_id.as_str())
            .collect();
        require_sorted(&budget_ids, "budgets")?;
        if binding_set != budget_ids.iter().copied().collect() {
            return Err(ActiveSensingContractError::UnresolvedReference(
                "budget binding",
            ));
        }
        let window_bindings: BTreeSet<&str> = self
            .acquisition_windows
            .iter()
            .map(|item| item.binding_id.as_str())
            .collect();
        if !binding_set.is_subset(&window_bindings) {
            return Err(ActiveSensingContractError::UnresolvedReference(
                "window binding",
            ));
        }
        for binding in &self.bindings {
            validate_binding(binding)?;
        }
        for window in &self.acquisition_windows {
            validate_window(window, &binding_set)?;
        }
        for budget in &self.budgets {
            validate_budget(budget, &binding_set)?;
        }
        let rule_keys: Vec<String> = self
            .interference_rules
            .iter()
            .map(|item| format!("{}\n{}", item.active_channel_id, item.concurrent_channel_id))
            .collect();
        require_sorted_owned(&rule_keys, "interference_rules")?;
        for rule in &self.interference_rules {
            if rule.active_channel_id == rule.concurrent_channel_id
                || rule.allowed != rule.calibration_ref.is_some()
            {
                return Err(ActiveSensingContractError::InvalidState(
                    "interference rule",
                ));
            }
        }
        let stop = &self.stop_policy;
        if stop.maximum_latency_ns == 0
            || stop.maximum_latency_ns > MAX_WIRE_INTEGER
            || !stop.acknowledgement_required
            || stop.on_acknowledgement_timeout != "stop"
            || stop.on_permission_loss != "stop"
            || stop.on_disconnect != "stop"
            || stop.on_stale_qualification != "stop"
        {
            return Err(ActiveSensingContractError::InvalidState("stop policy"));
        }
        Ok(())
    }
}

impl ActiveSensingAdmissionResult {
    /// Validate accepted and rejected result exclusivity.
    pub fn validate(&self) -> Result<(), ActiveSensingContractError> {
        if self.schema_id != ACTIVE_SENSING_ADMISSION_RESULT_SCHEMA_V1 {
            return Err(ActiveSensingContractError::InvalidSchema);
        }
        validate_digest(&self.plan_sha256, true)?;
        let binding_ids: Vec<&str> = self
            .accepted_binding_ids
            .iter()
            .map(String::as_str)
            .collect();
        require_sorted(&binding_ids, "accepted_binding_ids")?;
        let rejection_keys: Vec<String> = self
            .rejections
            .iter()
            .map(|item| format!("{}\n{}", item.reason_code, item.subject_id))
            .collect();
        require_sorted_owned(&rejection_keys, "rejections")?;
        let valid = match self.status {
            AdmissionStatus::Accepted => {
                self.admission_id.is_some()
                    && !self.accepted_binding_ids.is_empty()
                    && self.rejections.is_empty()
            }
            AdmissionStatus::Rejected => {
                self.admission_id.is_none()
                    && self.accepted_binding_ids.is_empty()
                    && !self.rejections.is_empty()
            }
        };
        if !valid {
            return Err(ActiveSensingContractError::InvalidState(
                "admission outcome",
            ));
        }
        Ok(())
    }
}

impl ActiveSensingObservation {
    /// Validate evidence availability, attribution, and source-time windows.
    pub fn validate(&self) -> Result<(), ActiveSensingContractError> {
        if self.schema_id != ACTIVE_SENSING_OBSERVATION_SCHEMA_V1 {
            return Err(ActiveSensingContractError::InvalidSchema);
        }
        validate_count(&self.channel_evidence, 1, 256, "channel_evidence")?;
        validate_count(&self.frame_evidence, 0, MAX_EVIDENCE, "frame_evidence")?;
        let channels: Vec<&str> = self
            .channel_evidence
            .iter()
            .map(|item| item.channel_id.as_str())
            .collect();
        require_sorted(&channels, "channel_evidence")?;
        let frames: Vec<&str> = self
            .frame_evidence
            .iter()
            .map(|item| item.frame_id.as_str())
            .collect();
        require_sorted(&frames, "frame_evidence")?;
        for evidence in &self.channel_evidence {
            let event_ids: Vec<&str> = evidence
                .delivery_event_ids
                .iter()
                .map(String::as_str)
                .collect();
            require_sorted(&event_ids, "delivery_event_ids")?;
            let valid = match evidence.availability {
                EvidenceAvailability::Observed => {
                    !evidence.delivery_event_ids.is_empty() && evidence.reason_code.is_none()
                }
                EvidenceAvailability::Unavailable => {
                    evidence.delivery_event_ids.is_empty() && evidence.reason_code.is_some()
                }
                EvidenceAvailability::Declared => evidence.reason_code.is_none(),
            };
            if !valid {
                return Err(ActiveSensingContractError::InvalidState("channel evidence"));
            }
        }
        for evidence in &self.frame_evidence {
            validate_digest(&evidence.frame_sha256, true)?;
            evidence
                .window_start
                .validate_shape()
                .map_err(|_| ActiveSensingContractError::InvalidState("frame time"))?;
            evidence
                .window_end
                .validate_shape()
                .map_err(|_| ActiveSensingContractError::InvalidState("frame time"))?;
            if evidence.window_start.domain_id != evidence.window_end.domain_id
                || evidence.window_start.epoch_id != evidence.window_end.epoch_id
                || evidence.window_start.ticks > evidence.window_end.ticks
            {
                return Err(ActiveSensingContractError::InvalidState("frame window"));
            }
        }
        let all_observed = self
            .channel_evidence
            .iter()
            .all(|item| item.availability == EvidenceAvailability::Observed);
        if self.measurement_attribution == MeasurementAttribution::ActiveEmissionObserved
            && (!all_observed || self.frame_evidence.is_empty())
        {
            return Err(ActiveSensingContractError::InvalidState(
                "measurement attribution",
            ));
        }
        if self.measurement_attribution == MeasurementAttribution::Unavailable
            && !self.frame_evidence.is_empty()
        {
            return Err(ActiveSensingContractError::InvalidState(
                "unavailable measurement",
            ));
        }
        if self.fallback_applied != self.fallback_mode.is_some()
            || (self.stop_reason.is_some() && !self.fallback_applied)
        {
            return Err(ActiveSensingContractError::InvalidState("fallback"));
        }
        Ok(())
    }
}

/// Return stable, recursively key-sorted JSON for a validated wire object.
pub fn canonical_active_sensing_json<T: Serialize>(
    value: &T,
) -> Result<String, ActiveSensingContractError> {
    let value = serde_json::to_value(value)
        .map_err(|error| ActiveSensingContractError::Serialization(error.to_string()))?;
    serde_json::to_string(&sort_json(value))
        .map_err(|error| ActiveSensingContractError::Serialization(error.to_string()))
}

/// Return the prefixed SHA-256 digest of canonical active-sensing JSON.
pub fn active_sensing_digest<T: Serialize>(
    value: &T,
) -> Result<String, ActiveSensingContractError> {
    let canonical = canonical_active_sensing_json(value)?;
    Ok(format!(
        "sha256:{}",
        hex::encode(Sha256::digest(canonical.as_bytes()))
    ))
}

fn validate_binding(binding: &ActiveSensingBinding) -> Result<(), ActiveSensingContractError> {
    for value in [
        &binding.binding_id,
        &binding.active_channel_id,
        &binding.emitter_capability_channel_id,
        &binding.receiver_capability_channel_id,
        &binding.measure_id,
        &binding.actuator_id,
        &binding.calibrations.emitter,
        &binding.calibrations.receiver,
    ] {
        validate_id(value)?;
    }
    if binding.maximum_clock_error_ns > MAX_WIRE_INTEGER {
        return Err(ActiveSensingContractError::InvalidField(
            "maximum_clock_error_ns",
        ));
    }
    Ok(())
}

fn validate_window(
    window: &AcquisitionWindow,
    bindings: &BTreeSet<&str>,
) -> Result<(), ActiveSensingContractError> {
    if !bindings.contains(window.binding_id.as_str()) {
        return Err(ActiveSensingContractError::UnresolvedReference(
            "window binding",
        ));
    }
    if window.duration_ns == 0
        || [
            window.offset_ns,
            window.duration_ns,
            window.blanking_ns,
            window.recovery_ns,
        ]
        .into_iter()
        .any(|value| value > MAX_WIRE_INTEGER)
        || window.blanking_ns.saturating_add(window.recovery_ns) >= window.duration_ns
    {
        return Err(ActiveSensingContractError::InvalidState(
            "acquisition window",
        ));
    }
    Ok(())
}

fn validate_budget(
    budget: &EmissionBudget,
    bindings: &BTreeSet<&str>,
) -> Result<(), ActiveSensingContractError> {
    if !bindings.contains(budget.binding_id.as_str()) {
        return Err(ActiveSensingContractError::UnresolvedReference(
            "budget binding",
        ));
    }
    validate_digest(&budget.exposure_calculation_sha256, true)?;
    if budget.duty_window_ns == 0
        || budget.maximum_on_time_ns == 0
        || budget.maximum_on_time_ns > budget.duty_window_ns
        || budget.duty_window_ns > MAX_WIRE_INTEGER
        || ![
            budget.maximum_instantaneous,
            budget.planned_exposure,
            budget.maximum_exposure,
        ]
        .into_iter()
        .all(|value| value.is_finite() && value >= 0.0)
        || budget.planned_exposure > budget.maximum_exposure
    {
        return Err(ActiveSensingContractError::InvalidState("emission budget"));
    }
    Ok(())
}

fn validate_count<T>(
    values: &[T],
    minimum: usize,
    maximum: usize,
    field: &'static str,
) -> Result<(), ActiveSensingContractError> {
    if !(minimum..=maximum).contains(&values.len()) {
        return Err(ActiveSensingContractError::InvalidCollection(field));
    }
    Ok(())
}

fn require_sorted(values: &[&str], field: &'static str) -> Result<(), ActiveSensingContractError> {
    if !values.windows(2).all(|pair| pair[0] < pair[1]) {
        return Err(ActiveSensingContractError::InvalidOrder(field));
    }
    Ok(())
}

fn require_sorted_owned(
    values: &[String],
    field: &'static str,
) -> Result<(), ActiveSensingContractError> {
    if !values.windows(2).all(|pair| pair[0] < pair[1]) {
        return Err(ActiveSensingContractError::InvalidOrder(field));
    }
    Ok(())
}

fn validate_id(value: &str) -> Result<(), ActiveSensingContractError> {
    if value.is_empty()
        || value.chars().count() > 128
        || value.chars().any(char::is_control)
        || !value
            .chars()
            .all(|character| character.is_ascii_alphanumeric() || "._:/+-".contains(character))
    {
        return Err(ActiveSensingContractError::InvalidField("identifier"));
    }
    Ok(())
}

fn validate_digest(value: &str, prefixed: bool) -> Result<(), ActiveSensingContractError> {
    let suffix = if prefixed {
        value.strip_prefix("sha256:").unwrap_or_default()
    } else {
        value
    };
    if suffix.len() != 64
        || !suffix
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
    {
        return Err(ActiveSensingContractError::InvalidField("digest"));
    }
    Ok(())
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

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture() -> Value {
        serde_json::from_str(include_str!(
            "../../../../tests/fixtures/active_sensing_v1_examples.json"
        ))
        .expect("valid shared fixture json")
    }

    #[test]
    fn shared_fixture_validates_and_round_trips_canonically() {
        let fixture = fixture();
        let plan: ActiveSensingPlan =
            serde_json::from_value(fixture["plan"].clone()).expect("plan fixture");
        let admission: ActiveSensingAdmissionResult =
            serde_json::from_value(fixture["accepted_admission"].clone())
                .expect("admission fixture");
        let observation: ActiveSensingObservation =
            serde_json::from_value(fixture["observation"].clone()).expect("observation fixture");

        plan.validate().expect("valid plan");
        admission.validate().expect("valid admission");
        observation.validate().expect("valid observation");
        assert_eq!(
            active_sensing_digest(&plan).expect("plan digest"),
            admission.plan_sha256
        );
        assert_eq!(
            active_sensing_digest(&admission).expect("admission digest"),
            observation.admission_sha256
        );
    }

    #[test]
    fn fail_closed_states_are_rejected() {
        let fixture = fixture();
        let mut admission: ActiveSensingAdmissionResult =
            serde_json::from_value(fixture["accepted_admission"].clone())
                .expect("admission fixture");
        admission.admission_id = None;
        assert!(admission.validate().is_err());

        let mut observation: ActiveSensingObservation =
            serde_json::from_value(fixture["observation"].clone()).expect("observation fixture");
        observation.channel_evidence[0].availability = EvidenceAvailability::Declared;
        assert!(observation.validate().is_err());
    }
}
