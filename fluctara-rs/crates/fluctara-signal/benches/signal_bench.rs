// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Signal Benches
//! Criterion workloads for existing signal primitives.
//!
//! The 44,100-sample biquad buffer and filter state persist across iterations;
//! the 1024-point FFT also repeatedly transforms its mutated complex buffer.
//! Welch uses 4096 constant samples at 256 Hz,256-sample segments/50% overlap.
//! Permutation entropy uses 1024 constant samples with order 3/delay 1.
//! These workload definitions are not validation or independent fresh-input
//! timing experiments; published timing requires an actual bounded benchmark run.

use criterion::{Criterion, criterion_group, criterion_main};
use fluctara_signal::fft::FFTProcessor;
use fluctara_signal::filters::{BiquadFilter, FilterType};
use num_complex::Complex64;
use std::hint::black_box;

fn bench_biquad_filter_1s(c: &mut Criterion) {
    let mut filter = BiquadFilter::new(FilterType::Lowpass, 44100.0, 1000.0, 0.707);
    let mut buffer = vec![0.1f64; 44100];
    c.bench_function("biquad_filter_1s", |b| {
        b.iter(|| filter.process_buffer(black_box(&mut buffer)))
    });
}

fn bench_fft_1024(c: &mut Criterion) {
    let mut buf = vec![Complex64::new(0.1, 0.0); 1024];
    let proc = FFTProcessor::new(44100.0, 1024);
    c.bench_function("fft_in_place_1024", |b| {
        b.iter(|| proc.fft_in_place(black_box(&mut buf)))
    });
}

fn bench_welch_psd_4096(c: &mut Criterion) {
    let signal = vec![0.1f64; 4096];
    c.bench_function("welch_psd_4096", |b| {
        b.iter(|| fluctara_signal::fft::welch_psd(black_box(&signal), 256.0, 256, 0.5))
    });
}

fn bench_permutation_entropy_1024(c: &mut Criterion) {
    let signal = vec![0.1f64; 1024];
    c.bench_function("permutation_entropy_1024", |b| {
        b.iter(|| fluctara_signal::eeg::permutation_entropy(black_box(&signal), 3, 1))
    });
}

criterion_group!(
    benches,
    bench_biquad_filter_1s,
    bench_fft_1024,
    bench_welch_psd_4096,
    bench_permutation_entropy_1024
);
criterion_main!(benches);
