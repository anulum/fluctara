// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Entrainment Benches

//! Criterion workloads for catalogue, classification and runner paths.
//!
//! Repeated ticks can reach Completed, after which further ticks do no work.
//! Timings describe these workloads, not a device callback latency bound.

// The runner is driven once per update for the whole of a session, so `tick`
// and `snapshot` are the paths whose cost is paid repeatedly. Both are measured
// on their steady path and across a phase boundary. A running tick checks the
// current duration even without crossing a boundary; a crossing can advance
// multiple phases. Snapshot always evaluates its factor and lerp, whose input
// targets and factor differ during a transition. These are workload timings.
use criterion::{BatchSize, Criterion, criterion_group, criterion_main};
use fluctara_entrainment::protocol::deep_focus;
use fluctara_entrainment::{
    ProtocolRunner, all_protocols, target::BrainwaveBand, target::FrequencyTarget,
};
use std::hint::black_box;

/// A running runner positioned `elapsed_s` into its protocol.
fn running_at(elapsed_s: f64) -> ProtocolRunner {
    let mut runner = ProtocolRunner::new(deep_focus());
    runner.start();
    if elapsed_s > 0.0 {
        runner.tick(elapsed_s);
    }
    runner
}

fn bench_runner_tick_steady(c: &mut Criterion) {
    // Mid-phase: the advance loop breaks on its first test.
    let mut runner = running_at(60.0);
    c.bench_function("runner_tick_steady", |b| {
        b.iter(|| black_box(&mut runner).tick(black_box(0.02)))
    });
}

fn bench_runner_tick_phase_advance(c: &mut Criterion) {
    // A tick long enough to cross every phase, so the advance loop runs to the
    // end of the protocol rather than breaking immediately.
    //
    // Batched: building the runner allocates the phase vector, and a first
    // attempt timed that allocation together with the tick and reported it as
    // the tick's cost. Only the call under test is inside the timed closure.
    let total = deep_focus().total_duration_s();
    c.bench_function("runner_tick_phase_advance", |b| {
        b.iter_batched_ref(
            || {
                let mut runner = ProtocolRunner::new(deep_focus());
                runner.start();
                runner
            },
            |runner| runner.tick(black_box(total)),
            BatchSize::SmallInput,
        )
    });
}

fn bench_runner_snapshot_in_transition(c: &mut Criterion) {
    // Inside the transition window, where the two targets are interpolated.
    let runner = running_at(deep_focus().phases[0].duration_s + 1.0);
    c.bench_function("runner_snapshot_in_transition", |b| {
        b.iter(|| black_box(black_box(&runner).snapshot()))
    });
}

fn bench_runner_snapshot_settled(c: &mut Criterion) {
    // Past the transition window: `transition_factor` returns early.
    let runner = running_at(60.0);
    c.bench_function("runner_snapshot_settled", |b| {
        b.iter(|| black_box(black_box(&runner).snapshot()))
    });
}

fn bench_runner_update_pair(c: &mut Criterion) {
    // What a live session actually pays per update: advance, then read.
    //
    // The runner is taken through `black_box` and the snapshot returned through
    // it as well, matching the two snapshot benches exactly. Without that the
    // pair measured FASTER than the snapshot alone, because the runner stayed in
    // registers here and was re-read from memory there — a comparison between
    // two different compilations, not between two amounts of work.
    let mut runner = running_at(60.0);
    c.bench_function("runner_update_pair", |b| {
        b.iter(|| {
            black_box(&mut runner).tick(black_box(0.02));
            black_box(black_box(&runner).snapshot())
        })
    });
}

fn bench_runner_full_session_sweep(c: &mut Criterion) {
    // Every boundary in one measurement, at a 50 Hz update rate.
    let protocol = deep_focus();
    let steps = (protocol.total_duration_s() / 0.02).ceil() as usize;
    c.bench_function("runner_full_session_sweep_deep_focus", |b| {
        b.iter(|| {
            let mut runner = ProtocolRunner::new(deep_focus());
            runner.start();
            let mut last = None;
            for _ in 0..steps {
                runner.tick(0.02);
                last = runner.snapshot();
            }
            black_box(last)
        })
    });
}

fn bench_band_from_frequency(c: &mut Criterion) {
    // Classification walks the band ladder, so sweep the whole range rather than
    // probing one band: the first arm and the last cost different amounts.
    let sweep: Vec<f64> = (0..64).map(|i| 0.4 + i as f64 * 0.75).collect();
    c.bench_function("band_from_frequency_sweep64", |b| {
        b.iter(|| {
            for hz in black_box(&sweep) {
                black_box(BrainwaveBand::from_frequency(*hz));
            }
        })
    });
}

fn bench_target_from_band(c: &mut Criterion) {
    c.bench_function("target_from_band", |b| {
        b.iter(|| FrequencyTarget::from_band(black_box(BrainwaveBand::Alpha)))
    });
}

fn bench_all_protocols(c: &mut Criterion) {
    // Catalogue construction: paid once per session start, and it allocates.
    c.bench_function("all_protocols", |b| b.iter(|| black_box(all_protocols())));
}

criterion_group!(
    benches,
    bench_runner_tick_steady,
    bench_runner_tick_phase_advance,
    bench_runner_snapshot_in_transition,
    bench_runner_snapshot_settled,
    bench_runner_update_pair,
    bench_runner_full_session_sweep,
    bench_band_from_frequency,
    bench_target_from_band,
    bench_all_protocols,
);
criterion_main!(benches);
