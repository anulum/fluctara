// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Actuation Intent and Intervention IR Contracts

//! Versioned, bounded contracts for requested actuation and deterministic IR.
//!
//! [`ActuationIntent`](crate::actuation::ActuationIntent) describes requested
//! modalities without claiming that a device can deliver them.
//! [`InterventionIr`](crate::actuation::InterventionIr) is the deterministic compiler
//! output consumed by later capability, qualification, receipt, and runtime
//! gates. A parsed schema is not hardware support, successful delivery, human
//! safety, clinical evidence, regulatory clearance, or release authority.
//!
//! Rust owns the wire semantics. Python mirrors the trust-boundary validation,
//! and TypeScript is a validating consumer rather than an independent author of
//! intervention meaning. Unknown modalities may remain in an intent with an
//! explicit fail-closed behavior. They may enter IR only as route-free,
//! non-actuating artifacts.

use std::collections::{BTreeMap, BTreeSet};

use serde::{Deserialize, Serialize};
use serde_json::Value;
use thiserror::Error;

use crate::time::{TimeContractError, TimePoint};

/// Wire identifier for the first actuation-intent contract.
pub const ACTUATION_INTENT_SCHEMA_V1: &str = "fluctara.actuation-intent.v1";
/// Wire identifier for the first deterministic intervention-IR contract.
pub const INTERVENTION_IR_SCHEMA_V1: &str = "fluctara.intervention-ir.v1";
/// Largest exact JSON integer shared with JavaScript/TypeScript consumers.
pub const MAX_WIRE_INTEGER: u64 = 9_007_199_254_740_991;
/// Physical modality identifiers that v1 can represent as live IR channels.
pub const SUPPORTED_MODALITIES_V1: [&str; 13] = [
    "audio_air",
    "audio_bone",
    "visual_display",
    "optical_emitter",
    "tactile_local",
    "vibration_hand_arm",
    "vibration_whole_body",
    "vestibular_motion",
    "thermal_contact",
    "electrical_surface",
    "ultrasound_active",
    "rf_active",
    "active_sensing",
];

/// Maximum channels accepted by this wire contract.
pub const MAX_CHANNELS: usize = 256;
/// Maximum constraints accepted by this wire contract.
pub const MAX_CONSTRAINTS: usize = 256;
/// Maximum policy refs accepted by this wire contract.
pub const MAX_POLICY_REFS: usize = 32;
/// Maximum policy items accepted by this wire contract.
pub const MAX_POLICY_ITEMS: usize = 64;
/// Maximum envelope points accepted by this wire contract.
pub const MAX_ENVELOPE_POINTS: usize = 4_096;
/// Maximum segments accepted by this wire contract.
pub const MAX_SEGMENTS: usize = 4_096;
/// Maximum limits accepted by this wire contract.
pub const MAX_LIMITS: usize = 64;
/// Maximum route channels accepted by this wire contract.
pub const MAX_ROUTE_CHANNELS: usize = 64;
/// Maximum coupling groups accepted by this wire contract.
pub const MAX_COUPLING_GROUPS: usize = 256;
/// Maximum extensions accepted by this wire contract.
pub const MAX_EXTENSIONS: usize = 64;
/// Maximum extension depth accepted by this wire contract.
pub const MAX_EXTENSION_DEPTH: usize = 8;
/// Maximum extension nodes accepted by this wire contract.
pub const MAX_EXTENSION_NODES: usize = 4_096;

const MAX_ID_LEN: usize = 128;
const MAX_DIGEST_LEN: usize = 256;
const FORBIDDEN_ELECTRICAL_SITES: [&str; 2] = ["transthoracic", "transcerebral"];

/// Validation failures for actuation-intent and intervention-IR records.
#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum ActuationContractError {
    #[error("invalid actuation contract schema")]
    /// Intent or IR uses an unsupported wire identifier.
    InvalidSchema,
    #[error("{field} must be non-empty, control-free, and at most {max} characters")]
    /// Text is empty, contains controls or exceeds its character limit.
    InvalidText {
        /// Name of the rejected text field.
        field: &'static str,
        /// Maximum permitted Unicode character count.
        max: usize,
    },
    #[error("invalid scientific time: {0}")]
    /// Nested scientific-time shape or role/origin validation failed.
    InvalidTime(#[from] TimeContractError),
    #[error("{field} exceeds maximum {max}")]
    /// A bounded collection exceeds its maximum count.
    TooMany {
        /// Name of the oversized collection.
        field: &'static str,
        /// Maximum permitted item count.
        max: usize,
    },
    #[error("{field} must not be empty")]
    /// A required collection or duration has no value.
    Empty {
        /// Name of the required value or collection.
        field: &'static str,
    },
    #[error("{field} exceeds the cross-runtime exact-integer maximum {max}")]
    /// An integer exceeds the exact cross-runtime JSON bound.
    WireIntegerTooLarge {
        /// Name of the integer quantity.
        field: &'static str,
        /// Maximum representable wire value.
        max: u64,
    },
    #[error("physical quantities must be finite")]
    /// A physical scalar contains NaN or infinity.
    NonFiniteValue,
    #[error("intensity bounds or physical limits are unordered or dimensionally incompatible")]
    /// Bounds are absent, unordered, nonfinite or use unequal unit labels.
    InvalidBounds,
    #[error(
        "envelope points must start at zero, increase strictly, stay within duration, and use scales from zero to one"
    )]
    /// Envelope start, order, duration bound or [0, 1] scales are invalid.
    InvalidEnvelope,
    #[error("duplicate identifier in {field}")]
    /// An identifier repeats within a required unique collection.
    DuplicateIdentifier {
        /// Name of the duplicated identifier collection.
        field: &'static str,
    },
    #[error("unresolved reference in {field}")]
    /// A policy, constraint or coupling reference cannot resolve locally.
    UnresolvedReference {
        /// Name of the unresolved reference collection.
        field: &'static str,
    },
    #[error("active sensing must name one supported emitted-energy modality")]
    /// Active sensing has no supported emitted-energy modality, or a non-active channel declares
    /// one.
    InvalidActiveSensing,
    #[error("electrical surface placement cannot be transthoracic or transcerebral")]
    /// Electrical-surface placement contains a forbidden transthoracic/transcerebral label.
    ForbiddenElectricalSite,
    #[error(
        "live output requires a supported modality, qualified route, non-unknown limits, and positive command TTL"
    )]
    /// Live-output route, TTL, qualification vocabulary or certainty requirements are not met.
    InvalidLiveOutput,
    #[error("unsupported modalities may enter IR only as route-free non-actuating artifacts")]
    /// Unsupported output was given a physical route, TTL or qualified state.
    InvalidUnsupportedModality,
    #[error(
        "command segments must be ordered, non-overlapping, bounded by duration, and covered by same-unit limits"
    )]
    /// Segments overlap, exceed duration, are empty or lack matching live-output limit coverage.
    InvalidSegments,
    #[error("physical route endpoints must be unique")]
    /// Two channels address the same device/actuator/physical-channel tuple.
    DuplicatePhysicalEndpoint,
    #[error(
        "coupling groups must resolve channels and mixed groups require a combination profile with stop-together behavior"
    )]
    /// Stop-group membership, full assignment or mixed-modality combination requirements failed.
    InvalidCouplingGroup,
    #[error("extension data exceeds bounded depth or node count")]
    /// Extension JSON exceeds its depth or aggregate node bound.
    ExtensionTooComplex,
}

