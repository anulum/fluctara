// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available

//! Audio synthesis engine for consciousness-grade entrainment.
//!
//! Provides binaural beat generation, isochronic tones, colored noise,
//! HRTF-based spatial positioning, and multi-carrier mixing.

pub mod binaural;
pub mod cymatics;
pub mod isochronic;
pub mod mixer;
pub mod noise;
pub mod spatial;

pub use binaural::BinauralGenerator;
pub use isochronic::IsochronicGenerator;
pub use mixer::{CarrierConfig, CarrierType, MixerConfig, MultiCarrierMixer};
pub use noise::{NoiseColor, NoiseGenerator};
pub use spatial::{Position3D, SpatialProcessor};

/// Default sample rate (CD quality). Engine supports up to 192 kHz.
pub const DEFAULT_SAMPLE_RATE: u32 = 44100;

pub fn version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}
