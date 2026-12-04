// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Chaos Attractors

//! Deterministic fixed-parameter attractors for sample-domain modulation.
//!
//! Time step and state are dimensionless simulation coordinates, not an audio
//! sample clock. Each attractor starts inside its chaotic basin from a
//! symmetry-breaking default state and enforces a per-attractor RK4 stability
//! ceiling ([`AttractorType::max_stable_dt`]) plus a runtime finite/bound
//! backstop ([`MAX_CHAOS_STATE_COORD`]) so integration never propagates `NaN`
//! or unbounded coordinates into audio output.

use serde::{Deserialize, Serialize};

/// Absolute coordinate ceiling (`1e6`) for the runtime divergence backstop.
///
/// Any attractor step that produces a non-finite coordinate or exceeds this
/// magnitude on any axis is treated as diverged; fail-closed APIs return an
/// error and infallible APIs latch divergence and reset to the attractor's
/// symmetry-breaking default state.
pub const MAX_CHAOS_STATE_COORD: f64 = 1.0e6;

/// Supported chaotic attractor types.
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum AttractorType {
    /// Lorenz equations with sigma=10, rho=28 and beta=8/3.
    Lorenz,
    /// Rössler equations with a=b=0.2 and c=5.7.
    Rossler,
    /// Chen equations with a=35, b=3 and c=28.
    Chen,
    /// Implemented Sprott polynomial system with a=2.07 and b=1.79.
    Sprott,
    /// Chua piecewise-linear system with alpha=15.6 and beta=28.
    Chua,
    /// Cyclic Halvorsen system with a=1.89.
    Halvorsen,
    /// Thomas cyclic sine system with damping 0.208186.
    Thomas,
    /// Aizawa system with the fixed coefficients used by this kernel.
    Aizawa,
}

impl AttractorType {
    /// Return all eight supported attractors in canonical order.
    #[must_use]
    pub const fn all() -> [Self; 8] {
        [
            Self::Lorenz,
            Self::Rossler,
            Self::Chen,
            Self::Sprott,
            Self::Chua,
            Self::Halvorsen,
            Self::Thomas,
            Self::Aizawa,
        ]
    }

    /// Return the canonical snake-case identifier of this attractor.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Lorenz => "lorenz",
            Self::Rossler => "rossler",
            Self::Chen => "chen",
            Self::Sprott => "sprott",
            Self::Chua => "chua",
            Self::Halvorsen => "halvorsen",
            Self::Thomas => "thomas",
            Self::Aizawa => "aizawa",
        }
    }

    /// Return the symmetry-breaking in-basin default initial state for this attractor.
    ///
    /// Cyclic systems (`Halvorsen`, `Thomas`) lie on a 1D invariant diagonal when
    /// initialised at `(1, 1, 1)`, decaying to silence or freezing at a fixed point,
    /// and `Chua` diverges outside its double-scroll basin from `(1, 1, 1)`. These
    /// defaults place every attractor cleanly inside its bounded chaotic basin.
    #[must_use]
    pub const fn default_initial_state(self) -> ChaosPoint {
        match self {
            Self::Lorenz => ChaosPoint::new(1.0, 1.0, 1.0),
            Self::Rossler => ChaosPoint::new(1.0, 1.0, 1.0),
            Self::Chen => ChaosPoint::new(1.0, 1.0, 1.0),
            Self::Sprott => ChaosPoint::new(0.63, 0.47, -0.54),
            Self::Chua => ChaosPoint::new(0.7, 0.0, 0.0),
            Self::Halvorsen => ChaosPoint::new(-1.48, -1.51, 2.04),
            Self::Thomas => ChaosPoint::new(1.1, 1.1, -0.01),
            Self::Aizawa => ChaosPoint::new(0.1, 0.0, 0.0),
        }
    }

    /// Return the documented maximum stable RK4 integration step `dt` for this attractor.
    ///
    /// Each ceiling leaves at least a 2× margin below empirical RK4 blow-up onset on
    /// the attractor's default trajectory while retaining all standard modulation steps.
    #[must_use]
    pub const fn max_stable_dt(self) -> f64 {
        match self {
            Self::Lorenz => 0.05,
            Self::Rossler => 0.10,
            Self::Chen => 0.025,
            Self::Sprott => 0.20,
            Self::Chua => 0.25,
            Self::Halvorsen => 0.08,
            Self::Thomas => 0.25,
            Self::Aizawa => 0.25,
        }
    }
}