/// Compiler behavior when an intent names a modality unknown to v1.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum UnsupportedModalityBehavior {
    /// Unknown modalities must fail compilation instead of entering a physical output path.
    Reject,
    /// Unknown modalities may survive only as explicit route-free artifacts.
    NonActuatingArtifact,
}

/// Whether an IR channel can command a physical output.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DeliveryMode {
    /// IR represents output commands subject to route, TTL, limit and qualification requirements.
    LiveOutput,
    /// IR carries an artifact without a physical route or command TTL; it remains
    /// UnqualifiedOutput.
    NonActuatingArtifact,
}

/// Qualification state copied from the governing safety policy vocabulary.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum QualificationState {
    /// Declared passive input state; cannot satisfy live-output qualification.
    PassiveReadOnly,
    /// Declared qualified-output vocabulary; the actual exact-device qualification remains
    /// external.
    QualifiedOutput,
    /// Declared constrained-output vocabulary admitted only with the remaining live-output checks.
    ConstrainedOutput,
    /// Explicit unqualified state; required for a non-actuating artifact.
    UnqualifiedOutput,
}

/// Provenance certainty for one physical limit.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum LimitCertainty {
    /// Limit is declared to originate in a normative source; source verification is external.
    NormativeLimit,
    /// External reference is retained without asserting it is a product limit.
    ExternalReferenceNotProductLimit,
    /// Limit is declared to originate in a qualified device profile.
    QualifiedDeviceProfile,
    /// Limit is declared to originate in a local empirical bound.
    EmpiricalLocalBound,
    /// Limit certainty is unknown and cannot satisfy the live-output certainty condition.
    Unknown,
}

/// Interpolation used between normalized intent envelope points.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EnvelopeInterpolation {
    /// Normalized envelope uses piecewise constant interpolation.
    Step,
    /// Normalized envelope uses linear interpolation between points.
    Linear,
}

/// Immutable reference to a versioned safety policy and its exact rules.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SafetyPolicyReference {
    /// Bounded identity unique among this contract's policy references.
    pub reference_id: String,
    /// Bounded identity of the referenced safety policy.
    pub policy_id: String,
    /// Bounded exact policy-version reference.
    pub policy_version: String,
    /// Nonempty non-control digest reference of at most 256 characters; digest format is not
    /// checked.
    pub policy_digest: String,
    /// One to 64 unique bounded rule identifiers retained with the policy reference.
    pub rule_ids: Vec<String>,
}

impl SafetyPolicyReference {
    fn validate(&self) -> Result<(), ActuationContractError> {
        validate_id("reference_id", &self.reference_id)?;
        validate_id("policy_id", &self.policy_id)?;
        validate_id("policy_version", &self.policy_version)?;
        validate_text("policy_digest", &self.policy_digest, MAX_DIGEST_LEN)?;
        bound("policy rule_ids", self.rule_ids.len(), MAX_POLICY_ITEMS)?;
        non_empty("policy rule_ids", &self.rule_ids)?;
        validate_unique_ids("policy rule_ids", &self.rule_ids)
    }
}

/// Open body, object, or environment placement descriptor.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ActuationSite {
    /// Open bounded placement identity; electrical-surface forbidden labels are checked
    /// case-insensitively.
    pub site_id: String,
    /// Optional bounded laterality label; absence preserves unspecified placement.
    pub laterality: Option<String>,
    /// Optional bounded placement text; also checked for forbidden electrical-surface labels.
    pub placement: Option<String>,
    /// Optional bounded spatial reference-frame label.
    pub reference_frame: Option<String>,
}

impl ActuationSite {
    fn validate(&self) -> Result<(), ActuationContractError> {
        validate_id("site_id", &self.site_id)?;
        validate_optional("laterality", self.laterality.as_deref())?;
        validate_optional("placement", self.placement.as_deref())?;
        validate_optional("reference_frame", self.reference_frame.as_deref())
    }

    fn rejects_electrical_route(&self) -> bool {
        std::iter::once(self.site_id.as_str())
            .chain(self.placement.as_deref())
            .map(|value| value.to_ascii_lowercase())
            .any(|value| {
                FORBIDDEN_ELECTRICAL_SITES
                    .iter()
                    .any(|forbidden| value.contains(forbidden))
            })
    }
}

/// Finite physical scalar with an explicit UCUM unit.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PhysicalQuantity {
    /// Finite scalar in unit_ucum; physical validity and device deliverability are external.
    pub value: f64,
    /// Bounded explicit unit label; compatibility is exact string equality rather than UCUM
    /// dimensional algebra.
    pub unit_ucum: String,
}

impl PhysicalQuantity {
    fn validate(&self) -> Result<(), ActuationContractError> {
        if !self.value.is_finite() {
            return Err(ActuationContractError::NonFiniteValue);
        }
        validate_id("unit_ucum", &self.unit_ucum)
    }
}

