// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Objective Audio Quality Oracle

//! Stable facade for deterministic sample-domain quality observations.
//!
//! A failed threshold yields a valid report with `passed == false`; malformed
//! PCM or configuration yields an error. Receipt verification checks canonical
//! report consistency, not authorship or a signature from a trusted analyser.
//!
//! # Example
//! ```
//! use fluctara_audio::{BinauralGenerator, QualityConfig, analyze_quality, verify_quality_report};
//! let (left, right) = BinauralGenerator::new(48_000).generate(220.0, 6.0, 0.1, 0.0, 24_000);
//! let report = analyze_quality(&[left, right], &[], &QualityConfig::default())?;
//! assert!(report.passed);
//! assert!(verify_quality_report(&report));
//! assert!(report.integrated_lufs.is_some());
//! # Ok::<(), String>(())
//! ```

mod analysis;
mod channel;
mod codec;
mod contracts;
mod mastering;
mod receipt;
mod spectral;

pub use analysis::analyze_quality;
pub use channel::{cycle_alignment_error, observe_channel, observe_seam};
pub use codec::observe_codec_survival;
pub use contracts::{
    ChannelObservation, ChannelPairObservation, ChannelSpectralObservation,
    CodecSurvivalObservation, MasteringPlan, MidSideSpectralObservation, QUALITY_ALGORITHM,
    QUALITY_REPORT_SCHEMA, QualityConfig, QualityReport, QualityViolation, SeamObservation,
    SpectralObservation,
};
pub use mastering::{apply_mastering_gain, plan_mastering_gain};
pub use receipt::verify_quality_report;

#[cfg(test)]
mod tests;
