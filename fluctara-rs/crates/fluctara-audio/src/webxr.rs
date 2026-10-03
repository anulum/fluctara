// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — WebXR Immersive Spatial Mapping

//! Decorative immersive node coordinates; no WebXR session or headset driver.

use crate::spatial::Position3D;
use serde::{Deserialize, Serialize};

/// A node in 3D immersive space, linked to a sacred-geometry (VIBRANA) vertex.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct XRNode {
    /// Declarative node identifier, such as `core` or `vertex_0`.
    pub id: String,
    /// Spherical position with angles in degrees and distance in metres.
    pub position: Position3D,
    /// Declared audio frequency in hertz; constructing a node plays no audio.
    pub frequency_hz: f64,
    /// Declared oscillator phase in radians.
    pub phase: f64,
    /// Declared linear intensity, without device calibration or enforced bounds.
    pub intensity: f32,
}

/// Mapper for projecting 2D sacred geometry into 3D WebXR space.
pub struct XRMapper;

impl XRMapper {
    /// Project a 2D sacred-geometry point into a 3D spherical shell.
    /// Maps `x * 180` to azimuth and `y * 90` to elevation in degrees, retaining
    /// `radius` as metres. Inputs conventionally span `[-1, 1]`; no clamp or
    /// finiteness check is applied.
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
    /// Returns the centre plus six equatorial nodes at 60° increments; the centre
    /// has zero distance and outer nodes use `radius` verbatim. This simplified
    /// seven-node map differs from the thirteen-point planar geometry catalogue.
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
