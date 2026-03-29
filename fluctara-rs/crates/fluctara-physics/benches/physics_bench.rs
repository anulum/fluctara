// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available
use criterion::{Criterion, criterion_group, criterion_main};

fn bench_placeholder(c: &mut Criterion) {
    c.bench_function("physics_noop", |b| b.iter(|| 1 + 1));
}

criterion_group!(benches, bench_placeholder);
criterion_main!(benches);
