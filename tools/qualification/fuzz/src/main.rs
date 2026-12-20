// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Bounded conformance checks for compiled oscillator programs

//! Exercise the same JSON constructor used by the Python extension.
#![no_main]

use fluctara_physics::compiled_kuramoto::CompiledKuramotoV1;
use libfuzzer_sys::fuzz_target;

/// Prove the corpus reaches both outcomes before accepting a fuzz run.
fn check_corpus() {
    let valid = include_str!("../corpus/max-seed.json");
    let engine = CompiledKuramotoV1::from_json(valid).expect("compiler fixture must decode");
    assert_eq!(engine.program().seed, u64::MAX);
    let overflow = valid.replace(
        "\"seed\":18446744073709551615",
        "\"seed\":18446744073709551616",
    );
    assert!(CompiledKuramotoV1::from_json(&overflow).is_err());
    assert!(CompiledKuramotoV1::from_json(include_str!("../corpus/overflow.json")).is_err());
}

fuzz_target!(
    init: check_corpus(),
    |data: &[u8]| {
        if data.len() > 16_384 {
            return;
        }
        let Ok(text) = std::str::from_utf8(data) else {
            return;
        };
        if let Ok(engine) = CompiledKuramotoV1::from_json(text) {
            let snapshot = engine.snapshot();
            assert_eq!(snapshot.step_count, 0);
            assert_eq!(snapshot.theta.len(), engine.program().node_names.len());
            assert_eq!(snapshot.program_sha256, engine.program().program_sha256);
            assert!(snapshot.theta.iter().all(|phase| phase.is_finite()));
            assert!((0.0..=1.0).contains(&snapshot.r_global));
        }
    }
);
