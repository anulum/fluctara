// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Fluctara Engine PyO3 FFI Bindings

//! CPython bindings for the Fluctara Rust workspace.
//!
//! The extension exposes selected core, audio, protocol, signal-model, and
//! experimental numerical APIs through PyO3. Rust vectors and Python containers
//! generally cross the boundary by conversion or allocation; callers should not
//! assume zero-copy behavior. Only explicitly detached operations release the
//! Python GIL while Rust work runs.
//!
//! Many validation failures are translated to `ValueError`, while panic behavior
//! and other errors remain those of the wrapped implementation. The binding does
//! not add measurement provenance, scientific validity, hardware qualification,
//! or clinical meaning to a Rust result. API compatibility is governed jointly
//! by the Python package surface and the compiled extension version.

// This crate measures zero undocumented public items, so the ratchet becomes a
// denial here: the cross-language documentation standard requires a scope that
// reaches zero to close permanently rather than remain a figure someone has to
// keep re-checking. Its surface is reached from Python through PyO3, so it is
// public API rather than an internal layer.
#![deny(missing_docs)]

use std::sync::Arc;

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyDict;

use fluctara_core::knowledge::ExternalKnowledge;
use fluctara_core::nli::ExternalNli;
use fluctara_core::{CoherenceScorer, InMemoryKnowledge, SafetyKernel, StreamingKernel};
use fluctara_types::score::CoherenceScore;
use fluctara_types::{FluctaraConfig, StreamSession};

use fluctara_audio::{
    AttractorType, BinauralGenerator, BoneConductionRouteConfig, ChaosEngine, ChaosPoint,
    DEFAULT_DC_BLOCKER_HZ, DEFAULT_LIMITER_CEILING_DBTP, DEFAULT_LIMITER_LOOKAHEAD_MS,
    DEFAULT_LIMITER_RELEASE_MS, DEFAULT_UNCALIBRATED_PROXY_EAV_A8_FS,
    DEFAULT_UNCALIBRATED_PROXY_ELV_A8_FS, DEFAULT_VIRTUAL_BASS_CROSSOVER_HZ,
    DEFAULT_VIRTUAL_BASS_MIX, DEFAULT_VIRTUAL_BASS_UPPER_HZ, GenerativeConfig, GenerativeEngine,
    HapticPattern, IsochronicGenerator, LookaheadTruePeakLimiter, MonauralBeatGenerator,
    MultiCarrierMixer, NoiseColor, NoiseGenerator, PartitionedConvolver, Position3D, QualityConfig,
    QualityReport, ShokzBoneConductionRouter, SomaticEngine, SomaticScreenConfirmation,
    SpatialAmProcessor, SpatialProcessor, StereoPartitionedConvolver, SymmetricDcBlocker,
    SyntheticRoomPreset, TactileProfileShaper, TactileTransducerId, TuningLatticeKind,
    VibrationDoseConfig, VibrationDoseTracker, VibrationWeighting, VirtualBassConfig,
    VirtualBassProcessor, XRMapper, all_tactile_transducer_profiles_json, analyze_quality,
    audio_fingerprint, convolve_stereo_loudness_compensated, fingerprint_similarity,
    generate_synthetic_room_ir, limit_stereo_true_peak,
    mixer::{CarrierConfig, MixNormalisationMode, MixerConfig},
    observe_codec_survival, plan_mastering_gain, tactile_transducer_profile_json,
};
use fluctara_consciousness::{
    DEFAULT_LIVE_SUBSAMPLE_MAX, DEFAULT_TOPOLOGY_BUDGET_MS, PGBOConfig, PGBOEngine, TCBOConfig,
    TCBOController, TCBOControllerConfig, TCBOObserver, TopologicalSummary,
    vietoris_rips_summary_budgeted,
};
use fluctara_entrainment::{BrainwaveBand, Protocol, ProtocolRunner, RunnerState, all_protocols};
use fluctara_evs::{EVSConfig, EVSScorer};
use fluctara_llm::ArcaneSapienceEngine;
use fluctara_physics::{
    CompiledKuramotoSnapshot, CompiledKuramotoV1, L16Controller, RuntimeSensorObservation,
    SECFunctional, UPDEState, UPDEStepper, l16_closure::L16CostInputs, params::N_LAYERS,
};
use fluctara_sc::StochasticSCPN;
use fluctara_ssgf::{SSGFConfig, SSGFEngine};

mod bindings;
mod functional;
mod samples;
mod sonification;

// ─── Module Registration ────────────────────────────────────────────

/// Register the compiled FLUCTARA extension without importing Python package code.
#[pymodule]
fn fluctara_engine(m: &Bound<'_, PyModule>) -> PyResult<()> {
    bindings::register(m)?;
    functional::register(m)?;
    sonification::register(m)?;
    Ok(())
}
