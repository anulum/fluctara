// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Closed-Loop Default Oscillator Programme

//! The compiled four-node Kuramoto programme the engine loads until a host supplies
//! its own: slow-oscillation, theta, respiratory and gamma nodes with their couplings.

use core::f64::consts::TAU;
use fluctara_physics::{
    COMPILED_KURAMOTO_MODEL_NAME, COMPILED_KURAMOTO_MODEL_VERSION, COMPILED_KURAMOTO_SCHEMA_V1,
    CompiledDirectedEdge, CompiledKuramotoProgramV1, CompiledObjectiveKind,
    ObservationProjectionLink, OscillatorRole, PrcKind, StimulusChannelSpec, StimulusCouplingLink,
};

pub(super) fn default_worklet_kuramoto_program() -> CompiledKuramotoProgramV1 {
    CompiledKuramotoProgramV1 {
        schema: COMPILED_KURAMOTO_SCHEMA_V1.to_owned(),
        model_name: COMPILED_KURAMOTO_MODEL_NAME.to_owned(),
        model_version: COMPILED_KURAMOTO_MODEL_VERSION.to_owned(),
        program_sha256: "7f4a2e91c80b3d5619a4f08e2c7b6d1350a9e4f281c7d30b6e95a214c8f0d371"
            .to_owned(),
        calibrated: false,
        passport_sha256: None,
        iaf_source_record_id: None,
        breath_resonance_source_record_id: None,
        illustrative: true,
        frequency_recipe: "closedloop_worklet_4node_default_v1".to_owned(),
        seed: 0xC105_ED10_09F4_01A7,
        dt_s: 0.001,
        objective: CompiledObjectiveKind::PhaseSynchronisation,
        node_names: vec![
            "frontal_slow_oscillation".to_owned(),
            "hippocampal_cortical_theta".to_owned(),
            "auditory_cortical_gamma".to_owned(),
            "cardiorespiratory_baroreflex".to_owned(),
        ],
        node_roles: vec![
            Some(OscillatorRole::SlowOscillation),
            Some(OscillatorRole::Theta),
            Some(OscillatorRole::Gamma),
            Some(OscillatorRole::Respiratory),
        ],
        omega_rad_s: vec![TAU * 0.85, TAU * 6.0, TAU * 40.0, TAU * 0.10],
        sigma: vec![0.02, 0.03, 0.04, 0.01],
        prc_kinds: vec![
            PrcKind::TypeI,
            PrcKind::TypeIi,
            PrcKind::TypeIi,
            PrcKind::TypeI,
        ],
        initial_phases_rad: vec![0.0, 0.5, 1.0, 0.0],
        edges: vec![
            CompiledDirectedEdge {
                src: 0,
                dst: 1,
                coupling_rad_s: 1.2,
                delay_s: 0.012,
                phase_offset_rad: 0.0,
                plastic: false,
            },
            CompiledDirectedEdge {
                src: 1,
                dst: 2,
                coupling_rad_s: 2.0,
                delay_s: 0.006,
                phase_offset_rad: 0.0,
                plastic: false,
            },
            CompiledDirectedEdge {
                src: 3,
                dst: 1,
                coupling_rad_s: 0.8,
                delay_s: 0.025,
                phase_offset_rad: 0.0,
                plastic: false,
            },
            CompiledDirectedEdge {
                src: 1,
                dst: 0,
                coupling_rad_s: 0.9,
                delay_s: 0.012,
                phase_offset_rad: 0.0,
                plastic: false,
            },
        ],
        stimulus_channels: vec![StimulusChannelSpec {
            channel_id: "acoustic_worklet_drive".to_owned(),
            initial_phase_rad: 0.0,
            omega_rad_s: TAU * 6.0,
            drive: 0.0,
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
                gain_rad_s: 2.2,
                phase_offset_rad: 0.0,
            },
            StimulusCouplingLink {
                osc_idx: 2,
                stim_idx: 0,
                gain_rad_s: 2.5,
                phase_offset_rad: 0.0,
            },
            StimulusCouplingLink {
                osc_idx: 3,
                stim_idx: 0,
                gain_rad_s: 1.1,
                phase_offset_rad: 0.0,
            },
        ],
        observation_channel_count: 4,
        observation_links: vec![
            ObservationProjectionLink {
                osc_idx: 0,
                obs_idx: 0,
                weight_rad_s: 3.5,
            },
            ObservationProjectionLink {
                osc_idx: 1,
                obs_idx: 1,
                weight_rad_s: 4.0,
            },
            ObservationProjectionLink {
                osc_idx: 3,
                obs_idx: 2,
                weight_rad_s: 3.0,
            },
            ObservationProjectionLink {
                osc_idx: 2,
                obs_idx: 3,
                weight_rad_s: 2.5,
            },
        ],
        target_indices: vec![0, 1, 2, 3],
        cluster_indices: vec![],
        metastability_window: 64,
        plasticity_enabled: false,
        plasticity_eta: 0.0,
        plasticity_decay: 0.0,
        plasticity_beta_rad: 0.0,
    }
}
