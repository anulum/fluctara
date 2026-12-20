// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Physics Bench

//! Single-step Criterion workloads for UPDE and compiled conduction-delayed
//! Kuramoto-Sakaguchi-PRC networks (`N = 16` and `N = 64`, sparse and dense).
//! The 20-node V2 baseline keeps the local edges. A separate workload adds
//! phase-to-amplitude coupling and a second harmonic across longer distances.
//! No physiological or clinical claim is assigned to these execution timings.

#![deny(missing_docs)]

use core::f64::consts::TAU;
use criterion::{Criterion, criterion_group, criterion_main};
use fluctara_physics::{
    COMPILED_KURAMOTO_MODEL_NAME, COMPILED_KURAMOTO_MODEL_VERSION, COMPILED_KURAMOTO_SCHEMA_V1,
    COMPILED_KURAMOTO_SCHEMA_V2, COMPILED_KURAMOTO_V2_MODEL_VERSION, CompiledDirectedEdge,
    CompiledEdgeV2, CompiledKuramotoProgramV1, CompiledKuramotoProgramV2, CompiledKuramotoV1,
    CompiledKuramotoV2, CompiledObjectiveKind, CouplingModeV2, DEFAULT_SLOW_DECIMATION,
    DelayRingKind, PrcKind, StimulusChannelSpec, StimulusCouplingLink, UPDEState, UPDEStepper,
};

fn build_bench_program(n: usize, dense: bool) -> CompiledKuramotoProgramV1 {
    let mut edges = Vec::new();
    for dst in 0..n {
        for src in 0..n {
            if src == dst {
                continue;
            }
            let diff = src.abs_diff(dst);
            let keep = dense || diff <= 4 || (src + dst) % 9 == 0;
            if keep {
                edges.push(CompiledDirectedEdge {
                    src,
                    dst,
                    coupling_rad_s: 0.25 + 0.01 * ((src + dst) % 5) as f64,
                    delay_s: 0.004 + 0.0005 * (diff % 12) as f64,
                    phase_offset_rad: 0.05,
                    plastic: false,
                });
            }
        }
    }
    CompiledKuramotoProgramV1 {
        schema: COMPILED_KURAMOTO_SCHEMA_V1.to_string(),
        model_name: COMPILED_KURAMOTO_MODEL_NAME.to_string(),
        model_version: COMPILED_KURAMOTO_MODEL_VERSION.to_string(),
        program_sha256: "0".repeat(64),
        calibrated: false,
        passport_sha256: None,
        iaf_source_record_id: None,
        breath_resonance_source_record_id: None,
        illustrative: true,
        frequency_recipe: "klimesch-1999-genus-smr-hrv.v1".to_string(),
        seed: 42,
        dt_s: 0.001,
        objective: CompiledObjectiveKind::PhaseSynchronisation,
        node_names: (0..n).map(|idx| format!("n_{idx}")).collect(),
        node_roles: Vec::new(),
        omega_rad_s: (0..n)
            .map(|idx| TAU * (8.0 + 0.25 * (idx as f64)))
            .collect(),
        sigma: vec![0.25; n],
        prc_kinds: (0..n)
            .map(|idx| {
                if idx % 2 == 0 {
                    PrcKind::TypeI
                } else {
                    PrcKind::TypeIi
                }
            })
            .collect(),
        initial_phases_rad: (0..n).map(|idx| 0.19 * (idx as f64)).collect(),
        edges,
        stimulus_channels: vec![StimulusChannelSpec {
            channel_id: "alpha_carrier".to_string(),
            initial_phase_rad: 0.0,
            omega_rad_s: TAU * 10.0,
            drive: 0.75,
        }],
        stimulus_links: vec![
            StimulusCouplingLink {
                osc_idx: 0,
                stim_idx: 0,
                gain_rad_s: 1.5,
                phase_offset_rad: 0.0,
            },
            StimulusCouplingLink {
                osc_idx: 1,
                stim_idx: 0,
                gain_rad_s: 1.5,
                phase_offset_rad: 0.0,
            },
        ],
        observation_channel_count: 2,
        observation_links: vec![],
        target_indices: (0..(n / 2).max(1)).collect(),
        cluster_indices: vec![0, 1],
        metastability_window: 64,
        plasticity_enabled: false,
        plasticity_eta: 0.0,
        plasticity_decay: 0.0,
        plasticity_beta_rad: 0.0,
    }
}

fn bench_physics_step(c: &mut Criterion) {
    let mut stepper = UPDEStepper::default_params();
    let state = UPDEState::new(vec![0.1; 16]);

    c.bench_function("upde_step_16_layers", |b| {
        b.iter(|| stepper.step(&state).unwrap())
    });

    let mut ck_16_sparse =
        CompiledKuramotoV1::from_program(build_bench_program(16, false)).unwrap();
    c.bench_function("compiled_kuramoto_n16_sparse", |b| {
        b.iter(|| ck_16_sparse.step_once())
    });

    let mut ck_16_dense = CompiledKuramotoV1::from_program(build_bench_program(16, true)).unwrap();
    c.bench_function("compiled_kuramoto_n16_dense", |b| {
        b.iter(|| ck_16_dense.step_once())
    });

    let mut ck_64_sparse =
        CompiledKuramotoV1::from_program(build_bench_program(64, false)).unwrap();
    c.bench_function("compiled_kuramoto_n64_sparse", |b| {
        b.iter(|| ck_64_sparse.step_once())
    });

    let mut ck_64_dense = CompiledKuramotoV1::from_program(build_bench_program(64, true)).unwrap();
    c.bench_function("compiled_kuramoto_n64_dense", |b| {
        b.iter(|| ck_64_dense.step_once())
    });
}

