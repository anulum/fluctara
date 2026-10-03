// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Measurement Frame Contract

//! Bounded, versioned frames for acquired signals, events, and derived features.
//!
//! Measurement identifiers, units, sites, axes, quality codes, and extensions
//! are open strings rather than closed device enums. This lets new sensorics be
//! represented without claiming that a measure, inference, or device is valid.
//! All frames retain explicit time, source, authorization, missingness, quality,
//! calibration, and transformation references.

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::Value;
use thiserror::Error;

use crate::time::{TimeContractError, TimePoint, TimeRole};

/// Canonical version-one schema identifier for frame.
pub const FRAME_SCHEMA_V1: &str = "fluctara.frame.v1";
/// Maximum channels accepted by this wire contract.
pub const MAX_CHANNELS: usize = 256;
/// Maximum values accepted by this wire contract.
pub const MAX_VALUES: usize = 1_048_576;
/// Maximum event fields accepted by this wire contract.
pub const MAX_EVENT_FIELDS: usize = 256;
/// Maximum features accepted by this wire contract.
pub const MAX_FEATURES: usize = 4_096;
/// Maximum vector values accepted by this wire contract.
pub const MAX_VECTOR_VALUES: usize = 65_536;
/// Maximum auth refs accepted by this wire contract.
pub const MAX_AUTH_REFS: usize = 64;
/// Maximum quality items accepted by this wire contract.
pub const MAX_QUALITY_ITEMS: usize = 256;
/// Maximum missing spans accepted by this wire contract.
pub const MAX_MISSING_SPANS: usize = 4_096;
/// Maximum provenance refs accepted by this wire contract.
pub const MAX_PROVENANCE_REFS: usize = 256;
/// Maximum extensions accepted by this wire contract.
pub const MAX_EXTENSIONS: usize = 64;
/// Maximum extension depth accepted by this wire contract.
pub const MAX_EXTENSION_DEPTH: usize = 8;
/// Maximum extension nodes accepted by this wire contract.
pub const MAX_EXTENSION_NODES: usize = 4_096;

const MAX_ID_LEN: usize = 128;
const MAX_TEXT_LEN: usize = 256;

