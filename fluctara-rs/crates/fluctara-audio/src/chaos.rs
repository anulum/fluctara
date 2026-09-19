// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Chaos Attractors

use serde::{Deserialize, Serialize};

/// Supported chaotic attractor types.
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "snake_case")]
pub enum AttractorType {
    Lorenz,
    Rossler,
    Chen,
    Sprott,
    Chua,
    Halvorsen,
    Thomas,
    Aizawa,
}

/// A point in 3D chaotic state space.
#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
pub struct ChaosPoint {
    pub x: f64,
    pub y: f64,
    pub z: f64,
}

impl ChaosPoint {
    pub fn new(x: f64, y: f64, z: f64) -> Self {
        Self { x, y, z }
    }
}

/// Engine for generating chaotic trajectories.
pub struct ChaosEngine {
    attractor_type: AttractorType,
    state: ChaosPoint,
    dt: f64,
}

impl ChaosEngine {
    pub fn new(attractor_type: AttractorType, dt: f64) -> Self {
        Self {
            attractor_type,
            state: ChaosPoint::new(1.0, 1.0, 1.0),
            dt,
        }
    }

    pub fn set_state(&mut self, state: ChaosPoint) {
        self.state = state;
    }

    /// Compute the derivative at the current state.
    #[inline(always)]
    fn derivatives(&self, p: ChaosPoint) -> ChaosPoint {
        match self.attractor_type {
            AttractorType::Lorenz => {
                let sigma = 10.0;
                let rho = 28.0;
                let beta = 8.0 / 3.0;
                ChaosPoint::new(
                    sigma * (p.y - p.x),
                    p.x * (rho - p.z) - p.y,
                    p.x * p.y - beta * p.z,
                )
            }
            AttractorType::Rossler => {
                let a = 0.2;
                let b = 0.2;
                let c = 5.7;
                ChaosPoint::new(-p.y - p.z, p.x + a * p.y, b + p.z * (p.x - c))
            }
            AttractorType::Chen => {
                let a = 35.0;
                let b = 3.0;
                let c = 28.0;
                ChaosPoint::new(
                    a * (p.y - p.x),
                    (c - a) * p.x - p.x * p.z + c * p.y,
                    p.x * p.y - b * p.z,
                )
            }
            AttractorType::Sprott => {
                let a = 2.07;
                let b = 1.79;
                ChaosPoint::new(
                    p.y + a * p.x * p.y + p.x * p.z,
                    1.0 - b * p.x * p.x + p.y * p.z,
                    p.x - p.x * p.x - p.y * p.y,
                )
            }
            AttractorType::Chua => {
                let alpha = 15.6;
                let beta = 28.0;
                let m0 = -1.143;
                let m1 = -0.714;
                let h = m1 * p.x + 0.5 * (m0 - m1) * ((p.x + 1.0).abs() - (p.x - 1.0).abs());
                ChaosPoint::new(alpha * (p.y - p.x - h), p.x - p.y + p.z, -beta * p.y)
            }
            AttractorType::Halvorsen => {
                let a = 1.89;
                ChaosPoint::new(
                    -a * p.x - 4.0 * p.y - 4.0 * p.z - p.y * p.y,
                    -a * p.y - 4.0 * p.z - 4.0 * p.x - p.z * p.z,
                    -a * p.z - 4.0 * p.x - 4.0 * p.y - p.x * p.x,
                )
            }
            AttractorType::Thomas => {
                let b = 0.208186;
                ChaosPoint::new(
                    p.y.sin() - b * p.x,
                    p.z.sin() - b * p.y,
                    p.x.sin() - b * p.z,
                )
            }
            AttractorType::Aizawa => {
                let a = 0.95;
                let b = 0.7;
                let c = 0.6;
                let d = 3.5;
                let e = 0.25;
                let f = 0.1;
                ChaosPoint::new(
                    (p.z - b) * p.x - d * p.y,
                    d * p.x + (p.z - b) * p.y,
                    c + a * p.z - p.z * p.z * p.z / 3.0 - (p.x * p.x + p.y * p.y) * (1.0 + e * p.z)
                        + f * p.z * p.x * p.x * p.x,
                )
            }
        }
    }

    /// Step the simulation using Runge-Kutta 4th order.
    #[inline(always)]
    pub fn step(&mut self) -> ChaosPoint {
        let h = self.dt;
        let p = self.state;

        let k1 = self.derivatives(p);

        let p2 = ChaosPoint::new(
            p.x + h * 0.5 * k1.x,
            p.y + h * 0.5 * k1.y,
            p.z + h * 0.5 * k1.z,
        );
        let k2 = self.derivatives(p2);

        let p3 = ChaosPoint::new(
            p.x + h * 0.5 * k2.x,
            p.y + h * 0.5 * k2.y,
            p.z + h * 0.5 * k2.z,
        );
        let k3 = self.derivatives(p3);

        let p4 = ChaosPoint::new(p.x + h * k3.x, p.y + h * k3.y, p.z + h * k3.z);
        let k4 = self.derivatives(p4);

        self.state.x += (h / 6.0) * (k1.x + 2.0 * k2.x + 2.0 * k3.x + k4.x);
        self.state.y += (h / 6.0) * (k1.y + 2.0 * k2.y + 2.0 * k3.y + k4.y);
        self.state.z += (h / 6.0) * (k1.z + 2.0 * k2.z + 2.0 * k3.z + k4.z);

        self.state
    }

    /// Advance the attractor by `n` steps and return each raw `0.5x + 0.3y + 0.2z` projection.
    ///
    /// Consecutive calls continue one trajectory, so a long signal can be read in blocks and
    /// normalised afterwards exactly as [`ChaosEngine::generate_modulation`] normalises it.
    pub fn raw_modulation(&mut self, n: usize) -> Vec<f64> {
        (0..n)
            .map(|_| {
                let p = self.step();
                0.5 * p.x + 0.3 * p.y + 0.2 * p.z
            })
            .collect()
    }

    /// Generate a normalized modulation signal.
    pub fn generate_modulation(&mut self, n: usize) -> Vec<f32> {
        let mut signal = Vec::with_capacity(n);
        let mut min_val = f64::MAX;
        let mut max_val = f64::MIN;
        let mut raw = Vec::with_capacity(n);

        for _ in 0..n {
            let p = self.step();
            let val = 0.5 * p.x + 0.3 * p.y + 0.2 * p.z;
            raw.push(val);
            if val < min_val {
                min_val = val;
            }
            if val > max_val {
                max_val = val;
            }
        }

        let range = max_val - min_val;
        if range > 1e-9 {
            for v in raw {
                signal.push((2.0 * (v - min_val) / range - 1.0) as f32);
            }
        } else {
            signal.resize(n, 0.0);
        }

        signal
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn raw_blocks_normalise_to_the_modulation() {
        let mut whole = ChaosEngine::new(AttractorType::Chen, 0.005);
        let expected = whole.generate_modulation(7_777);
        let mut blocks = ChaosEngine::new(AttractorType::Chen, 0.005);
        let mut raw = blocks.raw_modulation(4_000);
        raw.extend(blocks.raw_modulation(3_777));
        let min = raw.iter().copied().fold(f64::MAX, f64::min);
        let max = raw.iter().copied().fold(f64::MIN, f64::max);
        let normalised: Vec<f32> = raw
            .iter()
            .map(|v| (2.0 * (v - min) / (max - min) - 1.0) as f32)
            .collect();
        assert_eq!(expected, normalised);
    }
}