/// Requested physical range. It is not itself a qualified safety envelope.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct IntensityRange {
    /// Finite requested lower scalar, in the same unit as nominal and maximum.
    pub minimum: PhysicalQuantity,
    /// Finite requested nominal scalar between minimum and maximum.
    pub nominal: PhysicalQuantity,
    /// Finite requested upper scalar, in the same unit as minimum and nominal.
    pub maximum: PhysicalQuantity,
}

impl IntensityRange {
    fn validate(&self) -> Result<(), ActuationContractError> {
        self.minimum.validate()?;
        self.nominal.validate()?;
        self.maximum.validate()?;
        if self.minimum.unit_ucum != self.nominal.unit_ucum
            || self.nominal.unit_ucum != self.maximum.unit_ucum
            || self.minimum.value > self.nominal.value
            || self.nominal.value > self.maximum.value
        {
            return Err(ActuationContractError::InvalidBounds);
        }
        Ok(())
    }
}

/// One normalized point in a requested channel envelope.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EnvelopePoint {
    /// Nonnegative nanosecond offset from channel start, bounded by duration and MAX_WIRE_INTEGER.
    pub offset_ns: u64,
    /// Finite normalized envelope scale in [0, 1].
    pub scale: f64,
}

/// Bounded normalized envelope applied to the requested intensity range.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct IntensityEnvelope {
    /// Declared interpolation between normalized points; no waveform is generated by this type.
    pub interpolation: EnvelopeInterpolation,
    /// Two to 4096 points starting at zero with strictly increasing offsets within intent duration.
    pub points: Vec<EnvelopePoint>,
}

impl IntensityEnvelope {
    fn validate(&self, duration_ns: u64) -> Result<(), ActuationContractError> {
        bound("envelope points", self.points.len(), MAX_ENVELOPE_POINTS)?;
        if self.points.len() < 2 || self.points[0].offset_ns != 0 {
            return Err(ActuationContractError::InvalidEnvelope);
        }
        let valid_points = self.points.iter().all(|point| {
            point.scale.is_finite()
                && (0.0..=1.0).contains(&point.scale)
                && point.offset_ns <= MAX_WIRE_INTEGER
                && point.offset_ns <= duration_ns
        });
        let ordered = self
            .points
            .windows(2)
            .all(|pair| pair[0].offset_ns < pair[1].offset_ns);
        if !valid_points || !ordered {
            return Err(ActuationContractError::InvalidEnvelope);
        }
        Ok(())
    }
}

/// Requested bound linked to one policy reference.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct IntentConstraint {
    /// Bounded constraint identity unique within the intent.
    pub constraint_id: String,
    /// Bounded physical quantity identifier matched exactly against a segment or limit.
    pub quantity_id: String,
    /// Bounded explicit unit label; compatibility is exact string equality rather than UCUM
    /// dimensional algebra.
    pub unit_ucum: String,
    /// Optional finite lower bound; at least one bound is required and supplied endpoints must be
    /// ordered.
    pub minimum: Option<f64>,
    /// Optional finite upper bound; at least one bound is required and supplied endpoints must be
    /// ordered.
    pub maximum: Option<f64>,
    /// Bounded reference resolving to a policy reference in the enclosing intent/IR.
    pub policy_ref_id: String,
}

impl IntentConstraint {
    fn validate(&self) -> Result<(), ActuationContractError> {
        validate_id("constraint_id", &self.constraint_id)?;
        validate_id("quantity_id", &self.quantity_id)?;
        validate_id("constraint unit_ucum", &self.unit_ucum)?;
        validate_id("constraint policy_ref_id", &self.policy_ref_id)?;
        validate_optional_bounds(self.minimum, self.maximum)
    }
}

/// One logical requested output channel.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct IntentChannel {
    /// Bounded logical channel identity unique within the enclosing intent/IR.
    pub channel_id: String,
    /// Open bounded modality identifier; unsupported names cannot enter live IR.
    pub modality_id: String,
    /// Required only for active_sensing; must name another supported modality, never active_sensing
    /// itself.
    pub emitted_energy_modality_id: Option<String>,
    /// Validated declared placement; no physical setup qualification follows from its shape.
    pub site: ActuationSite,
    /// Validated requested range; not a qualified safety envelope.
    pub intensity: IntensityRange,
    /// Normalized requested envelope bounded by the enclosing intent duration.
    pub envelope: IntensityEnvelope,
    /// Up to 256 unique references resolving to intent constraints.
    pub constraint_refs: Vec<String>,
}

impl IntentChannel {
    fn validate(&self, duration_ns: u64) -> Result<(), ActuationContractError> {
        validate_id("channel_id", &self.channel_id)?;
        validate_id("modality_id", &self.modality_id)?;
        self.site.validate()?;
        self.intensity.validate()?;
        self.envelope.validate(duration_ns)?;
        bound(
            "channel constraint_refs",
            self.constraint_refs.len(),
            MAX_CONSTRAINTS,
        )?;
        validate_unique_ids("channel constraint_refs", &self.constraint_refs)?;
        validate_energy_modality(
            &self.modality_id,
            self.emitted_energy_modality_id.as_deref(),
        )?;
        if self.modality_id == "electrical_surface" && self.site.rejects_electrical_route() {
            return Err(ActuationContractError::ForbiddenElectricalSite);
        }
        Ok(())
    }
}

/// Modality-neutral request compiled later against capabilities and policy.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ActuationIntent {
    #[serde(rename = "schema")]
    /// Exact ACTUATION_INTENT_SCHEMA_V1 identifier, serialized as schema.
    pub schema_id: String,
    /// Bounded identity of the actuation request.
    pub intent_id: String,
    /// Bounded declared programme reference.
    pub programme_id: String,
    /// Scientific-time start checked for shape and cross-runtime integer bounds; domain resolution
    /// is external.
    pub requested_start: TimePoint,
    /// Positive duration in nanoseconds no greater than MAX_WIRE_INTEGER.
    pub duration_ns: u64,
    /// Explicit compiler policy for unknown intent modalities.
    pub unsupported_modality_behavior: UnsupportedModalityBehavior,
    /// One to 32 valid, uniquely identified safety-policy references.
    pub policy_refs: Vec<SafetyPolicyReference>,
    /// One to 256 valid logical requests with unique channel IDs.
    pub channels: Vec<IntentChannel>,
    /// Up to 256 valid, uniquely identified constraints resolving to policies.
    pub constraints: Vec<IntentConstraint>,
    #[serde(flatten)]
    /// Flattened future JSON fields with at most 64 keys, depth 8 and 4096 value nodes.
    pub extensions: BTreeMap<String, Value>,
}

