// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Lib

//! Sample-domain audio and body-transducer signal synthesis.
//!
//! This crate generates binaural, isochronic, noise, spatial, somatic, and
//! procedural ambience buffers and provides objective mastering/quality
//! observations. Frequencies are in hertz, durations are in seconds or sample
//! frames as documented by each API, and floating-point samples conventionally
//! use the full-scale interval `[-1.0, 1.0]`. Generators may allocate buffers;
//! callers must validate rates, lengths, amplitudes, channel layouts, and finite
//! inputs before routing output to hardware.
//!
//! The default `native` feature enables ONNX and parallel native components.
//! WebAssembly consumers disable it and retain deterministic DSP generators.
//! The native generative-model adapter returns errors instead of audio when a
//! model is missing or invalid, inference fails, or output is empty or
//! non-finite; it never substitutes silence.
//!
//! Procedural comfort sound is an independent mix layer. Its presence does not
//! establish carrier preservation, audibility, safe exposure, entrainment, or
//! therapeutic efficacy; those require separate quality and evidence gates.
//!
//! # Example
//!
//! ```
//! use fluctara_audio::BinauralGenerator;
//!
//! let generator = BinauralGenerator::new(48_000);
//! let (left, right) = generator.generate(220.0, 6.0, 0.1, 0.0, 480);
//! assert_eq!((left.len(), right.len()), (480, 480));
//! ```

#![deny(missing_docs)]
#![forbid(unsafe_code)]

use once_cell::sync::Lazy;
use std::f64::consts::TAU;

/// Additive stereo oscillators, chirps, and stateful chaos modulation.
pub mod binaural;
/// Fixed-parameter attractors integrated by fourth-order Runge–Kutta steps.
pub mod chaos;
/// Real-time non-uniform Gardner partitioned overlap-save FFT convolution and synthetic modal IRs.
pub mod convolution_ir;
#[cfg(feature = "native")]
pub mod cymatics;
/// File-based EBU Mode measurements and declared native-rate profiles.
pub mod ebu;
/// Bounded decoded-PCM fingerprints for similarity triage.
pub mod fingerprint;
/// Narrowband velvet-pink carriers, chord-voiced triads, and A-weighted dose metering.
pub mod functional;
#[cfg(feature = "native")]
pub mod generative;
/// Pinned recorded material a granular ambient source reads.
pub mod grain_library;
/// Stateless granular render of recorded ambient material.
pub mod granular;
/// Mono pulse envelopes with replacement and additive buffer APIs.
pub mod isochronic;
/// Stereo session mixing and separately labelled multichannel carrier buffers.
pub mod mixer;
/// Native monaural-beat synthesis and phase-locked spatial amplitude modulation.
pub mod monaural;
/// Seeded coloured-noise streams with persistent random and filter state.
pub mod noise;
/// Objective audio-quality observations, reports, and mastering plans.
pub mod quality;
/// Decorative geometry and audio-to-visual parameter mappings.
pub mod sacred_geometry;
/// Sample-domain haptic patterns and declarative twenty-node body labels.
pub mod somatic;
/// Deterministic phase-continuous sinusoidal sonification rendering.
pub mod sonification;
/// Procedural ambience, environmental mixing, and bounded integrity observations.
pub mod soundscape;
/// Governed procedural source catalogue and deterministic asset builds.
pub mod soundscape_library;
/// Analytic azimuth/distance stereo positioning without measured HRTF filters.
pub mod spatial;
/// Shared phase-continuous binaural and isochronic synthesizer for native and WASM hosts.
pub mod stateful_synth;
/// Bounded phase and seeded-noise kernels matching the Studio player's worklets.
pub mod studio_stream;
/// Primary-source vibroacoustic transducer calibration profiles, ISO vibration-dose tracking, and bone-conduction routing.
pub mod tactile_profiles;
/// Deterministic Neo-Riemannian 5-limit Just-Intonation Tonnetz procedural harmony engine.
pub mod tonnetz_harmony;
/// Microtonal cultural and mathematical tuning lattices.
pub mod tuning_lattice;
/// Psychoacoustic virtual bass, lookahead true-peak limiting, and symmetric DC blocking.
pub mod virtual_bass;
/// Declarative spherical coordinates for immersive decorative nodes.
pub mod webxr;