fn organ_edge(source: usize, target: usize, mode: CouplingModeV2, n_order: u8) -> CompiledEdgeV2 {
    // Only sources 16 and 17 stay below the slow ring phase-advance bound.
    let slow = matches!(source, 16 | 17);
    CompiledEdgeV2 {
        source,
        target,
        coupling: 0.25,
        delay_s: if slow { 2.5 } else { 0.012 },
        frustration_rad: 0.05,
        mode,
        n_order,
        m_order: 1,
        delay_ring: if slow {
            DelayRingKind::Slow
        } else {
            DelayRingKind::Fast
        },
    }
}

fn local_organ_program() -> CompiledKuramotoProgramV2 {
    let mut edges_v2 = Vec::new();
    for dst in 0..20_usize {
        for src in 0..20_usize {
            if src == dst || src.abs_diff(dst) > 3 {
                continue;
            }
            let mode = if (src, dst) == (15, 14) {
                CouplingModeV2::RsaPhaseToFrequency
            } else {
                CouplingModeV2::PhaseHarmonic
            };
            edges_v2.push(organ_edge(src, dst, mode, 1));
        }
    }
    CompiledKuramotoProgramV2 {
        schema: COMPILED_KURAMOTO_SCHEMA_V2.to_string(),
        model_version: COMPILED_KURAMOTO_V2_MODEL_VERSION.to_string(),
        dt_s: 0.001,
        slow_decimation: DEFAULT_SLOW_DECIMATION,
        seed: 42,
        node_ids: (0..20).map(|idx| format!("organ_{idx}")).collect(),
        node_roles: vec![None; 20],
        omega_rad_s: (0..20)
            .map(|idx| {
                if idx == 16 {
                    TAU * 0.05
                } else if idx == 17 {
                    TAU * 0.15
                } else {
                    TAU * (6.0 + 0.4 * (idx as f64))
                }
            })
            .collect(),
        mu: vec![1.0; 20],
        noise_sigma: vec![0.1; 20],
        initial_re: vec![1.0; 20],
        initial_im: vec![0.0; 20],
        edges: edges_v2,
        target_indices: (0..10).collect(),
        prior_sha256: None,
        program_sha256: None,
    }
}

// Compare each special edge with a first harmonic at the same gain and delay.
// Step beyond the 12 ms delay so the source has left its initial phase.
fn check_organ_modes(program: &CompiledKuramotoProgramV2) {
    let mut probe = CompiledKuramotoV2::new(program.clone()).expect("valid extended V2 workload");
    let expected = probe.step_n(24);
    for (target, mode, order) in [
        (2, CouplingModeV2::PacPhaseToAmplitude, 1),
        (1, CouplingModeV2::PhaseHarmonic, 2),
    ] {
        let mut control = program.clone();
        let edge = control
            .edges
            .iter_mut()
            .find(|edge| edge.source == 6 && edge.target == target)
            .expect("missing long-range edge from node 6");
        assert_eq!((edge.mode, edge.n_order, edge.m_order), (mode, order, 1));
        edge.mode = CouplingModeV2::PhaseHarmonic;
        edge.n_order = 1;
        let observed = CompiledKuramotoV2::new(control)
            .expect("valid control")
            .step_n(24);
        let delta = (expected.re[target] - observed.re[target]).abs()
            + (expected.im[target] - observed.im[target]).abs();
        assert!(
            delta.is_finite() && delta > 0.0,
            "inactive edge 6 -> {target}"
        );
    }
}

fn bench_organ_step(c: &mut Criterion) {
    let local = local_organ_program();
    assert_eq!(local.edges.len(), 108);
    let mut extended = local.clone();
    extended.edges.extend([
        organ_edge(6, 2, CouplingModeV2::PacPhaseToAmplitude, 1),
        organ_edge(6, 1, CouplingModeV2::PhaseHarmonic, 2),
    ]);
    check_organ_modes(&extended);

    let mut baseline = CompiledKuramotoV2::new(local).expect("valid local V2 workload");
    let mut mixed = CompiledKuramotoV2::new(extended).expect("valid extended V2 workload");
    c.bench_function("compiled_kuramoto_v2_n20_4organ", |b| {
        b.iter(|| baseline.step())
    });
    c.bench_function("compiled_kuramoto_v2_n20_4organ_pac_h2", |b| {
        b.iter(|| mixed.step())
    });
}

criterion_group!(benches, bench_physics_step, bench_organ_step);
criterion_main!(benches);