/// A point in 3D chaotic state space.
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq)]
pub struct ChaosPoint {
    /// Dimensionless first state coordinate.
    pub x: f64,
    /// Dimensionless second state coordinate.
    pub y: f64,
    /// Dimensionless third state coordinate.
    pub z: f64,
}

impl ChaosPoint {
    /// Construct a 3D state coordinate triple.
    #[must_use]
    pub const fn new(x: f64, y: f64, z: f64) -> Self {
        Self { x, y, z }
    }

    /// Return `true` when all three coordinates are finite and within [`MAX_CHAOS_STATE_COORD`].
    #[must_use]
    pub fn is_bounded_finite(self) -> bool {
        self.x.is_finite()
            && self.y.is_finite()
            && self.z.is_finite()
            && self.x.abs() <= MAX_CHAOS_STATE_COORD
            && self.y.abs() <= MAX_CHAOS_STATE_COORD
            && self.z.abs() <= MAX_CHAOS_STATE_COORD
    }
}

/// Engine for generating chaotic trajectories.
pub struct ChaosEngine {
    attractor_type: AttractorType,
    state: ChaosPoint,
    dt: f64,
    diverged: bool,
}

impl ChaosEngine {
    #[inline]
    fn is_valid_dt(attractor_type: AttractorType, dt: f64) -> bool {
        dt.is_finite() && dt > 0.0 && dt <= attractor_type.max_stable_dt()
    }

    fn divergence_message(attractor_type: AttractorType, dt: f64) -> String {
        format!(
            "the {} attractor diverges at dt={}; use a smaller step",
            attractor_type.as_str(),
            dt
        )
    }

    /// Construct at the attractor's symmetry-breaking default initial state, refusing
    /// non-positive, non-finite or over-ceiling integration steps.
    ///
    /// # Errors
    ///
    /// Returns an authored refusal message if `dt` is non-finite, non-positive or
    /// exceeds [`AttractorType::max_stable_dt`].
    pub fn try_new(attractor_type: AttractorType, dt: f64) -> Result<Self, String> {
        if !Self::is_valid_dt(attractor_type, dt) {
            return Err(Self::divergence_message(attractor_type, dt));
        }
        Ok(Self {
            attractor_type,
            state: attractor_type.default_initial_state(),
            dt,
            diverged: false,
        })
    }

    /// Construct at the attractor's symmetry-breaking default initial state with step `dt`.
    ///
    /// When `dt` is non-finite, non-positive or exceeds [`AttractorType::max_stable_dt`],
    /// the engine latches [`Self::has_diverged`] immediately so infallible callers receive
    /// finite fallback values rather than `NaN` or unbounded trajectories. Prefer
    /// [`Self::try_new`] when step validation should fail closed with an error.
    #[must_use]
    pub fn new(attractor_type: AttractorType, dt: f64) -> Self {
        let valid = Self::is_valid_dt(attractor_type, dt);
        Self {
            attractor_type,
            state: attractor_type.default_initial_state(),
            dt,
            diverged: !valid,
        }
    }

    /// Return `true` if `dt` exceeded the attractor stability ceiling or the runtime
    /// finite/bound backstop tripped.
    #[must_use]
    pub const fn has_diverged(&self) -> bool {
        self.diverged
    }

    /// Return the current 3D state coordinate.
    #[must_use]
    pub const fn state(&self) -> ChaosPoint {
        self.state
    }

