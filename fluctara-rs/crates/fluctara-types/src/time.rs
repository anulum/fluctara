// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Scientific Time and Provenance Contract

//! Versioned time, continuity, and transformation provenance for sensor data.
//!
//! This contract deliberately has no generic `timestamp` field. A reading is a
//! raw tick in a named clock domain and epoch, with an explicit semantic role,
//! origin, and uncertainty. Clock correction is a separately versioned,
//! auditable transform; corrected or synthetic time never rewrites source time.
//!
//! # Legacy migration
//!
//! Legacy floating-point timestamps must be retained as source metadata until
//! their clock is known. An adapter may map a value to `SourceDevice` only when
//! device documentation or transport evidence identifies the device clock and
//! epoch. Otherwise it must use `HostReceive` with a legacy/unknown domain and
//! conservative uncertainty. Adapters must never infer `DeviceMeasured` merely
//! from a field name. UTC strings are parsed into [`crate::time::UtcInstant`] and the original
//! zone label may be retained as metadata; daylight-saving labels never alter
//! the UTC instant. New producers should emit this v1 contract directly.

use serde::{Deserialize, Serialize};
use thiserror::Error;

/// Wire identifier for the first scientific-time contract.
pub const SCIENTIFIC_TIME_SCHEMA_V1: &str = "fluctara.scientific-time.v1";

const MAX_ID_LEN: usize = 128;
const MAX_TEXT_LEN: usize = 256;
const MAX_LINEAGE_INPUTS: usize = 256;

/// Validation failures for scientific-time records.
#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum TimeContractError {
    #[error("{field} must be non-empty and at most {max} characters")]
    /// A schema or identifier fails the required length/control-character check.
    InvalidText {
        /// Name of the rejected field.
        field: &'static str,
        /// Maximum permitted Unicode character count.
        max: usize,
    },
    #[error("tick denominator must be greater than zero")]
    /// A rational tick period has a zero divisor.
    ZeroTickDenominator,
    #[error("wrap modulus must be greater than one")]
    /// A declared modulus is at most one, or a regressing tick lies outside it.
    InvalidWrapModulus,
    #[error("domain {actual:?} is incompatible with time role {role:?}")]
    /// The declared time role is incompatible with the resolved clock kind.
    RoleDomainMismatch {
        /// Semantic pipeline role carried by the point.
        role: TimeRole,
        /// Kind of the resolved clock domain.
        actual: ClockKind,
    },
    #[error("origin {origin:?} is incompatible with time role {role:?}")]
    /// The time role cannot be produced by the declared origin.
    RoleOriginMismatch {
        /// Semantic role assigned to the timestamp.
        role: TimeRole,
        /// Declared means by which the timestamp was obtained.
        origin: TimeOrigin,
    },
    #[error("time point domain or epoch does not match its clock domain")]
    /// The point names a different domain or epoch from the resolved clock.
    DomainIdentityMismatch,
    #[error("synthetic time cannot be labelled as device-measured source time")]
    /// Synthetic provenance was labelled as source-device measurement.
    SyntheticDeviceTime,
    #[error("clock tick regressed without a declared wrap modulus or epoch reset")]
    /// Ticks decreased without an explicit wrap modulus.
    UndeclaredClockRegression,
    #[error("clock tick conversion overflowed")]
    /// Checked integer multiplication or addition exceeded the representable range.
    TickConversionOverflow,
    #[error("valid sequence range must be ordered")]
    /// Both correction-window endpoints exist and the start exceeds the end.
    InvalidSequenceRange,
    #[error("clock correction needs at least one observation")]
    /// A correction fit has no supporting observations.
    EmptyClockCorrection,
    #[error("lineage input count exceeds {max}")]
    /// The combined input, calibration and correction references exceed the lineage limit.
    TooManyLineageInputs {
        /// Maximum total number of lineage references.
        max: usize,
    },
    #[error("resampling rates must be greater than zero")]
    /// A resampling input or output rate is zero.
    InvalidSampleRate,
}

/// The physical or logical behavior of a clock.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ClockKind {
    /// Device-local tick counter used for source-device observations.
    DeviceMonotonic,
    /// Host-local tick counter used for receive observations.
    HostMonotonic,
    /// Experiment time basis for explicitly corrected estimates.
    Experiment,
    /// UTC wall-clock domain; may have administrative adjustments.
    UtcWall,
    /// Synthetic time basis that cannot represent measured device time.
    Simulation,
    /// Unclassified domain; no current TimeRole validates against this kind.
    Other,
}

