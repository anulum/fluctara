// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — WebXR Immersive Spatial Mapping

use crate::spatial::Position3D;
use serde::{Deserialize, Serialize};

/// A node in 3D immersive space, linked to a sacred-geometry (VIBRANA) vertex.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct XRNode {
    pub id: String,
    pub position: Position3D,
    pub frequency_hz: f64,
    pub phase: f64,
    pub intensity: f32,
}

/// Mapper for projecting 2D sacred geometry into 3D WebXR space.
pub struct XRMapper;

impl XRMapper {
    /// Project a 2D sacred-geometry point into a 3D spherical shell.
    pub fn project_to_shell(x: f64, y: f64, radius: f64) -> Position3D {
        // Map 2D (x, y) [-1, 1] to azimuth and elevation
        let azimuth = x * 180.0; // [-180, 180]
        let elevation = y * 90.0; // [-90, 90]
        Position3D {
            azimuth,
            elevation,
            distance: radius,
        }
    }

    /// Map Metatron Cube vertices to XR nodes.
    pub fn map_metatron(radius: f64) -> Vec<XRNode> {
        let mut nodes = Vec::new();
        // Core center node
        nodes.push(XRNode {
            id: "core".to_string(),
            position: Position3D {
                azimuth: 0.0,
                elevation: 0.0,
                distance: 0.0,
            },
            frequency_hz: 136.1, // Earth OM
            phase: 0.0,
            intensity: 1.0,
        });

        // Outer vertices (simplified 6-fold for XR base)
        for i in 0..6 {
            let angle = (i as f64) * 60.0;
            nodes.push(XRNode {
                id: format!("vertex_{}", i),
                position: Position3D {
                    azimuth: angle,
                    elevation: 0.0,
                    distance: radius,
                },
                frequency_hz: 432.0,
                phase: 0.0,
                intensity: 0.8,
            });
        }
        nodes
    }
}
