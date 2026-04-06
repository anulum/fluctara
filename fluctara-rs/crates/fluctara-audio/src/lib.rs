// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Lib

//! Audio synthesis engine for consciousness-grade entrainment.

use std::f64::consts::TAU;
use once_cell::sync::Lazy;

pub mod binaural;
pub mod chaos;
pub mod cymatics;
pub mod generative;
pub mod isochronic;
pub mod mixer;
pub mod noise;
pub mod somatic;
pub mod soundscape;
pub mod spatial;
pub mod vibrana;
pub mod webxr;

pub use binaural::BinauralGenerator;
pub use chaos::{AttractorType, ChaosEngine, ChaosPoint};
pub use generative::{GenerativeConfig, GenerativeEngine};
pub use isochronic::IsochronicGenerator;
pub use mixer::{CarrierConfig, CarrierType, MixerConfig, MultiCarrierMixer};
pub use noise::{NoiseColor, NoiseGenerator};
pub use somatic::{HapticPattern, SomaticEngine, SomaticNode};
pub use soundscape::{SoundscapeType, generate_soundscape};
pub use spatial::{Position3D, SpatialProcessor};
pub use vibrana::{VibranaSyncResult, sync_with_entrainment};
pub use webxr::{XRMapper, XRNode};

pub const SIN_LUT_SIZE: usize = 8192;
pub static SIN_LUT: Lazy<Vec<f32>> = Lazy::new(|| {
    let mut table = Vec::with_capacity(SIN_LUT_SIZE * 2 + 2);
    let inv_frac_scale = 1.0 / 524288.0; // 1 / 2^19
    for i in 0..=SIN_LUT_SIZE {
        let v1 = (i as f64 * TAU / SIN_LUT_SIZE as f64).sin() as f32;
        let v2 = (((i + 1) % SIN_LUT_SIZE) as f64 * TAU / SIN_LUT_SIZE as f64).sin() as f32;
        table.push(v1);
        table.push(((v2 - v1) * inv_frac_scale as f32));
    }
    table
});

#[inline(always)]
pub fn fast_sin(x: f64) -> f32 {
    let x_pos = x.rem_euclid(TAU);
    let idx_f = x_pos * (SIN_LUT_SIZE as f64 / TAU);
    let idx = (idx_f as usize).min(SIN_LUT_SIZE - 1);
    let frac = (idx_f - idx as f64) as f32;
    
    let v1 = SIN_LUT[idx * 2];
    let diff_scaled = SIN_LUT[idx * 2 + 1];
    v1 + diff_scaled * (frac * 524288.0)
}

pub const DEFAULT_SAMPLE_RATE: u32 = 44100;

pub fn version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}
