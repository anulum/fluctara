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
    /// Reject active emission when admission fails.
    Reject,
    /// Permit a declared passive-only fallback without admitting active emission.
    PassiveMeasurementOnly,
}

/// Outcome of deterministic active-sensing admission.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum AdmissionStatus {
    /// Result records a present admission ID, nonempty accepted bindings and no rejections.
    Accepted,
    /// Result records no admission ID or accepted bindings and at least one rejection.
    Rejected,
}

/// Authority state for active-emission evidence.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceAvailability {
    /// Channel evidence is declared rather than observed; no reason code is permitted.
    Declared,
    /// Channel evidence requires nonempty delivery-event references and no reason code.
    Observed,
    /// Channel evidence requires a reason and no delivery-event references.
    Unavailable,
}

/// Attribution ceiling for acquired frames.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum MeasurementAttribution {
    /// All channel evidence is Observed and at least one acquired frame is retained; not causal
    /// inference.
    ActiveEmissionObserved,
    /// Acquired frames are retained without attribution to observed active emission.
    Unattributed,
    /// Measurement evidence is unavailable and frame_evidence must be empty.
    Unavailable,
}

/// Exact software platform bound by qualification.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PlatformIdentity {
    /// Declared exact operating-system identity; platform resolution occurs during admission.
    pub operating_system: String,
    /// Declared exact operating-system version.
    pub operating_system_version: String,
    /// Declared exact application identity.
    pub application_id: String,
    /// Declared exact application version.
    pub application_version: String,
}

/// Immutable qualification claim identity expected at admission.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct QualificationReference {
    /// Declared immutable qualification-series identity; external admission resolves it.
    pub qualification_id: String,
    /// Positive qualification version no greater than MAX_WIRE_INTEGER.
    pub version: u64,
    /// Declared lowercase 64-hex qualification-claim digest without a prefix.
    pub claim_sha256: String,
    #[serde(default)]
    /// Whether limited qualification may be considered by admission; false by default.
    pub allow_limited: bool,
}

/// Emitter, receiver, and optional cross-talk calibration references.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CalibrationReferences {
    /// Bounded ASCII calibration identifier for the emission path.
    pub emitter: String,
    /// Bounded ASCII calibration identifier for the acquisition path.
    pub receiver: String,
    /// Optional declared cross-talk calibration reference; this structural validator does not
    /// resolve it.
    pub crosstalk: Option<String>,
}

/// One active-emission and acquisition binding.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ActiveSensingBinding {
    /// Binding identity, sorted and unique within a plan.
    pub binding_id: String,
    /// Declared active IR channel identifier; resolved by the admission consumer.
    pub active_channel_id: String,
    /// Bounded ASCII identifier for the emitter capability channel.
    pub emitter_capability_channel_id: String,
    /// Bounded ASCII identifier for the receiver capability channel.
    pub receiver_capability_channel_id: String,
    /// Bounded ASCII measure identifier; no measure validity is established by its presence.
    pub measure_id: String,
    /// Bounded ASCII actuator identifier; no hardware qualification is implied.
    pub actuator_id: String,
    /// Declared emitter, receiver and optional cross-talk calibration references.
    pub calibrations: CalibrationReferences,
    /// Declared maximum clock error in nanoseconds, bounded by MAX_WIRE_INTEGER.
    pub maximum_clock_error_ns: u64,
}

/// Acquisition interval relative to intervention start.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct AcquisitionWindow {
    /// Acquisition-window identity, sorted and unique within a plan.
    pub window_id: String,
    /// Reference resolving to a plan binding; every binding needs at least one window.
    pub binding_id: String,
    /// Declared acquisition stream reference; stream resolution is external.
    pub input_stream_id: String,
    /// Nonnegative nanosecond offset from intervention start, bounded by MAX_WIRE_INTEGER.
    pub offset_ns: u64,
    /// Positive nanosecond acquisition duration, greater than blanking plus recovery.
    pub duration_ns: u64,
    #[serde(default)]
    /// Excluded blanking duration in nanoseconds, zero by default and bounded by MAX_WIRE_INTEGER.
    pub blanking_ns: u64,
    #[serde(default)]
    /// Excluded recovery duration in nanoseconds, zero by default and bounded by MAX_WIRE_INTEGER.
    pub recovery_ns: u64,
    /// Declared acquisition clock-domain reference; domain resolution is external.
    pub clock_domain_id: String,
}