impl ActuationIntent {
    /// Validate v1 shape, references, physical values, and extension bounds.
    pub fn validate(&self) -> Result<(), ActuationContractError> {
        if self.schema_id != ACTUATION_INTENT_SCHEMA_V1 {
            return Err(ActuationContractError::InvalidSchema);
        }
        validate_id("intent_id", &self.intent_id)?;
        validate_id("programme_id", &self.programme_id)?;
        validate_time_point(&self.requested_start)?;
        if self.duration_ns == 0 {
            return Err(ActuationContractError::Empty {
                field: "duration_ns",
            });
        }
        validate_wire_integer("duration_ns", self.duration_ns)?;
        bound("policy_refs", self.policy_refs.len(), MAX_POLICY_REFS)?;
        non_empty("policy_refs", &self.policy_refs)?;
        bound("channels", self.channels.len(), MAX_CHANNELS)?;
        non_empty("channels", &self.channels)?;
        bound("constraints", self.constraints.len(), MAX_CONSTRAINTS)?;

        for policy in &self.policy_refs {
            policy.validate()?;
        }
        for constraint in &self.constraints {
            constraint.validate()?;
        }
        for channel in &self.channels {
            channel.validate(self.duration_ns)?;
        }

        let policy_ids = unique_field(
            "policy reference_id",
            self.policy_refs
                .iter()
                .map(|item| item.reference_id.as_str()),
        )?;
        let constraint_ids = unique_field(
            "constraint_id",
            self.constraints
                .iter()
                .map(|item| item.constraint_id.as_str()),
        )?;
        unique_field(
            "intent channel_id",
            self.channels.iter().map(|item| item.channel_id.as_str()),
        )?;

        for constraint in &self.constraints {
            require_reference(
                "constraint policy_ref_id",
                &policy_ids,
                &constraint.policy_ref_id,
            )?;
        }
        for channel in &self.channels {
            for reference in &channel.constraint_refs {
                require_reference("channel constraint_ref", &constraint_ids, reference)?;
            }
        }
        validate_extensions(&self.extensions)
    }

    /// Return sorted unique modalities that v1 cannot compile as live output.
    pub fn unsupported_modalities(&self) -> Vec<String> {
        let mut values = self
            .channels
            .iter()
            .filter(|channel| !is_supported_modality(&channel.modality_id))
            .map(|channel| channel.modality_id.clone())
            .collect::<Vec<_>>();
        values.sort();
        values.dedup();
        values
    }
}

/// Exact compiler identity and source/configuration digests.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CompilerIdentity {
    /// Bounded declared compiler identity.
    pub compiler_id: String,
    /// Bounded exact compiler-version reference.
    pub compiler_version: String,
    /// Bounded non-control configuration digest reference of at most 256 characters; not recomputed
    /// here.
    pub configuration_digest: String,
    /// Bounded non-control source-intent digest reference of at most 256 characters; not recomputed
    /// here.
    pub source_intent_digest: String,
}

impl CompilerIdentity {
    fn validate(&self) -> Result<(), ActuationContractError> {
        validate_id("compiler_id", &self.compiler_id)?;
        validate_id("compiler_version", &self.compiler_version)?;
        validate_text(
            "configuration_digest",
            &self.configuration_digest,
            MAX_DIGEST_LEN,
        )?;
        validate_text(
            "source_intent_digest",
            &self.source_intent_digest,
            MAX_DIGEST_LEN,
        )
    }
}

/// Deterministic timing window for the complete IR.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct InterventionTiming {
    /// Scientific-time IR start checked for shape and cross-runtime integer bounds.
    pub start: TimePoint,
    /// Positive duration in nanoseconds no greater than MAX_WIRE_INTEGER.
    pub duration_ns: u64,
}

impl InterventionTiming {
    fn validate(&self) -> Result<(), ActuationContractError> {
        validate_time_point(&self.start)?;
        if self.duration_ns == 0 {
            return Err(ActuationContractError::Empty {
                field: "duration_ns",
            });
        }
        validate_wire_integer("duration_ns", self.duration_ns)?;
        Ok(())
    }
}

/// Qualified physical route for one live IR channel.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RouteTarget {
    /// Bounded declared qualified device-profile reference; actual qualification is resolved
    /// externally.
    pub device_profile_id: String,
    /// Bounded declared setup-profile reference.
    pub setup_profile_id: String,
    /// Bounded declared actuator reference.
    pub actuator_id: String,
    /// One to 64 unique bounded endpoint identifiers; device/actuator/endpoint tuples are unique
    /// across IR.
    pub physical_channel_ids: Vec<String>,
    /// Bounded declared calibration reference; artifact verification is external.
    pub calibration_ref: String,
}

impl RouteTarget {
    fn validate(&self) -> Result<(), ActuationContractError> {
        validate_id("device_profile_id", &self.device_profile_id)?;
        validate_id("setup_profile_id", &self.setup_profile_id)?;
        validate_id("actuator_id", &self.actuator_id)?;
        validate_id("calibration_ref", &self.calibration_ref)?;
        bound(
            "physical_channel_ids",
            self.physical_channel_ids.len(),
            MAX_ROUTE_CHANNELS,
        )?;
        non_empty("physical_channel_ids", &self.physical_channel_ids)?;
        validate_unique_ids("physical_channel_ids", &self.physical_channel_ids)
    }
}

/// One source-backed physical limit applied to a channel quantity.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SafetyLimit {
    /// Bounded limit identity unique within the channel.
    pub limit_id: String,
    /// Bounded physical quantity identifier matched exactly against a segment or limit.
    pub quantity_id: String,
    /// Bounded explicit unit label; compatibility is exact string equality rather than UCUM
    /// dimensional algebra.
    pub unit_ucum: String,
    /// Optional finite lower bound; at least one bound is required and supplied endpoints must be
    /// ordered.
    pub minimum: Option<f64>,
    /// Optional finite upper bound; at least one bound is required and supplied endpoints must be
    /// ordered.
    pub maximum: Option<f64>,
    /// Declared source certainty; Unknown is rejected for live channels.
    pub certainty: LimitCertainty,
    /// Bounded reference resolving to a policy reference in the enclosing intent/IR.
    pub policy_ref_id: String,
    /// Up to 64 unique bounded source references; referenced evidence is not fetched.
    pub source_refs: Vec<String>,
}

