// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Protocol Benchmarks

use criterion::{Criterion, criterion_group, criterion_main};
use fluctara_protocols::pll::{FrequencyTracker, PhaseLockLoop};

fn bench_pll_update(c: &mut Criterion) {
    let mut pll = PhaseLockLoop::new(0.3, 0.05, 1.0);
    c.bench_function("pll_update", |b| b.iter(|| pll.update(1.0, 0.5, 0.02)));
}

fn bench_frequency_tracker(c: &mut Criterion) {
    let mut ft = FrequencyTracker::new(50);
    for i in 0..50 {
        let t = i as f64 * 0.02;
        let phase = (2.0 * std::f64::consts::PI * 10.0 * t) % (2.0 * std::f64::consts::PI);
        ft.add(phase, t);
    }
    c.bench_function("freq_tracker_estimate", |b| b.iter(|| ft.estimate()));
}

criterion_group!(benches, bench_pll_update, bench_frequency_tracker);
criterion_main!(benches);
