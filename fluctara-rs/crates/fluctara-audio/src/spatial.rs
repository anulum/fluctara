// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Spatial

//! Analytic azimuth and distance cues for stereo positioning.
//!
//! Converts mono signal to binaural stereo using:
//! - ITD (Interaural Time Difference) from head shadow model
//! - ILD (Interaural Level Difference), frequency-dependent
//! - Distance attenuation (inverse distance law)
//!
//! These are scalar gains and integer delays, not measured HRTF convolution.
//! Elevation is retained in the position record but is not used by the processor.

use serde::{Deserialize, Serialize};

use crate::DEFAULT_SAMPLE_RATE;

const SPEED_OF_SOUND: f64 = 343.0; // m/s at 20C
const HEAD_RADIUS: f64 = 0.0875; // m (~8.75 cm)
const MIN_DISTANCE: f64 = 0.1; // m
const REFERENCE_DISTANCE: f64 = 1.0; // m (0 dB reference)

/// 3D source position in spherical coordinates.
#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
pub struct Position3D {
    /// Azimuth in degrees. 0 = front, positive = right, range [-180, 180].
    pub azimuth: f64,
    /// Elevation in degrees. 0 = level, positive = up, range [-90, 90].
    pub elevation: f64,
    /// Distance in meters from listener head center.
    pub distance: f64,
}

impl Default for Position3D {
    fn default() -> Self {
        Self {
            azimuth: 0.0,
            elevation: 0.0,
            distance: 1.0,
        }
    }
}

/// Stateless mono-to-stereo gain and integer-delay processor at a fixed clock.
pub struct SpatialProcessor {
    sample_rate: u32,
}

impl SpatialProcessor {
    /// Construct a validated spatial processor at `sample_rate` frames per second.
    ///
    /// # Errors
    /// Returns an error string when `sample_rate` is zero.
    pub fn try_new(sample_rate: u32) -> Result<Self, &'static str> {
        if sample_rate == 0 {
            return Err("sample_rate must be > 0");
        }
        Ok(Self { sample_rate })
    }

    /// Construct at `sample_rate` frames per second.
    ///
    /// # Panics
    /// Panics when `sample_rate` is zero. Prefer [`Self::try_new`] at FFI boundaries.
    pub fn new(sample_rate: u32) -> Self {
        Self::try_new(sample_rate).expect("sample_rate must be > 0")
    }

    /// Interaural Time Difference in seconds.
    /// Positive = delay left ear (sound from right).
    pub fn itd(&self, azimuth_deg: f64) -> f64 {
        let az = azimuth_deg.to_radians();
        (HEAD_RADIUS / SPEED_OF_SOUND) * az.sin()
    }

    /// Interaural Level Difference as (left_gain, right_gain).
    /// ILD is frequency-dependent: minimal below 500 Hz, maximal above 2000 Hz.
    pub fn ild(&self, azimuth_deg: f64, frequency_hz: f64) -> (f64, f64) {
        let az = azimuth_deg.to_radians();
        let ild_factor = ((frequency_hz - 500.0) / 1500.0).clamp(0.0, 1.0);
        let shadow = ild_factor * 0.3 * az.sin().abs();

        if azimuth_deg >= 0.0 {
            (1.0 - shadow, 1.0)
        } else {
            (1.0, 1.0 - shadow)
        }
    }

    /// Distance attenuation gain (inverse distance law).
    pub fn distance_gain(&self, distance: f64) -> f64 {
        (REFERENCE_DISTANCE / distance.max(MIN_DISTANCE)).min(1.0)
    }

    /// Process mono signal into binaural stereo based on source position.
    ///
    /// `frequency_hz` is the dominant frequency of the signal (for ILD calculation).
    /// The output slices must have exactly `mono.len()` frames. Samples replace
    /// existing output; there is no filter history between calls. Elevation is
    /// ignored. A delay as long as the buffer is omitted, and shorter delays
    /// zero the leading frames and discard the trailing ones.
    ///
    /// # Panics
    /// Unequal lengths panic in debug builds; shorter outputs also panic on
    /// indexing in release builds. Position and frequency finiteness is unchecked.
    pub fn process(
        &self,
        mono: &[f32],
        position: &Position3D,
        frequency_hz: f64,
        left: &mut [f32],
        right: &mut [f32],
    ) {
        debug_assert_eq!(mono.len(), left.len());
        debug_assert_eq!(mono.len(), right.len());
        let n = mono.len();

        let itd = self.itd(position.azimuth);
        let itd_samples = (itd.abs() * self.sample_rate as f64).round() as usize;
        let (gain_l, gain_r) = self.ild(position.azimuth, frequency_hz);
        let dist_gain = self.distance_gain(position.distance);

        let gl = (gain_l * dist_gain) as f32;
        let gr = (gain_r * dist_gain) as f32;

        // Apply gains
        for i in 0..n {
            left[i] = mono[i] * gl;
            right[i] = mono[i] * gr;
        }

        // Apply ITD as integer sample delay
        if itd > 0.0 && itd_samples > 0 && itd_samples < n {
            // Sound from right → delay left ear
            left.copy_within(..n - itd_samples, itd_samples);
            for s in &mut left[..itd_samples] {
                *s = 0.0;
            }
        } else if itd < 0.0 && itd_samples > 0 && itd_samples < n {
            // Sound from left → delay right ear
            right.copy_within(..n - itd_samples, itd_samples);
            for s in &mut right[..itd_samples] {
                *s = 0.0;
            }
        }
    }

    /// Process mono to binaural, returning new (left, right) buffers.
    pub fn spatialize(
        &self,
        mono: &[f32],
        position: &Position3D,
        frequency_hz: f64,
    ) -> (Vec<f32>, Vec<f32>) {
        let n = mono.len();
        let mut left = vec![0.0f32; n];
        let mut right = vec![0.0f32; n];
        self.process(mono, position, frequency_hz, &mut left, &mut right);
        (left, right)
    }
}