#[derive(Debug, Clone, PartialEq, Error)]
/// Validation failures for canonical frame contracts.
pub enum FrameContractError {
    #[error("invalid frame schema")]
    /// Frame header uses an unsupported schema.
    InvalidSchema,
    #[error("{field} must be non-empty, control-free, and at most {max} characters")]
    /// Text is empty, contains controls or exceeds its Unicode character limit.
    InvalidText {
        /// Name of the rejected text field.
        field: &'static str,
        /// Maximum permitted Unicode character count.
        max: usize,
    },
    #[error("invalid time point: {0}")]
    /// Nested scientific-time shape or role/origin validation failed.
    InvalidTime(#[from] TimeContractError),
    #[error("{field} exceeds maximum {max}")]
    /// A collection is empty where required or exceeds its upper bound.
    TooMany {
        /// Name of the rejected collection.
        field: &'static str,
        /// Maximum permitted item count.
        max: usize,
    },
    #[error("sampling rate numerator and denominator must be greater than zero")]
    /// The rational sampling numerator or denominator is zero.
    InvalidSamplingRate,
    #[error("signal sample count, channel count, layout, and payload length disagree")]
    /// Sample count times channel count is zero, too large or differs from payload length.
    SignalShapeMismatch,
    #[error("floating payload contains NaN or infinity")]
    /// A floating scalar or vector contains NaN or infinity.
    NonFiniteValue,
    #[error("missing span is empty or exceeds the frame sample count")]
    /// A missing interval is empty, overflows or exceeds the signal sample count.
    InvalidMissingSpan,
    #[error("channel or axis indices must be unique")]
    /// Channel indices or indices within one axis list repeat.
    DuplicateIndex,
    #[error("feature uncertainty must be finite and non-negative")]
    /// Feature uncertainty is negative or nonfinite.
    InvalidUncertainty,
    #[error("feature window must be ordered within one clock domain and epoch")]
    /// Window endpoints use different domains/epochs or their ticks are reversed.
    InvalidFeatureWindow,
    #[error("source simulated flag and time role disagree")]
    /// The simulated source flag disagrees with the SyntheticSimulation time role.
    SimulatedSourceMismatch,
    #[error("extension data exceeds bounded depth or node count")]
    /// Extension JSON exceeds its depth or aggregate node bound.
    ExtensionTooComplex,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Privacy classification carried by a frame source.
pub enum PrivacyClass {
    /// Source declares publicly shareable data; this label does not enforce access.
    Public,
    /// Source declares personal data.
    Personal,
    /// Source declares sensitive data.
    Sensitive,
    /// Source declares health-related data; not clinical qualification.
    Health,
    /// Source declares research-restricted data.
    ResearchRestricted,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Severity levels for frame quality annotations.
pub enum QualitySeverity {
    /// Informational quality annotation.
    Information,
    /// Quality warning retained with the frame.
    Warning,
    /// Quality annotation marking an invalid observation; validation does not interpret individual
    /// quality codes.
    Invalid,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Memory layout of samples in a signal payload.
pub enum SampleLayout {
    /// Values are ordered by sample, then by channel within each sample.
    SampleMajor,
    /// Values are ordered by channel, then by sample within each channel.
    ChannelMajor,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Stable identity and provenance of a frame source.
pub struct SourceIdentity {
    /// Source identifier of 1–128 non-control characters.
    pub source_id: String,
    /// Open source-category identifier; does not certify a device or measure.
    pub source_kind: String,
    /// Optional bounded manufacturer label; None preserves unknown provenance.
    pub manufacturer: Option<String>,
    /// Optional bounded source-model label.
    pub model: Option<String>,
    /// Optional bounded firmware-version label.
    pub firmware: Option<String>,
    /// Optional bounded pseudonymous hardware reference; digest format is not verified.
    pub hardware_id_hash: Option<String>,
    /// True exactly when the frame uses the SyntheticSimulation time role.
    pub simulated: bool,
}

impl SourceIdentity {
    fn validate(&self) -> Result<(), FrameContractError> {
        validate_id("source_id", &self.source_id)?;
        validate_id("source_kind", &self.source_kind)?;
        validate_optional("manufacturer", self.manufacturer.as_deref())?;
        validate_optional("model", self.model.as_deref())?;
        validate_optional("firmware", self.firmware.as_deref())?;
        validate_optional("hardware_id_hash", self.hardware_id_hash.as_deref())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Reference to authorization governing frame acquisition.
pub struct AuthorizationReference {
    /// Bounded identifier of the acquisition authorization record; resolution is external.
    pub authority_id: String,
    /// Bounded declared acquisition-purpose identifier.
    pub purpose_id: String,
    /// Bounded declared authorization-basis label; no consent enforcement occurs in this type.
    pub basis: String,
    /// Bounded exact policy-version reference.
    pub policy_version: String,
}

impl AuthorizationReference {
    fn validate(&self) -> Result<(), FrameContractError> {
        validate_id("authority_id", &self.authority_id)?;
        validate_id("purpose_id", &self.purpose_id)?;
        validate_id("basis", &self.basis)?;
        validate_id("policy_version", &self.policy_version)
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Named axis and unit metadata for sampled values.
pub struct AxisDescriptor {
    /// Axis index unique within its channel; not required to be contiguous.
    pub index: u16,
    /// Open bounded axis identifier.
    pub axis_id: String,
    /// Optional bounded unit label; UCUM syntax is not parsed.
    pub unit_ucum: Option<String>,
}

impl AxisDescriptor {
    fn validate(&self) -> Result<(), FrameContractError> {
        validate_id("axis_id", &self.axis_id)?;
        validate_optional("axis_unit_ucum", self.unit_ucum.as_deref())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Anatomical placement metadata for a signal channel.
pub struct BodySite {
    /// Open bounded anatomical site identifier.
    pub site_id: String,
    /// Optional bounded laterality label; no anatomical vocabulary is enforced.
    pub laterality: Option<String>,
    /// Optional bounded placement description.
    pub placement: Option<String>,
}

impl BodySite {
    fn validate(&self) -> Result<(), FrameContractError> {
        validate_id("site_id", &self.site_id)?;
        validate_optional("laterality", self.laterality.as_deref())?;
        validate_optional("placement", self.placement.as_deref())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Identity, modality, unit, and calibration metadata for a channel.
pub struct ChannelDescriptor {
    /// Channel index unique within a signal frame; not required to be contiguous.
    pub index: u16,
    /// Bounded channel identifier; text uniqueness is not enforced here.
    pub channel_id: String,
    /// Open bounded measurement identifier; not evidence of measure validity.
    pub measure_id: String,
    /// Bounded unit label; UCUM syntax or physical compatibility is not checked.
    pub unit_ucum: String,
    /// At most 256 axis descriptors, each with a distinct index within this channel.
    pub axes: Vec<AxisDescriptor>,
    /// Optional declared anatomical placement metadata.
    pub body_site: Option<BodySite>,
}

impl ChannelDescriptor {
    fn validate(&self) -> Result<(), FrameContractError> {
        validate_id("channel_id", &self.channel_id)?;
        validate_id("measure_id", &self.measure_id)?;
        validate_id("unit_ucum", &self.unit_ucum)?;
        if self.axes.len() > MAX_CHANNELS {
            return Err(FrameContractError::TooMany {
                field: "axes",
                max: MAX_CHANNELS,
            });
        }
        let mut indices = self.axes.iter().map(|axis| axis.index).collect::<Vec<_>>();
        indices.sort_unstable();
        indices.dedup();
        if indices.len() != self.axes.len() {
            return Err(FrameContractError::DuplicateIndex);
        }
        for axis in &self.axes {
            axis.validate()?;
        }
        if let Some(site) = &self.body_site {
            site.validate()?;
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Machine-readable quality issue attached to a frame.
pub struct QualityAnnotation {
    /// Open bounded quality code; retained without inferring measurement validity.
    pub code: String,
    /// Declared severity of this quality annotation.
    pub severity: QualitySeverity,
    /// Optional affected channel index; resolution to channels is not performed here.
    pub channel_index: Option<u16>,
    /// Optional nonempty quality text of at most 256 non-control characters.
    pub detail: Option<String>,
}

impl QualityAnnotation {
    fn validate(&self) -> Result<(), FrameContractError> {
        validate_id("quality_code", &self.code)?;
        validate_optional("quality_detail", self.detail.as_deref())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Contiguous missing-sample interval in a signal frame.
pub struct MissingSpan {
    /// Zero-based first missing sample within the frame.
    pub offset: u64,
    /// Positive missing-sample count; offset plus length cannot exceed sample_count.
    pub length: u64,
    /// Bounded non-control reason identifying the missing interval.
    pub reason: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Exact rational sampling rate for a signal stream.
pub struct SamplingRate {
    /// Positive numerator of the sampling rate in samples per second.
    pub numerator_hz: u64,
    /// Positive divisor of the rational sampling rate.
    pub denominator: u64,
}

impl SamplingRate {
    fn validate(&self) -> Result<(), FrameContractError> {
        if self.numerator_hz == 0 || self.denominator == 0 {
            return Err(FrameContractError::InvalidSamplingRate);
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "encoding", content = "values", rename_all = "snake_case")]
/// Typed sample values and their declared memory layout.
pub enum SamplePayload {
    /// Contiguous single-precision values; NaN and infinity are rejected by signal validation.
    Float32(Vec<f32>),
    /// Contiguous double-precision values; NaN and infinity are rejected by signal validation.
    Float64(Vec<f64>),
    /// Contiguous signed 16-bit sample values.
    Int16(Vec<i16>),
    /// Contiguous signed 32-bit sample values.
    Int32(Vec<i32>),
}

impl SamplePayload {
    fn len(&self) -> usize {
        match self {
            Self::Float32(values) => values.len(),
            Self::Float64(values) => values.len(),
            Self::Int16(values) => values.len(),
            Self::Int32(values) => values.len(),
        }
    }

    fn validate(&self) -> Result<(), FrameContractError> {
        let finite = match self {
            Self::Float32(values) => values.iter().all(|value| value.is_finite()),
            Self::Float64(values) => values.iter().all(|value| value.is_finite()),
            Self::Int16(_) | Self::Int32(_) => true,
        };
        if !finite {
            return Err(FrameContractError::NonFiniteValue);
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", content = "value", rename_all = "snake_case")]
/// Scalar typed value carried by an event field.
pub enum TypedValue {
    /// Boolean event/feature value encoded with kind and value fields.
    Boolean(bool),
    /// Signed 64-bit event/feature value; no browser-safe integer bound is enforced here.
    Integer(i64),
    /// Finite double-precision event/feature scalar.
    Number(f64),
    /// Nonempty event/feature text of at most 256 non-control characters.
    Text(String),
    /// Up to 65536 finite double-precision values; an empty vector is allowed.
    NumberVector(Vec<f64>),
}

impl TypedValue {
    fn validate(&self) -> Result<(), FrameContractError> {
        match self {
            Self::Number(value) if !value.is_finite() => Err(FrameContractError::NonFiniteValue),
            Self::NumberVector(values) => {
                if values.len() > MAX_VECTOR_VALUES {
                    return Err(FrameContractError::TooMany {
                        field: "vector_values",
                        max: MAX_VECTOR_VALUES,
                    });
                }
                if values.iter().any(|value| !value.is_finite()) {
                    return Err(FrameContractError::NonFiniteValue);
                }
                Ok(())
            }
            Self::Text(value) => validate_text("typed_text", value, MAX_TEXT_LEN),
            _ => Ok(()),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Named scalar or vector value carried by a feature frame.
pub struct FeatureValue {
    /// Open bounded derived-feature identifier.
    pub feature_id: String,
    /// Bounded unit label; UCUM syntax or physical compatibility is not checked.
    pub unit_ucum: String,
    /// Typed scalar/vector observation checked for representation validity.
    pub value: TypedValue,
    /// Optional finite nonnegative uncertainty in the feature's declared unit; estimator quality is
    /// external.
    pub uncertainty: Option<f64>,
}

impl FeatureValue {
    fn validate(&self) -> Result<(), FrameContractError> {
        validate_id("feature_id", &self.feature_id)?;
        validate_id("feature_unit_ucum", &self.unit_ucum)?;
        self.value.validate()?;
        if self
            .uncertainty
            .is_some_and(|value| !value.is_finite() || value < 0.0)
        {
            return Err(FrameContractError::InvalidUncertainty);
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Shared identity, timing, authorization, and provenance metadata.
pub struct FrameHeader {
    /// Exact FRAME_SCHEMA_V1 identifier.
    pub schema: String,
    /// Bounded identity of this frame.
    pub frame_id: String,
    /// Bounded identity of the source stream.
    pub stream_id: String,
    /// Declared source identity and simulation provenance.
    pub source: SourceIdentity,
    /// Scientific-time point validated for shape; resolved clock-domain validation is a consumer
    /// responsibility.
    pub time: TimePoint,
    /// Declared privacy classification; actual custody/access controls are external.
    pub privacy_class: PrivacyClass,
    /// Up to 64 structurally valid authorization references; an empty list is allowed.
    pub authorization_refs: Vec<AuthorizationReference>,
    /// Up to 256 retained quality annotations.
    pub quality: Vec<QualityAnnotation>,
    /// Up to 256 bounded calibration-record identifiers; records are not resolved here.
    pub calibration_refs: Vec<String>,
    /// Up to 256 bounded transformation-record identifiers; records are not resolved here.
    pub transformation_refs: Vec<String>,
}

impl FrameHeader {
    fn validate(&self) -> Result<(), FrameContractError> {
        if self.schema != FRAME_SCHEMA_V1 {
            return Err(FrameContractError::InvalidSchema);
        }
        validate_id("frame_id", &self.frame_id)?;
        validate_id("stream_id", &self.stream_id)?;
        self.source.validate()?;
        self.time.validate_shape()?;
        if self.source.simulated != (self.time.role == TimeRole::SyntheticSimulation) {
            return Err(FrameContractError::SimulatedSourceMismatch);
        }
        bound(
            "authorization_refs",
            self.authorization_refs.len(),
            MAX_AUTH_REFS,
        )?;
        bound("quality", self.quality.len(), MAX_QUALITY_ITEMS)?;
        bound(
            "calibration_refs",
            self.calibration_refs.len(),
            MAX_PROVENANCE_REFS,
        )?;
        bound(
            "transformation_refs",
            self.transformation_refs.len(),
            MAX_PROVENANCE_REFS,
        )?;
        for item in &self.authorization_refs {
            item.validate()?;
        }
        for item in &self.quality {
            item.validate()?;
        }
        for item in self
            .calibration_refs
            .iter()
            .chain(&self.transformation_refs)
        {
            validate_id("provenance_ref", item)?;
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
/// Canonical frame containing sampled signal channels.
pub struct SignalFrame {
    #[serde(flatten)]
    /// Shared frame metadata flattened into the serialized frame object.
    pub header: FrameHeader,
    /// Positive rational sampling rate; not an inferred rate from timestamps.
    pub sampling_rate: SamplingRate,
    /// Samples per channel; multiplied by channel count to validate payload shape and MAX_VALUES.
    pub sample_count: u64,
    /// Declared flattening order; validation checks shape rather than rearranging values.
    pub layout: SampleLayout,
    /// One to 256 channel descriptors with unique indices.
    pub channels: Vec<ChannelDescriptor>,
    /// Typed finite sample payload whose length must equal sample_count times channel count.
    pub samples: SamplePayload,
    /// Up to 4096 nonempty in-bounds missing intervals; overlap is not checked.
    pub missing: Vec<MissingSpan>,
    #[serde(flatten)]
    /// Flattened unknown JSON fields, up to 64 keys, depth 8 and 4096 aggregate value nodes.
    pub extensions: BTreeMap<String, Value>,
}

impl SignalFrame {
    /// Validate this contract value against its structural and semantic invariants.
    pub fn validate(&self) -> Result<(), FrameContractError> {
        self.header.validate()?;
        self.sampling_rate.validate()?;
        if self.channels.is_empty() || self.channels.len() > MAX_CHANNELS {
            return Err(FrameContractError::TooMany {
                field: "channels",
                max: MAX_CHANNELS,
            });
        }
        let expected = usize::try_from(self.sample_count)
            .ok()
            .and_then(|count| count.checked_mul(self.channels.len()))
            .ok_or(FrameContractError::SignalShapeMismatch)?;
        if expected == 0 || expected > MAX_VALUES || expected != self.samples.len() {
            return Err(FrameContractError::SignalShapeMismatch);
        }
        self.samples.validate()?;
        let mut indices = self
            .channels
            .iter()
            .map(|channel| channel.index)
            .collect::<Vec<_>>();
        indices.sort_unstable();
        indices.dedup();
        if indices.len() != self.channels.len() {
            return Err(FrameContractError::DuplicateIndex);
        }
        for channel in &self.channels {
            channel.validate()?;
        }
        bound("missing", self.missing.len(), MAX_MISSING_SPANS)?;
        for span in &self.missing {
            validate_id("missing_reason", &span.reason)?;
            if span.length == 0
                || span
                    .offset
                    .checked_add(span.length)
                    .is_none_or(|end| end > self.sample_count)
            {
                return Err(FrameContractError::InvalidMissingSpan);
            }
        }
        validate_extensions(&self.extensions)
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
/// Canonical frame containing a timestamped structured event.
pub struct EventFrame {
    #[serde(flatten)]
    /// Shared frame metadata flattened into the serialized frame object.
    pub header: FrameHeader,
    /// Open bounded identifier for the recorded event kind.
    pub event_type: String,
    /// Optional declared event duration in nanoseconds; None means not supplied.
    pub duration_ns: Option<u64>,
    /// Up to 256 bounded field names mapped to validated typed values.
    pub fields: BTreeMap<String, TypedValue>,
    #[serde(flatten)]
    /// Flattened unknown JSON fields, up to 64 keys, depth 8 and 4096 aggregate value nodes.
    pub extensions: BTreeMap<String, Value>,
}

impl EventFrame {
    /// Validate this contract value against its structural and semantic invariants.
    pub fn validate(&self) -> Result<(), FrameContractError> {
        self.header.validate()?;
        validate_id("event_type", &self.event_type)?;
        bound("event_fields", self.fields.len(), MAX_EVENT_FIELDS)?;
        for (key, value) in &self.fields {
            validate_id("event_field", key)?;
            value.validate()?;
        }
        validate_extensions(&self.extensions)
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
/// Canonical frame containing derived feature values.
pub struct FeatureFrame {
    #[serde(flatten)]
    /// Shared frame metadata flattened into the serialized frame object.
    pub header: FrameHeader,
    /// Scientific-time start of the feature window in the same domain/epoch as window_end.
    pub window_start: TimePoint,
    /// Scientific-time end whose ticks are at least window_start ticks; domain resolution remains
    /// external.
    pub window_end: TimePoint,
    /// One to 4096 validated feature values; feature-ID uniqueness is not enforced.
    pub features: Vec<FeatureValue>,
    #[serde(flatten)]
    /// Flattened unknown JSON fields, up to 64 keys, depth 8 and 4096 aggregate value nodes.
    pub extensions: BTreeMap<String, Value>,
}

impl FeatureFrame {
    /// Validate this contract value against its structural and semantic invariants.
    pub fn validate(&self) -> Result<(), FrameContractError> {
        self.header.validate()?;
        self.window_start.validate_shape()?;
        self.window_end.validate_shape()?;
        if self.window_start.domain_id != self.window_end.domain_id
            || self.window_start.epoch_id != self.window_end.epoch_id
            || self.window_start.ticks > self.window_end.ticks
        {
            return Err(FrameContractError::InvalidFeatureWindow);
        }
        if self.features.is_empty() || self.features.len() > MAX_FEATURES {
            return Err(FrameContractError::TooMany {
                field: "features",
                max: MAX_FEATURES,
            });
        }
        for value in &self.features {
            value.validate()?;
        }
        validate_extensions(&self.extensions)
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "frame_type", rename_all = "snake_case")]
/// Tagged envelope over all canonical frame variants.
///
/// ```
/// use fluctara_types::frame::FrameEnvelope;
///
/// let json = include_str!(concat!(env!("CARGO_MANIFEST_DIR"),
///     "/../../../tests/fixtures/frame_contract_v1_examples.json"));
/// let frames: Vec<FrameEnvelope> = serde_json::from_str(json)?;
/// for frame in &frames { frame.validate()?; }
/// let encoded = serde_json::to_string(&frames)?;
/// let decoded: Vec<FrameEnvelope> = serde_json::from_str(&encoded)?;
/// assert_eq!(decoded, frames); // Unknown bounded extension fields survive.
/// # Ok::<(), Box<dyn std::error::Error>>(())
/// ```
pub enum FrameEnvelope {
    /// Envelope for sampled signal data, serialized with frame_type=signal.
    Signal(SignalFrame),
    /// Envelope for a structured event, serialized with frame_type=event.
    Event(EventFrame),
    /// Envelope for derived features, serialized with frame_type=feature.
    Feature(FeatureFrame),
}

impl FrameEnvelope {
    /// Validate this contract value against its structural and semantic invariants.
    pub fn validate(&self) -> Result<(), FrameContractError> {
        match self {
            Self::Signal(frame) => frame.validate(),
            Self::Event(frame) => frame.validate(),
            Self::Feature(frame) => frame.validate(),
        }
    }
}

fn bound(field: &'static str, actual: usize, max: usize) -> Result<(), FrameContractError> {
    if actual > max {
        return Err(FrameContractError::TooMany { field, max });
    }
    Ok(())
}

fn validate_id(field: &'static str, value: &str) -> Result<(), FrameContractError> {
    validate_text(field, value, MAX_ID_LEN)
}

fn validate_optional(field: &'static str, value: Option<&str>) -> Result<(), FrameContractError> {
    match value {
        Some(value) => validate_text(field, value, MAX_TEXT_LEN),
        None => Ok(()),
    }
}

fn validate_text(field: &'static str, value: &str, max: usize) -> Result<(), FrameContractError> {
    if value.is_empty() || value.chars().count() > max || value.chars().any(char::is_control) {
        return Err(FrameContractError::InvalidText { field, max });
    }
    Ok(())
}

fn validate_extensions(values: &BTreeMap<String, Value>) -> Result<(), FrameContractError> {
    bound("extensions", values.len(), MAX_EXTENSIONS)?;
    let mut nodes = 0;
    for (key, value) in values {
        validate_id("extension_key", key)?;
        count_json(value, 1, &mut nodes)?;
    }
    Ok(())
}

fn count_json(value: &Value, depth: usize, nodes: &mut usize) -> Result<(), FrameContractError> {
    *nodes = nodes.saturating_add(1);
    if depth > MAX_EXTENSION_DEPTH || *nodes > MAX_EXTENSION_NODES {
        return Err(FrameContractError::ExtensionTooComplex);
    }
    match value {
        Value::Array(values) => {
            for value in values {
                count_json(value, depth + 1, nodes)?;
            }
        }
        Value::Object(values) => {
            for (key, value) in values {
                validate_id("extension_nested_key", key)?;
                count_json(value, depth + 1, nodes)?;
            }
        }
        _ => {}
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::time::{SCIENTIFIC_TIME_SCHEMA_V1, TimeOrigin, TimeRole};

    fn time(role: TimeRole, origin: TimeOrigin) -> TimePoint {
        TimePoint {
            schema: SCIENTIFIC_TIME_SCHEMA_V1.into(),
            role,
            origin,
            domain_id: "watch-clock".into(),
            epoch_id: "boot-1".into(),
            ticks: 1_000,
            sequence: Some(7),
            uncertainty_ns: 1_000_000,
        }
    }

    fn header() -> FrameHeader {
        FrameHeader {
            schema: FRAME_SCHEMA_V1.into(),
            frame_id: "frame-1".into(),
            stream_id: "stream-1".into(),
            source: SourceIdentity {
                source_id: "watch-1".into(),
                source_kind: "wearable.ppg".into(),
                manufacturer: Some("Example".into()),
                model: Some("Watch".into()),
                firmware: Some("1.0".into()),
                hardware_id_hash: Some("sha256:device".into()),
                simulated: false,
            },
            time: time(TimeRole::SourceDevice, TimeOrigin::DeviceMeasured),
            privacy_class: PrivacyClass::Health,
            authorization_refs: vec![AuthorizationReference {
                authority_id: "consent-1".into(),
                purpose_id: "self-regulation".into(),
                basis: "consent".into(),
                policy_version: "2026-07".into(),
            }],
            quality: vec![],
            calibration_refs: vec!["calibration-1".into()],
            transformation_refs: vec![],
        }
    }

    fn signal(measure_id: &str, unit: &str, channels: usize) -> SignalFrame {
        let descriptors = (0..channels)
            .map(|index| ChannelDescriptor {
                index: u16::try_from(index).unwrap(),
                channel_id: format!("ch-{index}"),
                measure_id: measure_id.into(),
                unit_ucum: unit.into(),
                axes: vec![],
                body_site: None,
            })
            .collect::<Vec<_>>();
        SignalFrame {
            header: header(),
            sampling_rate: SamplingRate {
                numerator_hz: 100,
                denominator: 1,
            },
            sample_count: 2,
            layout: SampleLayout::SampleMajor,
            channels: descriptors,
            samples: SamplePayload::Float32(vec![0.1; channels * 2]),
            missing: vec![],
            extensions: BTreeMap::new(),
        }
    }

    #[test]
    fn representative_eeg_ecg_watch_and_environment_signals_validate() {
        for (measure, unit, channels) in [
            ("eeg.potential", "uV", 4),
            ("ecg.potential", "mV", 2),
            ("watch.ppg", "1", 1),
            ("environment.illuminance", "lx", 1),
        ] {
            assert!(signal(measure, unit, channels).validate().is_ok());
        }
    }

    #[test]
    fn representative_hrv_feature_and_subjective_event_validate() {
        let feature = FeatureFrame {
            header: header(),
            window_start: time(TimeRole::SourceDevice, TimeOrigin::DeviceMeasured),
            window_end: TimePoint {
                ticks: 2_000,
                ..time(TimeRole::SourceDevice, TimeOrigin::DeviceMeasured)
            },
            features: vec![FeatureValue {
                feature_id: "hrv.rmssd".into(),
                unit_ucum: "ms".into(),
                value: TypedValue::Number(42.0),
                uncertainty: Some(1.5),
            }],
            extensions: BTreeMap::new(),
        };
        assert!(feature.validate().is_ok());
        let mut reversed = feature.clone();
        reversed.window_end.ticks = 500;
        assert_eq!(
            reversed.validate(),
            Err(FrameContractError::InvalidFeatureWindow)
        );

        let mut fields = BTreeMap::new();
        fields.insert("rating".into(), TypedValue::Integer(4));
        fields.insert("scale".into(), TypedValue::Text("comfort-1-to-5".into()));
        let event = EventFrame {
            header: header(),
            event_type: "subjective.comfort_rating".into(),
            duration_ns: None,
            fields,
            extensions: BTreeMap::new(),
        };
        assert!(event.validate().is_ok());
    }

    #[test]
    fn unknown_extensions_survive_round_trip() {
        let mut frame = signal("eeg.potential", "uV", 1);
        frame.extensions.insert(
            "future_vendor_metadata".into(),
            serde_json::json!({"gain": 24, "labels": ["Fp1"]}),
        );
        let envelope = FrameEnvelope::Signal(frame);
        let json = serde_json::to_string(&envelope).unwrap();
        let decoded: FrameEnvelope = serde_json::from_str(&json).unwrap();
        assert_eq!(decoded, envelope);
        assert!(decoded.validate().is_ok());
    }

    #[test]
    fn sample_shape_rate_nonfinite_and_missingness_fail_closed() {
        let mut frame = signal("eeg.potential", "uV", 2);
        frame.samples = SamplePayload::Float32(vec![0.0; 3]);
        assert_eq!(
            frame.validate(),
            Err(FrameContractError::SignalShapeMismatch)
        );

        let mut frame = signal("eeg.potential", "uV", 1);
        frame.sampling_rate.denominator = 0;
        assert_eq!(
            frame.validate(),
            Err(FrameContractError::InvalidSamplingRate)
        );

        let mut frame = signal("eeg.potential", "uV", 1);
        frame.samples = SamplePayload::Float64(vec![f64::NAN, 0.0]);
        assert_eq!(frame.validate(), Err(FrameContractError::NonFiniteValue));

        let mut frame = signal("eeg.potential", "uV", 1);
        frame.missing.push(MissingSpan {
            offset: 1,
            length: 2,
            reason: "transport_loss".into(),
        });
        assert_eq!(
            frame.validate(),
            Err(FrameContractError::InvalidMissingSpan)
        );
    }

    #[test]
    fn synthetic_source_time_and_excessive_extensions_fail_closed() {
        let mut frame = signal("simulation.eeg", "uV", 1);
        frame.header.time.origin = TimeOrigin::Synthetic;
        frame.header.source.simulated = true;
        assert!(matches!(
            frame.validate(),
            Err(FrameContractError::InvalidTime(
                TimeContractError::SyntheticDeviceTime
            ))
        ));

        let mut frame = signal("watch.ppg", "1", 1);
        let mut nested = serde_json::json!(0);
        for _ in 0..=MAX_EXTENSION_DEPTH {
            nested = serde_json::json!({"nested": nested});
        }
        frame.extensions.insert("future".into(), nested);
        assert_eq!(
            frame.validate(),
            Err(FrameContractError::ExtensionTooComplex)
        );
    }

    #[test]
    fn shared_python_wire_examples_decode_and_validate_in_rust() {
        let fixtures = include_str!("../../../../tests/fixtures/frame_contract_v1_examples.json");
        let frames: Vec<FrameEnvelope> = serde_json::from_str(fixtures).unwrap();
        assert_eq!(frames.len(), 6);
        for frame in &frames {
            frame.validate().unwrap();
        }
        let encoded = serde_json::to_string(&frames).unwrap();
        let decoded: Vec<FrameEnvelope> = serde_json::from_str(&encoded).unwrap();
        assert_eq!(decoded, frames);
    }
}
