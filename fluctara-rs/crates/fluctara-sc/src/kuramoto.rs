// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Stochastic SCPN (Kuramoto) Engine

use crate::bipolar::{Bitstream, StochasticError, NONZERO_DEFAULT_SEED};

/// Derive an independent non-zero stream seed via SplitMix64 mixing so
/// consecutive bitstreams and MUX select masks never walk shifted overlapping
/// xorshift64 trajectories.
#[inline]
fn derive_stream_seed(state: &mut u64) -> u64 {
    *state = state.wrapping_add(0x9E37_79B9_7F4A_7C15);
    let mut z = *state;
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
    z ^= z >> 31;
    if z == 0 {
        NONZERO_DEFAULT_SEED
    } else {
        z
    }
}

/// A Kuramoto oscillator population integrated through stochastic bitstreams.
///
/// Bipolar stochastic bitstreams represent values within the closed interval
/// `[-1.0, 1.0]`. When every off-diagonal coupling weight satisfies
/// `|K_ij| <= 1.0`, the weights are encoded directly (`coupling_scale = 1.0`).
/// When any off-diagonal weight exceeds `1.0` in magnitude, [`Self::try_step`]
/// (and [`Self::step`]) rescales every off-diagonal weight by
/// `coupling_scale = max_{i != j} |K_ij| > 1.0` so each encoded stream lies
/// within the closed interval `[-1.0, 1.0]` without silent clamping, multiplies
/// the decoded coupling sum back by `coupling_scale`, and records that exact
/// factor in [`Self::last_coupling_scale`]. Because the decoded sum is
/// multiplied back by `coupling_scale`, decoded coupling approximation noise
/// scales proportionally with `coupling_scale` (increase `bit_len` to hold
/// absolute phase noise constant at high `|K_ij|`). Non-finite or non-positive
/// `dt`, non-finite `phases` or `omegas`, non-finite couplings, or mismatched
/// vector/matrix dimensions are refused by [`Self::try_step`] before any work
/// without mutating [`Self::phases`].
///
/// The struct holds model parameters only — it acquires nothing, calibrates
/// nothing, and its agreement with a deterministic Kuramoto integrator is a
/// statement about arithmetic, not about a biological population.
pub struct StochasticSCPN {
    /// How many oscillators the vectors below are expected to describe.
    pub num_oscillators: usize,
    /// Bitstream length used for every encoded value in a step. This is the
    /// accuracy control: the coupling term is decoded from streams of this
    /// length, so a short one integrates noise.
    pub bit_len: usize,
    /// Phase per oscillator, in radians. [`Self::step`] wraps with a remainder
    /// rather than a modulus, so a phase that integrates negative stays in
    /// `(-2π, 0]` instead of folding into `[0, 2π)`.
    pub phases: Vec<f64>,
    /// Natural angular frequency per oscillator, in radians per unit of `dt`.
    pub omegas: Vec<f64>,
    /// Coupling weight from oscillator `j` to oscillator `i` at
    /// `coupling_matrix[i][j]`. The diagonal is skipped during a step and its
    /// contents are therefore never read. Off-diagonal weights outside
    /// `[-1.0, 1.0]` are automatically rescaled by `max |K_ij|` and restored on
    /// decode, with the applied factor exposed via [`Self::last_coupling_scale`].
    pub coupling_matrix: Vec<Vec<f64>>,
    /// Integration step, in the time unit `omegas` is expressed against. The
    /// integrator is explicit Euler, so this is the whole of the accuracy
    /// budget the deterministic side of the calculation has.
    pub dt: f64,
    rng_state: Option<u64>,
    last_coupling_scale: f64,
}

impl StochasticSCPN {
    /// Build a population of `num_oscillators` with placeholder dynamics.
    ///
    /// Phases start at zero, every natural frequency at `10.0`, and every
    /// coupling weight at `0.5` including the diagonal that is never read. Those
    /// are defaults chosen to make the struct constructible, not a calibrated
    /// or physically motivated configuration: a caller integrating this without
    /// first replacing `omegas` and `coupling_matrix` is integrating a
    /// fully synchronised population by accident. This constructor is infallible
    /// for backwards compatibility; non-finite or non-positive `dt` is refused
    /// by [`Self::try_step`] (and panics in [`Self::step`]). Use
    /// [`Self::new_seeded`] for immediate `dt` and seed validation.
    pub fn new(num_oscillators: usize, bit_len: usize, dt: f64) -> Self {
        Self {
            num_oscillators,
            bit_len,
            phases: vec![0.0; num_oscillators],
            omegas: vec![10.0; num_oscillators],
            coupling_matrix: vec![vec![0.5; num_oscillators]; num_oscillators],
            dt,
            rng_state: None,
            last_coupling_scale: 1.0,
        }
    }

