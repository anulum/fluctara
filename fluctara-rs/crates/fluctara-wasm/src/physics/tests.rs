// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Browser bindings of the compiled oscillator solver before its first step

//! Browser bindings of the compiled oscillator solver before its first step.

use crate::WasmCompiledKuramotoV2;

const PROGRAM: &str = r#"{
    "schema": "fluctara.compiled-kuramoto-program.v2", "model_version": "2.0.0",
    "dt_s": 0.001, "slow_decimation": 50, "seed": 7,
    "node_ids": ["heart", "breath"], "node_roles": [null, null],
    "omega_rad_s": [6.283185307179586, 1.5707963267948966], "mu": [1.0, 0.25],
    "noise_sigma": [0.0, 0.0], "initial_re": [0.6, -0.25], "initial_im": [0.8, 0.5],
    "edges": [], "target_indices": [0, 1]
}"#;

#[test]
fn the_initial_state_is_readable_bit_for_bit_and_through_both_delay_rings() {
    let mut solver = WasmCompiledKuramotoV2::new(PROGRAM).expect("valid program");
    let hex = |values: [f64; 2]| values.map(|value| format!("{:016x}", value.to_bits()));
    for _ in 0..2 {
        assert_eq!(solver.node_count(), 2);
        assert_eq!(solver.re_hex(), hex([0.6, -0.25]));
        assert_eq!(solver.im_hex(), hex([0.8, 0.5]));
        for ring in ["fast", "slow"] {
            assert_eq!(
                solver.delayed_state(0, 0.0, ring).expect("known ring"),
                [0.6, 0.8]
            );
            assert_eq!(
                solver.delayed_state(1, 0.0, ring).expect("known ring"),
                [-0.25, 0.5]
            );
        }
        solver.reset();
    }
    // Without a delayed edge both rings keep the smallest capacity.
    assert_eq!(solver.fast_ring_capacity(), solver.slow_ring_capacity());
    assert!(solver.fast_ring_capacity() >= 2);
}