impl SafetyLimit {
    fn validate(&self) -> Result<(), ActuationContractError> {
        validate_id("limit_id", &self.limit_id)?;
        validate_id("limit quantity_id", &self.quantity_id)?;
        validate_id("limit unit_ucum", &self.unit_ucum)?;
        validate_id("limit policy_ref_id", &self.policy_ref_id)?;
        bound(
            "limit source_refs",
            self.source_refs.len(),
            MAX_POLICY_ITEMS,
        )?;
        validate_unique_ids("limit source_refs", &self.source_refs)?;
        validate_optional_bounds(self.minimum, self.maximum)
    }

    fn covers(&self, segment: &CommandSegment) -> bool {
        self.quantity_id == segment.quantity_id
            && self.unit_ucum == segment.target.unit_ucum
            && self
                .minimum
                .is_none_or(|minimum| segment.target.value >= minimum)
            && self
                .maximum
                .is_none_or(|maximum| segment.target.value <= maximum)
    }
}

/// Exact, non-overlapping command segment for one physical quantity.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CommandSegment {
    /// Bounded segment identity unique within its channel.
    pub segment_id: String,
    /// Nonnegative nanosecond offset; segment end must stay within the enclosing IR duration.
    pub offset_ns: u64,
    /// Positive wire-bounded duration; segments must be ordered and non-overlapping.
    pub duration_ns: u64,
    /// Bounded physical quantity identifier matched exactly against a segment or limit.
    pub quantity_id: String,
    /// Finite scalar target whose quantity/unit/range must be covered by a limit for live output.
    pub target: PhysicalQuantity,
}

impl CommandSegment {
    fn validate(&self) -> Result<(), ActuationContractError> {
        validate_id("segment_id", &self.segment_id)?;
        validate_id("segment quantity_id", &self.quantity_id)?;
        if self.duration_ns == 0 {
            return Err(ActuationContractError::InvalidSegments);
        }
        validate_wire_integer("segment offset_ns", self.offset_ns)?;
        validate_wire_integer("segment duration_ns", self.duration_ns)?;
        self.target.validate()
    }
}

/// One deterministic low-level output or route-free artifact channel.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct InterventionChannel {
    /// Bounded logical channel identity unique within the enclosing intent/IR.
    pub channel_id: String,
    /// Open bounded modality identifier; unsupported names cannot enter live IR.
    pub modality_id: String,
    /// Required only for active_sensing; must name another supported modality, never active_sensing
    /// itself.
    pub emitted_energy_modality_id: Option<String>,
    /// Validated declared placement; no physical setup qualification follows from its shape.
    pub site: ActuationSite,
    /// Whether this channel is live output or an explicit non-actuating artifact.
    pub delivery_mode: DeliveryMode,
    /// Declared state constrained by delivery mode; not independently verified hardware
    /// qualification.
    pub qualification_state: QualificationState,
    /// Required validated route for LiveOutput; forbidden for NonActuatingArtifact.
    pub route: Option<RouteTarget>,
    /// Positive wire-bounded nanosecond TTL for LiveOutput; absent for NonActuatingArtifact.
    pub command_ttl_ns: Option<u64>,
    /// Bounded identity matching the one coupling group containing this channel.
    pub stop_group_id: String,
    /// One to 32 unique bounded references resolving to enclosing IR policies.
    pub safety_policy_ref_ids: Vec<String>,
    /// Up to 64 unique valid limits; live output requires at least one, all with known certainty.
    pub limits: Vec<SafetyLimit>,
    /// One to 4096 unique ordered, non-overlapping bounded segments; live targets require limit
    /// coverage.
    pub segments: Vec<CommandSegment>,
}

impl InterventionChannel {
    fn validate(
        &self,
        duration_ns: u64,
        policy_ids: &BTreeSet<String>,
    ) -> Result<(), ActuationContractError> {
        validate_id("channel_id", &self.channel_id)?;
        validate_id("modality_id", &self.modality_id)?;
        validate_id("stop_group_id", &self.stop_group_id)?;
        self.site.validate()?;
        validate_energy_modality(
            &self.modality_id,
            self.emitted_energy_modality_id.as_deref(),
        )?;
        if self.modality_id == "electrical_surface" && self.site.rejects_electrical_route() {
            return Err(ActuationContractError::ForbiddenElectricalSite);
        }
        bound(
            "channel safety_policy_ref_ids",
            self.safety_policy_ref_ids.len(),
            MAX_POLICY_REFS,
        )?;
        non_empty("channel safety_policy_ref_ids", &self.safety_policy_ref_ids)?;
        validate_unique_ids("channel safety_policy_ref_ids", &self.safety_policy_ref_ids)?;
        for reference in &self.safety_policy_ref_ids {
            require_reference("channel safety_policy_ref_id", policy_ids, reference)?;
        }
        bound("channel limits", self.limits.len(), MAX_LIMITS)?;
        bound("channel segments", self.segments.len(), MAX_SEGMENTS)?;
        non_empty("channel segments", &self.segments)?;
        for limit in &self.limits {
            limit.validate()?;
            require_reference("limit policy_ref_id", policy_ids, &limit.policy_ref_id)?;
        }
        for segment in &self.segments {
            segment.validate()?;
        }
        unique_field(
            "limit_id",
            self.limits.iter().map(|item| item.limit_id.as_str()),
        )?;
        unique_field(
            "segment_id",
            self.segments.iter().map(|item| item.segment_id.as_str()),
        )?;
        self.validate_delivery_mode()?;
        self.validate_segments(duration_ns)
    }