/// Whether a clock may be administratively adjusted.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ClockAdjustment {
    /// Declared adjustment behavior that preserves clock ordering.
    Monotonic,
    /// Declared rate adjustments applied gradually.
    Slewed,
    /// Declared clock behavior that permits discontinuous adjustments.
    Steppable,
    /// Adjustment behavior has not been established.
    Unknown,
}

/// What the clock is documented to do while its host/device is suspended.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SuspendBehavior {
    /// Clock is declared to keep advancing while suspended.
    Continues,
    /// Clock is declared to stop advancing while suspended.
    Pauses,
    /// Clock is declared to restart after suspension; use a new epoch.
    Resets,
    /// Suspend behavior is not known; do not infer continuity.
    Unknown,
}

/// Traceability source. This is descriptive and is not a certification claim.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ClockTraceability {
    /// Only a local clock reference is declared.
    LocalOnly,
    /// Network Time Protocol is the declared reference source.
    Ntp,
    /// Precision Time Protocol is the declared reference source.
    Ptp,
    /// A satellite-navigation time reference is declared.
    Gnss,
    /// A manually assigned reference is declared.
    Manual,
    /// Caller-supplied name of another reference source, preserved verbatim.
    Other(String),
    /// No traceability source is established.
    Unknown,
}

/// Exact tick duration, expressed as a rational number of nanoseconds.
///
/// ```
/// use fluctara_types::time::{TickPeriod, TimeContractError};
///
/// let audio_tick = TickPeriod { numerator_ns: 1_000_000_000, denominator: 48_000 };
/// assert_eq!(audio_tick.delta_ns(96_000)?, 2_000_000_000);
/// assert_eq!(audio_tick.delta_ns(-1)?, -20_833); // Truncates toward zero.
/// let invalid = TickPeriod { denominator: 0, ..audio_tick };
/// assert_eq!(invalid.validate(), Err(TimeContractError::ZeroTickDenominator));
/// # Ok::<(), TimeContractError>(())
/// ```
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub struct TickPeriod {
    /// Nanosecond numerator of one tick; zero is structurally permitted.
    pub numerator_ns: u64,
    /// Rational divisor of one tick duration; must be nonzero.
    pub denominator: u64,
}

impl TickPeriod {
    /// Validate this contract value against its structural and semantic invariants.
    pub fn validate(&self) -> Result<(), TimeContractError> {
        if self.denominator == 0 {
            return Err(TimeContractError::ZeroTickDenominator);
        }
        Ok(())
    }

    /// Convert signed ticks to integer nanoseconds with checked multiplication.
    ///
    /// Validates a nonzero denominator. Division truncates toward zero; any
    /// fractional nanosecond remainder is discarded. Multiplication overflow
    /// returns TickConversionOverflow.
    pub fn delta_ns(&self, ticks: i128) -> Result<i128, TimeContractError> {
        self.validate()?;
        ticks
            .checked_mul(i128::from(self.numerator_ns))
            .ok_or(TimeContractError::TickConversionOverflow)
            .map(|value| value / i128::from(self.denominator))
    }
}

/// A named clock incarnation. `epoch_id` changes after reset/reboot.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ClockDomain {
    /// Exact scientific-time wire identifier SCIENTIFIC_TIME_SCHEMA_V1.
    pub schema: String,
    /// Clock-domain identifier, 1–128 characters with no control characters.
    pub domain_id: String,
    /// Clock incarnation identifier, changed on reset/reboot; 1–128 characters without controls.
    pub epoch_id: String,
    /// Declared physical or logical category; does not certify the clock.
    pub kind: ClockKind,
    /// Exact rational tick duration used for integer conversion.
    pub tick_period: TickPeriod,
    /// Declared counter modulus greater than one; None means no wrap has been declared.
    pub wrap_modulus: Option<u64>,
    /// Declared administrative adjustment behavior.
    pub adjustment: ClockAdjustment,
    /// Declared behavior while the device or host is suspended.
    pub suspend_behavior: SuspendBehavior,
    /// Declared clock reference source; not proof of synchronization quality.
    pub traceability: ClockTraceability,
}

impl ClockDomain {
    /// Validate this contract value against its structural and semantic invariants.
    pub fn validate(&self) -> Result<(), TimeContractError> {
        validate_schema(&self.schema)?;
        validate_id("domain_id", &self.domain_id)?;
        validate_id("epoch_id", &self.epoch_id)?;
        self.tick_period.validate()?;
        if self.wrap_modulus.is_some_and(|modulus| modulus <= 1) {
            return Err(TimeContractError::InvalidWrapModulus);
        }
        Ok(())
    }
}

