// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Lib

//! Numeric signal-processing primitives.
//!
//! The crate provides FFT/PSD, filters, HRV, EEG band summaries, correlation,
//! coherence, pitch, EDF serialization, and experimental integrated-information
//! calculations. Sampling rates and frequencies are in hertz; RR intervals are
//! milliseconds where documented; buffer layout and normalization are specific
//! to each API. Functions operating on bare slices cannot infer units, channel
//! sites, clocks, calibration, artifacts, or missingness.
//!
//! Some low-level routines assert structural preconditions such as radix-2 FFT
//! length. Validate dimensions and finite inputs at external boundaries. A
//! computed biomarker, phase-locking value, or information metric is not by
//! itself a diagnosis, validated measure, causal result, or proof of entrainment.

pub mod coherence;
pub mod correlation;
pub mod edf;
pub mod eeg;
pub mod fft;
pub mod filters;
pub mod hrv;
pub mod integrated_information;
pub mod voice_analysis;

pub use coherence::{CoherenceAnalyzer, heart_brain_coherence, phase_locking_value};
pub use eeg::{
    ArtifactType, BandPower, BrainwaveBand, EEGProcessor, classify_artifact, permutation_entropy,
};
pub use fft::{FFTProcessor, welch_psd};
pub use filters::{BiquadFilter, ButterworthBandpass, FilterType};
pub use hrv::{HRVAnalyzer, HRVMetrics, HRVState};
pub use integrated_information::{integrated_information, integrated_information_nats};