    fn validate_delivery_mode(&self) -> Result<(), ActuationContractError> {
        let supported = is_supported_modality(&self.modality_id);
        if let Some(ttl) = self.command_ttl_ns {
            validate_wire_integer("command_ttl_ns", ttl)?;
        }
        match self.delivery_mode {
            DeliveryMode::LiveOutput => {
                let qualified = matches!(
                    self.qualification_state,
                    QualificationState::QualifiedOutput | QualificationState::ConstrainedOutput
                );
                let ttl_valid = self.command_ttl_ns.is_some_and(|value| value > 0);
                let limits_valid = !self.limits.is_empty()
                    && self
                        .limits
                        .iter()
                        .all(|limit| limit.certainty != LimitCertainty::Unknown);
                if !supported || !qualified || self.route.is_none() || !ttl_valid || !limits_valid {
                    return Err(ActuationContractError::InvalidLiveOutput);
                }
                match &self.route {
                    Some(route) => route.validate(),
                    None => Err(ActuationContractError::InvalidLiveOutput),
                }
            }
            DeliveryMode::NonActuatingArtifact => {
                if self.route.is_some()
                    || self.command_ttl_ns.is_some()
                    || self.qualification_state != QualificationState::UnqualifiedOutput
                {
                    return Err(if supported {
                        ActuationContractError::InvalidLiveOutput
                    } else {
                        ActuationContractError::InvalidUnsupportedModality
                    });
                }
                Ok(())
            }
        }
    }

    fn validate_segments(&self, duration_ns: u64) -> Result<(), ActuationContractError> {
        let ordered = self.segments.windows(2).all(|pair| {
            pair[0]
                .offset_ns
                .checked_add(pair[0].duration_ns)
                .is_some_and(|end| end <= pair[1].offset_ns)
        });
        let bounded = self.segments.iter().all(|segment| {
            segment
                .offset_ns
                .checked_add(segment.duration_ns)
                .is_some_and(|end| end <= duration_ns)
        });
        let covered = self.delivery_mode != DeliveryMode::LiveOutput
            || self
                .segments
                .iter()
                .all(|segment| self.limits.iter().any(|limit| limit.covers(segment)));
        if !ordered || !bounded || !covered {
            return Err(ActuationContractError::InvalidSegments);
        }
        Ok(())
    }
}

/// Stop topology and qualification for a channel combination.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CouplingGroup {
    /// Bounded coupling-group identity unique within the IR.
    pub group_id: String,
    /// One to 256 unique resolved channel references; each IR channel belongs to exactly one group.
    pub channel_ids: Vec<String>,
    /// Required bounded profile reference for a group mixing modalities; resolution remains
    /// external.
    pub combination_profile_id: Option<String>,
    /// Required true for mixed-modality coupling; records topology rather than proving stop
    /// latency.
    pub stop_together: bool,
}

impl CouplingGroup {
    fn validate(&self) -> Result<(), ActuationContractError> {
        validate_id("coupling group_id", &self.group_id)?;
        bound("coupling channel_ids", self.channel_ids.len(), MAX_CHANNELS)?;
        non_empty("coupling channel_ids", &self.channel_ids)?;
        validate_unique_ids("coupling channel_ids", &self.channel_ids)?;
        validate_optional(
            "combination_profile_id",
            self.combination_profile_id.as_deref(),
        )
    }
}

/// Deterministic low-level intervention representation.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct InterventionIr {
    #[serde(rename = "schema")]
    /// Exact INTERVENTION_IR_SCHEMA_V1 identifier, serialized as schema.
    pub schema_id: String,
    /// Bounded identity of the deterministic intervention representation.
    pub ir_id: String,
    /// Bounded identity of the source request; the source object is not resolved by this validator.
    pub source_intent_id: String,
    /// Shape-valid start and positive bounded duration governing every segment.
    pub timing: InterventionTiming,
    /// Exact declared compiler identity and source/configuration references.
    pub compiler: CompilerIdentity,
    /// One to 32 valid, uniquely identified safety-policy references.
    pub policy_refs: Vec<SafetyPolicyReference>,
    /// One to 256 unique validated deterministic channels.
    pub channels: Vec<InterventionChannel>,
    /// One to 256 unique groups covering every channel exactly once.
    pub coupling_groups: Vec<CouplingGroup>,
    #[serde(flatten)]
    /// Flattened future JSON fields with at most 64 keys, depth 8 and 4096 value nodes.
    pub extensions: BTreeMap<String, Value>,
}

impl InterventionIr {
    /// Validate deterministic schedules, routes, limits, coupling, and bounds.
    pub fn validate(&self) -> Result<(), ActuationContractError> {
        if self.schema_id != INTERVENTION_IR_SCHEMA_V1 {
            return Err(ActuationContractError::InvalidSchema);
        }
        validate_id("ir_id", &self.ir_id)?;
        validate_id("source_intent_id", &self.source_intent_id)?;
        self.timing.validate()?;
        self.compiler.validate()?;
        bound("policy_refs", self.policy_refs.len(), MAX_POLICY_REFS)?;
        non_empty("policy_refs", &self.policy_refs)?;
        bound("channels", self.channels.len(), MAX_CHANNELS)?;
        non_empty("channels", &self.channels)?;
        bound(
            "coupling_groups",
            self.coupling_groups.len(),
            MAX_COUPLING_GROUPS,
        )?;
        non_empty("coupling_groups", &self.coupling_groups)?;

        for policy in &self.policy_refs {
            policy.validate()?;
        }
        let policy_ids = unique_field(
            "policy reference_id",
            self.policy_refs
                .iter()
                .map(|item| item.reference_id.as_str()),
        )?;
        let channel_ids = unique_field(
            "intervention channel_id",
            self.channels.iter().map(|item| item.channel_id.as_str()),
        )?;
        for channel in &self.channels {
            channel.validate(self.timing.duration_ns, &policy_ids)?;
        }
        for group in &self.coupling_groups {
            group.validate()?;
        }
        unique_field(
            "coupling group_id",
            self.coupling_groups
                .iter()
                .map(|item| item.group_id.as_str()),
        )?;
        self.validate_routes()?;
        self.validate_coupling(&channel_ids)?;
        validate_extensions(&self.extensions)
    }

    fn validate_routes(&self) -> Result<(), ActuationContractError> {
        let mut endpoints = BTreeSet::new();
        for channel in &self.channels {
            let Some(route) = &channel.route else {
                continue;
            };
            for physical_channel in &route.physical_channel_ids {
                let endpoint = format!(
                    "{}\0{}\0{}",
                    route.device_profile_id, route.actuator_id, physical_channel
                );
                if !endpoints.insert(endpoint) {
                    return Err(ActuationContractError::DuplicatePhysicalEndpoint);
                }
            }
        }
        Ok(())
    }