/// Meaning assigned to a time point in the acquisition pipeline.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TimeRole {
    /// Raw time measured by a device in a device-monotonic domain.
    SourceDevice,
    /// Raw time observed upon host receipt in a host-monotonic domain.
    HostReceive,
    /// Estimated time after an explicit correction into an experiment domain.
    ExperimentCorrected,
    /// UTC-domain observation or corrected estimate, with explicit origin.
    UtcWall,
    /// Synthetic time in a simulation domain.
    SyntheticSimulation,
}

/// How a time point entered the record.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TimeOrigin {
    /// Origin declared as a device measurement; requires the SourceDevice role.
    DeviceMeasured,
    /// Origin declared as a host observation; requires the HostReceive role.
    HostObserved,
    /// A derived estimate; permitted for ExperimentCorrected or UtcWall roles.
    CorrectedEstimate,
    /// Observed wall-clock time; requires the UtcWall role.
    WallClockObserved,
    /// Constructed simulation time; cannot be labelled as source-device measurement.
    Synthetic,
}

/// A raw point in one clock domain; never an implicit cross-clock conversion.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TimePoint {
    /// Exact scientific-time wire identifier SCIENTIFIC_TIME_SCHEMA_V1.
    pub schema: String,
    /// Meaning of this point in the acquisition pipeline.
    pub role: TimeRole,
    /// Declared provenance category, checked for compatibility with role.
    pub origin: TimeOrigin,
    /// Clock-domain identifier, 1–128 characters with no control characters.
    pub domain_id: String,
    /// Clock incarnation identifier, changed on reset/reboot; 1–128 characters without controls.
    pub epoch_id: String,
    /// Uncorrected unsigned tick reading in the named domain and epoch.
    pub ticks: u64,
    /// Optional transport/source sequence number; None means it was not supplied.
    pub sequence: Option<u64>,
    /// Declared timing uncertainty in nanoseconds; not independently measured by validation.
    pub uncertainty_ns: u64,
}

impl TimePoint {
    /// Validate record shape and the role/origin invariant without resolving a domain.
    ///
    /// Frame decoders use this at trust boundaries, then resolve `domain_id` and
    /// call [`Self::validate`] against the experiment's clock-domain registry.
    pub fn validate_shape(&self) -> Result<(), TimeContractError> {
        validate_schema(&self.schema)?;
        validate_id("domain_id", &self.domain_id)?;
        validate_id("epoch_id", &self.epoch_id)?;
        if self.origin == TimeOrigin::Synthetic && self.role == TimeRole::SourceDevice {
            return Err(TimeContractError::SyntheticDeviceTime);
        }
        let origin_ok = matches!(
            (self.role, self.origin),
            (TimeRole::SourceDevice, TimeOrigin::DeviceMeasured)
                | (TimeRole::HostReceive, TimeOrigin::HostObserved)
                | (TimeRole::ExperimentCorrected, TimeOrigin::CorrectedEstimate)
                | (TimeRole::UtcWall, TimeOrigin::WallClockObserved)
                | (TimeRole::UtcWall, TimeOrigin::CorrectedEstimate)
                | (TimeRole::SyntheticSimulation, TimeOrigin::Synthetic)
        );
        if !origin_ok {
            return Err(TimeContractError::RoleOriginMismatch {
                role: self.role,
                origin: self.origin,
            });
        }
        Ok(())
    }

    /// Validate both record shape and semantic compatibility with its domain.
    pub fn validate(&self, domain: &ClockDomain) -> Result<(), TimeContractError> {
        self.validate_shape()?;
        domain.validate()?;
        if self.domain_id != domain.domain_id || self.epoch_id != domain.epoch_id {
            return Err(TimeContractError::DomainIdentityMismatch);
        }
        let domain_ok = matches!(
            (self.role, domain.kind),
            (TimeRole::SourceDevice, ClockKind::DeviceMonotonic)
                | (TimeRole::HostReceive, ClockKind::HostMonotonic)
                | (TimeRole::ExperimentCorrected, ClockKind::Experiment)
                | (TimeRole::UtcWall, ClockKind::UtcWall)
                | (TimeRole::SyntheticSimulation, ClockKind::Simulation)
        );
        if !domain_ok {
            return Err(TimeContractError::RoleDomainMismatch {
                role: self.role,
                actual: domain.kind,
            });
        }

        Ok(())
    }
}

