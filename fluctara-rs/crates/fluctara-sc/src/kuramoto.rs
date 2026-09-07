// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Stochastic SCPN (Kuramoto) Engine

use crate::bipolar::Bitstream;

/// A Kuramoto oscillator population integrated through stochastic bitstreams.
///
/// Every field is public and none is validated, here or in [`Self::step`]: the
/// vectors are indexed by oscillator and a length that disagrees with
/// `num_oscillators` panics on the step rather than at the point the field was
/// set. The struct holds model parameters only — it acquires nothing, calibrates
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
    /// contents are therefore never read.
    pub coupling_matrix: Vec<Vec<f64>>,
    /// Integration step, in the time unit `omegas` is expressed against. The
    /// integrator is explicit Euler, so this is the whole of the accuracy
    /// budget the deterministic side of the calculation has.
    pub dt: f64,
}

impl StochasticSCPN {
    /// Build a population of `num_oscillators` with placeholder dynamics.
    ///
    /// Phases start at zero, every natural frequency at `10.0`, and every
    /// coupling weight at `0.5` including the diagonal that is never read. Those
    /// are defaults chosen to make the struct constructible, not a calibrated
    /// or physically motivated configuration: a caller integrating this without
    /// first replacing `omegas` and `coupling_matrix` is integrating a
    /// fully synchronised population by accident.
    pub fn new(num_oscillators: usize, bit_len: usize, dt: f64) -> Self {
        Self {
            num_oscillators,
            bit_len,
            phases: vec![0.0; num_oscillators],
            omegas: vec![10.0; num_oscillators],
            coupling_matrix: vec![vec![0.5; num_oscillators]; num_oscillators],
            dt,
        }
    }

    /// Performs one integration step using Stochastic Computing logic
    #[allow(clippy::needless_range_loop)]
    pub fn step(&mut self) {
        let mut new_phases = self.phases.clone();

        for i in 0..self.num_oscillators {
            // We encode the coupling sums. In SC, it's highly efficient to do this
            // via probability, but for demonstration of the bridge, we map the continuous
            // sin(j - i) into a bitstream, multiply it by the weight bitstream (XNOR),
            // and accumulate.

            let mut sum_stream = Bitstream::from_f64(0.0, self.bit_len);

            for j in 0..self.num_oscillators {
                if i == j {
                    continue;
                }

                // Continuous phase difference mapped to [-1, 1] for bipolar SC
                let phase_diff = self.phases[j] - self.phases[i];
                let sin_diff = phase_diff.sin();

                // 1. Encode signals
                let sin_stream = Bitstream::from_f64(sin_diff, self.bit_len);
                let weight_stream = Bitstream::from_f64(self.coupling_matrix[i][j], self.bit_len);

                // 2. SC Multiplication (1 cycle per 64-bits via XNOR)
                let interaction = weight_stream.mul(&sin_stream);

                // 3. SC Addition (MUX)
                // Note: True SC addition scales down by 2, so we account for that in the decode step
                sum_stream = sum_stream.add_scaled(&interaction);
            }

            // Decode the stochastic stream back to continuous for integration
            // Since add_scaled divides by 2 on each iteration, we scale back up.
            let mut decoded_sum = sum_stream.to_f64();
            let n = (self.num_oscillators - 1) as f64;
            // Reverse the MUX scaling: if we added N items, the value is roughly sum / (N)
            // (Assuming a balanced tree MUX, but simple linear accumulation divides by N here)
            decoded_sum *= n;

            new_phases[i] = self.phases[i]
                + self.dt * (self.omegas[i] + decoded_sum / self.num_oscillators as f64);
            new_phases[i] %= std::f64::consts::TAU;
        }

        self.phases = new_phases;
    }
}
