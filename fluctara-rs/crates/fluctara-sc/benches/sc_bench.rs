// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — SC Benches
use criterion::{Criterion, criterion_group, criterion_main};
use fluctara_sc::bipolar::Bitstream;
use fluctara_sc::kuramoto::StochasticSCPN;
use std::hint::black_box;

fn bench_sc_kuramoto_step(c: &mut Criterion) {
    let mut engine = StochasticSCPN::new(16, 1024, 0.01);
    c.bench_function("sc_kuramoto_step_16_1024", |b| b.iter(|| engine.step()));
}

fn bench_bitstream_from_f64(c: &mut Criterion) {
    c.bench_function("bitstream_from_f64_1024", |b| {
        b.iter(|| Bitstream::from_f64(black_box(0.5), 1024))
    });
}

criterion_group!(benches, bench_sc_kuramoto_step, bench_bitstream_from_f64);
criterion_main!(benches);