/// UTC wall-clock instant. Local time-zone and DST labels are deliberately absent.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct UtcInstant {
    /// Exact scientific-time wire identifier SCIENTIFIC_TIME_SCHEMA_V1.
    pub schema: String,
    /// Signed nanoseconds since the Unix epoch, independent of local zone or DST labels.
    pub unix_time_ns: i64,
    /// Declared timing uncertainty in nanoseconds; not independently measured by validation.
    pub uncertainty_ns: u64,
    /// Declared clock reference source; not proof of synchronization quality.
    pub traceability: ClockTraceability,
}

impl UtcInstant {
    /// Validate this contract value against its structural and semantic invariants.
    pub fn validate(&self) -> Result<(), TimeContractError> {
        validate_schema(&self.schema)
    }
}

/// Method used to estimate a transform between two clock domains.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ClockCorrectionMethod {
    /// An identity clock mapping is declared.
    Identity,
    /// A correction obtained through Network Time Protocol is declared.
    Ntp,
    /// A correction obtained through Precision Time Protocol is declared.
    Ptp,
    /// A Lab Streaming Layer offset fit is declared.
    LslOffsetFit,
    /// An affine correction obtained by linear regression is declared.
    LinearRegression,
    /// A correction estimated after acquisition is declared.
    OfflineFit,
    /// A manually specified correction is declared.
    Manual,
    /// Caller-supplied correction method name, preserved verbatim.
    Other(String),
}

/// An affine source-to-target clock correction with explicit fit evidence.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ClockCorrection {
    /// Exact scientific-time wire identifier SCIENTIFIC_TIME_SCHEMA_V1.
    pub schema: String,
    /// Stable correction-record identifier, 1–128 non-control characters.
    pub correction_id: String,
    /// Identifier of the clock domain being corrected.
    pub source_domain_id: String,
    /// Source clock incarnation to which this fit applies.
    pub source_epoch_id: String,
    /// Identifier of the destination clock domain.
    pub target_domain_id: String,
    /// Destination clock incarnation to which this fit applies.
    pub target_epoch_id: String,
    /// Raw source-clock tick at the declared correction anchor.
    pub source_anchor_ticks: u64,
    /// Raw destination-clock tick at the declared correction anchor.
    pub target_anchor_ticks: u64,
    /// Target minus source offset at the anchor.
    pub offset_ns: i64,
    /// Rate error relative to the source, in signed parts per billion.
    pub drift_ppb: i64,
    /// Declared timing uncertainty in nanoseconds; not independently measured by validation.
    pub uncertainty_ns: u64,
    /// Optional inclusive first sequence covered by the fit; None leaves this endpoint unspecified.
    pub valid_sequence_start: Option<u64>,
    /// Optional inclusive last sequence covered by the fit; checked against start when both exist.
    pub valid_sequence_end: Option<u64>,
    /// Number of supporting observations; validation requires at least one.
    pub observation_count: u32,
    /// Declared estimation method; validation does not assess fit quality.
    pub method: ClockCorrectionMethod,
    /// Optional UTC instant at which the fit was produced.
    pub fitted_at_utc: Option<UtcInstant>,
}

impl ClockCorrection {
    /// Validate this contract value against its structural and semantic invariants.
    pub fn validate(&self) -> Result<(), TimeContractError> {
        validate_schema(&self.schema)?;
        validate_id("correction_id", &self.correction_id)?;
        validate_id("source_domain_id", &self.source_domain_id)?;
        validate_id("source_epoch_id", &self.source_epoch_id)?;
        validate_id("target_domain_id", &self.target_domain_id)?;
        validate_id("target_epoch_id", &self.target_epoch_id)?;
        if self.observation_count == 0 {
            return Err(TimeContractError::EmptyClockCorrection);
        }
        if matches!(
            (self.valid_sequence_start, self.valid_sequence_end),
            (Some(start), Some(end)) if start > end
        ) {
            return Err(TimeContractError::InvalidSequenceRange);
        }
        if let Some(instant) = &self.fitted_at_utc {
            instant.validate()?;
        }
        Ok(())
    }

    /// Return source_ns plus source_ns * drift_ppb / 1000000000.
    ///
    /// Integer division truncates toward zero and checked arithmetic detects
    /// overflow. This helper applies only elapsed-rate correction: it does not
    /// add offset_ns, resolve anchors, or call validate on the fit.
    pub fn corrected_elapsed_ns(&self, source_ns: i128) -> Result<i128, TimeContractError> {
        let drift = source_ns
            .checked_mul(i128::from(self.drift_ppb))
            .ok_or(TimeContractError::TickConversionOverflow)?
            / 1_000_000_000_i128;
        source_ns
            .checked_add(drift)
            .ok_or(TimeContractError::TickConversionOverflow)
    }
}

