// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Stochastic SCPN (Kuramoto) Engine

use crate::bipolar::Bitstream;

pub struct StochasticSCPN {
    pub num_oscillators: usize,
    pub bit_len: usize,
    pub phases: Vec<f64>,
    pub omegas: Vec<f64>,
    pub coupling_matrix: Vec<Vec<f64>>,
    pub dt: f64,
}

impl StochasticSCPN {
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
