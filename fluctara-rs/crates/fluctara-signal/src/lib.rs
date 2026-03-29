// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available

//! Signal processing: FFT, HRV analysis, EEG band power, coherence, digital filters.

pub mod coherence;
pub mod correlation;
pub mod edf;
pub mod eeg;
pub mod fft;
pub mod filters;
pub mod hrv;
pub mod voice_analysis;

pub use coherence::{CoherenceEngine, heart_brain_coherence, phase_locking_value};
pub use eeg::{ArtifactType, BandPower, BrainwaveBand, EEGProcessor, classify_artifact, permutation_entropy};
pub use fft::{FFTProcessor, welch_psd};
pub use filters::{BiquadFilter, FilterType};
pub use hrv::{HRVAnalyzer, HRVMetrics, HRVState};
