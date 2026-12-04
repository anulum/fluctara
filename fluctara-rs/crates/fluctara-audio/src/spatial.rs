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
//! - Woodworth spherical-head ITD (Interaural Time Difference) with front/back
//!   symmetry across the interaural axis and canonical `[-180°, 180°]` azimuth
//!   wrapping
//! - ILD (Interaural Level Difference), frequency-dependent
//! - Distance attenuation (inverse distance law)
//! - A stateful fractional-delay ring buffer for click-free chunked streaming
//!
//! These are analytic scalar gains and fractional interaural delays, not
//! measured HRTF convolution. Elevation is retained in the position record but
//! is not used by the processor.

use serde::{Deserialize, Serialize};

use crate::DEFAULT_SAMPLE_RATE;

const SPEED_OF_SOUND: f64 = 343.0; // m/s at 20 C
const HEAD_RADIUS: f64 = 0.0875; // m (~8.75 cm)
const MIN_DISTANCE: f64 = 0.1; // m
const REFERENCE_DISTANCE: f64 = 1.0; // m (0 dB reference)
const MAX_SAMPLE_RATE_HZ: u32 = 1_536_000;
const MAX_WOODWORTH_ITD_S: f64 =
    (HEAD_RADIUS / SPEED_OF_SOUND) * (std::f64::consts::FRAC_PI_2 + 1.0);

/// Fold an arbitrary azimuth angle in degrees into `[-180.0, 180.0]`.
///
/// Positive multiples of `180°` (such as `+180°` or `+540°`) stay at `+180.0`,
/// negative multiples (such as `-180°`) stay at `-180.0`, and non-finite angles
/// fall back to `0.0` (front-centre).
#[must_use]
pub fn wrap_azimuth_deg(azimuth_deg: f64) -> f64 {
    if !azimuth_deg.is_finite() {
        return 0.0;
    }
    let mut wrapped = (azimuth_deg + 180.0).rem_euclid(360.0) - 180.0;
    if wrapped == -180.0 && azimuth_deg > 0.0 {
        wrapped = 180.0;
    }
    if wrapped == 0.0 { 0.0 } else { wrapped }
}

#[inline]
fn lateral_angle_deg(wrapped_deg: f64) -> f64 {
    let abs_deg = wrapped_deg.abs();
    abs_deg.min(180.0 - abs_deg)
}

#[inline]
fn sanitize_sample(sample: f32) -> f32 {
    if sample.is_finite() { sample } else { 0.0 }
}

/// 3D source position in spherical coordinates.
#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
pub struct Position3D {
    /// Azimuth in degrees. 0 = front, positive = right; arbitrary angles wrap into `[-180, 180]`.
    pub azimuth: f64,
    /// Elevation in degrees. 0 = level, positive = up, range [-90, 90].
    pub elevation: f64,
    /// Distance in metres from listener head centre.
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

/// Mono-to-stereo gain and Woodworth fractional-delay processor at a fixed clock.
///
/// [`Self::process`] and [`Self::spatialize_stream`] maintain a circular delay
/// ring across consecutive blocks so chunk boundaries do not introduce leading
/// zero clicks or drop delays shorter than the block length. [`Self::spatialize`]
/// performs a one-shot render from a silent delay history without mutating the
/// streaming ring.
#[derive(Debug, Clone)]
pub struct SpatialProcessor {
    sample_rate: u32,
    delay_ring: Vec<f32>,
    write_pos: usize,
}

impl SpatialProcessor {
    /// Construct a validated spatial processor at `sample_rate` frames per second.
    ///
    /// # Errors
    /// Returns an error string when `sample_rate` is zero or exceeds `1_536_000` Hz.
    pub fn try_new(sample_rate: u32) -> Result<Self, &'static str> {
        if sample_rate == 0 {
            return Err("sample_rate must be > 0");
        }
        if sample_rate > MAX_SAMPLE_RATE_HZ {
            return Err("sample_rate must be <= 1536000");
        }
        let max_delay_samples = (MAX_WOODWORTH_ITD_S * f64::from(sample_rate)).ceil() as usize;
        let ring_len = max_delay_samples + 2;
        Ok(Self {
            sample_rate,
            delay_ring: vec![0.0f32; ring_len],
            write_pos: 0,
        })
    }

