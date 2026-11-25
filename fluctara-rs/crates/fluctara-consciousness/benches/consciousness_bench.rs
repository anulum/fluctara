// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Consciousness Gate Benches
//
// Vietoris-Rips persistence is the expensive call in this crate and its cost
// grows steeply with the point count, so it is measured at several sizes rather
// than one: a single figure would say nothing about how it scales, which is the
// only thing worth knowing before putting it on a live path.
//
// The TCBO observer is measured on both of its branches, but note WHICH branch
// the shipped configuration takes: `compute_every_n` defaults to 1, so
// `is_multiple_of(1)` is always true and the default observer runs the full
// persistence pass on EVERY step. There is no skip to measure without changing
// the configuration, and a benchmark named "skip" that used the default would
// be measuring the expensive path under a cheap name.
use criterion::{BatchSize, Criterion, criterion_group, criterion_main};
use fluctara_consciousness::{
    DEFAULT_LIVE_SUBSAMPLE_MAX, DEFAULT_TOPOLOGY_BUDGET_MS, PGBOEngine, TCBOConfig, TCBOObserver,
    vietoris_rips_persistence, vietoris_rips_summary_budgeted,
};
use std::hint::black_box;

/// Deterministic point cloud on a noisy circle: a shape with real H1 structure,
/// so the persistence pass does the work it would do on an embedded signal
/// rather than degenerating on collinear or identical points.
fn circle_cloud(points: usize) -> Vec<Vec<f64>> {
    (0..points)
        .map(|i| {
            let t = i as f64 / points as f64 * std::f64::consts::TAU;
            let wobble = 1.0 + 0.05 * (7.0 * t).sin();
            vec![wobble * t.cos(), wobble * t.sin()]
        })
        .collect()
}

/// Deterministic phase vector for the observer and engine inputs.
fn phases(n: usize) -> Vec<f64> {
    (0..n).map(|i| (i as f64 * 0.37).sin()).collect()
}

fn bench_vietoris_rips_scaling(c: &mut Criterion) {
    let mut group = c.benchmark_group("vietoris_rips_persistence");
    for points in [16usize, 24, 32, 48] {
        let cloud = circle_cloud(points);
        group.bench_function(format!("{points}_points"), |b| {
            b.iter(|| vietoris_rips_persistence(black_box(&cloud)))
        });
    }
    group.finish();
}

fn bench_h1_max_lifetime(c: &mut Criterion) {
    // Reading the summary off a computed diagram, separated from computing it.
    let diagram = vietoris_rips_persistence(&circle_cloud(32));
    c.bench_function("h1_max_lifetime", |b| {
        b.iter(|| black_box(&diagram).h1_max_lifetime())
    });
}

fn bench_pgbo_compute(c: &mut Criterion) {
    let theta = phases(16);
    let mut engine = PGBOEngine::default_params(16);
    c.bench_function("pgbo_compute_n16", |b| {
        b.iter(|| {
            let (a, b2) = engine.compute(black_box(&theta), black_box(0.01));
            black_box((a.len(), b2.len()))
        })
    });
}

fn bench_tcbo_cadence_skipped(c: &mut Criterion) {
    // The early return, reachable only with a cadence wider than the default:
    // buffer the sample, find the step is not due, return the previous value.
    //
    // Positioned so the timed call is one of the skipped steps: 64 warm-up
    // pushes leave `step_count` at 64, and 65 % 8 != 0.
    let theta = phases(8);
    let config = TCBOConfig {
        compute_every_n: 8,
        ..TCBOConfig::default()
    };
    c.bench_function("tcbo_step_cadence_skipped", |b| {
        b.iter_batched_ref(
            || {
                let mut observer = TCBOObserver::new(8, config.clone());
                for _ in 0..64 {
                    observer.push_and_compute(&theta, false);
                }
                observer
            },
            |observer| black_box(observer.push_and_compute(black_box(&theta), false)),
            BatchSize::SmallInput,
        )
    });
}

fn bench_tcbo_step_computes(c: &mut Criterion) {
    // The expensive step: the persistence pass actually runs. Under the shipped
    // default this is what EVERY step costs, not an occasional one.
    //
    // Batched with a warm observer, because an empty buffer takes a different
    // path and would measure the window filling rather than the computation.
    let theta = phases(8);
    c.bench_function("tcbo_step_computes", |b| {
        b.iter_batched_ref(
            || {
                let mut observer = TCBOObserver::default_params(8);
                for _ in 0..64 {
                    observer.push_and_compute(&theta, false);
                }
                observer
            },
            |observer| black_box(observer.push_and_compute(black_box(&theta), true)),
            BatchSize::SmallInput,
        )
    });
}

fn bench_vietoris_rips_summary_budgeted_24(c: &mut Criterion) {
    let cloud = circle_cloud(64);
    c.bench_function("vietoris_rips_summary_budgeted_24_points", |b| {
        b.iter(|| {
            black_box(vietoris_rips_summary_budgeted(
                black_box(&cloud),
                DEFAULT_LIVE_SUBSAMPLE_MAX,
                DEFAULT_TOPOLOGY_BUDGET_MS,
            ))
        })
    });
}

criterion_group!(
    benches,
    bench_vietoris_rips_scaling,
    bench_vietoris_rips_summary_budgeted_24,
    bench_h1_max_lifetime,
    bench_pgbo_compute,
    bench_tcbo_cadence_skipped,
    bench_tcbo_step_computes,
);
criterion_main!(benches);
