// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Analytics Benchmarks

use criterion::{Criterion, criterion_group, criterion_main};
use fluctara_analytics::correlation::{lagged_correlation, pearson_r};

fn bench_pearson_r(c: &mut Criterion) {
    let x: Vec<f64> = (0..1000).map(|i| (i as f64 * 0.01).sin()).collect();
    let y: Vec<f64> = (0..1000).map(|i| (i as f64 * 0.01).cos()).collect();
    c.bench_function("pearson_r_1000", |b| b.iter(|| pearson_r(&x, &y)));
}

fn bench_lagged(c: &mut Criterion) {
    let x: Vec<f64> = (0..100).map(|i| (i as f64 * 0.1).sin()).collect();
    let y: Vec<f64> = (0..100).map(|i| (i as f64 * 0.1).cos()).collect();
    c.bench_function("lagged_correlation_7", |b| {
        b.iter(|| lagged_correlation(&x, &y, 7))
    });
}

criterion_group!(benches, bench_pearson_r, bench_lagged);
criterion_main!(benches);