pub use binaural::BinauralGenerator;
pub use chaos::{AttractorType, ChaosEngine, ChaosPoint, MAX_CHAOS_STATE_COORD};
pub use convolution_ir::{
    CONVOLUTION_BLOCK_SIZE, CONVOLUTION_CEILING_DBTP, CONVOLUTION_FFT_SIZE, ConvolvedStereoResult,
    MAX_IR_DURATION_SECONDS, MAX_IR_SAMPLES, PartitionedConvolver, StereoPartitionedConvolver,
    SyntheticRoomPreset, convolve_stereo_loudness_compensated, generate_synthetic_room_ir,
};
pub use ebu::{
    AudioRateProfile, ChannelRole, EbuModeMeasurement, audio_rate_profile, default_channel_roles,
    measure_ebu_mode,
};
pub use fingerprint::{
    AUDIO_FINGERPRINT_ALGORITHM, FINGERPRINT_BANDS, FINGERPRINT_SAMPLE_RATE_HZ,
    FINGERPRINT_SEGMENTS, FINGERPRINT_WINDOW_FRAMES, audio_fingerprint, fingerprint_similarity,
};
pub use fluctara_dsp_core::{
    BinauralCore, Biquad, DeclickSlew, IsochronicCore, KWeightingFilter, KWeightingStereo,
    PhaseAccumulator32, PhaseAccumulator64, StereoBiquad, StereoBlockProcessor, StudioNoiseCore,
    StudioTonalCore, VelvetPinkCore, VelvetPinkCoreConfig, bandpass_biquad, k_weighting_biquads,
    k_weighting_coefficients,
};
pub use functional::{
    AcousticDoseSnapshot, AcousticDoseTracker, ChordVoicing, DAILY_DOSE_REFERENCE_DBA,
    DEFAULT_CEILING_DBTP, DEFAULT_REFERENCE_SPL_DBA, DEFAULT_TARGET_LUFS, DoseStatus,
    EIGHT_HOUR_SECONDS, HarmonicTriadConfig, LoudnessMasterResult, MAX_FUNCTIONAL_SAMPLES,
    TuningProfile, VelvetPinkConfig, generate_harmonic_triad, generate_velvet_pink_carrier,
    normalise_lufs_dbtp,
};
#[cfg(feature = "native")]
pub use generative::{GenerativeConfig, GenerativeEngine};
pub use grain_library::{
    GRAIN_LIBRARY_CREST_AUTHORITY, GRAIN_LIBRARY_SCHEMA, GrainClipRecord, GrainLibrary,
    GrainLibraryCrest, GrainLibraryManifest, MAX_ADMITTED_CREST_LINEAR, MAX_CLIP_PEAK,
    TARGET_CLIP_RMS, load_library, parse_manifest, verify_payload,
};
pub use granular::{
    GrainClipExtent, GrainSchedule, MAX_OVERLAP, MIN_OVERLAP, ROUGHNESS_BAND_HZ, active_grains,
    admissible_offsets, grain_reads, grain_window, render_grains,
};
pub use isochronic::{IsochronicGenerator, MAX_EDGE_MS};
pub use mixer::{CarrierConfig, CarrierType, MixNormalisationMode, MixerConfig, MultiCarrierMixer};
pub use monaural::{MonauralBeatGenerator, SpatialAmProcessor};
pub use noise::{NoiseColor, NoiseGenerator};
pub use quality::{
    ChannelObservation, ChannelPairObservation, ChannelSpectralObservation,
    CodecSurvivalObservation, MasteringPlan, MidSideSpectralObservation, QualityConfig,
    QualityReport, QualityViolation, SeamObservation, SpectralObservation, analyze_quality,
    apply_mastering_gain, cycle_alignment_error, observe_channel, observe_codec_survival,
    observe_seam, plan_mastering_gain, verify_quality_report,
};
pub use sacred_geometry::{VisualSyncResult, sync_with_entrainment};
pub use somatic::{HapticPattern, SomaticEngine, SomaticNode};
pub use sonification::{
    SONIFICATION_RENDER_SCHEMA, SONIFICATION_RENDERER_VERSION, SonificationEvent,
    SonificationRenderManifest, SonificationRenderOutcome, SonificationRenderRequest,
    render_sonification,
};
pub use soundscape::{
    BED_CARRIER_BALANCE_AUTHORITY, BED_TO_CARRIER_RATIO_STEP_DB, BED_TO_CARRIER_RATIO_STEPS_DB,
    BedCarrierBalance, BedRoute, CarrierBalancePolicy, ENVIRONMENTAL_INTEGRITY_ALGORITHM,
    ENVIRONMENTAL_MIX_SCHEMA, ENVIRONMENTAL_RECEIPT_SCHEMA, EnvironmentalCrossfade,
    EnvironmentalKind, EnvironmentalMixConfig, EnvironmentalMixOutcome, EnvironmentalMixReceipt,
    EnvironmentalSource, GRANULAR_SOURCE_VERSION, GranularMixMaterial, GranularSourceSpec,
    IntegrityProbe, LocalProbeObservation, LocalSignalChecks, MAX_BED_TO_CARRIER_RATIO_DB,
    MAX_DERIVED_BED_GAIN_DB, MIN_BED_TO_CARRIER_RATIO_DB, MIN_OBSERVED_CYCLES, ObservationInterval,
    PROCEDURAL_SOURCE_VERSION, ProbeKind, ProbeObservation, REFERENCE_BED_TO_CARRIER_RATIO_DB,
    SOURCE_CREST_AUTHORITY, SoundscapeType, SourceCrestObservation, StemReceipt,
    ULTRASONIC_BED_GUARD_CUTOFF_HZ, ULTRASONIC_BED_GUARD_STOPBAND_HZ, apply_ultrasonic_bed_guard,
    generate_soundscape, generate_soundscape_guarded, mix_environmental_soundscape,
    mix_environmental_soundscape_guarded, mix_environmental_soundscape_with_material,
    observe_probe_interval, observe_source_crest, solve_bed_carrier_balance,
    verify_environmental_mix_receipt,
};
pub use soundscape_library::{
    ACTIVE_SOURCE_VERSION, BoundGranularSource, EXTENDED_SOURCE_VERSION,
    EXTENDED_USE_WINDOW_SECONDS, GRANULAR_CATALOGUE_VERSION, GRANULAR_LONG_GRAIN_MS,
    GRANULAR_REFERENCE_OVERLAP, GRANULAR_SHORT_GRAIN_MS, GranularScheduleProfile,
    RepetitionObservation, SOUNDSCAPE_BUILD_MANIFEST_SCHEMA, SOUNDSCAPE_BUILD_SCHEMA,
    SOUNDSCAPE_LIBRARY_SCHEMA, SOUNDSCAPE_LIBRARY_VERSION, SoundscapeAccessibility,
    SoundscapeBuildManifest, SoundscapeBuildOutcome, SoundscapeBuildRequest,
    SoundscapeLevelProfile, SoundscapeLifecycle, SoundscapeProvenance, SoundscapeSafetyLabels,
    SoundscapeSourceClass, SoundscapeSourceVersion, bind_granular_catalogue_source,
    build_procedural_soundscape_asset, extended_soundscape_catalogue, get_soundscape_source,
    granular_soundscape_catalogue, soundscape_catalogue, verify_soundscape_build_manifest,
};
pub use spatial::{Position3D, SpatialProcessor};
pub use stateful_synth::StatefulAudioSynthesizer;
pub use studio_stream::{
    DEFAULT_STUDIO_NOISE_RAMP_FRAMES, LinearParameterRamp, MAX_STUDIO_BLOCK_FRAMES,
    STUDIO_PARAMETER_RAMP_SECONDS, StudioNoiseStream, StudioStreamError, StudioTonalConfig,
    StudioTonalStream, studio_parameter_ramp_frames,
};
pub use tactile_profiles::{
    BoneConductionRouteConfig, DEFAULT_UNCALIBRATED_PROXY_EAV_A8_FS,
    DEFAULT_UNCALIBRATED_PROXY_ELV_A8_FS, FourChannelAirBoneOutput, ISO_2631_CALIBRATED_AUTHORITY,
    ISO_2631_EAV_A8_M_S2, ISO_2631_EAV_VDV_M_S175, ISO_2631_ELV_A8_M_S2, ISO_2631_ELV_VDV_M_S175,
    ISO_2631_PROXY_AUTHORITY, ISO_5349_CALIBRATED_AUTHORITY, ISO_5349_EAV_A8_M_S2,
    ISO_5349_ELV_A8_M_S2, ISO_5349_PROXY_AUTHORITY, MAX_BONE_CONDUCTION_DELAY_MS,
    MAX_TACTILE_SAMPLE_RATE_HZ, MIN_BONE_CONDUCTION_TRIM_DB, MIN_TACTILE_SAMPLE_RATE_HZ,
    ProvenanceScalar, RESONANCE_DAMPING_GAIN_DB, RESONANCE_DAMPING_Q, ShokzBoneConductionRouter,
    SomaticScreenConfirmation, TACTILE_CEILING_DBFS, TACTILE_CEILING_GAIN, TACTILE_MAX_HZ,
    TACTILE_MIN_HZ, TactileProfileShaper, TactileTransducerId, TactileTransducerProfile,
    ValueProvenance, VibrationDoseConfig, VibrationDoseSnapshot, VibrationDoseStatus,
    VibrationDoseTracker, VibrationWeighting, all_tactile_transducer_profiles,
    all_tactile_transducer_profiles_json, apply_tactile_ceiling_f32, compute_monotonic_dose_taper,
    tactile_transducer_profile, tactile_transducer_profile_json,
};
pub use tonnetz_harmony::{
    CANONICAL_5LIMIT_RATIOS, MAX_CHORD_DURATION_S, MAX_TONNETZ_ANCHOR_HZ, MAX_TONNETZ_BEAT_HZ,
    MIN_CHORD_DURATION_S, MIN_TONNETZ_ANCHOR_HZ, MIN_TRANSITION_S, SYNTONIC_COMMA_RATIO,
    TonnetzConfig, TonnetzEntrainmentMode, TonnetzHarmonyEngine, TonnetzSnapshot, TonnetzTransform,
    TriadMode, TriadState, canonical_five_limit_ratio, parsimonious_voice_lead,
    unanchored_multiplicative_comma_drift_cents,
};
pub use tuning_lattice::{
    BOHLEN_PIERCE_FRACTIONS, FIVE_LIMIT_JUST_FRACTIONS, MAQAM_BAYATI_CENTS, MAQAM_HIJAZ_CENTS,
    MAQAM_RAST_CENTS, PELOG_CENTS, PYTHAGOREAN_FRACTIONS, SHRUTI_22_FRACTIONS, SLENDRO_CENTS,
    TuningLatticeKind,
};
pub use virtual_bass::{
    DEFAULT_DC_BLOCKER_HZ, DEFAULT_LIMITER_CEILING_DBTP, DEFAULT_LIMITER_LOOKAHEAD_MS,
    DEFAULT_LIMITER_RELEASE_MS, DEFAULT_VIRTUAL_BASS_CROSSOVER_HZ, DEFAULT_VIRTUAL_BASS_MIX,
    DEFAULT_VIRTUAL_BASS_UPPER_HZ, LookaheadTruePeakLimiter, SymmetricDcBlocker, VirtualBassConfig,
    VirtualBassProcessor, limit_stereo_true_peak,
};
pub use webxr::{XRMapper, XRNode};

