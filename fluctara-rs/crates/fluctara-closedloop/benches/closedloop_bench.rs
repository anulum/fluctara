// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Closed-Loop Benches
//
// Every call here sits on a per-update path, so each is measured on both of the
// branches it can take: the PID with its output inside the range and clamped
// against it, and the rule evaluator with its rules quiet and firing. A
// single-branch figure would report whichever half happened to be cheaper.
use criterion::{BatchSize, Criterion, criterion_group, criterion_main};
use fluctara_closedloop::{
    AdaptationRuleEvaluator, AudioParams, AudioRouteLatencyProfile, BiometricSnapshot,
    BiometricToAudioMapper, ClosedLoopActuationMode, ClosedLoopAudioEngine, PidController,
    SessionStateMachine, SleepCueGate, SleepCueGateConfig,
};
use fluctara_signal::RealtimeQualityFlag;
use std::hint::black_box;

fn bench_pid_update_linear(c: &mut Criterion) {
    // Output well inside the range: no clamp taken.
    let mut pid = PidController::new(0.5, 0.1, 0.05, -10.0, 10.0);
    c.bench_function("pid_update_linear", |b| {
        b.iter(|| black_box(&mut pid).update(black_box(0.25), black_box(0.01)))
    });
}

fn bench_pid_update_saturated(c: &mut Criterion) {
    // A large error drives the output onto the limit, taking the clamp branch
    // and whatever integral handling goes with it.
    let mut pid = PidController::new(5.0, 2.0, 0.5, -1.0, 1.0);
    c.bench_function("pid_update_saturated", |b| {
        b.iter(|| black_box(&mut pid).update(black_box(50.0), black_box(0.01)))
    });
}

fn bench_mapper_map(c: &mut Criterion) {
    // Biometrics to audio parameters, once per update.
    let mapper = BiometricToAudioMapper::new(AudioParams::default());
    let bio = BiometricSnapshot::default();
    c.bench_function("mapper_map", |b| {
        b.iter(|| black_box(&mapper).map(black_box(&bio)))
    });
}

fn bench_adaptation_quiet(c: &mut Criterion) {
    // Every metric inside its threshold: the loop walks all rules and fires none.
    let mut evaluator = AdaptationRuleEvaluator::default_rules();
    let metrics = [0.5f64, 0.6, 0.6, 0.5];
    let mut now = 0.0f64;
    c.bench_function("adaptation_evaluate_quiet", |b| {
        b.iter(|| {
            now += 0.01;
            black_box(evaluator.evaluate(black_box(&metrics), black_box(now)))
        })
    });
}

fn bench_adaptation_firing(c: &mut Criterion) {
    // Metrics that cross every threshold at once.
    //
    // Batched with a fresh evaluator, because the rules carry cooldowns of 30 to
    // 60 seconds: reusing one evaluator would fire on the first iteration and
    // measure the cooldown path for all the rest, under a name that says firing.
    let metrics = [0.9f64, 0.2, 0.2, 0.9];
    c.bench_function("adaptation_evaluate_firing", |b| {
        b.iter_batched_ref(
            AdaptationRuleEvaluator::default_rules,
            |evaluator| black_box(evaluator.evaluate(black_box(&metrics), black_box(120.0))),
            BatchSize::SmallInput,
        )
    });
}

fn bench_state_machine_tick(c: &mut Criterion) {
    let mut machine = SessionStateMachine::new(30.0, 15.0);
    machine.start();
    c.bench_function("state_machine_tick", |b| {
        b.iter(|| black_box(&mut machine).tick(black_box(0.01)))
    });
}

