// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Full-Body Somatic Routing & Haptic SDK

//! Declarative body-node labels and raw sampled haptic envelopes.
//!
//! No physical driver, actuator calibration or exposure limit is provided here.

use serde::{Deserialize, Serialize};
use std::f64::consts::TAU;

#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
/// Shape of the raw control waveform before application-specific device mapping.
pub enum HapticPattern {
    /// Unipolar sine shifted/scaled into `[0, 1]` before intensity multiplication.
    Sine,
    /// Unipolar square envelope with 50% duty cycle.
    Pulse,
    /// Bipolar triangular waveform spanning `[-1, 1]` for positive frequency.
    Wave,
    /// Unipolar rectangular envelope with 5% duty cycle.
    Impulse,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
/// Declarative routing label and intensity; not a hardware capability receipt.
pub struct SomaticNode {
    /// Generated `node_<index>` identifier for this mapping.
    pub id: String,
    /// Zero-based position in the fixed twenty-node label sequence.
    pub index: usize,
    /// Human-readable body location such as `Chest_L` or `Core`.
    pub label: String,
    /// Linear routing intensity, capped above at 1 by the mapping but not below.
    pub intensity: f32,
}

/// Fixed-clock generator of raw control samples with no persistent pattern phase.
pub struct SomaticEngine {
    sample_rate: u32,
    inv_sr: f64,
}

impl SomaticEngine {
    /// Construct a validated engine at a positive clock in samples per second.
    ///
    /// # Errors
    /// Returns an error string when `sample_rate` is zero.
    pub fn try_new(sample_rate: u32) -> Result<Self, &'static str> {
        if sample_rate == 0 {
            return Err("sample_rate must be > 0");
        }
        Ok(Self {
            sample_rate,
            inv_sr: 1.0 / sample_rate as f64,
        })
    }

    /// Construct with a clock in samples per second, without validating it.
    ///
    /// Callers must supply a positive rate; prefer [`Self::try_new`] at FFI boundaries.
    pub fn new(sample_rate: u32) -> Self {
        Self {
            sample_rate,
            inv_sr: if sample_rate == 0 {
                0.0
            } else {
                1.0 / sample_rate as f64
            },
        }
    }

    /// Generate a haptic control signal for a specific pattern.
    /// Duration is seconds and frequency is hertz. Returns
    /// `floor(duration_s * sample_rate)` samples for finite nonnegative duration,
    /// or an empty vector when `sample_rate == 0` or inputs are non-finite / non-positive.
    /// Sine, Pulse and Impulse are unipolar; Wave is bipolar. All are multiplied
    /// by the unchecked linear `base_intensity`. Each call starts at time zero.
    /// Validate clock, finite inputs, duration bounds and device polarity before
    /// allocation or hardware use; this API neither clamps nor routes actuators.
    pub fn generate_pattern(
        &self,
        pattern: HapticPattern,
        frequency_hz: f64,
        base_intensity: f32,
        duration_s: f64,
    ) -> Vec<f32> {
        if self.sample_rate == 0
            || !duration_s.is_finite()
            || duration_s <= 0.0
            || !frequency_hz.is_finite()
            || !base_intensity.is_finite()
        {
            return Vec::new();
        }
        let num_samples = (duration_s * self.sample_rate as f64) as usize;
        let mut buffer = vec![0.0f32; num_samples];
        let amp = base_intensity as f64;

        for (i, sample) in buffer.iter_mut().enumerate() {
            let t = i as f64 * self.inv_sr;
            let val = match pattern {
                HapticPattern::Sine => 0.5 * (1.0 + (TAU * frequency_hz * t).sin()),
                HapticPattern::Pulse => {
                    if (t * frequency_hz) % 1.0 < 0.5 {
                        1.0
                    } else {
                        0.0
                    }
                }
                HapticPattern::Wave => {
                    let phase = (t * frequency_hz) % 1.0;
                    if phase < 0.25 {
                        phase * 4.0
                    } else if phase < 0.75 {
                        2.0 - phase * 4.0
                    } else {
                        phase * 4.0 - 4.0
                    }
                }
                HapticPattern::Impulse => {
                    if (t * frequency_hz) % 1.0 < 0.05 {
                        1.0
                    } else {
                        0.0
                    }
                }
            };
            *sample = (val * amp) as f32;
        }
        buffer
    }

    /// Map repeated frequency entries to twenty fixed body labels.
    ///
    /// Each intensity is `min(frequency_hz / 100, 1)`, without a lower clamp.
    /// Labels and ordering are descriptive; there is no TCM inference or device
    /// protocol here. Returns an empty vector without panicking if `frequencies` is empty.
    pub fn map_to_nodes(&self, frequencies: &[f64]) -> Vec<SomaticNode> {
        if frequencies.is_empty() {
            return Vec::new();
        }
        // Example mapping for a standard 20-node haptic suit (e.g. Tactot)
        let labels = [
            "Chest_L",
            "Chest_R",
            "Abs_L",
            "Abs_R",
            "Shoulder_L",
            "Shoulder_R",
            "Arm_L",
            "Arm_R",
            "Waist_L",
            "Shoulder_Back_L",
            "Shoulder_Back_R",
            "Waist_R",
            "Back_Upper_L",
            "Back_Upper_R",
            "Back_Lower_L",
            "Back_Lower_R",
            "Back_Spine_Top",
            "Back_Spine_Mid",
            "Back_Spine_Bottom",
            "Core",
        ];

        let mut nodes = Vec::with_capacity(labels.len());
        for (i, &label) in labels.iter().enumerate() {
            let freq = frequencies[i % frequencies.len()];
            nodes.push(SomaticNode {
                id: format!("node_{}", i),
                index: i,
                label: label.to_string(),
                intensity: (freq / 100.0).min(1.0) as f32,
            });
        }
        nodes
    }

    /// Validated wrapper over [`Self::map_to_nodes`] rejecting empty or non-finite frequency lists.
    ///
    /// # Errors
    /// Returns an error string if `frequencies` is empty or contains non-finite values.
    pub fn try_map_to_nodes(&self, frequencies: &[f64]) -> Result<Vec<SomaticNode>, &'static str> {
        if frequencies.is_empty() {
            return Err("frequencies must be non-empty");
        }
        if !frequencies.iter().all(|f| f.is_finite()) {
            return Err("frequencies must contain only finite values");
        }
        Ok(self.map_to_nodes(frequencies))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn somatic_engine_rejects_zero_rate_and_empty_frequencies_without_panicking() {
        assert!(SomaticEngine::try_new(0).is_err());
        let eng = SomaticEngine::try_new(48_000).expect("valid rate");
        assert!(eng.map_to_nodes(&[]).is_empty());
        assert!(eng.try_map_to_nodes(&[]).is_err());
        assert!(eng.try_map_to_nodes(&[f64::NAN]).is_err());
        assert_eq!(
            eng.try_map_to_nodes(&[10.0, 20.0]).expect("valid").len(),
            20
        );

        let zero = SomaticEngine::new(0);
        assert!(
            zero.generate_pattern(HapticPattern::Sine, 10.0, 0.5, 1.0)
                .is_empty()
        );
    }
}
