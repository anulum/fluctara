// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — WebAssembly Audio Synthesizer

//! Browser-facing WebAssembly bindings for deterministic audio generation.
//!
//! The crate builds `fluctara-audio` without its native ONNX/parallel feature.
//! [`WasmAudioSynthesizer::generate_binaural`] returns interleaved stereo
//! `Float32Array` data (`L, R, L, R, …`); isochronic generation returns mono
//! samples. Frequencies are hertz, amplitude is a floating-point sample scale,
//! and `num_samples` counts frames for binaural output.
//!
//! These calls allocate returned arrays and do not schedule Web Audio, calibrate
//! output level, negotiate a device, or prove that a browser delivered the
//! requested timing. The host must validate parameters, enforce exposure and
//! channel constraints, and handle browser permission/suspension behavior.

// This crate measures zero undocumented public items, so the ratchet becomes a
// denial here: a scope that reaches zero closes permanently rather than staying
// a figure someone has to re-check. Every item below is reached from JavaScript,
// where the compiler checks nothing about how it is called, so what the
// documentation says is the only contract a caller has.
#![deny(missing_docs)]

mod audio;
mod convolution;
mod harmony;
mod loopback;
mod physics;
mod signal;
mod tactile;

/// Sub-5 ms `AudioWorkletGlobalScope` and typed WebAssembly closed-loop engine bindings.
pub mod closedloop;
/// Main-thread and AudioWorklet WebAssembly bindings for real-time vocal toning and Bhramari biofeedback.
pub mod vocal;
pub use vocal::{
    WasmVocalToningTracker, vocal_worklet_create, vocal_worklet_destroy, vocal_worklet_input_ptr,
    vocal_worklet_max_staging_samples, vocal_worklet_process, vocal_worklet_reset,
    vocal_worklet_set_target_hz, vocal_worklet_telemetry_len, vocal_worklet_telemetry_ptr,
    wasm_analyze_vocal_toning_frame,
};

pub use closedloop::{
    MAX_PROGRAM_UTF8_BYTES, WasmBurgArPredictor, WasmClosedLoopEngine, WasmSleepCueGate,
    WasmSspeForecaster, closedloop_worklet_configure_sleep_gate_from_staging,
    closedloop_worklet_configure_slot, closedloop_worklet_configure_sspe_from_staging,
    closedloop_worklet_create, closedloop_worklet_destroy, closedloop_worklet_disable_sleep_gate,
    closedloop_worklet_disable_sspe_slot, closedloop_worklet_ingest_staged_samples,
    closedloop_worklet_ingest_staging_ptr, closedloop_worklet_left_out_ptr,
    closedloop_worklet_load_program_utf8, closedloop_worklet_max_quantum_frames,
    closedloop_worklet_observe_sleep_imu, closedloop_worklet_program_scratch_ptr,
    closedloop_worklet_render_quantum, closedloop_worklet_report_ring_overflow,
    closedloop_worklet_reset, closedloop_worklet_reset_trust, closedloop_worklet_right_out_ptr,
    closedloop_worklet_set_max_phase_variance, closedloop_worklet_set_mode,
    closedloop_worklet_set_pac_parameters, closedloop_worklet_set_plas_thresholds,
    closedloop_worklet_set_route_profile, closedloop_worklet_sspe_last_variance_rad2,
    closedloop_worklet_telemetry_len, closedloop_worklet_telemetry_ptr,
    closedloop_worklet_unplug_slot,
};

pub use audio::{
    WasmAudioSynthesizer, WasmLookaheadTruePeakLimiter, WasmMonauralBeatGenerator,
    WasmSpatialAmProcessor, WasmSymmetricDcBlocker, WasmVirtualBassProcessor,
};
pub use convolution::{WasmPartitionedConvolver, WasmStereoPartitionedConvolver};
pub use harmony::{WasmTonnetzHarmonyEngine, wasm_tuning_lattice_frequency_hz};
pub use loopback::{
    WasmLoopbackQualifier, loopback_qual_analyze, loopback_qual_bundle_len,
    loopback_qual_bundle_ptr, loopback_qual_capture_len, loopback_qual_capture_ptr,
    loopback_qual_create, loopback_qual_destroy, loopback_qual_meta_cap, loopback_qual_meta_ptr,
    loopback_qual_probe_len, loopback_qual_probe_ptr,
};
pub use physics::{WasmCompiledKuramoto, WasmCompiledKuramotoV2};
pub use signal::{WasmArtifactPipeline, WasmSensorProjector};
pub use tactile::{
    WasmShokzBoneConductionRouter, WasmTactileProfileShaper, wasm_tactile_profiles_json,
};