fn bench_worklet_quantum_sws_plas(c: &mut Criterion) {
    let mut engine =
        ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas).expect("engine");
    engine
        .set_route_profile(AudioRouteLatencyProfile::measured(6.0, false))
        .expect("route");
    // 80 s of slow waves open the default sleep gate, so the quantum measured is an admitted one.
    let eeg: Vec<f64> = (0..20_000)
        .map(|n| 55.0 * (2.0 * std::f64::consts::PI * 0.85 * (n as f64) / 250.0).cos())
        .collect();
    for packet in eeg.chunks(250) {
        engine
            .ingest_samples(0, packet, 250.0, 500_000, RealtimeQualityFlag::Normal, 0.0)
            .expect("warmup");
    }
    let mut now_ms = 1.0_f64;
    c.bench_function("worklet_quantum_128_sws_plas", |b| {
        b.iter(|| {
            if now_ms > 1_000.0 {
                let _ = engine.ingest_samples(
                    0,
                    black_box(&eeg[..8]),
                    250.0,
                    500_000,
                    RealtimeQualityFlag::Normal,
                    now_ms,
                );
                now_ms = 1.0;
            }
            now_ms += 2.666_667;
            black_box(&mut engine)
                .render_quantum(black_box(128), black_box(now_ms))
                .expect("quantum");
        })
    });
}

fn bench_worklet_quantum_theta_gamma_pac(c: &mut Criterion) {
    let mut engine =
        ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::ThetaGammaPac).expect("engine");
    engine
        .set_route_profile(AudioRouteLatencyProfile::measured(8.0, false))
        .expect("route");
    let eeg: Vec<f64> = (0..125)
        .map(|n| 35.0 * (2.0 * std::f64::consts::PI * 6.0 * (n as f64) / 250.0).cos())
        .collect();
    engine
        .ingest_samples(1, &eeg, 250.0, 500_000, RealtimeQualityFlag::Normal, 0.0)
        .expect("warmup");
    let mut now_ms = 1.0_f64;
    c.bench_function("worklet_quantum_128_theta_gamma_pac", |b| {
        b.iter(|| {
            if now_ms > 1_000.0 {
                let _ = engine.ingest_samples(
                    1,
                    black_box(&eeg[..8]),
                    250.0,
                    500_000,
                    RealtimeQualityFlag::Normal,
                    now_ms,
                );
                now_ms = 1.0;
            }
            now_ms += 2.666_667;
            black_box(&mut engine)
                .render_quantum(black_box(128), black_box(now_ms))
                .expect("quantum");
        })
    });
}

fn bench_worklet_quantum_rsa_baroreflex(c: &mut Criterion) {
    let mut engine =
        ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::RsaBaroreflex).expect("engine");
    engine
        .ingest_samples(
            2,
            &[980.0, 1020.0],
            1.0,
            1_000_000,
            RealtimeQualityFlag::Normal,
            0.0,
        )
        .expect("warmup");
    let mut now_ms = 1.0_f64;
    c.bench_function("worklet_quantum_128_rsa_baroreflex", |b| {
        b.iter(|| {
            if now_ms > 1_000.0 {
                let _ = engine.ingest_samples(
                    2,
                    black_box(&[1000.0]),
                    1.0,
                    1_000_000,
                    RealtimeQualityFlag::Normal,
                    now_ms,
                );
                now_ms = 1.0;
            }
            now_ms += 2.666_667;
            black_box(&mut engine)
                .render_quantum(black_box(128), black_box(now_ms))
                .expect("quantum");
        })
    });
}

fn bench_sleep_gate_update_block_256(c: &mut Criterion) {
    let mut gate =
        SleepCueGate::new(SleepCueGateConfig::default_for_rate(256.0)).expect("sleep gate");
    let eeg: Vec<f64> = (0..256)
        .map(|n| 55.0 * (2.0 * std::f64::consts::PI * 0.85 * (n as f64) / 256.0).sin())
        .collect();
    c.bench_function("sleep_gate_update_block_256", |b| {
        b.iter(|| {
            black_box(&mut gate)
                .update_block(black_box(&eeg), None)
                .expect("block")
        })
    });
}

criterion_group!(
    benches,
    bench_pid_update_linear,
    bench_pid_update_saturated,
    bench_mapper_map,
    bench_adaptation_quiet,
    bench_adaptation_firing,
    bench_state_machine_tick,
    bench_worklet_quantum_sws_plas,
    bench_worklet_quantum_theta_gamma_pac,
    bench_worklet_quantum_rsa_baroreflex,
    bench_sleep_gate_update_block_256,
);
criterion_main!(benches);