/// Sequence state detected between two frames in one stream.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SequenceDisposition {
    /// Sequence advanced by exactly one within the same epoch.
    InOrder,
    /// Sequence number repeated within the same epoch.
    Duplicate,
    /// Sequence advanced by more than one within the same epoch.
    Gap {
        /// Number of intervening sequence numbers absent between the two stamps.
        missing: u64,
    },
    /// Current sequence is less than the previous one without a recognized wrap.
    OutOfOrder {
        /// Unsigned distance behind the previous sequence.
        behind_by: u64,
    },
    /// Previous sequence was modulus minus one and current is zero in the same epoch.
    Wrap,
    /// Epoch identity changed; classification takes precedence over sequence comparisons.
    Reset,
}

/// Minimal state needed to classify continuity without conflating clock time.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SequenceStamp {
    /// Clock incarnation label compared verbatim by classify_sequence; its format is not validated
    /// by that helper.
    pub epoch_id: String,
    /// Unsigned sequence number classified independently of clock ticks.
    pub sequence: u64,
}

/// Classify sequence continuity. Epoch changes are resets, not wraps.
pub fn classify_sequence(
    previous: &SequenceStamp,
    current: &SequenceStamp,
    sequence_modulus: Option<u64>,
) -> SequenceDisposition {
    if previous.epoch_id != current.epoch_id {
        return SequenceDisposition::Reset;
    }
    if current.sequence == previous.sequence {
        return SequenceDisposition::Duplicate;
    }
    if sequence_modulus.is_some_and(|modulus| {
        modulus > 1 && previous.sequence == modulus - 1 && current.sequence == 0
    }) {
        return SequenceDisposition::Wrap;
    }
    if current.sequence > previous.sequence {
        let delta = current.sequence - previous.sequence;
        return if delta == 1 {
            SequenceDisposition::InOrder
        } else {
            SequenceDisposition::Gap { missing: delta - 1 }
        };
    }
    SequenceDisposition::OutOfOrder {
        behind_by: previous.sequence - current.sequence,
    }
}

/// Compute elapsed ticks when the clock's wrap behavior is declared.
pub fn elapsed_ticks(
    previous: u64,
    current: u64,
    wrap_modulus: Option<u64>,
) -> Result<u64, TimeContractError> {
    if current >= previous {
        return Ok(current - previous);
    }
    let modulus = wrap_modulus.ok_or(TimeContractError::UndeclaredClockRegression)?;
    if modulus <= 1 || previous >= modulus || current >= modulus {
        return Err(TimeContractError::InvalidWrapModulus);
    }
    (modulus - previous)
        .checked_add(current)
        .ok_or(TimeContractError::TickConversionOverflow)
}

/// Provenance for calibration applied to one or more measurements.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CalibrationProvenance {
    /// Exact scientific-time wire identifier SCIENTIFIC_TIME_SCHEMA_V1.
    pub schema: String,
    /// Identifier of the declared calibration record.
    pub calibration_id: String,
    /// Identifier of the device to which the calibration applies.
    pub device_id: String,
    /// Nonempty procedure description, at most 256 characters without controls.
    pub procedure: String,
    /// Nonempty procedure version, at most 256 characters without controls.
    pub procedure_version: String,
    /// Nonempty parameter reference, at most 128 characters; no digest algorithm/hex check is
    /// applied.
    pub parameter_digest: String,
    /// Optional declared calibration validity start; chronological ordering is not checked.
    pub valid_from_utc: Option<UtcInstant>,
    /// Optional declared calibration validity end; None leaves the endpoint unspecified.
    pub valid_until_utc: Option<UtcInstant>,
}

impl CalibrationProvenance {
    /// Validate this contract value against its structural and semantic invariants.
    pub fn validate(&self) -> Result<(), TimeContractError> {
        validate_schema(&self.schema)?;
        validate_id("calibration_id", &self.calibration_id)?;
        validate_id("device_id", &self.device_id)?;
        validate_text("procedure", &self.procedure, MAX_TEXT_LEN)?;
        validate_text("procedure_version", &self.procedure_version, MAX_TEXT_LEN)?;
        validate_id("parameter_digest", &self.parameter_digest)?;
        if let Some(value) = &self.valid_from_utc {
            value.validate()?;
        }
        if let Some(value) = &self.valid_until_utc {
            value.validate()?;
        }
        Ok(())
    }
}