    /// Construct at `sample_rate` frames per second.
    ///
    /// # Panics
    /// Panics when `sample_rate` is zero or exceeds `1_536_000` Hz. Prefer
    /// [`Self::try_new`] at FFI boundaries.
    pub fn new(sample_rate: u32) -> Self {
        Self::try_new(sample_rate).expect("sample_rate must lie in 1..=1536000")
    }

    /// Return the configured sample rate in frames per second.
    #[must_use]
    pub fn sample_rate(&self) -> u32 {
        self.sample_rate
    }

    /// Clear the internal fractional-delay ring so streaming resumes from silence.
    pub fn reset(&mut self) {
        self.delay_ring.fill(0.0);
        self.write_pos = 0;
    }

    /// Woodworth spherical-head Interaural Time Difference in seconds.
    ///
    /// Positive values delay the left ear (sound from the right); negative values
    /// delay the right ear (sound from the left). Angles are wrapped into
    /// `[-180°, 180°]` and folded symmetrically across the interaural axis
    /// (`±90°`). Non-finite angles return `0.0`.
    #[must_use]
    pub fn itd(&self, azimuth_deg: f64) -> f64 {
        let wrapped_deg = wrap_azimuth_deg(azimuth_deg);
        let lateral_deg = lateral_angle_deg(wrapped_deg);
        if lateral_deg == 0.0 {
            return 0.0;
        }
        let lateral_rad = lateral_deg.to_radians();
        let mag = (HEAD_RADIUS / SPEED_OF_SOUND) * (lateral_rad + lateral_rad.sin());
        mag.copysign(wrapped_deg)
    }

    /// Interaural Level Difference as `(left_gain, right_gain)`.
    ///
    /// ILD is frequency-dependent: minimal below 500 Hz, maximal above 2000 Hz.
    /// Azimuth is wrapped into `[-180°, 180°]` so left/right ear attenuation
    /// always agrees with [`Self::itd`]. Non-finite arguments return `(1.0, 1.0)`.
    #[must_use]
    pub fn ild(&self, azimuth_deg: f64, frequency_hz: f64) -> (f64, f64) {
        if !azimuth_deg.is_finite() || !frequency_hz.is_finite() {
            return (1.0, 1.0);
        }
        let wrapped_deg = wrap_azimuth_deg(azimuth_deg);
        let lateral_deg = lateral_angle_deg(wrapped_deg);
        if lateral_deg == 0.0 {
            return (1.0, 1.0);
        }
        let ild_factor = ((frequency_hz - 500.0) / 1500.0).clamp(0.0, 1.0);
        let shadow = ild_factor * 0.3 * lateral_deg.to_radians().sin();

        if wrapped_deg > 0.0 {
            (1.0 - shadow, 1.0)
        } else {
            (1.0, 1.0 - shadow)
        }
    }

    /// Distance attenuation gain (inverse distance law, capped at `1.0`).
    ///
    /// Non-finite `NaN` distances fall back to `1.0`; positive infinity yields `0.0`.
    #[must_use]
    pub fn distance_gain(&self, distance: f64) -> f64 {
        if distance.is_nan() {
            return 1.0;
        }
        (REFERENCE_DISTANCE / distance.max(MIN_DISTANCE)).min(1.0)
    }

    fn cue_parameters(
        &self,
        position: &Position3D,
        frequency_hz: f64,
    ) -> (f64, usize, f64, f32, f32) {
        let itd = self.itd(position.azimuth);
        let max_delay = (self.delay_ring.len() - 2) as f64;
        let delay_samples = (itd.abs() * f64::from(self.sample_rate)).min(max_delay);
        let int_delay = delay_samples.floor() as usize;
        let frac = delay_samples - int_delay as f64;
        let (gain_l, gain_r) = self.ild(position.azimuth, frequency_hz);
        let dist_gain = self.distance_gain(position.distance);

        let gl = (gain_l * dist_gain) as f32;
        let gr = (gain_r * dist_gain) as f32;
        (itd, int_delay, frac, gl, gr)
    }