/// Duty, instantaneous command, and exposure ceiling.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EmissionBudget {
    /// Reference resolving to a plan binding; budgets cover every binding exactly once.
    pub binding_id: String,
    /// Declared commanded quantity to which the instantaneous ceiling applies.
    pub quantity_id: String,
    /// Declared unit label for the commanded quantity; unit syntax is not checked here.
    pub unit_ucum: String,
    /// Positive nanosecond duty window no greater than MAX_WIRE_INTEGER.
    pub duty_window_ns: u64,
    /// Positive permitted on-time no greater than duty_window_ns.
    pub maximum_on_time_ns: u64,
    /// Finite nonnegative command ceiling in unit_ucum; qualification of this bound is external.
    pub maximum_instantaneous: f64,
    /// Declared exposure quantity associated with the exposure calculation.
    pub exposure_quantity_id: String,
    /// Declared unit label for the exposure quantity.
    pub exposure_unit_ucum: String,
    /// Finite nonnegative declared exposure, no greater than maximum_exposure.
    pub planned_exposure: f64,
    /// Finite nonnegative declared exposure ceiling; not a validated human safety limit.
    pub maximum_exposure: f64,
    /// sha256:-prefixed lowercase 64-hex reference to the declared calculation.
    pub exposure_calculation_sha256: String,
}

/// Decision for an active and concurrent channel pair.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct InterferenceRule {
    /// Declared active IR channel identifier; resolved by the admission consumer.
    pub active_channel_id: String,
    /// Declared concurrent-channel identity, different from active_channel_id.
    pub concurrent_channel_id: String,
    /// True exactly when a calibration_ref is present; does not by itself authorize emission.
    pub allowed: bool,
    /// Present only for an allowed channel pair; calibration verification is external.
    pub calibration_ref: Option<String>,
}

/// Bound local stop behavior for active emission.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ActiveStopPolicy {
    /// Positive declared stop latency in nanoseconds no greater than MAX_WIRE_INTEGER.
    pub maximum_latency_ns: u64,
    /// Must be true for the active stop policy.
    pub acknowledgement_required: bool,
    /// Must equal stop when an acknowledgment times out.
    pub on_acknowledgement_timeout: String,
    /// Must equal stop when required permission is lost.
    pub on_permission_loss: String,
    /// Must equal stop when the output path disconnects.
    pub on_disconnect: String,
    /// Must equal stop when the exact qualification becomes stale.
    pub on_stale_qualification: String,
}

/// Immutable active-emission and acquisition composition plan.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ActiveSensingPlan {
    #[serde(rename = "schema")]
    /// Exact ACTIVE_SENSING_PLAN_SCHEMA_V1 identifier, serialized as schema.
    pub schema_id: String,
    /// Declared plan identity; plan validation requires a bounded ASCII identifier.
    pub plan_id: String,
    /// Bounded ASCII identity of the protocol covered by the plan.
    pub protocol_id: String,
    /// Declared protocol version; exact version admission is a consumer responsibility.
    pub protocol_version: String,
    /// Bounded ASCII identity of the referenced intervention IR.
    pub ir_id: String,
    /// sha256:-prefixed lowercase 64-hex IR digest reference.
    pub ir_sha256: String,
    /// Bounded ASCII identity of the target capability snapshot.
    pub capability_descriptor_id: String,
    /// Positive target capability revision no greater than MAX_WIRE_INTEGER.
    pub capability_revision: u64,
    /// Declared exact platform tuple; structural validation does not resolve the runtime.
    pub platform: PlatformIdentity,
    /// Exact declared claim reference, positive version and unprefixed claim digest.
    pub qualification: QualificationReference,
    /// One to 32 declared acquisition authorizations; policy/consent resolution is external.
    pub authorization_refs: Vec<AuthorizationReference>,
    /// Bounded ASCII declared consent revision.
    pub consent_revision: String,
    /// One to 64 sorted unique active bindings with bounded source/channel/calibration identities.
    pub bindings: Vec<ActiveSensingBinding>,
    /// One to 256 sorted unique windows covering every binding.
    pub acquisition_windows: Vec<AcquisitionWindow>,
    /// One to 64 sorted unique budgets covering exactly the binding IDs.
    pub budgets: Vec<EmissionBudget>,
    #[serde(default)]
    /// Up to 4096 unique rules ordered by active/concurrent channel pair.
    pub interference_rules: Vec<InterferenceRule>,
    /// Required local stop behavior; structural validity is not a latency measurement.
    pub stop_policy: ActiveStopPolicy,
    /// Declared fail-closed behavior retained across admission and observation.
    pub fallback_mode: FallbackMode,
    /// Bounded ASCII evidence-vocabulary label; no empirical evidence is inferred.
    pub evidence_ceiling: String,
}

/// One deterministic reason preventing active emission.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct AdmissionRejection {
    /// Declared admission-rejection or evidence-unavailability category.
    pub reason_code: String,
    /// Declared subject of the admission rejection.
    pub subject_id: String,
    /// Declared rejection explanation retained without resolving its external evidence.
    pub detail: String,
}

