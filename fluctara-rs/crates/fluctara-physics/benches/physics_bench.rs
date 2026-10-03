// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Physics Bench

//! Existing UPDE single-step Criterion workload over a fixed sixteen-phase input.
//! Each iteration advances the same stepper RNG and discards the returned
//! snapshot: it does not simulate consecutive trajectory steps. No performance
//! or physiological claim is assigned to this workload.

#![deny(missing_docs)]

use criterion::{Criterion, criterion_group, criterion_main};
use fluctara_physics::{UPDEState, UPDEStepper};

fn bench_physics_step(c: &mut Criterion) {
    let mut stepper = UPDEStepper::default_params();
    let state = UPDEState::new(vec![0.1; 16]);

    c.bench_function("upde_step_16_layers", |b| {
        b.iter(|| stepper.step(&state).unwrap())
    });
}

criterion_group!(benches, bench_physics_step);
criterion_main!(benches);
