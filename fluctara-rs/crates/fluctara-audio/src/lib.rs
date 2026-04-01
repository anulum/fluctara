// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Lib

//! Audio synthesis engine for consciousness-grade entrainment.
//!
//! Provides binaural beat generation, isochronic tones, colored noise,
//! HRTF-based spatial positioning, and multi-carrier mixing.

pub mod binaural;
pub mod cymatics;
pub mod isochronic;
pub mod mixer;
pub mod noise;
pub mod soundscape;
pub mod spatial;
pub mod vibrana;
pub mod chaos;
pub mod generative;
pub mod webxr;
pub mod somatic;

pub use binaural::BinauralGenerator;
pub use isochronic::IsochronicGenerator;
pub use mixer::{CarrierConfig, CarrierType, MixerConfig, MultiCarrierMixer};
pub use noise::{NoiseColor, NoiseGenerator};
pub use soundscape::{SoundscapeType, generate_soundscape};
pub use spatial::{Position3D, SpatialProcessor};
pub use vibrana::{VibranaSyncResult, sync_with_entrainment};
pub use chaos::{AttractorType, ChaosEngine, ChaosPoint};
pub use generative::{GenerativeConfig, GenerativeEngine};
pub use webxr::{XRMapper, XRNode};
pub use somatic::{HapticPattern, SomaticEngine, SomaticNode};

/// Default sample rate (CD quality). Engine supports up to 192 kHz.
pub const DEFAULT_SAMPLE_RATE: u32 = 44100;

pub fn version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}