/// Number of equal phase intervals in one turn of the sine interpolation table.
pub const SIN_LUT_SIZE: usize = 8192;
/// Lazy pairs of sine value and scaled forward difference, including an endpoint.
///
/// Pair `i` contains `sin(i * TAU / SIN_LUT_SIZE)` and its next-value difference
/// divided by `2^19`; the latter is multiplied by the fractional phase bits.
pub static SIN_LUT: Lazy<Vec<f32>> = Lazy::new(|| {
    let mut table = Vec::with_capacity(SIN_LUT_SIZE * 2 + 2);
    let inv_frac_scale = 1.0 / 524288.0; // 1 / 2^19
    for i in 0..=SIN_LUT_SIZE {
        let v1 = (i as f64 * TAU / SIN_LUT_SIZE as f64).sin() as f32;
        let v2 = (((i + 1) % SIN_LUT_SIZE) as f64 * TAU / SIN_LUT_SIZE as f64).sin() as f32;
        table.push(v1);
        table.push((v2 - v1) * inv_frac_scale as f32);
    }
    table
});

#[inline(always)]
/// Approximate sine of a finite phase in radians by linear table interpolation.
///
/// Negative and multiple-turn phases wrap with `rem_euclid(TAU)`. Non-finite
/// phases are not rejected and can produce non-finite samples.
pub fn fast_sin(x: f64) -> f32 {
    let x_pos = x.rem_euclid(TAU);
    let idx_f = x_pos * (SIN_LUT_SIZE as f64 / TAU);
    let idx = (idx_f as usize).min(SIN_LUT_SIZE - 1);
    let frac = (idx_f - idx as f64) as f32;

    let v1 = SIN_LUT[idx * 2];
    let diff_scaled = SIN_LUT[idx * 2 + 1];
    v1 + diff_scaled * (frac * 524288.0)
}