    fn validate_coupling(
        &self,
        channel_ids: &BTreeSet<String>,
    ) -> Result<(), ActuationContractError> {
        let channel_by_id = self
            .channels
            .iter()
            .map(|channel| (channel.channel_id.as_str(), channel))
            .collect::<BTreeMap<_, _>>();
        let mut assigned = BTreeSet::new();
        for group in &self.coupling_groups {
            let mut modalities = BTreeSet::new();
            for channel_id in &group.channel_ids {
                require_reference("coupling channel_id", channel_ids, channel_id)?;
                if !assigned.insert(channel_id.clone()) {
                    return Err(ActuationContractError::InvalidCouplingGroup);
                }
                let channel = channel_by_id
                    .get(channel_id.as_str())
                    .ok_or(ActuationContractError::InvalidCouplingGroup)?;
                if channel.stop_group_id != group.group_id {
                    return Err(ActuationContractError::InvalidCouplingGroup);
                }
                modalities.insert(channel.modality_id.as_str());
            }
            if modalities.len() > 1
                && (group.combination_profile_id.is_none() || !group.stop_together)
            {
                return Err(ActuationContractError::InvalidCouplingGroup);
            }
        }
        if assigned.len() != self.channels.len() {
            return Err(ActuationContractError::InvalidCouplingGroup);
        }
        Ok(())
    }
}

/// Tagged union for shared JSON fixtures and trust-boundary dispatch.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "contract_type", rename_all = "snake_case")]
pub enum ActuationContract {
    /// Tagged request contract serialized as contract_type=actuation_intent.
    ActuationIntent(ActuationIntent),
    /// Tagged deterministic output contract serialized as contract_type=intervention_ir.
    InterventionIr(InterventionIr),
}

impl ActuationContract {
    /// Validate the concrete contract selected by `contract_type`.
    pub fn validate(&self) -> Result<(), ActuationContractError> {
        match self {
            Self::ActuationIntent(intent) => intent.validate(),
            Self::InterventionIr(ir) => ir.validate(),
        }
    }
}

/// Return whether v1 permits a modality identifier in a live IR channel.
pub fn is_supported_modality(modality_id: &str) -> bool {
    SUPPORTED_MODALITIES_V1.contains(&modality_id)
}

fn validate_energy_modality(
    modality_id: &str,
    emitted_energy_modality_id: Option<&str>,
) -> Result<(), ActuationContractError> {
    if modality_id == "active_sensing" {
        let Some(emitted) = emitted_energy_modality_id else {
            return Err(ActuationContractError::InvalidActiveSensing);
        };
        validate_id("emitted_energy_modality_id", emitted)?;
        if emitted == "active_sensing" || !is_supported_modality(emitted) {
            return Err(ActuationContractError::InvalidActiveSensing);
        }
    } else if emitted_energy_modality_id.is_some() {
        return Err(ActuationContractError::InvalidActiveSensing);
    }
    Ok(())
}

fn validate_optional_bounds(
    minimum: Option<f64>,
    maximum: Option<f64>,
) -> Result<(), ActuationContractError> {
    if minimum.is_none() && maximum.is_none() {
        return Err(ActuationContractError::InvalidBounds);
    }
    if minimum.is_some_and(|value| !value.is_finite())
        || maximum.is_some_and(|value| !value.is_finite())
        || matches!((minimum, maximum), (Some(low), Some(high)) if low > high)
    {
        return Err(ActuationContractError::InvalidBounds);
    }
    Ok(())
}

fn validate_time_point(time: &TimePoint) -> Result<(), ActuationContractError> {
    time.validate_shape()?;
    validate_wire_integer("time ticks", time.ticks)?;
    if let Some(sequence) = time.sequence {
        validate_wire_integer("time sequence", sequence)?;
    }
    validate_wire_integer("time uncertainty_ns", time.uncertainty_ns)
}

fn validate_wire_integer(field: &'static str, value: u64) -> Result<(), ActuationContractError> {
    if value > MAX_WIRE_INTEGER {
        return Err(ActuationContractError::WireIntegerTooLarge {
            field,
            max: MAX_WIRE_INTEGER,
        });
    }
    Ok(())
}

fn bound(field: &'static str, actual: usize, max: usize) -> Result<(), ActuationContractError> {
    if actual > max {
        return Err(ActuationContractError::TooMany { field, max });
    }
    Ok(())
}

fn non_empty<T>(field: &'static str, values: &[T]) -> Result<(), ActuationContractError> {
    if values.is_empty() {
        return Err(ActuationContractError::Empty { field });
    }
    Ok(())
}

fn validate_id(field: &'static str, value: &str) -> Result<(), ActuationContractError> {
    validate_text(field, value, MAX_ID_LEN)
}

fn validate_optional(
    field: &'static str,
    value: Option<&str>,
) -> Result<(), ActuationContractError> {
    if let Some(value) = value {
        validate_text(field, value, MAX_ID_LEN)?;
    }
    Ok(())
}

fn validate_text(
    field: &'static str,
    value: &str,
    max: usize,
) -> Result<(), ActuationContractError> {
    if value.is_empty() || value.chars().count() > max || value.chars().any(char::is_control) {
        return Err(ActuationContractError::InvalidText { field, max });
    }
    Ok(())
}

fn validate_unique_ids(
    field: &'static str,
    values: &[String],
) -> Result<(), ActuationContractError> {
    for value in values {
        validate_id(field, value)?;
    }
    unique_field(field, values.iter().map(String::as_str)).map(|_| ())
}

fn unique_field<'a>(
    field: &'static str,
    values: impl Iterator<Item = &'a str>,
) -> Result<BTreeSet<String>, ActuationContractError> {
    let mut unique = BTreeSet::new();
    for value in values {
        if !unique.insert(value.to_owned()) {
            return Err(ActuationContractError::DuplicateIdentifier { field });
        }
    }
    Ok(unique)
}

fn require_reference(
    field: &'static str,
    values: &BTreeSet<String>,
    reference: &str,
) -> Result<(), ActuationContractError> {
    if !values.contains(reference) {
        return Err(ActuationContractError::UnresolvedReference { field });
    }
    Ok(())
}

