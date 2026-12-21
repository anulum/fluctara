// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — The coupling potential keeps the properties proved in formal/lean

use fluctara_physics::SECFunctional;
use fluctara_physics::params::{N_LAYERS, build_knm_matrix};

/// Spread phases over the circle without a random source.
fn phases(seed: usize) -> [f64; N_LAYERS] {
    std::array::from_fn(|i| {
        ((seed * N_LAYERS + i) as f64 * 2.399_963).rem_euclid(std::f64::consts::TAU)
    })
}

#[test]
fn the_factored_form_equals_the_pairwise_sum_within_its_bounds() {
    let knm = build_knm_matrix();
    let total: f64 = knm.iter().flatten().sum();
    let sec = SECFunctional::default_params();
    for seed in 0..64 {
        let theta = phases(seed);
        let pairwise: f64 = (0..N_LAYERS)
            .flat_map(|i| (0..N_LAYERS).map(move |j| (i, j)))
            .map(|(i, j)| knm[i][j] * (1.0 - (theta[i] - theta[j]).cos()))
            .sum();
        let factored = sec.coupling_potential(&theta);
        assert!((factored - pairwise).abs() <= 1e-12 * total, "seed {seed}");
        assert!((0.0..=2.0 * total).contains(&factored), "seed {seed}");
    }
}

#[test]
fn the_catalogue_couplings_satisfy_the_premises_of_the_proofs() {
    let knm = build_knm_matrix();
    for i in 0..N_LAYERS {
        for j in 0..N_LAYERS {
            assert!(knm[i][j] >= 0.0);
            assert_eq!(knm[i][j].to_bits(), knm[j][i].to_bits());
        }
    }
}