/// Provenance for sample-rate conversion without implying signal equivalence.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ResamplingProvenance {
    /// Exact scientific-time wire identifier SCIENTIFIC_TIME_SCHEMA_V1.
    pub schema: String,
    /// Identifier of the declared sample-rate conversion.
    pub resampling_id: String,
    /// Nonempty algorithm name, at most 256 characters without controls.
    pub algorithm: String,
    /// Nonempty algorithm version, at most 256 characters without controls.
    pub algorithm_version: String,
    /// Positive input sample rate in samples per second.
    pub input_rate_hz: u64,
    /// Positive output sample rate in samples per second.
    pub output_rate_hz: u64,
    /// Nonempty parameter reference, at most 128 characters; no digest algorithm/hex check is
    /// applied.
    pub parameter_digest: String,
}

impl ResamplingProvenance {
    /// Validate this contract value against its structural and semantic invariants.
    pub fn validate(&self) -> Result<(), TimeContractError> {
        validate_schema(&self.schema)?;
        validate_id("resampling_id", &self.resampling_id)?;
        validate_text("algorithm", &self.algorithm, MAX_TEXT_LEN)?;
        validate_text("algorithm_version", &self.algorithm_version, MAX_TEXT_LEN)?;
        validate_id("parameter_digest", &self.parameter_digest)?;
        if self.input_rate_hz == 0 || self.output_rate_hz == 0 {
            return Err(TimeContractError::InvalidSampleRate);
        }
        Ok(())
    }
}

/// Category of a lineage step; custom kinds remain explicit and preserved.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TransformationKind {
    /// Lineage step that transforms clock coordinates.
    ClockCorrection,
    /// Lineage step that applies declared measurement calibration.
    Calibration,
    /// Lineage step that changes sample rate.
    Resampling,
    /// Lineage step that applies a signal filter.
    Filtering,
    /// Lineage step that derives features from inputs.
    FeatureExtraction,
    /// Lineage step that combines input observations.
    Aggregation,
    /// Lineage step that produces simulated data.
    Simulation,
    /// Caller-supplied transformation category, preserved verbatim.
    Other(String),
}

/// Content-addressable lineage for a derived artifact or frame.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TransformationProvenance {
    /// Exact scientific-time wire identifier SCIENTIFIC_TIME_SCHEMA_V1.
    pub schema: String,
    /// Identifier of the derived transformation record.
    pub transformation_id: String,
    /// Declared transformation category; not a quality or equivalence assertion.
    pub kind: TransformationKind,
    /// Nonempty algorithm name, at most 256 characters without controls.
    pub algorithm: String,
    /// Nonempty algorithm version, at most 256 characters without controls.
    pub algorithm_version: String,
    /// Nonempty parameter reference, at most 128 characters; no digest algorithm/hex check is
    /// applied.
    pub parameter_digest: String,
    /// Input artifact identifiers, each 1–128 non-control characters; included in the 256-reference
    /// total.
    pub input_ids: Vec<String>,
    /// Calibration references contributing to the combined 256-reference limit.
    pub calibration_ids: Vec<String>,
    /// Clock-correction references contributing to the combined 256-reference limit.
    pub clock_correction_ids: Vec<String>,
    /// Identifier of the output artifact; the validator does not resolve it.
    pub output_id: String,
    /// Optional UTC instant at which the transformation was performed.
    pub performed_at_utc: Option<UtcInstant>,
}

impl TransformationProvenance {
    /// Validate this contract value against its structural and semantic invariants.
    pub fn validate(&self) -> Result<(), TimeContractError> {
        validate_schema(&self.schema)?;
        validate_id("transformation_id", &self.transformation_id)?;
        validate_text("algorithm", &self.algorithm, MAX_TEXT_LEN)?;
        validate_text("algorithm_version", &self.algorithm_version, MAX_TEXT_LEN)?;
        validate_id("parameter_digest", &self.parameter_digest)?;
        validate_id("output_id", &self.output_id)?;
        let count = self
            .input_ids
            .len()
            .saturating_add(self.calibration_ids.len())
            .saturating_add(self.clock_correction_ids.len());
        if count > MAX_LINEAGE_INPUTS {
            return Err(TimeContractError::TooManyLineageInputs {
                max: MAX_LINEAGE_INPUTS,
            });
        }
        for value in self
            .input_ids
            .iter()
            .chain(&self.calibration_ids)
            .chain(&self.clock_correction_ids)
        {
            validate_id("lineage_id", value)?;
        }
        if let Some(value) = &self.performed_at_utc {
            value.validate()?;
        }
        Ok(())
    }
}

fn validate_schema(schema: &str) -> Result<(), TimeContractError> {
    if schema != SCIENTIFIC_TIME_SCHEMA_V1 {
        return Err(TimeContractError::InvalidText {
            field: "schema",
            max: SCIENTIFIC_TIME_SCHEMA_V1.len(),
        });
    }
    Ok(())
}