impl Default for SpatialProcessor {
    fn default() -> Self {
        Self::new(DEFAULT_SAMPLE_RATE)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn itd_zero_at_front() {
        let sp = SpatialProcessor::default();
        assert!(sp.itd(0.0).abs() < 1e-10);
    }

    #[test]
    fn itd_max_at_90_degrees() {
        let sp = SpatialProcessor::default();
        let max_itd = HEAD_RADIUS / SPEED_OF_SOUND;
        assert!((sp.itd(90.0) - max_itd).abs() < 1e-6);
    }

    #[test]
    fn itd_symmetric() {
        let sp = SpatialProcessor::default();
        assert!((sp.itd(45.0) + sp.itd(-45.0)).abs() < 1e-10);
    }

    #[test]
    fn ild_equal_at_front() {
        let sp = SpatialProcessor::default();
        let (l, r) = sp.ild(0.0, 1000.0);
        assert!((l - r).abs() < 1e-10);
    }

    #[test]
    fn ild_right_louder_for_positive_azimuth() {
        let sp = SpatialProcessor::default();
        let (l, r) = sp.ild(60.0, 2000.0);
        assert!(
            r > l,
            "right={r:.4} should be > left={l:.4} for source on right"
        );
    }

    #[test]
    fn ild_minimal_at_low_frequency() {
        let sp = SpatialProcessor::default();
        let (l, r) = sp.ild(90.0, 100.0);
        assert!((l - r).abs() < 0.05, "ILD should be minimal at 100Hz");
    }

    #[test]
    fn distance_attenuation() {
        let sp = SpatialProcessor::default();
        assert!((sp.distance_gain(1.0) - 1.0).abs() < 1e-10);
        assert!((sp.distance_gain(2.0) - 0.5).abs() < 1e-10);
        assert!((sp.distance_gain(0.5) - 1.0).abs() < 1e-10); // capped at 1.0
    }

    #[test]
    fn spatialize_output_length() {
        let sp = SpatialProcessor::default();
        let mono = vec![1.0f32; 1000];
        let pos = Position3D::default();
        let (l, r) = sp.spatialize(&mono, &pos, 400.0);
        assert_eq!(l.len(), 1000);
        assert_eq!(r.len(), 1000);
    }

    #[test]
    fn front_center_equal_channels() {
        let sp = SpatialProcessor::default();
        let mono: Vec<f32> = (0..1000).map(|i| (i as f32 * 0.01).sin()).collect();
        let pos = Position3D {
            azimuth: 0.0,
            elevation: 0.0,
            distance: 1.0,
        };
        let (l, r) = sp.spatialize(&mono, &pos, 400.0);
        for (a, b) in l.iter().zip(r.iter()) {
            assert!((a - b).abs() < 1e-6, "front-center should have equal L/R");
        }
    }

    #[test]
    fn far_source_quieter() {
        let sp = SpatialProcessor::default();
        let mono = vec![1.0f32; 100];
        let near = Position3D {
            azimuth: 0.0,
            elevation: 0.0,
            distance: 1.0,
        };
        let far = Position3D {
            azimuth: 0.0,
            elevation: 0.0,
            distance: 5.0,
        };
        let (l_near, _) = sp.spatialize(&mono, &near, 400.0);
        let (l_far, _) = sp.spatialize(&mono, &far, 400.0);
        let rms = |buf: &[f32]| {
            (buf.iter().map(|s| (*s as f64).powi(2)).sum::<f64>() / buf.len() as f64).sqrt()
        };
        assert!(rms(&l_far) < rms(&l_near), "far source should be quieter");
    }
}
