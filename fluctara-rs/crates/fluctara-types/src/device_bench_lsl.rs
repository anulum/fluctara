// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — LSL Device Bench Capture Metadata
//! Recorded Lab Streaming Layer stream identity mirrored from
//! `fluctara.contracts.device_bench`.

use std::collections::HashSet;

use serde::{Deserialize, Serialize};

use super::{
    DeviceBenchError, invalid, validate_id, validate_label, validate_revision, validate_scale,
    validate_ucum,
};

const MAX_LSL_CHANNELS: usize = 1_024;

fn default_rate_denominator() -> u32 {
    1
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Explicit warning recorded when an LSL channel omitted or declared an unrecognised unit.
pub enum LslUnitWarningCode {
    /// Stream omitted `<unit>`, so the modality default was assumed without scaling.
    LslUnitNotDeclared,
    /// Stream declared an unrecognised `<unit>`, so raw samples stay unscaled as UCUM `1`.
    LslUnitUnrecognised,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// One recorded LSL channel descriptor carried inside a capture's stream identity.
pub struct LslCapturedChannel {
    /// Canonical lowercase contract channel identifier.
    pub channel_id: String,
    /// Human-readable channel label.
    pub label: String,
    /// Canonical physiological or physical measure identifier.
    pub measure_id: String,
    /// Target UCUM unit emitted after applying `10^scale_exponent`.
    pub unit_ucum: String,
    #[serde(default)]
    /// Power-of-10 scaling exponent converting raw samples to `unit_ucum`.
    pub scale_exponent: i32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    /// Optional unit-honesty warning preserved identically across live and replay frames.
    pub unit_warning_code: Option<LslUnitWarningCode>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
/// Stream identity and exact rational nominal rate of a recorded LSL capture.
pub struct LslStreamCapture {
    /// Recorded LSL stream name.
    pub name: String,
    /// Recorded LSL source identifier.
    pub source_id: String,
    /// Recorded LSL stream type.
    pub stream_type: String,
    /// Positive numerator of the exact rational nominal sample rate in hertz.
    pub rate_numerator_hz: u32,
    #[serde(default = "default_rate_denominator")]
    /// Positive denominator of the exact rational nominal sample rate.
    pub rate_denominator: u32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    /// Optional manufacturer read from LSL `<desc><manufacturer>`.
    pub manufacturer: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    /// Optional model read from LSL `<desc><model>`.
    pub model: Option<String>,
    /// Recorded channel descriptors in chunk column order.
    pub channels: Vec<LslCapturedChannel>,
}

impl LslCapturedChannel {
    /// Validate channel identifier, label, measure identifier, UCUM code, scale exponent,
    /// and unit-warning invariants.
    pub fn validate(&self) -> Result<(), DeviceBenchError> {
        validate_id(&self.channel_id, "channel_id")?;
        validate_label(&self.label, "label")?;
        validate_id(&self.measure_id, "measure_id")?;
        validate_ucum(&self.unit_ucum)?;
        validate_scale(self.scale_exponent)?;
        match self.unit_warning_code {
            Some(LslUnitWarningCode::LslUnitUnrecognised)
                if self.unit_ucum != "1" || self.scale_exponent != 0 =>
            {
                return invalid(
                    "lsl_unit_unrecognised requires unit_ucum '1' and scale_exponent 0",
                );
            }
            Some(LslUnitWarningCode::LslUnitNotDeclared) if self.scale_exponent != 0 => {
                return invalid("lsl_unit_not_declared requires scale_exponent 0");
            }
            _ => {}
        }
        Ok(())
    }
}

impl LslStreamCapture {
    /// Validate stream labels, exact rational rate, channel bounds, and channel uniqueness.
    pub fn validate(&self) -> Result<(), DeviceBenchError> {
        validate_label(&self.name, "name")?;
        validate_label(&self.source_id, "source_id")?;
        validate_label(&self.stream_type, "stream_type")?;
        validate_revision(self.rate_numerator_hz)?;
        validate_revision(self.rate_denominator)?;
        if let Some(manufacturer) = &self.manufacturer {
            validate_label(manufacturer, "manufacturer")?;
        }
        if let Some(model) = &self.model {
            validate_label(model, "model")?;
        }
        if self.channels.is_empty() || self.channels.len() > MAX_LSL_CHANNELS {
            return invalid("lsl_stream requires 1 to 1024 channels");
        }
        let mut seen = HashSet::new();
        for channel in &self.channels {
            channel.validate()?;
            if !seen.insert(channel.channel_id.as_str()) {
                return invalid("lsl_stream channel_ids must be unique");
            }
        }
        Ok(())
    }
}