/// Default generator clock in samples per second; APIs may accept other rates.
pub const DEFAULT_SAMPLE_RATE: u32 = 44100;

/// Return the crate package version embedded at compile time.
pub fn version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::f64::consts::{FRAC_PI_2, PI, TAU};

    #[test]
    fn fast_sin_matches_std_at_key_points() {
        let cases = [0.0, FRAC_PI_2, PI, 3.0 * FRAC_PI_2, TAU];
        for &x in &cases {
            let expected = x.sin() as f32;
            let got = fast_sin(x);
            assert!(
                (got - expected).abs() < 1e-3,
                "fast_sin({x}) = {got}, expected {expected}"
            );
        }
    }

    #[test]
    fn fast_sin_negative_input() {
        let x: f64 = -1.5;
        let expected = x.sin() as f32;
        let got = fast_sin(x);
        assert!(
            (got - expected).abs() < 1e-3,
            "fast_sin({x}) = {got}, expected {expected}"
        );
    }

    #[test]
    fn fast_sin_large_input_wraps() {
        let x = 100.0 * TAU + 0.5;
        let expected = (0.5_f64).sin() as f32;
        let got = fast_sin(x);
        assert!(
            (got - expected).abs() < 1e-3,
            "fast_sin({x}) = {got}, expected {expected}"
        );
    }

    #[test]
    fn fast_sin_sweep_max_error_below_threshold() {
        let n = 10000;
        let mut max_err: f32 = 0.0;
        for i in 0..n {
            let x = i as f64 * TAU / n as f64;
            let err = (fast_sin(x) - x.sin() as f32).abs();
            if err > max_err {
                max_err = err;
            }
        }
        assert!(
            max_err < 5e-3,
            "fast_sin max error over full sweep: {max_err}"
        );
    }

    #[test]
    fn sin_lut_size_correct() {
        assert_eq!(SIN_LUT_SIZE, 8192);
        assert_eq!(SIN_LUT.len(), (SIN_LUT_SIZE + 1) * 2);
    }
}
