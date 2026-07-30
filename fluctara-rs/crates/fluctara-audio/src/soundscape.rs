// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Soundscape Generator

//! Seeded procedural ambience: rain, ocean, forest, wind, drone, and bowls.
//!
//! These previews are synthesized from noise and tones; no model inference or
//! field recording is involved. They are comfort/masking layers, not proof that
//! an independently mixed carrier remains perceptible or functionally intact.

use std::f64::consts::PI;

/// Soundscape types.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SoundscapeType {
    Rain,
    Ocean,
    Forest,
    Wind,
    Fireplace,
    SingingBowls,
    Drone,
    Custom,
}

impl SoundscapeType {
    pub fn parse(s: &str) -> Self {
        match s {
            "rain" => Self::Rain,
            "ocean" => Self::Ocean,
            "forest" => Self::Forest,
            "wind" => Self::Wind,
            "fireplace" => Self::Fireplace,
            "singing_bowls" => Self::SingingBowls,
            "drone" => Self::Drone,
            _ => Self::Custom,
        }
    }
}

/// Generate a soundscape preview (mono, float32 samples).
/// Returns (samples, rms).
pub fn generate_soundscape(
    soundscape_type: SoundscapeType,
    sample_rate: u32,
    duration_s: f64,
    intensity: f64,
    seed: u64,
) -> (Vec<f32>, f32) {
    let n = (sample_rate as f64 * duration_s) as usize;
    let mut rng = SimpleRng(seed.wrapping_add(1));
    let mut samples = vec![0.0f32; n];

    // Generate white noise base
    for s in &mut samples {
        *s = rng.next_normal_fast() * intensity as f32;
    }

    match soundscape_type {
        SoundscapeType::Rain | SoundscapeType::Ocean => {
            // Pink noise filter (Paul Kellet 3-tap IIR)
            let mut b0 = 0.0f32;
            let mut b1 = 0.0f32;
            let mut b2 = 0.0f32;
            for s in &mut samples {
                b0 = 0.99886 * b0 + *s * 0.0555179;
                b1 = 0.99332 * b1 + *s * 0.0750759;
                b2 = 0.96900 * b2 + *s * 0.153_852;
                *s = b0 + b1 + b2 + *s * 0.5362;
            }
        }
        SoundscapeType::Drone => {
            let sr = sample_rate as f64;
            for (i, s) in samples.iter_mut().enumerate() {
                let t = i as f64 / sr;
                *s = (intensity as f32)
                    * crate::fast_sin(2.0 * PI * 60.0 * t)
                    * (1.0f32 + 0.3f32 * crate::fast_sin(2.0 * PI * 0.1 * t));
            }
        }
        SoundscapeType::SingingBowls => {
            let sr = sample_rate as f64;
            let freqs = [174.0, 285.0, 396.0, 528.0];
            for (i, s) in samples.iter_mut().enumerate() {
                let t = i as f64 / sr;
                let mut val = 0.0;
                for &f in &freqs {
                    val += crate::fast_sin(2.0 * PI * f * t) as f64 * (-0.5 * t).exp();
                }
                *s = (val * intensity / freqs.len() as f64) as f32;
            }
        }
        _ => {}
    }

    // Normalise
    let peak = samples.iter().fold(0.0f32, |mx, &v| mx.max(v.abs()));
    if peak > 1e-12 {
        let scale = intensity as f32 / peak;
        for s in &mut samples {
            *s *= scale;
        }
    }

    let rms = (samples.iter().map(|&s| (s * s) as f64).sum::<f64>() / n as f64).sqrt() as f32;
    (samples, rms)
}

struct SimpleRng(u64);

impl SimpleRng {
    fn next_u64(&mut self) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0
    }

    fn next_f32(&mut self) -> f32 {
        (self.next_u64() >> 40) as f32 / 16777216.0
    }

    fn next_normal_fast(&mut self) -> f32 {
        let sum: f32 = self.next_f32() + self.next_f32() + self.next_f32() + self.next_f32();
        (sum - 2.0) * 1.73205
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_rain_length() {
        let (samples, _) = generate_soundscape(SoundscapeType::Rain, 44100, 1.0, 0.5, 42);
        assert_eq!(samples.len(), 44100);
    }

    #[test]
    fn test_drone_not_silent() {
        let (_, rms) = generate_soundscape(SoundscapeType::Drone, 44100, 1.0, 0.8, 42);
        assert!(rms > 0.01);
    }

    #[test]
    fn test_singing_bowls() {
        let (samples, _) = generate_soundscape(SoundscapeType::SingingBowls, 44100, 0.5, 0.5, 42);
        assert!(!samples.is_empty());
    }
}
