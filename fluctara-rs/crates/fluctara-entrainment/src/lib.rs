// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available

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