fn validate_id(field: &'static str, value: &str) -> Result<(), TimeContractError> {
    validate_text(field, value, MAX_ID_LEN)
}

fn validate_text(field: &'static str, value: &str, max: usize) -> Result<(), TimeContractError> {
    if value.is_empty() || value.chars().count() > max || value.chars().any(char::is_control) {
        return Err(TimeContractError::InvalidText { field, max });
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn domain(kind: ClockKind, epoch_id: &str) -> ClockDomain {
        ClockDomain {
            schema: SCIENTIFIC_TIME_SCHEMA_V1.into(),
            domain_id: format!("{kind:?}-clock"),
            epoch_id: epoch_id.into(),
            kind,
            tick_period: TickPeriod {
                numerator_ns: 1_000_000_000,
                denominator: 48_000,
            },
            wrap_modulus: None,
            adjustment: ClockAdjustment::Monotonic,
            suspend_behavior: SuspendBehavior::Continues,
            traceability: ClockTraceability::LocalOnly,
        }
    }

    fn point(domain: &ClockDomain, role: TimeRole, origin: TimeOrigin) -> TimePoint {
        TimePoint {
            schema: SCIENTIFIC_TIME_SCHEMA_V1.into(),
            role,
            origin,
            domain_id: domain.domain_id.clone(),
            epoch_id: domain.epoch_id.clone(),
            ticks: 96_000,
            sequence: Some(42),
            uncertainty_ns: 500,
        }
    }

    fn correction(method: ClockCorrectionMethod) -> ClockCorrection {
        ClockCorrection {
            schema: SCIENTIFIC_TIME_SCHEMA_V1.into(),
            correction_id: "correction-1".into(),
            source_domain_id: "watch-clock".into(),
            source_epoch_id: "boot-17".into(),
            target_domain_id: "experiment-clock".into(),
            target_epoch_id: "session-3".into(),
            source_anchor_ticks: 1_000,
            target_anchor_ticks: 2_000,
            offset_ns: -750_000,
            drift_ppb: 25_000,
            uncertainty_ns: 125_000,
            valid_sequence_start: Some(10),
            valid_sequence_end: Some(1_000),
            observation_count: 12,
            method,
            fitted_at_utc: None,
        }
    }

    #[test]
    fn source_device_time_requires_device_measurement() {
        let clock = domain(ClockKind::DeviceMonotonic, "boot-1");
        assert!(
            point(&clock, TimeRole::SourceDevice, TimeOrigin::DeviceMeasured)
                .validate(&clock)
                .is_ok()
        );
        assert_eq!(
            point(&clock, TimeRole::SourceDevice, TimeOrigin::Synthetic).validate(&clock),
            Err(TimeContractError::SyntheticDeviceTime)
        );
    }

    #[test]
    fn synthetic_time_has_a_separate_domain_and_role() {
        let clock = domain(ClockKind::Simulation, "simulation-1");
        assert!(
            point(&clock, TimeRole::SyntheticSimulation, TimeOrigin::Synthetic)
                .validate(&clock)
                .is_ok()
        );
        assert!(matches!(
            point(&clock, TimeRole::SourceDevice, TimeOrigin::DeviceMeasured).validate(&clock),
            Err(TimeContractError::RoleDomainMismatch { .. })
        ));
    }

    #[test]
    fn clock_wrap_is_explicit_and_exact() {
        assert_eq!(elapsed_ticks(250, 3, Some(256)), Ok(9));
        assert_eq!(
            elapsed_ticks(250, 3, None),
            Err(TimeContractError::UndeclaredClockRegression)
        );
    }

    #[test]
    fn epoch_change_is_reset_not_wrap() {
        let before = SequenceStamp {
            epoch_id: "boot-1".into(),
            sequence: u64::MAX,
        };
        let after = SequenceStamp {
            epoch_id: "boot-2".into(),
            sequence: 0,
        };
        assert_eq!(
            classify_sequence(&before, &after, None),
            SequenceDisposition::Reset
        );
    }

    #[test]
    fn duplicate_gap_out_of_order_and_sequence_wrap_are_distinct() {
        let stamp = |sequence| SequenceStamp {
            epoch_id: "same".into(),
            sequence,
        };
        assert_eq!(
            classify_sequence(&stamp(7), &stamp(7), None),
            SequenceDisposition::Duplicate
        );
        assert_eq!(
            classify_sequence(&stamp(7), &stamp(10), None),
            SequenceDisposition::Gap { missing: 2 }
        );
        assert_eq!(
            classify_sequence(&stamp(10), &stamp(8), None),
            SequenceDisposition::OutOfOrder { behind_by: 2 }
        );
        assert_eq!(
            classify_sequence(&stamp(255), &stamp(0), Some(256)),
            SequenceDisposition::Wrap
        );
    }

    #[test]
    fn drift_correction_uses_integer_parts_per_billion() {
        let fit = correction(ClockCorrectionMethod::LinearRegression);
        assert!(fit.validate().is_ok());
        assert_eq!(fit.corrected_elapsed_ns(10_000_000_000), Ok(10_000_250_000));
    }

    #[test]
    fn offline_sync_preserves_method_uncertainty_and_fit_window() {
        let fit = correction(ClockCorrectionMethod::OfflineFit);
        let json = serde_json::to_string(&fit).unwrap();
        let decoded: ClockCorrection = serde_json::from_str(&json).unwrap();
        assert_eq!(decoded.method, ClockCorrectionMethod::OfflineFit);
        assert_eq!(decoded.uncertainty_ns, 125_000);
        assert_eq!(decoded.valid_sequence_start, Some(10));
        assert_eq!(decoded.valid_sequence_end, Some(1_000));
        assert!(decoded.validate().is_ok());
    }

    #[test]
    fn utc_instants_do_not_encode_dst_or_local_zone() {
        let before_fall_back = UtcInstant {
            schema: SCIENTIFIC_TIME_SCHEMA_V1.into(),
            unix_time_ns: 1_730_590_200_000_000_000,
            uncertainty_ns: 1_000_000,
            traceability: ClockTraceability::Ntp,
        };
        let after_fall_back = UtcInstant {
            unix_time_ns: before_fall_back.unix_time_ns + 3_600_000_000_000,
            ..before_fall_back.clone()
        };
        assert!(after_fall_back.unix_time_ns > before_fall_back.unix_time_ns);
        let json = serde_json::to_string(&after_fall_back).unwrap();
        assert!(!json.contains("timezone"));
        assert!(!json.contains("dst"));
    }

    #[test]
    fn suspend_resume_behavior_is_declared_not_inferred() {
        let mut clock = domain(ClockKind::HostMonotonic, "boot-1");
        clock.suspend_behavior = SuspendBehavior::Pauses;
        assert!(clock.validate().is_ok());

        let resumed_clock = ClockDomain {
            epoch_id: "boot-2".into(),
            suspend_behavior: SuspendBehavior::Resets,
            ..clock
        };
        let before = SequenceStamp {
            epoch_id: "boot-1".into(),
            sequence: 500,
        };
        let after = SequenceStamp {
            epoch_id: resumed_clock.epoch_id,
            sequence: 0,
        };
        assert_eq!(
            classify_sequence(&before, &after, None),
            SequenceDisposition::Reset
        );
    }

    #[test]
    fn rational_tick_conversion_avoids_float_accumulation() {
        let period = TickPeriod {
            numerator_ns: 1_000_000_000,
            denominator: 48_000,
        };
        assert_eq!(period.delta_ns(96_000), Ok(2_000_000_000));
    }

    #[test]
    fn provenance_records_round_trip_and_validate() {
        let resampling = ResamplingProvenance {
            schema: SCIENTIFIC_TIME_SCHEMA_V1.into(),
            resampling_id: "resample-1".into(),
            algorithm: "polyphase-fir".into(),
            algorithm_version: "1.2.0".into(),
            input_rate_hz: 44_100,
            output_rate_hz: 48_000,
            parameter_digest: "sha256:abc".into(),
        };
        assert!(resampling.validate().is_ok());

        let lineage = TransformationProvenance {
            schema: SCIENTIFIC_TIME_SCHEMA_V1.into(),
            transformation_id: "transform-1".into(),
            kind: TransformationKind::Resampling,
            algorithm: "polyphase-fir".into(),
            algorithm_version: "1.2.0".into(),
            parameter_digest: "sha256:abc".into(),
            input_ids: vec!["frame-1".into()],
            calibration_ids: vec!["calibration-1".into()],
            clock_correction_ids: vec!["correction-1".into()],
            output_id: "frame-2".into(),
            performed_at_utc: None,
        };
        assert!(lineage.validate().is_ok());
        let json = serde_json::to_string(&lineage).unwrap();
        let decoded: TransformationProvenance = serde_json::from_str(&json).unwrap();
        assert_eq!(decoded, lineage);
    }

    #[test]
    fn schema_is_strictly_versioned() {
        let mut clock = domain(ClockKind::DeviceMonotonic, "boot-1");
        clock.schema = "fluctara.scientific-time.v2".into();
        assert!(clock.validate().is_err());
    }
}