    /// Replace the trajectory state without changing system or step.
    ///
    /// A non-finite or out-of-bound coordinate (exceeding [`MAX_CHAOS_STATE_COORD`])
    /// latches [`Self::has_diverged`] and resets the state to the attractor default so
    /// non-finite values are never retained.
    pub fn set_state(&mut self, state: ChaosPoint) {
        if state.is_bounded_finite() {
            self.state = state;
            self.diverged = !Self::is_valid_dt(self.attractor_type, self.dt);
        } else {
            self.state = self.attractor_type.default_initial_state();
            self.diverged = true;
        }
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

    /// Advance one RK4 step with fail-closed divergence detection.
    ///
    /// # Errors
    ///
    /// Returns an authored divergence message when the step ceiling was exceeded
    /// or the resulting state leaves the finite [`MAX_CHAOS_STATE_COORD`] bound,
    /// latching [`Self::has_diverged`] and restoring the attractor default state.
    #[inline(always)]
    pub fn try_step(&mut self) -> Result<ChaosPoint, String> {
        if self.diverged || !self.state.is_bounded_finite() {
            self.diverged = true;
            self.state = self.attractor_type.default_initial_state();
            return Err(Self::divergence_message(self.attractor_type, self.dt));
        }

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

        let next = ChaosPoint::new(
            p.x + (h / 6.0) * (k1.x + 2.0 * k2.x + 2.0 * k3.x + k4.x),
            p.y + (h / 6.0) * (k1.y + 2.0 * k2.y + 2.0 * k3.y + k4.y),
            p.z + (h / 6.0) * (k1.z + 2.0 * k2.z + 2.0 * k3.z + k4.z),
        );

        if !next.is_bounded_finite() {
            self.diverged = true;
            self.state = self.attractor_type.default_initial_state();
            return Err(Self::divergence_message(self.attractor_type, self.dt));
        }

        self.state = next;
        Ok(self.state)
    }

    /// Step the simulation using Runge-Kutta 4th order.
    ///
    /// If the engine has diverged or the step leaves the finite
    /// [`MAX_CHAOS_STATE_COORD`] bound, divergence is latched and the finite
    /// default state is returned rather than `NaN` or `Inf`.
    #[inline(always)]
    pub fn step(&mut self) -> ChaosPoint {
        match self.try_step() {
            Ok(p) => p,
            Err(_) => self.state,
        }
    }

    /// Advance the attractor by `n` steps and return each raw `0.5x + 0.3y + 0.2z` projection,
    /// failing closed on divergence.
    ///
    /// # Errors
    ///
    /// Returns an authored divergence message if `dt` exceeds the stability ceiling or any
    /// step exceeds [`MAX_CHAOS_STATE_COORD`] or becomes non-finite.
    pub fn try_raw_modulation(&mut self, n: usize) -> Result<Vec<f64>, String> {
        let mut out = Vec::with_capacity(n);
        for _ in 0..n {
            let p = self.try_step()?;
            let val = 0.5 * p.x + 0.3 * p.y + 0.2 * p.z;
            if !val.is_finite() {
                self.diverged = true;
                self.state = self.attractor_type.default_initial_state();
                return Err(Self::divergence_message(self.attractor_type, self.dt));
            }
            out.push(val);
        }
        Ok(out)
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

    /// Advance `n` steps and min/max-normalise that call's projection to `[-1, 1]`.
    ///
    /// Ranges no greater than `1e-9` produce zeros; zero length returns an empty
    /// vector. State persists, but normalisation is local to this call. To join
    /// chunks with identical scaling, use [`Self::raw_modulation`] and normalise
    /// the combined projection once. Diverged or non-finite trajectories fail
    /// closed to finite zeros rather than propagating `NaN` or `Inf`.
    pub fn generate_modulation(&mut self, n: usize) -> Vec<f32> {
        if n == 0 {
            return Vec::new();
        }
        if self.diverged {
            return vec![0.0; n];
        }

        let mut min_val = f64::INFINITY;
        let mut max_val = f64::NEG_INFINITY;
        let mut raw = Vec::with_capacity(n);

        for _ in 0..n {
            let Ok(p) = self.try_step() else {
                return vec![0.0; n];
            };
            let val = 0.5 * p.x + 0.3 * p.y + 0.2 * p.z;
            if !val.is_finite() {
                self.diverged = true;
                self.state = self.attractor_type.default_initial_state();
                return vec![0.0; n];
            }
            raw.push(val);
            if val < min_val {
                min_val = val;
            }
            if val > max_val {
                max_val = val;
            }
        }

        let range = max_val - min_val;
        let mut signal = Vec::with_capacity(n);
        if range.is_finite() && range > 1e-9 {
            for v in raw {
                let norm = 2.0 * (v - min_val) / range - 1.0;
                signal.push(if norm.is_finite() { norm as f32 } else { 0.0 });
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

    #[test]
    fn all_default_attractors_are_bounded_and_non_degenerate() {
        for attractor in AttractorType::all() {
            let mut engine =
                ChaosEngine::try_new(attractor, 0.01).expect("dt=0.01 is within stability ceiling");
            let vals = engine
                .try_raw_modulation(4_000)
                .expect("default basin trajectory must stay bounded and finite");
            assert!(
                !engine.has_diverged(),
                "{:?} unexpectedly diverged",
                attractor
            );

            let max_abs = vals.iter().fold(0.0_f64, |acc, &v| {
                assert!(v.is_finite(), "{:?} produced non-finite value", attractor);
                acc.max(v.abs())
            });
            assert!(
                max_abs < 100.0,
                "{:?} default trajectory exceeded bound: max_abs={max_abs}",
                attractor
            );

            let tail = &vals[2_000..];
            let mean = tail.iter().sum::<f64>() / (tail.len() as f64);
            let variance =
                tail.iter().map(|&v| (v - mean) * (v - mean)).sum::<f64>() / (tail.len() as f64);
            assert!(
                variance > 0.01,
                "{:?} default trajectory decayed/froze: tail variance={variance}",
                attractor
            );
        }
    }

    #[test]
    fn dt_stability_ceilings_refuse_excessive_and_invalid_steps() {
        for attractor in AttractorType::all() {
            let limit = attractor.max_stable_dt();
            assert!(ChaosEngine::try_new(attractor, limit).is_ok());

            let over = limit * 1.1;
            let err = ChaosEngine::try_new(attractor, over)
                .err()
                .expect("over-ceiling dt must be refused");
            assert!(
                err.contains(&format!(
                    "the {} attractor diverges at dt=",
                    attractor.as_str()
                )),
                "unexpected message: {err}"
            );

            for bad_dt in [0.0, -0.01, f64::NAN, f64::INFINITY] {
                assert!(ChaosEngine::try_new(attractor, bad_dt).is_err());
            }
        }

        let chen_err = ChaosEngine::try_new(AttractorType::Chen, 0.1)
            .err()
            .expect("chen at dt=0.1 must be refused");
        assert!(chen_err.contains("the chen attractor diverges at dt=0.1"));
    }

    #[test]
    fn generate_modulation_and_step_never_emit_nan_on_divergence() {
        let mut over = ChaosEngine::new(AttractorType::Chen, 0.1);
        assert!(over.has_diverged());
        let mod_over = over.generate_modulation(256);
        assert_eq!(mod_over.len(), 256);
        assert!(mod_over.iter().all(|&v| v == 0.0 && v.is_finite()));

        // Valid dt but extreme caller-supplied state triggers runtime finite/bound backstop.
        let mut wild = ChaosEngine::try_new(AttractorType::Chen, 0.01).expect("valid dt");
        wild.set_state(ChaosPoint::new(1.0e5, 1.0e5, 1.0e5));
        let err = wild
            .try_raw_modulation(128)
            .expect_err("extreme initial state must trip divergence backstop");
        assert!(err.contains("the chen attractor diverges at dt=0.01"));
        assert!(wild.has_diverged());
        assert!(wild.state().is_bounded_finite());

        let mut wild_mod = ChaosEngine::try_new(AttractorType::Chen, 0.01).expect("valid dt");
        wild_mod.set_state(ChaosPoint::new(1.0e5, 1.0e5, 1.0e5));
        let out = wild_mod.generate_modulation(128);
        assert_eq!(out.len(), 128);
        assert!(out.iter().all(|&v| v.is_finite()));

        // NaN injected via set_state latches divergence and restores finite default.
        let mut nan_engine = ChaosEngine::try_new(AttractorType::Lorenz, 0.01).expect("valid dt");
        nan_engine.set_state(ChaosPoint::new(f64::NAN, 1.0, 1.0));
        assert!(nan_engine.has_diverged());
        assert!(nan_engine.state().is_bounded_finite());
        let p = nan_engine.step();
        assert!(p.is_bounded_finite());
    }
}