    /// Stream mono samples into binaural stereo using the stateful fractional-delay ring.
    ///
    /// `frequency_hz` is the dominant frequency of the signal (for ILD calculation).
    /// Samples replace existing output over the shared prefix length and advance the
    /// internal delay ring without allocating. Non-finite input samples are replaced
    /// with `0.0` before entering the ring so history cannot be poisoned. Elevation
    /// is ignored.
    ///
    /// # Panics
    /// Unequal slice lengths panic in debug builds; release builds process the
    /// minimum length across `mono`, `left`, and `right`.
    pub fn process(
        &mut self,
        mono: &[f32],
        position: &Position3D,
        frequency_hz: f64,
        left: &mut [f32],
        right: &mut [f32],
    ) {
        debug_assert_eq!(mono.len(), left.len());
        debug_assert_eq!(mono.len(), right.len());
        let n = mono.len().min(left.len()).min(right.len());

        let (itd, int_delay, frac, gl, gr) = self.cue_parameters(position, frequency_hz);
        let ring_len = self.delay_ring.len();
        let one_minus_frac = 1.0 - frac;

        for i in 0..n {
            let x = sanitize_sample(mono[i]);
            let wp = self.write_pos;
            self.delay_ring[wp] = x;

            if itd > 0.0 {
                // Sound from right -> fractionally delay left ear.
                let idx0 = (wp + ring_len - int_delay) % ring_len;
                let idx1 = (wp + ring_len - int_delay - 1) % ring_len;
                let delayed = (f64::from(self.delay_ring[idx0]) * one_minus_frac
                    + f64::from(self.delay_ring[idx1]) * frac) as f32;
                left[i] = delayed * gl;
                right[i] = x * gr;
            } else if itd < 0.0 {
                // Sound from left -> fractionally delay right ear.
                let idx0 = (wp + ring_len - int_delay) % ring_len;
                let idx1 = (wp + ring_len - int_delay - 1) % ring_len;
                let delayed = (f64::from(self.delay_ring[idx0]) * one_minus_frac
                    + f64::from(self.delay_ring[idx1]) * frac) as f32;
                left[i] = x * gl;
                right[i] = delayed * gr;
            } else {
                left[i] = x * gl;
                right[i] = x * gr;
            }

            self.write_pos = if wp + 1 == ring_len { 0 } else { wp + 1 };
        }
    }

