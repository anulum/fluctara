// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Lib

//! In-memory protocol catalogue and caller-driven phase progression.
//!
//! Defines entrainment protocols as sequences of [`ProtocolPhase`] steps, each
//! targeting a specific [`BrainwaveBand`] at a given intensity. The [`ProtocolRunner`]
//! advances protocol state with supplied ticks and parameter snapshots.
//!
//! Target frequencies are in hertz, phase durations are in seconds, and
//! gain parameters are stored without range validation. The
//! runner advances catalogue state; it does not schedule an audio device,
//! confirm delivered timing, or measure a participant response. Protocol and
//! band names are descriptive presets, not efficacy or clinical claims.

#![deny(missing_docs)]

/// Phase labels and frequency transition curves.
pub mod phase;
/// Owned protocols and six built-in catalogue constructors.
pub mod protocol;
/// Caller-driven state machine and parameter snapshots.
pub mod runner;
/// Nominal bands, classification and unvalidated targets.
pub mod target;

pub use phase::{PhaseKind, ProtocolPhase, TransitionStyle};
pub use protocol::{Protocol, ProtocolCategory, all_protocols};
pub use runner::{PhaseSnapshot, ProtocolRunner, RunnerState};
pub use target::{BrainwaveBand, FrequencyTarget};
