// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Contract Types Benches
//
//! Canonical JSON and its digest sit on the evidence path: a receipt is only
//! comparable if two producers canonicalise identically, and every comparison
//! pays this cost. It is measured at two document sizes because the cost is
//! carried by the document, not by the call.
//!
//! The cheap arithmetic here is measured on both branches where it has two:
//! `clamp_score` has a non-finite guard, and `elapsed_ticks` has a wrap path.
//!
//! Device bench validation re-derives every outcome and recomputes the seal, so
//! its cost grows with the capture. It is measured on the shared fixtures and,
//! when `FLUCTARA_BENCH_CAPTURE` names a file written by
//! `benchmarks/benchmark_device_bench.py write-capture`, on that ten-minute
//! capture: the same document the Python benchmark parses.
use criterion::{Criterion, criterion_group, criterion_main};
use fluctara_types::active_sensing::{active_sensing_digest, canonical_active_sensing_json};
use fluctara_types::device_bench::{DeviceBenchRecord, DeviceSessionCapture, DeviceUnitInventory};
use fluctara_types::score::clamp_score;
use fluctara_types::time::{TickPeriod, elapsed_ticks};
use serde_json::{Value, json};
use std::hint::black_box;

/// A receipt-shaped document with `entries` measurement rows.
fn document(entries: usize) -> Value {
    let rows: Vec<Value> = (0..entries)
        .map(|i| {
            json!({
                "index": i,
                "channel": format!("ch{i:03}"),
                "value_hz": 10.0 + i as f64 * 0.25,
                "quality": 0.5 + (i % 7) as f64 / 14.0,
                "flags": ["observed", "in_range"],
            })
        })
        .collect();
    json!({
        "schema_version": "bench.document.v1",
        "recorded_at_ns": 1_788_000_000_000_000_000_i64,
        "entries": rows,
    })
}

fn bench_canonical_json(c: &mut Criterion) {
    let mut group = c.benchmark_group("canonical_active_sensing_json");
    for entries in [8usize, 128] {
        let value = document(entries);
        group.bench_function(format!("{entries}_entries"), |b| {
            b.iter(|| canonical_active_sensing_json(black_box(&value)).unwrap())
        });
    }
    group.finish();
}

fn bench_digest(c: &mut Criterion) {
    // Canonicalisation plus SHA-256 — what a receipt comparison actually pays.
    let mut group = c.benchmark_group("active_sensing_digest");
    for entries in [8usize, 128] {
        let value = document(entries);
        group.bench_function(format!("{entries}_entries"), |b| {
            b.iter(|| active_sensing_digest(black_box(&value)).unwrap())
        });
    }
    group.finish();
}

fn bench_clamp_score_finite(c: &mut Criterion) {
    c.bench_function("clamp_score_finite", |b| {
        b.iter(|| clamp_score(black_box(0.42), black_box(0.0), black_box(1.0)))
    });
}

fn bench_clamp_score_nan(c: &mut Criterion) {
    // The guard branch, which also logs; measured so its cost is known rather
    // than assumed to be the same as the finite path.
    c.bench_function("clamp_score_nan", |b| {
        b.iter(|| clamp_score(black_box(f64::NAN), black_box(0.0), black_box(1.0)))
    });
}

fn bench_tick_delta_ns(c: &mut Criterion) {
    let period = TickPeriod {
        numerator_ns: 1_000_000_000,
        denominator: 48_000,
    };
    c.bench_function("tick_period_delta_ns", |b| {
        b.iter(|| black_box(&period).delta_ns(black_box(1_000_000)).unwrap())
    });
}

fn bench_elapsed_ticks(c: &mut Criterion) {
    c.bench_function("elapsed_ticks_monotonic", |b| {
        b.iter(|| elapsed_ticks(black_box(1_000), black_box(2_048), black_box(None)).unwrap())
    });
}

fn bench_elapsed_ticks_wrapped(c: &mut Criterion) {
    // The counter-wrap branch, which the monotonic path never reaches.
    c.bench_function("elapsed_ticks_wrapped", |b| {
        b.iter(|| {
            elapsed_ticks(black_box(65_000), black_box(500), black_box(Some(65_536))).unwrap()
        })
    });
}

/// Parse a capture document and validate it, seal included.
fn validate_capture(text: &str) {
    let capture: DeviceSessionCapture = serde_json::from_str(text).unwrap();
    capture.validate().unwrap();
}

fn bench_device_bench_validate(c: &mut Criterion) {
    let mut group = c.benchmark_group("device_bench_validate");
    let capture = include_str!("../../../../tests/fixtures/device_session_capture_v1.json");
    let record = include_str!("../../../../tests/fixtures/device_bench_record_v1.json");
    let inventory = include_str!("../../../../tests/fixtures/device_unit_inventory_v1.json");
    group.bench_function("capture_fixture", |b| {
        b.iter(|| validate_capture(black_box(capture)))
    });
    group.bench_function("record_fixture", |b| {
        b.iter(|| {
            let parsed: DeviceBenchRecord = serde_json::from_str(black_box(record)).unwrap();
            parsed.validate().unwrap();
        })
    });
    group.bench_function("inventory_fixture", |b| {
        b.iter(|| {
            let parsed: DeviceUnitInventory = serde_json::from_str(black_box(inventory)).unwrap();
            parsed.validate().unwrap();
        })
    });
    if let Ok(path) = std::env::var("FLUCTARA_BENCH_CAPTURE") {
        let long = std::fs::read_to_string(path).unwrap();
        group.sample_size(10);
        group.bench_function("long_capture", |b| {
            b.iter(|| validate_capture(black_box(&long)))
        });
    }
    group.finish();
}

criterion_group!(
    benches,
    bench_device_bench_validate,
    bench_canonical_json,
    bench_digest,
    bench_clamp_score_finite,
    bench_clamp_score_nan,
    bench_tick_delta_ns,
    bench_elapsed_ticks,
    bench_elapsed_ticks_wrapped,
);
criterion_main!(benches);
