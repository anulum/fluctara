// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Physics Bench
use criterion::{Criterion, criterion_group, criterion_main};
use fluctara_physics::{UPDEStepper, UPDEState};

fn bench_physics_step(c: &mut Criterion) {
    let mut stepper = UPDEStepper::default_params();
    let state = UPDEState::new(vec![0.1; 16]);
    
    c.bench_function("upde_step_16_layers", |b| {
        b.iter(|| stepper.step(&state).unwrap())
    });
}

criterion_group!(benches, bench_physics_step);
criterion_main!(benches);
