// SPDX-License-Identifier: AGPL-3.0-or-later
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// Fluctara — Sacred Geometry (public brand: VIBRANA)

//! Sacred geometry pattern generation: 13-fold, flower of life, torus,
//! metatron cube, merkaba, sri yantra. Includes the audio→visual sync mapping (public brand: VIBRANA).

use std::f64::consts::PI;

const PHI: f64 = 1.618_033_988_749_895;
const THIRTEEN_FOLD_ANGLE: f64 = 2.0 * PI / 13.0;
const MAX_VISUAL_FREQ: f64 = 15.0;

/// 2D point.
#[derive(Debug, Clone, Copy)]
pub struct Point2D {
    pub x: f64,
    pub y: f64,
}

/// 3D point.
#[derive(Debug, Clone, Copy)]
pub struct Point3D {
    pub x: f64,
    pub y: f64,
    pub z: f64,
}

/// Circle definition.
#[derive(Debug, Clone, Copy)]
pub struct Circle {
    pub cx: f64,
    pub cy: f64,
    pub r: f64,
}

/// Audio→visual sync parameters (VIBRANA surface).
#[derive(Debug, Clone)]
pub struct VisualSyncResult {
    pub visual_frequency: f64,
    pub clamped: bool,
    pub field_strength: f64,
    pub rotation_speed: f64,
    pub pulse_rate: f64,
    pub particle_density: f64,
}

/// Map audio entrainment → visual parameters with photosensitivity safety clamping.
pub fn sync_with_entrainment(audio_freq: f64, coherence: f64) -> VisualSyncResult {
    let visual_freq = audio_freq.min(MAX_VISUAL_FREQ);
    VisualSyncResult {
        visual_frequency: visual_freq,
        clamped: audio_freq > MAX_VISUAL_FREQ,
        field_strength: 0.3 + 0.7 * coherence,
        rotation_speed: 0.5 + visual_freq / 30.0,
        pulse_rate: visual_freq,
        particle_density: 0.2 + 0.8 * coherence,
    }
}

/// 13-fold sacred geometry pattern.
pub fn thirteen_fold() -> Vec<Point2D> {
    (0..13)
        .map(|i| {
            let angle = i as f64 * THIRTEEN_FOLD_ANGLE;
            Point2D {
                x: angle.cos(),
                y: angle.sin(),
            }
        })
        .collect()
}

/// Flower of Life: centre circle + 6 surrounding.
pub fn flower_of_life() -> Vec<Circle> {
    let mut circles = vec![Circle {
        cx: 0.0,
        cy: 0.0,
        r: 1.0,
    }];
    for i in 0..6 {
        let angle = i as f64 * PI / 3.0;
        circles.push(Circle {
            cx: angle.cos(),
            cy: angle.sin(),
            r: 1.0,
        });
    }
    circles
}

/// Torus points (major_r=2, minor_r=1).
pub fn torus(n_major: usize, n_minor: usize) -> Vec<Point3D> {
    let mut points = Vec::with_capacity(n_major * n_minor);
    for i in 0..n_major {
        let theta = i as f64 * PI / (n_major as f64 / 2.0);
        for j in 0..n_minor {
            let phi_angle = j as f64 * PI / (n_minor as f64 / 2.0);
            let r = 2.0 + phi_angle.cos();
            points.push(Point3D {
                x: r * theta.cos(),
                y: r * theta.sin(),
                z: phi_angle.sin(),
            });
        }
    }
    points
}

/// Metatron's cube vertices.
pub fn metatron_cube() -> Vec<Point2D> {
    let mut verts = vec![Point2D { x: 0.0, y: 0.0 }];
    for ring_r in [1.0, 2.0] {
        for i in 0..6 {
            let angle = i as f64 * 2.0 * PI / 6.0;
            verts.push(Point2D {
                x: ring_r * angle.cos(),
                y: ring_r * angle.sin(),
            });
        }
    }
    verts
}

/// Merkaba (interlocking tetrahedra).
pub fn merkaba() -> (Vec<Point3D>, Vec<Point3D>) {
    let s = 1.0;
    let up = vec![
        Point3D {
            x: 0.0,
            y: s,
            z: 0.0,
        },
        Point3D {
            x: s * 0.866,
            y: -s * 0.5,
            z: 0.0,
        },
        Point3D {
            x: -s * 0.866,
            y: -s * 0.5,
            z: 0.0,
        },
    ];
    let down: Vec<Point3D> = up
        .iter()
        .map(|v| Point3D {
            x: -v.x,
            y: -v.y,
            z: v.z,
        })
        .collect();
    (up, down)
}

/// Sri Yantra triangles.
pub fn sri_yantra() -> Vec<(f64, f64, bool)> {
    (0..9)
        .map(|i| {
            let angle = i as f64 * 2.0 * PI / 9.0;
            let radius = 1.0 - i as f64 * 0.08;
            let up = i % 2 == 0;
            (angle, radius, up)
        })
        .collect()
}

/// Golden ratio spiral parameters.
pub fn golden_ratio() -> f64 {
    PHI
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_thirteen_fold_count() {
        assert_eq!(thirteen_fold().len(), 13);
    }

    #[test]
    fn test_flower_of_life_count() {
        assert_eq!(flower_of_life().len(), 7);
    }

    #[test]
    fn test_torus_points() {
        let pts = torus(36, 18);
        assert_eq!(pts.len(), 36 * 18);
    }

    #[test]
    fn test_metatron_vertices() {
        assert_eq!(metatron_cube().len(), 13);
    }

    #[test]
    fn test_merkaba_triangles() {
        let (up, down) = merkaba();
        assert_eq!(up.len(), 3);
        assert_eq!(down.len(), 3);
    }

    #[test]
    fn test_sri_yantra_count() {
        assert_eq!(sri_yantra().len(), 9);
    }

    #[test]
    fn test_sync_clamping() {
        let r = sync_with_entrainment(40.0, 0.8);
        assert!(r.clamped);
        assert!((r.visual_frequency - 15.0).abs() < 0.01);
    }

    #[test]
    fn test_sync_no_clamp() {
        let r = sync_with_entrainment(10.0, 0.5);
        assert!(!r.clamped);
        assert!((r.visual_frequency - 10.0).abs() < 0.01);
    }
}
