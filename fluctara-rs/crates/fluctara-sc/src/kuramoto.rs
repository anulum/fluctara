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

    /// Perform one explicit Euler step with the coupling sum computed in stochastic logic.
    ///
    /// Each coupling product `K_ij · sin(θ_j − θ_i)` is an XNOR of two bipolar
    /// streams. The products are summed by a balanced tree of two-input MUXes,
    /// padded with zero streams to a power of two `P`, so every product carries
    /// the same weight `1/P` and the decoded value times `P` estimates the sum.
    /// (A chain of MUXes, which this replaced, weights the first product
    /// `2^-(N-1)` and the last `1/2`, so the coupling followed whichever
    /// oscillators came last.) The phase then advances by `dt·(ω_i + Σ/N)`.
    #[allow(clippy::needless_range_loop)]
    pub fn step(&mut self) {
        let mut new_phases = self.phases.clone();

        for i in 0..self.num_oscillators {
            // 1–2. Encode each coupling product as a bipolar stream (XNOR multiply).
            let mut layer: Vec<Bitstream> = (0..self.num_oscillators)
                .filter(|&j| j != i)
                .map(|j| {
                    let sin_diff = (self.phases[j] - self.phases[i]).sin();
                    let sin_stream = Bitstream::from_f64(sin_diff, self.bit_len);
                    let weight_stream =
                        Bitstream::from_f64(self.coupling_matrix[i][j], self.bit_len);
                    weight_stream.mul(&sin_stream)
                })
                .collect();

            // 3. Balanced MUX tree: pad to a power of two, then halve pairwise. A lone
            //    oscillator has no neighbours and no coupling (no zero stream's noise).
            let decoded_sum = if layer.is_empty() {
                0.0
            } else {
                let leaves = layer.len().next_power_of_two();
                layer.resize_with(leaves, || Bitstream::from_f64(0.0, self.bit_len));
                while layer.len() > 1 {
                    layer = layer
                        .chunks(2)
                        .map(|pair| pair[0].add_scaled(&pair[1]))
                        .collect();
                }
                layer[0].to_f64() * leaves as f64
            };

            new_phases[i] = self.phases[i]
                + self.dt * (self.omegas[i] + decoded_sum / self.num_oscillators as f64);
            new_phases[i] %= std::f64::consts::TAU;
        }

        self.phases = new_phases;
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
        scpn.step();
        assert!((scpn.phases[0] - 1.0).abs() < 1e-12);
    }
}