    /// Build a deterministic seeded population of `num_oscillators`.
    ///
    /// # Errors
    ///
    /// - [`StochasticError::ZeroSeed`] if `seed == 0` because xorshift64
    ///   locks permanently on a zero state.
    /// - [`StochasticError::InvalidTimeStep`] if `dt` is non-finite or `<= 0.0`.
    pub fn new_seeded(
        num_oscillators: usize,
        bit_len: usize,
        dt: f64,
        seed: u64,
    ) -> Result<Self, StochasticError> {
        if seed == 0 {
            return Err(StochasticError::ZeroSeed);
        }
        if !dt.is_finite() || dt <= 0.0 {
            return Err(StochasticError::InvalidTimeStep(dt));
        }
        let mut scpn = Self::new(num_oscillators, bit_len, dt);
        scpn.rng_state = Some(seed);
        Ok(scpn)
    }

    /// Return the explicit coupling rescale factor (`>= 1.0`) applied on the most recent step.
    ///
    /// Equals `1.0` when all off-diagonal coupling weights lie within the
    /// native bipolar range `[-1.0, 1.0]`, and `max_{i != j} |K_ij|` whenever
    /// any off-diagonal coupling exceeds unit magnitude.
    #[must_use]
    pub fn last_coupling_scale(&self) -> f64 {
        self.last_coupling_scale
    }

    /// Inspect the off-diagonal coupling matrix and return the explicit rescale factor `>= 1.0`.
    ///
    /// # Errors
    ///
    /// - [`StochasticError::DimensionMismatch`] if any vector/matrix dimension disagrees with `num_oscillators`.
    /// - [`StochasticError::NonFiniteCoupling`] if any off-diagonal coupling is `NaN` or infinite.
    pub fn coupling_scale(&self) -> Result<f64, StochasticError> {
        let n = self.num_oscillators;
        if self.phases.len() != n
            || self.omegas.len() != n
            || self.coupling_matrix.len() != n
            || self.coupling_matrix.iter().any(|row| row.len() != n)
        {
            return Err(StochasticError::DimensionMismatch);
        }
        let mut max_abs = 0.0_f64;
        for i in 0..n {
            for j in 0..n {
                if i == j {
                    continue;
                }
                let k = self.coupling_matrix[i][j];
                if !k.is_finite() {
                    return Err(StochasticError::NonFiniteCoupling(k));
                }
                max_abs = max_abs.max(k.abs());
            }
        }
        Ok(if max_abs > 1.0 { max_abs } else { 1.0 })
    }

    fn encode_bipolar(&mut self, value: f64) -> Result<Bitstream, StochasticError> {
        if let Some(ref mut state) = self.rng_state {
            let stream_seed = derive_stream_seed(state);
            Bitstream::from_f64_seeded(value, self.bit_len, stream_seed)
        } else {
            Bitstream::try_from_f64(value, self.bit_len)
        }
    }

    fn mux_add(&mut self, a: &Bitstream, b: &Bitstream) -> Result<Bitstream, StochasticError> {
        if let Some(ref mut state) = self.rng_state {
            let mux_seed = derive_stream_seed(state);
            a.add_scaled_seeded(b, mux_seed)
        } else {
            Ok(a.add_scaled(b))
        }
    }

