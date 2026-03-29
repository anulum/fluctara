// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Lib

//! Protocol engine — brainwave targets, phase sequencing, adaptive transitions.
//!
//! Defines entrainment protocols as sequences of [`ProtocolPhase`] steps, each
//! targeting a specific [`BrainwaveBand`] at a given intensity. The [`ProtocolRunner`]
//! drives playback with tick-based progression and state snapshots.

pub mod phase;
pub mod protocol;
pub mod runner;
pub mod target;

pub use phase::{PhaseKind, ProtocolPhase, TransitionStyle};
pub use protocol::{Protocol, ProtocolCategory, all_protocols};
pub use runner::{PhaseSnapshot, ProtocolRunner, RunnerState};
pub use target::{BrainwaveBand, FrequencyTarget};