fn validate_extensions(values: &BTreeMap<String, Value>) -> Result<(), ActuationContractError> {
    bound("extensions", values.len(), MAX_EXTENSIONS)?;
    let mut nodes = 0;
    for (key, value) in values {
        validate_id("extension key", key)?;
        count_json(value, 1, &mut nodes)?;
    }
    Ok(())
}

fn count_json(
    value: &Value,
    depth: usize,
    nodes: &mut usize,
) -> Result<(), ActuationContractError> {
    if depth > MAX_EXTENSION_DEPTH {
        return Err(ActuationContractError::ExtensionTooComplex);
    }
    *nodes = nodes.saturating_add(1);
    if *nodes > MAX_EXTENSION_NODES {
        return Err(ActuationContractError::ExtensionTooComplex);
    }
    match value {
        Value::Array(values) => {
            for value in values {
                count_json(value, depth + 1, nodes)?;
            }
        }
        Value::Object(values) => {
            for (key, value) in values {
                validate_id("extension nested key", key)?;
                count_json(value, depth + 1, nodes)?;
            }
        }
        Value::Null | Value::Bool(_) | Value::Number(_) | Value::String(_) => {}
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixtures() -> Vec<ActuationContract> {
        serde_json::from_str(include_str!(
            "../../../../tests/fixtures/actuation_contract_v1_examples.json"
        ))
        .unwrap()
    }

    #[test]
    fn shared_multimodal_fixtures_validate_and_round_trip() {
        let contracts = fixtures();
        assert_eq!(contracts.len(), 2);
        for contract in &contracts {
            contract.validate().unwrap();
        }
        let encoded = serde_json::to_string(&contracts).unwrap();
        let decoded: Vec<ActuationContract> = serde_json::from_str(&encoded).unwrap();
        assert_eq!(decoded, contracts);
    }

    #[test]
    fn intent_reports_future_modality_without_claiming_support() {
        let ActuationContract::ActuationIntent(intent) = &fixtures()[0] else {
            panic!("first fixture must be an intent");
        };
        assert_eq!(intent.unsupported_modalities(), vec!["olfactory_future"]);
        assert_eq!(
            intent.unsupported_modality_behavior,
            UnsupportedModalityBehavior::NonActuatingArtifact
        );
    }

    #[test]
    fn unknown_live_modality_and_unknown_live_limit_fail_closed() {
        let ActuationContract::InterventionIr(mut ir) = fixtures().remove(1) else {
            panic!("second fixture must be an IR");
        };
        let future = ir
            .channels
            .iter_mut()
            .find(|channel| channel.modality_id == "olfactory_future")
            .unwrap();
        future.delivery_mode = DeliveryMode::LiveOutput;
        assert_eq!(
            ir.validate(),
            Err(ActuationContractError::InvalidLiveOutput)
        );

        let ActuationContract::InterventionIr(mut ir) = fixtures().remove(1) else {
            panic!("second fixture must be an IR");
        };
        let audio = ir
            .channels
            .iter_mut()
            .find(|channel| channel.modality_id == "audio_air")
            .unwrap();
        audio.limits[0].certainty = LimitCertainty::Unknown;
        assert_eq!(
            ir.validate(),
            Err(ActuationContractError::InvalidLiveOutput)
        );
    }

    #[test]
    fn active_sensing_and_electrical_sites_fail_closed() {
        let ActuationContract::ActuationIntent(mut intent) = fixtures().remove(0) else {
            panic!("first fixture must be an intent");
        };
        let active = intent
            .channels
            .iter_mut()
            .find(|channel| channel.modality_id == "active_sensing")
            .unwrap();
        active.emitted_energy_modality_id = None;
        assert_eq!(
            intent.validate(),
            Err(ActuationContractError::InvalidActiveSensing)
        );

        let ActuationContract::ActuationIntent(mut intent) = fixtures().remove(0) else {
            panic!("first fixture must be an intent");
        };
        let electrical = intent
            .channels
            .iter_mut()
            .find(|channel| channel.modality_id == "electrical_surface")
            .unwrap();
        electrical.site.site_id = "transthoracic".into();
        assert_eq!(
            intent.validate(),
            Err(ActuationContractError::ForbiddenElectricalSite)
        );
    }

    #[test]
    fn overlapping_segments_and_unqualified_mixed_group_fail_closed() {
        let ActuationContract::InterventionIr(mut ir) = fixtures().remove(1) else {
            panic!("second fixture must be an IR");
        };
        let audio = ir
            .channels
            .iter_mut()
            .find(|channel| channel.modality_id == "audio_air")
            .unwrap();
        let mut overlapping = audio.segments[0].clone();
        overlapping.segment_id = "audio-segment-overlap".into();
        overlapping.offset_ns = 1;
        audio.segments.push(overlapping);
        assert_eq!(ir.validate(), Err(ActuationContractError::InvalidSegments));

        let ActuationContract::InterventionIr(mut ir) = fixtures().remove(1) else {
            panic!("second fixture must be an IR");
        };
        ir.coupling_groups[0].combination_profile_id = None;
        assert_eq!(
            ir.validate(),
            Err(ActuationContractError::InvalidCouplingGroup)
        );
    }

    #[test]
    fn excessive_extensions_fail_closed() {
        let ActuationContract::ActuationIntent(mut intent) = fixtures().remove(0) else {
            panic!("first fixture must be an intent");
        };
        let mut nested = serde_json::json!(0);
        for _ in 0..=MAX_EXTENSION_DEPTH {
            nested = serde_json::json!({"nested": nested});
        }
        intent.extensions.insert("future".into(), nested);
        assert_eq!(
            intent.validate(),
            Err(ActuationContractError::ExtensionTooComplex)
        );
    }

    #[test]
    fn cross_runtime_integer_overflow_fails_closed() {
        let ActuationContract::ActuationIntent(mut intent) = fixtures().remove(0) else {
            panic!("first fixture must be an intent");
        };
        intent.duration_ns = MAX_WIRE_INTEGER + 1;
        assert_eq!(
            intent.validate(),
            Err(ActuationContractError::WireIntegerTooLarge {
                field: "duration_ns",
                max: MAX_WIRE_INTEGER,
            })
        );
    }
}
