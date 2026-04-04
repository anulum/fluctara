// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Full-Body Somatic Routing & Haptic SDK

use serde::{Deserialize, Serialize};
use std::f64::consts::TAU;

#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum HapticPattern {
    Sine,
    Pulse,
    Wave,
    Impulse,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SomaticNode {
    pub id: String,
    pub index: usize,
    pub label: String,
    pub intensity: f32,
}

pub struct SomaticEngine {
    sample_rate: u32,
    inv_sr: f64,
}

impl SomaticEngine {
    pub fn new(sample_rate: u32) -> Self {
        Self {
            sample_rate,
            inv_sr: 1.0 / sample_rate as f64,
        }
    }

    /// Generate a haptic control signal for a specific pattern.
    /// Returns a normalized [0, 1] intensity buffer.
    pub fn generate_pattern(
        &self,
        pattern: HapticPattern,
        frequency_hz: f64,
        base_intensity: f32,
        duration_s: f64,
    ) -> Vec<f32> {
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

    /// Route a set of frequencies to haptic nodes based on TCM/Metatron mapping.
    pub fn map_to_nodes(&self, frequencies: &[f64]) -> Vec<SomaticNode> {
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

        let mut nodes = Vec::new();
        for (i, &label) in labels.iter().enumerate() {
            let freq = frequencies
                .get(i % frequencies.len())
                .copied()
                .unwrap_or(10.0);
            nodes.push(SomaticNode {
                id: format!("node_{}", i),
                index: i,
                label: label.to_string(),
                intensity: (freq / 100.0).min(1.0) as f32,
            });
        }
        nodes
    }
}