    /// Stream mono to binaural, returning newly allocated `(left, right)` buffers
    /// while preserving fractional-delay history across consecutive calls.
    #[must_use]
    pub fn spatialize_stream(
        &mut self,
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

    /// One-shot render of mono to binaural stereo from a zeroed delay history.
    ///
    /// Leaves the streaming delay ring untouched so independent renders never leak
    /// tail history across calls.
    #[must_use]
    pub fn spatialize(
        &self,
        mono: &[f32],
        position: &Position3D,
        frequency_hz: f64,
    ) -> (Vec<f32>, Vec<f32>) {
        let n = mono.len();
        let mut left = vec![0.0f32; n];
        let mut right = vec![0.0f32; n];

        let (itd, int_delay, frac, gl, gr) = self.cue_parameters(position, frequency_hz);
        let one_minus_frac = 1.0 - frac;

        if itd == 0.0 {
            for i in 0..n {
                let x = sanitize_sample(mono[i]);
                left[i] = x * gl;
                right[i] = x * gr;
            }
            return (left, right);
        }

        for i in 0..n {
            let x = sanitize_sample(mono[i]);
            let s0 = if i >= int_delay {
                f64::from(sanitize_sample(mono[i - int_delay]))
            } else {
                0.0
            };
            let s1 = if i > int_delay {
                f64::from(sanitize_sample(mono[i - int_delay - 1]))
            } else {
                0.0
            };
            let delayed = (s0 * one_minus_frac + s1 * frac) as f32;
            if itd > 0.0 {
                left[i] = delayed * gl;
                right[i] = x * gr;
            } else {
                left[i] = x * gl;
                right[i] = delayed * gr;
            }
        }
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
    fn wrap_azimuth_canonical_and_non_finite() {
        assert_eq!(wrap_azimuth_deg(0.0), 0.0);
        assert_eq!(wrap_azimuth_deg(90.0), 90.0);
        assert_eq!(wrap_azimuth_deg(-90.0), -90.0);
        assert_eq!(wrap_azimuth_deg(180.0), 180.0);
        assert_eq!(wrap_azimuth_deg(-180.0), -180.0);
        assert_eq!(wrap_azimuth_deg(270.0), -90.0);
        assert_eq!(wrap_azimuth_deg(-270.0), 90.0);
        assert_eq!(wrap_azimuth_deg(360.0), 0.0);
        assert_eq!(wrap_azimuth_deg(540.0), 180.0);
        assert_eq!(wrap_azimuth_deg(f64::NAN), 0.0);
        assert_eq!(wrap_azimuth_deg(f64::INFINITY), 0.0);
    }

    #[test]
    fn itd_zero_at_front_and_rear() {
        let sp = SpatialProcessor::default();
        assert_eq!(sp.itd(0.0), 0.0);
        assert_eq!(sp.itd(180.0), 0.0);
        assert_eq!(sp.itd(-180.0), 0.0);
        assert_eq!(sp.itd(360.0), 0.0);
    }

    #[test]
    fn itd_matches_woodworth_max_at_90_degrees() {
        let sp = SpatialProcessor::default();
        let woodworth_max = (HEAD_RADIUS / SPEED_OF_SOUND) * (std::f64::consts::FRAC_PI_2 + 1.0);
        assert!((sp.itd(90.0) - woodworth_max).abs() < 1e-12);
        assert!(
            sp.itd(90.0) > 6.55e-4 && sp.itd(90.0) < 6.57e-4,
            "Woodworth max ITD at 90 deg should be ~656 us, got {:.2} us",
            sp.itd(90.0) * 1e6
        );
    }

    #[test]
    fn itd_and_ild_front_back_and_left_right_symmetric() {
        let sp = SpatialProcessor::default();
        assert_eq!(sp.itd(45.0), -sp.itd(-45.0));
        assert_eq!(sp.itd(30.0), sp.itd(150.0));
        assert_eq!(sp.itd(-30.0), sp.itd(-150.0));
        assert_eq!(sp.ild(30.0, 2000.0), sp.ild(150.0, 2000.0));
        assert_eq!(sp.ild(-30.0, 2000.0), sp.ild(-150.0, 2000.0));
    }

    #[test]
    fn azimuth_270_agrees_with_minus_90_for_both_itd_and_ild() {
        let sp = SpatialProcessor::new(48_000);
        let itd_270 = sp.itd(270.0);
        let itd_m90 = sp.itd(-90.0);
        let ild_270 = sp.ild(270.0, 2000.0);
        let ild_m90 = sp.ild(-90.0, 2000.0);

        assert_eq!(itd_270, itd_m90);
        assert!(itd_270 < 0.0, "270 deg is left ear -> must delay right ear");
        assert_eq!(ild_270, ild_m90);
        assert!(
            ild_270.1 < ild_270.0,
            "270 deg is left ear -> must attenuate right ear, got {ild_270:?}"
        );

        let pos_270 = Position3D {
            azimuth: 270.0,
            elevation: 0.0,
            distance: 1.0,
        };
        let pos_m90 = Position3D {
            azimuth: -90.0,
            elevation: 0.0,
            distance: 1.0,
        };
        let mono: Vec<f32> = (0..256).map(|i| (i as f32 * 0.07).sin()).collect();
        assert_eq!(
            sp.spatialize(&mono, &pos_270, 2000.0),
            sp.spatialize(&mono, &pos_m90, 2000.0)
        );
    }

    #[test]
    fn ild_equal_at_front_and_non_finite() {
        let sp = SpatialProcessor::default();
        assert_eq!(sp.ild(0.0, 1000.0), (1.0, 1.0));
        assert_eq!(sp.ild(180.0, 2000.0), (1.0, 1.0));
        assert_eq!(sp.ild(f64::NAN, 2000.0), (1.0, 1.0));
        assert_eq!(sp.ild(45.0, f64::NAN), (1.0, 1.0));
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
        assert_eq!(sp.distance_gain(f64::NAN), 1.0);
        assert_eq!(sp.distance_gain(f64::INFINITY), 0.0);
    }

    #[test]
    fn fractional_delay_matches_woodworth_sub_sample_centroid() {
        let sp = SpatialProcessor::new(8_000);
        let mut mono = vec![0.0f32; 64];
        mono[10] = 1.0;
        let pos = Position3D {
            azimuth: 10.0,
            elevation: 0.0,
            distance: 1.0,
        };
        let (l, r) = sp.spatialize(&mono, &pos, 400.0);
        let sum_l: f64 = l.iter().map(|&v| f64::from(v)).sum();
        let sum_r: f64 = r.iter().map(|&v| f64::from(v)).sum();
        let centroid_l: f64 = l
            .iter()
            .enumerate()
            .map(|(i, &v)| i as f64 * f64::from(v))
            .sum::<f64>()
            / sum_l;
        let centroid_r: f64 = r
            .iter()
            .enumerate()
            .map(|(i, &v)| i as f64 * f64::from(v))
            .sum::<f64>()
            / sum_r;
        let expected_samples = sp.itd(10.0) * 8_000.0;
        assert!(
            ((centroid_l - centroid_r) - expected_samples).abs() < 1e-5,
            "measured delay {:.6} != Woodworth {:.6}",
            centroid_l - centroid_r,
            expected_samples
        );
    }

    #[test]
    fn stateful_chunked_process_matches_whole_render_bit_for_bit() {
        let sr = 48_000u32;
        let mono: Vec<f32> = (0..512)
            .map(|i| (2.0 * std::f64::consts::PI * 440.0 * (i as f64) / f64::from(sr)).sin() as f32)
            .collect();
        let pos = Position3D {
            azimuth: 60.0,
            elevation: 0.0,
            distance: 1.2,
        };

        let sp_ref = SpatialProcessor::new(sr);
        let (whole_l, whole_r) = sp_ref.spatialize(&mono, &pos, 1800.0);

        // Stream in irregular chunks including chunks shorter than the 23.4-sample delay.
        let mut sp_stream = SpatialProcessor::new(sr);
        let chunk_sizes = [7usize, 13, 19, 64, 128, 31, 250];
        let mut streamed_l = Vec::with_capacity(mono.len());
        let mut streamed_r = Vec::with_capacity(mono.len());
        let mut offset = 0usize;
        for &len in &chunk_sizes {
            let (cl, cr) = sp_stream.spatialize_stream(&mono[offset..offset + len], &pos, 1800.0);
            streamed_l.extend_from_slice(&cl);
            streamed_r.extend_from_slice(&cr);
            offset += len;
        }
        assert_eq!(offset, mono.len());
        assert_eq!(streamed_l, whole_l);
        assert_eq!(streamed_r, whole_r);

        // Reset replays the first chunk identically.
        sp_stream.reset();
        let (replay_l, replay_r) = sp_stream.spatialize_stream(&mono[..64], &pos, 1800.0);
        assert_eq!(replay_l, whole_l[..64]);
        assert_eq!(replay_r, whole_r[..64]);
    }

    #[test]
    fn non_finite_sample_does_not_poison_delay_ring() {
        let mut sp = SpatialProcessor::new(48_000);
        let pos = Position3D {
            azimuth: 90.0,
            elevation: 0.0,
            distance: 1.0,
        };
        let mut mono = vec![0.5f32; 128];
        mono[10] = f32::NAN;
        mono[11] = f32::INFINITY;
        let (l, r) = sp.spatialize_stream(&mono, &pos, 1000.0);
        assert!(l.iter().all(|v| v.is_finite()));
        assert!(r.iter().all(|v| v.is_finite()));
    }

    #[test]
    fn try_new_rejects_zero_and_excessive_sample_rates() {
        assert!(SpatialProcessor::try_new(0).is_err());
        assert!(SpatialProcessor::try_new(MAX_SAMPLE_RATE_HZ + 1).is_err());
        assert_eq!(
            SpatialProcessor::try_new(48_000).unwrap().sample_rate(),
            48_000
        );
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