    /// Perform one validated explicit Euler step, returning the applied coupling scale factor `>= 1.0`.
    ///
    /// Off-diagonal coupling weights `K_ij` are divided by `coupling_scale` so
    /// every bipolar stream lies within the closed interval `[-1.0, 1.0]`
    /// (never silently clamped); the decoded balanced-MUX sum is then
    /// multiplied back by `coupling_scale` before advancing phases (so decoded
    /// coupling approximation noise scales proportionally with
    /// `coupling_scale`). All state vectors, `dt`, dimensions, and off-diagonal
    /// couplings are validated before any work; on error, `self.phases`,
    /// `self.last_coupling_scale`, and the internal PRNG state are left
    /// untouched.
    ///
    /// # Errors
    ///
    /// - [`StochasticError::InvalidTimeStep`] if `dt` is non-finite or `<= 0.0`.
    /// - [`StochasticError::DimensionMismatch`] if `phases`, `omegas`, or `coupling_matrix`
    ///   disagree with `num_oscillators`.
    /// - [`StochasticError::NonFiniteState`] if any entry of `phases` or `omegas` is non-finite.
    /// - [`StochasticError::NonFiniteCoupling`] if any off-diagonal coupling weight is non-finite.
    pub fn try_step(&mut self) -> Result<f64, StochasticError> {
        if !self.dt.is_finite() || self.dt <= 0.0 {
            return Err(StochasticError::InvalidTimeStep(self.dt));
        }
        let coupling_scale = self.coupling_scale()?;
        for &p in &self.phases {
            if !p.is_finite() {
                return Err(StochasticError::NonFiniteState {
                    name: "phases",
                    value: p,
                });
            }
        }
        for &w in &self.omegas {
            if !w.is_finite() {
                return Err(StochasticError::NonFiniteState {
                    name: "omegas",
                    value: w,
                });
            }
        }
        let n = self.num_oscillators;
        let mut new_phases = self.phases.clone();

        for (i, next_phase) in new_phases.iter_mut().enumerate().take(n) {
            // 1–2. Encode each rescaled coupling product (K_ij / scale) * sin(θ_j − θ_i).
            let mut layer: Vec<Bitstream> = Vec::with_capacity(n.saturating_sub(1));
            for j in 0..n {
                if j == i {
                    continue;
                }
                let sin_diff = (self.phases[j] - self.phases[i]).sin();
                let sin_stream = self.encode_bipolar(sin_diff)?;
                let scaled_weight = (self.coupling_matrix[i][j] / coupling_scale).clamp(-1.0, 1.0);
                let weight_stream = self.encode_bipolar(scaled_weight)?;
                layer.push(weight_stream.mul(&sin_stream));
            }

            // 3. Balanced MUX tree: pad to a power of two, then halve pairwise. A lone
            //    oscillator has no neighbours and no coupling (no zero stream's noise).
            let decoded_sum = if layer.is_empty() {
                0.0
            } else {
                let leaves = layer.len().next_power_of_two();
                while layer.len() < leaves {
                    layer.push(self.encode_bipolar(0.0)?);
                }
                while layer.len() > 1 {
                    let mut next_layer = Vec::with_capacity(layer.len() / 2);
                    for pair in layer.as_chunks::<2>().0 {
                        next_layer.push(self.mux_add(&pair[0], &pair[1])?);
                    }
                    layer = next_layer;
                }
                layer[0].to_f64() * (leaves as f64) * coupling_scale
            };

            *next_phase = (self.phases[i] + self.dt * (self.omegas[i] + decoded_sum / n as f64))
                % std::f64::consts::TAU;
        }

        self.phases = new_phases;
        self.last_coupling_scale = coupling_scale;
        Ok(coupling_scale)
    }

