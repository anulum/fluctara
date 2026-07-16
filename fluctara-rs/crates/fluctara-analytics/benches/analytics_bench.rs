// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Analytics Benchmarks

use criterion::{Criterion, criterion_group, criterion_main};
use fluctara_analytics::correlation::{lagged_correlation, pearson_r};
use fluctara_analytics::distributions::{f_sf, normal_ppf, student_t_two_tailed_p};
use fluctara_analytics::dp::analytic_gaussian_sigma;
use fluctara_analytics::wellness::std_dev;
use std::hint::black_box;

fn bench_pearson_r_1024(c: &mut Criterion) {
    let x = vec![0.1; 1024];
    let y = vec![0.2; 1024];
    c.bench_function("pearson_r_1024", |b| {
        b.iter(|| pearson_r(black_box(&x), black_box(&y)))
    });
}

fn bench_std_dev_1024(c: &mut Criterion) {
    let data = vec![0.1; 1024];
    c.bench_function("std_dev_1024", |b| b.iter(|| std_dev(black_box(&data))));
}

fn bench_lagged(c: &mut Criterion) {
    let x: Vec<f64> = (0..100).map(|i| (i as f64 * 0.1).sin()).collect();
    let y: Vec<f64> = (0..100).map(|i| (i as f64 * 0.1).cos()).collect();
    c.bench_function("lagged_correlation_7", |b| {
        b.iter(|| lagged_correlation(black_box(&x), black_box(&y), 7))
    });
}

fn bench_student_t_two_tailed(c: &mut Criterion) {
    c.bench_function("student_t_two_tailed_p", |b| {
        b.iter(|| student_t_two_tailed_p(black_box(2.5), black_box(24.0)))
    });
}

fn bench_f_sf(c: &mut Criterion) {
    c.bench_function("f_sf", |b| {
        b.iter(|| f_sf(black_box(4.0), black_box(3.0), black_box(40.0)))
    });
}

fn bench_normal_ppf(c: &mut Criterion) {
    c.bench_function("normal_ppf", |b| b.iter(|| normal_ppf(black_box(0.975))));
}

fn bench_analytic_gaussian_sigma(c: &mut Criterion) {
    c.bench_function("analytic_gaussian_sigma", |b| {
        b.iter(|| analytic_gaussian_sigma(black_box(1.0), black_box(1e-5), black_box(1.0)))
    });
}

criterion_group!(
    benches,
    bench_pearson_r_1024,
    bench_std_dev_1024,
    bench_lagged,
    bench_student_t_two_tailed,
    bench_f_sf,
    bench_normal_ppf,
    bench_analytic_gaussian_sigma
);
criterion_main!(benches);