/// Closed accepted or rejected admission result.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ActiveSensingAdmissionResult {
    #[serde(rename = "schema")]
    /// Exact ACTIVE_SENSING_ADMISSION_RESULT_SCHEMA_V1 identifier, serialized as schema.
    pub schema_id: String,
    /// Accepted/rejected state controlling mutually exclusive result fields.
    pub status: AdmissionStatus,
    /// Declared plan identity; plan validation requires a bounded ASCII identifier.
    pub plan_id: String,
    /// Declared sha256:-prefixed plan digest; result validation checks format, not plan equality.
    pub plan_sha256: String,
    /// Present only for Accepted; result validation checks presence rather than resolving the
    /// admission.
    pub admission_id: Option<String>,
    #[serde(default)]
    /// Sorted unique nonempty list for Accepted; empty for Rejected.
    pub accepted_binding_ids: Vec<String>,
    #[serde(default)]
    /// Sorted unique reason/subject pairs; nonempty only for Rejected.
    pub rejections: Vec<AdmissionRejection>,
    /// Declared fail-closed behavior retained across admission and observation.
    pub fallback_mode: FallbackMode,
}

/// Observed, declared, or unavailable evidence for one active channel.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EmissionChannelEvidence {
    /// Channel identity, sorted and unique within observation channel_evidence.
    pub channel_id: String,
    /// Declared, observed or unavailable authority state controlling event references and reason.
    pub availability: EvidenceAvailability,
    #[serde(default)]
    /// Sorted unique event references; required when Observed and forbidden when Unavailable.
    pub delivery_event_ids: Vec<String>,
    /// Present only for Unavailable; observation validation checks presence, not reason vocabulary.
    pub reason_code: Option<String>,
}

/// Digest and scientific-time window for one acquired frame.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct AcquiredFrameEvidence {
    /// Frame identity, sorted and unique within observation frame_evidence.
    pub frame_id: String,
    /// sha256:-prefixed lowercase 64-hex acquired-frame digest reference.
    pub frame_sha256: String,
    /// Declared source stream reference; external composition resolves it.
    pub stream_id: String,
    /// Declared active binding reference; external composition resolves it.
    pub binding_id: String,
    /// Scientific-time acquisition start, shape-valid and in the same domain/epoch as window_end.
    pub window_start: TimePoint,
    /// Scientific-time acquisition end with ticks no smaller than window_start.
    pub window_end: TimePoint,
}

/// Composition of admission, delivery, and acquired-frame evidence.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ActiveSensingObservation {
    #[serde(rename = "schema")]
    /// Exact ACTIVE_SENSING_OBSERVATION_SCHEMA_V1 identifier, serialized as schema.
    pub schema_id: String,
    /// Declared identity of this evidence composition.
    pub observation_id: String,
    /// Declared admission reference; this observation validator does not fetch it.
    pub admission_id: String,
    /// Declared admission digest reference; external composition checks identity.
    pub admission_sha256: String,
    /// Declared plan identity; plan validation requires a bounded ASCII identifier.
    pub plan_id: String,
    /// Declared plan digest reference; observation.validate does not check its format or resolve
    /// the plan.
    pub plan_sha256: String,
    /// Declared delivery-receipt reference.
    pub delivery_receipt_id: String,
    /// Declared delivery-receipt digest; external composition checks identity.
    pub delivery_receipt_sha256: String,
    /// One to 256 sorted unique per-channel evidence records.
    pub channel_evidence: Vec<EmissionChannelEvidence>,
    #[serde(default)]
    /// Up to 4096 sorted unique frame references with validated digests and ordered time windows.
    pub frame_evidence: Vec<AcquiredFrameEvidence>,
    /// Bounded attribution ceiling; ActiveEmissionObserved requires all channels observed and
    /// retained frames.
    pub measurement_attribution: MeasurementAttribution,
    /// True exactly when fallback_mode is present.
    pub fallback_applied: bool,
    /// Present only when fallback_applied; records the applied fail-closed mode.
    pub fallback_mode: Option<FallbackMode>,
    /// Optional stop explanation permitted only when fallback_applied is true.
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

/// Return stable, recursively key-sorted JSON for a serializable value.
///
/// Does not call a contract validator. Validate the concrete plan, admission
/// result or observation first when a valid wire object is required.
pub fn canonical_active_sensing_json<T: Serialize>(
    value: &T,
) -> Result<String, ActiveSensingContractError> {
    let value = serde_json::to_value(value)
        .map_err(|error| ActiveSensingContractError::Serialization(error.to_string()))?;
    serde_json::to_string(&sort_json(value))
        .map_err(|error| ActiveSensingContractError::Serialization(error.to_string()))
}

/// Return sha256: plus lowercase SHA-256 of recursively sorted compact JSON.
///
/// Serialization is fallible; no contract validation or admission occurs here.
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