    /// Perform one explicit Euler step with the coupling sum computed in stochastic logic.
    ///
    /// Delegates to [`Self::try_step`], applying explicit rescaling whenever any
    /// off-diagonal `|K_ij| > 1.0` so supercritical couplings are never silently
    /// clamped. Callers that want non-panicking validation should call
    /// [`Self::try_step`] directly.
    ///
    /// # Panics
    ///
    /// Panics if [`Self::try_step`] returns an error:
    /// - `dt` is non-finite or non-positive (`<= 0.0`);
    /// - `phases`, `omegas`, or `coupling_matrix` dimensions disagree with `num_oscillators`;
    /// - any entry in `phases` or `omegas` is non-finite; or
    /// - any off-diagonal entry in `coupling_matrix` is non-finite.
    pub fn step(&mut self) {
        self.try_step().expect(
            "StochasticSCPN state must have positive finite dt, matching dimensions, and finite phases, omegas, and couplings",
        );
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Oscillator 0's phase change over one step with ω = 0, dt = 1: Σ/N.
    fn coupling_step(phases: &[f64]) -> f64 {
        let mut scpn = StochasticSCPN::new(phases.len(), 1 << 16, 1.0);
        scpn.omegas = vec![0.0; phases.len()];
        scpn.phases = phases.to_vec();
        scpn.step();
        scpn.phases[0] - phases[0]
    }

    #[test]
    fn every_neighbour_counts_equally_in_the_coupling_sum() {
        // Neighbours 1–7 pull with sin = 0.9, neighbours 8–15 not at all:
        // Σ K·sin = 0.5·0.9·7 = 3.15. The MUX chain weighted neighbour 1 by 2^-15
        // and 15 by 1/2, so it read the zeros at the end and left about 0.
        let mut phases = vec![0.0; 16];
        for phase in &mut phases[1..8] {
            *phase = 0.9f64.asin();
        }
        let estimate = coupling_step(&phases) * 16.0;
        assert!((estimate - 3.15).abs() < 0.35, "estimate {estimate}");

        // The same pulls placed last give the same sum (order independence).
        let mut reversed = vec![0.0; 16];
        for phase in &mut reversed[9..16] {
            *phase = 0.9f64.asin();
        }
        let reversed_estimate = coupling_step(&reversed) * 16.0;
        assert!(
            (reversed_estimate - estimate).abs() < 0.5,
            "{reversed_estimate} vs {estimate}"
        );
    }

    #[test]
    fn a_single_oscillator_has_no_coupling() {
        let mut scpn = StochasticSCPN::new(1, 1 << 10, 0.1);
        let scale = scpn.try_step().expect("valid single oscillator");
        assert_eq!(scale, 1.0);
        assert_eq!(scpn.last_coupling_scale(), 1.0);
        assert!((scpn.phases[0] - 1.0).abs() < 1e-12);
    }

    #[test]
    fn zero_seed_is_refused_and_seeded_runs_are_reproducible() {
        assert!(matches!(
            StochasticSCPN::new_seeded(4, 1024, 0.01, 0),
            Err(StochasticError::ZeroSeed)
        ));
        let mut a = StochasticSCPN::new_seeded(4, 4096, 0.05, 0xDEAD_BEEF).expect("valid seed");
        let mut b = StochasticSCPN::new_seeded(4, 4096, 0.05, 0xDEAD_BEEF).expect("valid seed");
        a.phases = vec![0.0, 0.5, 1.0, 1.5];
        b.phases = vec![0.0, 0.5, 1.0, 1.5];
        a.try_step().expect("step a");
        b.try_step().expect("step b");
        assert_eq!(a.phases, b.phases);
        assert_eq!(a.last_coupling_scale(), 1.0);
    }

    #[test]
    fn supercritical_coupling_rescales_without_silent_clamping_and_reports_factor() {
        // K = 4.0 across 4 oscillators where oscillators 1..4 sit at sin(theta) = 0.5:
        // exact coupling sum = 3 * 4.0 * 0.5 = 6.0 -> delta_theta_0 = dt * (6.0 / 4) = 0.15.
        // Silent clamping to K = 1.0 would yield only 0.0375 (4x too small!).
        let mut scpn = StochasticSCPN::new_seeded(4, 1 << 16, 0.1, 20261125).expect("valid seed");
        scpn.omegas = vec![0.0; 4];
        scpn.phases = vec![0.0, 0.5_f64.asin(), 0.5_f64.asin(), 0.5_f64.asin()];
        scpn.coupling_matrix = vec![vec![4.0; 4]; 4];

        let scale = scpn.try_step().expect("rescaled supercritical step");
        assert_eq!(scale, 4.0);
        assert_eq!(scpn.last_coupling_scale(), 4.0);
        assert!(
            (scpn.phases[0] - 0.15).abs() < 0.015,
            "expected ~0.15 with K=4.0 rescaling, got {} (silent clamp yields ~0.0375)",
            scpn.phases[0]
        );

        // Negative supercritical couplings (-3.5) also rescale accurately and report 3.5.
        let mut rep = StochasticSCPN::new_seeded(4, 1 << 16, 0.1, 20261126).expect("valid seed");
        rep.omegas = vec![0.0; 4];
        rep.phases = vec![0.0, 0.5_f64.asin(), 0.5_f64.asin(), 0.5_f64.asin()];
        rep.coupling_matrix = vec![vec![-3.5; 4]; 4];
        let neg_scale = rep.try_step().expect("rescaled negative step");
        assert_eq!(neg_scale, 3.5);
        assert_eq!(rep.last_coupling_scale(), 3.5);
        // exact delta = 0.1 * (3 * -3.5 * 0.5 / 4) = -0.13125
        assert!(
            (rep.phases[0] - (-0.13125)).abs() < 0.015,
            "expected ~-0.13125, got {}",
            rep.phases[0]
        );
    }

    #[test]
    fn non_finite_coupling_and_dimension_mismatch_refuse_without_mutating_phases() {
        let mut scpn = StochasticSCPN::new_seeded(3, 1024, 0.01, 99).expect("valid seed");
        scpn.phases = vec![0.1, 0.2, 0.3];
        scpn.coupling_matrix[0][1] = f64::NAN;
        assert!(matches!(
            scpn.try_step(),
            Err(StochasticError::NonFiniteCoupling(_))
        ));
        assert_eq!(scpn.phases, vec![0.1, 0.2, 0.3]);

        scpn.coupling_matrix[0][1] = f64::INFINITY;
        assert!(matches!(
            scpn.try_step(),
            Err(StochasticError::NonFiniteCoupling(_))
        ));

        scpn.coupling_matrix = vec![vec![0.5; 2]; 3];
        assert_eq!(scpn.try_step(), Err(StochasticError::DimensionMismatch));
        assert_eq!(scpn.phases, vec![0.1, 0.2, 0.3]);
    }

    #[test]
    fn non_finite_state_and_invalid_dt_refuse_before_mutating_phases() {
        for bad_dt in [0.0, -0.01, f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            assert!(matches!(
                StochasticSCPN::new_seeded(3, 1024, bad_dt, 99),
                Err(StochasticError::InvalidTimeStep(_))
            ));
        }

        // Non-finite omegas must fail on the FIRST try_step with NonFiniteState
        // and leave phases and last_coupling_scale untouched.
        let mut scpn = StochasticSCPN::new_seeded(3, 1024, 0.01, 99).expect("valid seed");
        scpn.phases = vec![0.1, 0.2, 0.3];
        scpn.omegas = vec![f64::NAN, 10.0, 10.0];
        assert!(matches!(
            scpn.try_step(),
            Err(StochasticError::NonFiniteState { name: "omegas", .. })
        ));
        assert_eq!(scpn.phases, vec![0.1, 0.2, 0.3]);
        assert_eq!(scpn.last_coupling_scale(), 1.0);

        // Non-finite phase fails with NonFiniteState naming "phases", leaving phases intact.
        scpn.omegas = vec![10.0, 10.0, 10.0];
        scpn.phases = vec![0.1, f64::INFINITY, 0.3];
        assert!(matches!(
            scpn.try_step(),
            Err(StochasticError::NonFiniteState { name: "phases", .. })
        ));
        assert_eq!(scpn.phases[0], 0.1);
        assert!(scpn.phases[1].is_infinite());
        assert_eq!(scpn.phases[2], 0.3);

        // Mutated non-finite or non-positive dt refuses before stepping.
        scpn.phases = vec![0.1, 0.2, 0.3];
        for bad_dt in [0.0, -0.05, f64::NAN, f64::INFINITY] {
            scpn.dt = bad_dt;
            assert!(matches!(
                scpn.try_step(),
                Err(StochasticError::InvalidTimeStep(_))
            ));
            assert_eq!(scpn.phases, vec![0.1, 0.2, 0.3]);
        }
    }

    #[test]
    fn consecutive_seeded_bitstreams_are_uncorrelated_across_lags() {
        // Without SplitMix64 mixing, consecutive encode_bipolar calls drew consecutive
        // xorshift64 states s_1, s_2 = F(s_1) as stream seeds, causing stream B's bit k
        // to compare the EXACT SAME xorshift64 word as stream A's bit k+1 (100% lag-1
        // correlation across 4095/4095 bits!).
        let bit_len = 4096;
        let mut scpn = StochasticSCPN::new_seeded(2, bit_len, 0.01, 0xCAFE_BABE_1234_5678)
            .expect("valid seed");
        let a = scpn.encode_bipolar(0.0).expect("stream a");
        let b = scpn.encode_bipolar(0.0).expect("stream b");
        let bit =
            |bs: &Bitstream, idx: usize| -> bool { ((bs.blocks[idx / 64] >> (idx % 64)) & 1) != 0 };
        for lag in [0usize, 1, 2] {
            let count = bit_len - lag;
            let matches = (0..count)
                .filter(|&k| bit(&a, k + lag) == bit(&b, k))
                .count();
            let agreement = matches as f64 / count as f64;
            assert!(
                (agreement - 0.5).abs() < 0.05,
                "consecutive seeded bitstreams correlated at lag {lag}: agreement={agreement:.4}"
            );
        }
    }
}
