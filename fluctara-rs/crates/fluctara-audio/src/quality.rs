// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Objective Audio Quality Oracle

//! Stable facade for deterministic sample-domain quality observations.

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
    ChannelObservation, ChannelPairObservation, CodecSurvivalObservation, MasteringPlan,
    QUALITY_ALGORITHM, QUALITY_REPORT_SCHEMA, QualityConfig, QualityReport, QualityViolation,
    SeamObservation, SpectralObservation,
};
pub use mastering::{apply_mastering_gain, plan_mastering_gain};
pub use receipt::verify_quality_report;

#[cfg(test)]
mod tests;
