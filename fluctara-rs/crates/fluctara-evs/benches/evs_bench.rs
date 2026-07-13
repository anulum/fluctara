// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — EVS Benches
use criterion::{Criterion, criterion_group, criterion_main};
use fluctara_evs::EVSConfig;
use fluctara_evs::EVSScorer;
use std::hint::black_box;

fn bench_evs_add_batch(c: &mut Criterion) {
    let mut engine = EVSScorer::new(EVSConfig {
        sample_rate: 256.0,
        window_seconds: 1.0,
        update_interval_ms: 100,
        ..Default::default()
    });
    engine.set_target(10.0);
    let signal = vec![0.1f64; 1024];

    c.bench_function("evs_add_samples_1024", |b| {
        b.iter(|| engine.add_samples(black_box(&signal)))
    });
}

criterion_group!(benches, bench_evs_add_batch);
criterion_main!(benches);
