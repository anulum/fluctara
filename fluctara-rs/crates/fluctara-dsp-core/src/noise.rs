// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Real-Time Coloured and Velvet-Pink Noise Kernels

//! Allocation-free coloured noise (Paul Kellet 3-tap $1/f$ pink, brown, blue, violet)
//! and narrowband Kasdin fractional-differencing velvet-pink generators.
//!
//! ### References
//!
//! - Kellet, P. (1999). *Economy pink noise filter* (3-pole $-3\;\text{dB/oct}$ IIR approximation).
//! - Kasdin, N. J. (1995). Discrete simulation of colored noise and stochastic processes and
//!   $1/f^\alpha$ power law noise generation. *Proc. IEEE* 83(5):802–827.
//! - Välimäki, V., Lehtonen, H.-M., & Takanen, M. (2013). A perceptual study on velvet noise
//!   and its variants at different pulse densities. *IEEE Trans. Audio Speech Lang. Process.*
//!   21(7):1481–1488.
//! - Marsaglia, G. (2003). Xorshift RNGs. *J. Stat. Softw.* 8(14):1–6.

use core::f64::consts::TAU;

#[cfg(feature = "serde")]
use serde::{Deserialize, Serialize};

use crate::biquad::{Biquad, bandpass_biquad};
use crate::oscillator::{MAX_STUDIO_BLOCK_FRAMES, StudioStreamError};
use crate::processor::StereoBlockProcessor;
use crate::ramp::{DEFAULT_STUDIO_NOISE_RAMP_FRAMES, LinearParameterRamp};

const KELLET_REF_SR: f64 = 44_100.0;
const KELLET_POLES_44K1: [f32; 3] = [0.99765, 0.96300, 0.57000];
const KELLET_GAINS_44K1: [f32; 3] = [0.0990460, 0.2965164, 1.0526913];
const KELLET_POLES_44K1_F64: [f64; 3] = [0.99765, 0.96300, 0.57000];
const KELLET_GAINS_44K1_F64: [f64; 3] = [0.0990460, 0.2965164, 1.0526913];
const BROWN_STEP_44K1: f64 = 0.02;

/// High-pass leak corner frequency in hertz ($\text{Hz}$) applied to brown-noise integration.
///
/// Replaces an undamped random walk (which pins to $\pm 1.0$ DC within fractions of a second)
/// with a stationary Ornstein-Uhlenbeck leaky integrator matching a pure integrator cascaded
/// with a 1-pole $16\;\text{Hz}$ high-pass filter.
pub const BROWN_HPF_CUTOFF_HZ: f64 = 16.0;

/// Autoregressive order of the causal Kasdin (1995) $1/f^\alpha$ fractional-differencing filter.
pub const KASDIN_ORDER: usize = 16;

/// Radial pole-damping factor guaranteeing strict BIBO stability of the Kasdin AR filter.
pub const KASDIN_POLE_RADIUS: f64 = 0.995;

/// Noise colour / spectral slope selector.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[cfg_attr(feature = "serde", derive(Serialize, Deserialize))]
pub enum NoiseColor {
    /// Unfiltered uniform pseudorandom samples with approximately flat spectrum.
    White,
    /// Three-pole Kellet filtered noise with an approximate $1/f$ power slope.
    Pink,
    /// Leaky high-pass integrated white noise ($16\;\text{Hz}$ corner, $1/f^2$ above corner).
    Brown,
    /// Half-scaled first difference of white samples ($+3\;\text{dB/oct}$).
    Blue,
    /// Quarter-scaled second difference of white samples ($+6\;\text{dB/oct}$).
    Violet,
}

/// Deterministic 64-bit xorshift pseudorandom generator (Marsaglia 2003).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Xorshift64 {
    state: u64,
}

impl Xorshift64 {
    /// Construct from `seed`; zero maps to a fixed non-zero fallback state.
    #[must_use]
    pub const fn new(seed: u64) -> Self {
        Self {
            state: if seed == 0 {
                0xDEAD_BEEF_CAFE_BABE
            } else {
                seed
            },
        }
    }

    /// Emit the next pseudorandom `u64` word.
    #[inline]
    pub fn next_u64(&mut self) -> u64 {
        let mut x = self.state;
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        self.state = x;
        x
    }

    /// Emit a uniform `f64` sample in `[-1.0, 1.0)`.
    #[inline]
    pub fn next_f64(&mut self) -> f64 {
        (self.next_u64() >> 11) as f64 / (1_u64 << 53) as f64 * 2.0 - 1.0
    }

    /// Emit a uniform `f32` sample in `[-1.0, 1.0)`.
    #[inline]
    pub fn next_f32(&mut self) -> f32 {
        (self.next_u64() >> 40) as f32 / 16_777_216.0 * 2.0 - 1.0
    }
}

/// Deterministic 32-bit Mulberry32 generator used for independent velvet-pink streams.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Mulberry32 {
    state: u32,
}

impl Mulberry32 {
    /// Construct from `seed`.
    #[must_use]
    pub const fn new(seed: u32) -> Self {
        Self { state: seed }
    }

    /// Emit the next pseudorandom `u32` word.
    #[inline]
    pub fn next_u32(&mut self) -> u32 {
        self.state = self.state.wrapping_add(0x6D2B_79F5);
        let mut z = self.state;
        z = (z ^ (z >> 15)).wrapping_mul(z | 1);
        z ^= z.wrapping_add((z ^ (z >> 7)).wrapping_mul(z | 61));
        z ^ (z >> 14)
    }

    /// Emit a uniform `f64` sample in `[0.0, 1.0)`.
    #[inline]
    pub fn next_unit_f64(&mut self) -> f64 {
        f64::from(self.next_u32()) / 4_294_967_296.0
    }
}

/// Map Paul Kellet's 44.1 kHz 3-pole pink filter coefficients to `sample_rate` ($\text{Hz}$)
/// preserving per-pole time constants and noise variance in `f32`.
#[must_use]
pub fn kellet_coefficients_for_rate(sample_rate: u32) -> ([f32; 3], [f32; 3]) {
    if sample_rate == 44_100 {
        return (KELLET_POLES_44K1, KELLET_GAINS_44K1);
    }
    let ratio = KELLET_REF_SR / f64::from(sample_rate);
    let mut poles = [0.0_f32; 3];
    let mut gains = [0.0_f32; 3];
    for i in 0..3 {
        let p_ref = f64::from(KELLET_POLES_44K1[i]);
        let g_ref = f64::from(KELLET_GAINS_44K1[i]);
        let p_fs = libm::pow(p_ref, ratio);
        let g_fs = g_ref * libm::sqrt((1.0 - p_fs * p_fs) / (1.0 - p_ref * p_ref));
        poles[i] = p_fs as f32;
        gains[i] = g_fs as f32;
    }
    (poles, gains)
}

/// Map Paul Kellet's 44.1 kHz 3-pole pink filter coefficients to `sample_rate` ($\text{Hz}$)
/// preserving per-pole time constants and noise variance in `f64`.
#[must_use]
pub fn kellet_coefficients_for_rate_f64(sample_rate: u32) -> ([f64; 3], [f64; 3]) {
    if sample_rate == 44_100 {
        return (KELLET_POLES_44K1_F64, KELLET_GAINS_44K1_F64);
    }
    let ratio = KELLET_REF_SR / f64::from(sample_rate);
    let mut poles = [0.0_f64; 3];
    let mut gains = [0.0_f64; 3];
    for i in 0..3 {
        let p_ref = KELLET_POLES_44K1_F64[i];
        let g_ref = KELLET_GAINS_44K1_F64[i];
        let p_fs = libm::pow(p_ref, ratio);
        let g_fs = g_ref * libm::sqrt((1.0 - p_fs * p_fs) / (1.0 - p_ref * p_ref));
        poles[i] = p_fs;
        gains[i] = g_fs;
    }
    (poles, gains)
}

/// Return `(leak_pole, step_gain)` for the [`BROWN_HPF_CUTOFF_HZ`] ($16\;\text{Hz}$) leaky
/// brown-noise integrator at `sample_rate` ($\text{Hz}$), preserving both the corner
/// frequency and stationary variance across sample rates.
#[must_use]
pub fn brown_coefficients_for_rate(sample_rate: u32) -> (f64, f64) {
    let r_ref = libm::exp(-TAU * BROWN_HPF_CUTOFF_HZ / KELLET_REF_SR);
    if sample_rate == 44_100 {
        return (r_ref, BROWN_STEP_44K1);
    }
    let r = libm::exp(-TAU * BROWN_HPF_CUTOFF_HZ / f64::from(sample_rate));
    let g = BROWN_STEP_44K1 * libm::sqrt((1.0 - r * r) / (1.0 - r_ref * r_ref));
    (r, g)
}

/// Compute the 16th-order damped Kasdin (1995) fractional-differencing AR coefficients for
/// spectral slope exponent `alpha` ($1/f^\alpha$, dimensionless).
#[must_use]
pub fn kasdin_ar_coeffs(alpha: f64) -> [f64; KASDIN_ORDER] {
    let mut coeffs = [0.0_f64; KASDIN_ORDER];
    let mut prev = 1.0_f64;
    let mut radius_pow = 1.0_f64;
    for (idx, slot) in coeffs.iter_mut().enumerate() {
        let k = (idx + 1) as f64;
        prev = (k - 1.0 - 0.5 * alpha) * prev / k;
        radius_pow *= KASDIN_POLE_RADIUS;
        *slot = prev * radius_pow;
    }
    coeffs
}

/// Allocation-free seeded coloured noise kernel matching `fluctara_audio::NoiseGenerator`.
#[derive(Debug, Clone, Copy)]
pub struct NoiseCore {
    initial_seed: u64,
    sample_rate: u32,
    default_color: NoiseColor,
    default_amplitude: f32,
    rng: Xorshift64,
    pink_poles: [f32; 3],
    pink_gains: [f32; 3],
    pink_b0: f32,
    pink_b1: f32,
    pink_b2: f32,
    brown_pole: f64,
    brown_gain: f64,
    brown_acc: f64,
    prev_white: f64,
    prev_blue: f64,
}

impl NoiseCore {
    /// Construct a validated deterministic coloured-noise core at `sample_rate` ($\text{Hz}$).
    ///
    /// # Errors
    /// Returns an error string when `sample_rate == 0`.
    pub fn try_with_sample_rate(seed: u64, sample_rate: u32) -> Result<Self, &'static str> {
        if sample_rate == 0 {
            return Err("sample_rate must be > 0");
        }
        let (pink_poles, pink_gains) = kellet_coefficients_for_rate(sample_rate);
        let (brown_pole, brown_gain) = brown_coefficients_for_rate(sample_rate);
        Ok(Self {
            initial_seed: seed,
            sample_rate,
            default_color: NoiseColor::Pink,
            default_amplitude: 0.25,
            rng: Xorshift64::new(seed),
            pink_poles,
            pink_gains,
            pink_b0: 0.0,
            pink_b1: 0.0,
            pink_b2: 0.0,
            brown_pole,
            brown_gain,
            brown_acc: 0.0,
            prev_white: 0.0,
            prev_blue: 0.0,
        })
    }

    /// Construct a deterministic coloured-noise core at `sample_rate` ($\text{Hz}$).
    ///
    /// # Panics
    /// Panics when `sample_rate == 0`. Prefer [`Self::try_with_sample_rate`] at FFI boundaries.
    #[must_use]
    pub fn with_sample_rate(seed: u64, sample_rate: u32) -> Self {
        Self::try_with_sample_rate(seed, sample_rate).expect("sample_rate must be > 0")
    }

    /// Configure the active colour and linear amplitude used by [`StereoBlockProcessor::process_block`].
    pub fn set_params(&mut self, color: NoiseColor, amplitude: f32) {
        self.default_color = color;
        self.default_amplitude = amplitude;
    }

    /// Return the configured sample rate in hertz ($\text{Hz}$).
    #[must_use]
    pub const fn sample_rate(&self) -> u32 {
        self.sample_rate
    }

    /// Reset RNG and all colour filter states back to construction state.
    pub fn reset_state(&mut self) {
        self.rng = Xorshift64::new(self.initial_seed);
        self.pink_b0 = 0.0;
        self.pink_b1 = 0.0;
        self.pink_b2 = 0.0;
        self.brown_acc = 0.0;
        self.prev_white = 0.0;
        self.prev_blue = 0.0;
    }

    /// Fill `out` in place with coloured noise samples with zero heap allocations.
    pub fn generate_into(&mut self, color: NoiseColor, amplitude: f32, out: &mut [f32]) {
        let amp = f64::from(amplitude);
        match color {
            NoiseColor::White => {
                let amp_f32 = amp as f32;
                for s in out.iter_mut() {
                    *s = amp_f32 * self.rng.next_f32();
                }
            }
            NoiseColor::Pink => {
                let amp_f32 = amp as f32;
                let [p0, p1, p2] = self.pink_poles;
                let [g0, g1, g2] = self.pink_gains;
                for s in out.iter_mut() {
                    let white = self.rng.next_f32();
                    self.pink_b0 = p0 * self.pink_b0 + white * g0;
                    self.pink_b1 = p1 * self.pink_b1 + white * g1;
                    self.pink_b2 = p2 * self.pink_b2 + white * g2;
                    let pink = self.pink_b0 + self.pink_b1 + self.pink_b2 + white * 0.1848;
                    *s = amp_f32 * pink * 0.11;
                }
            }
            NoiseColor::Brown => {
                let r = self.brown_pole;
                let g = self.brown_gain;
                for s in out.iter_mut() {
                    let white = self.rng.next_f64();
                    self.brown_acc = (self.brown_acc * r + white * g).clamp(-1.0, 1.0);
                    *s = (amp * self.brown_acc) as f32;
                }
            }
            NoiseColor::Blue => {
                let amp_f32 = amp as f32;
                for s in out.iter_mut() {
                    let white = self.rng.next_f32();
                    let blue = white - self.prev_white as f32;
                    self.prev_white = f64::from(white);
                    *s = amp_f32 * blue * 0.5;
                }
            }
            NoiseColor::Violet => {
                let amp_f32 = amp as f32;
                for s in out.iter_mut() {
                    let white = self.rng.next_f32();
                    let blue = white - self.prev_white as f32;
                    let violet = blue - self.prev_blue as f32;
                    self.prev_white = f64::from(white);
                    self.prev_blue = f64::from(blue);
                    *s = amp_f32 * violet * 0.25;
                }
            }
        }
    }
}

impl StereoBlockProcessor for NoiseCore {
    fn process_block(&mut self, left: &mut [f32], right: &mut [f32]) {
        let len = left.len().min(right.len());
        self.generate_into(self.default_color, self.default_amplitude, &mut left[..len]);
        right[..len].copy_from_slice(&left[..len]);
    }

    fn reset(&mut self) {
        self.reset_state();
    }
}

/// Seeded `xorshift32` noise kernel matching the Studio player's noise `AudioWorklet` bit-for-bit.
#[derive(Debug, Clone, Copy)]
pub struct StudioNoiseCore {
    initial_seed: u32,
    sample_rate: u32,
    state: u32,
    color: NoiseColor,
    amplitude: LinearParameterRamp,
    ramp_frames: usize,
    pink_poles: [f64; 3],
    pink_gains: [f64; 3],
    pink: [f64; 3],
    brown_pole: f64,
    brown_gain: f64,
    brown: f64,
    previous_white: f64,
    previous_blue: f64,
}

impl StudioNoiseCore {
    /// Freeze colour and initial amplitude at the default 44,100 Hz filter clock;
    /// seed `0` uses the nonzero fallback `0x6d2b_79f5`.
    ///
    /// # Errors
    /// Returns [`StudioStreamError::InvalidAmplitude`] if `amplitude` is non-finite or outside `[0, 1]`.
    pub fn new(seed: u32, color: NoiseColor, amplitude: f64) -> Result<Self, StudioStreamError> {
        Self::with_sample_rate(seed, color, amplitude, 44_100)
    }

    /// Freeze colour, initial amplitude, and sample clock (`8_000..=192_000` Hz), mapping
    /// both Kellet pink poles and the 16 Hz leaky brown high-pass pole to `sample_rate`.
    ///
    /// # Errors
    /// Returns [`StudioStreamError::InvalidSampleRate`] when `sample_rate` lies outside
    /// `8_000..=192_000`, or [`StudioStreamError::InvalidAmplitude`] when `amplitude` is
    /// non-finite or outside `[0, 1]`.
    pub fn with_sample_rate(
        seed: u32,
        color: NoiseColor,
        amplitude: f64,
        sample_rate: u32,
    ) -> Result<Self, StudioStreamError> {
        if !(8_000..=192_000).contains(&sample_rate) {
            return Err(StudioStreamError::InvalidSampleRate);
        }
        if !amplitude.is_finite() || !(0.0..=1.0).contains(&amplitude) {
            return Err(StudioStreamError::InvalidAmplitude);
        }
        let initial_seed = if seed == 0 { 0x6d2b_79f5 } else { seed };
        let (pink_poles, pink_gains) = kellet_coefficients_for_rate_f64(sample_rate);
        let (brown_pole, brown_gain) = brown_coefficients_for_rate(sample_rate);
        Ok(Self {
            initial_seed,
            sample_rate,
            state: initial_seed,
            color,
            amplitude: LinearParameterRamp::new(amplitude),
            ramp_frames: DEFAULT_STUDIO_NOISE_RAMP_FRAMES,
            pink_poles,
            pink_gains,
            pink: [0.0; 3],
            brown_pole,
            brown_gain,
            brown: 0.0,
            previous_white: 0.0,
            previous_blue: 0.0,
        })
    }

    /// Return the configured filter sample rate in hertz ($\text{Hz}$).
    #[must_use]
    pub const fn sample_rate(&self) -> u32 {
        self.sample_rate
    }

    /// Override the per-sample amplitude ramp length in sample frames (clamped to at least `1`).
    #[must_use]
    pub const fn with_ramp_frames(mut self, ramp_frames: usize) -> Self {
        self.ramp_frames = if ramp_frames == 0 { 1 } else { ramp_frames };
        self
    }

    /// Return the configured amplitude ramp length in sample frames.
    #[must_use]
    pub const fn ramp_frames(&self) -> usize {
        self.ramp_frames
    }

    /// Restore random/filter states and settle any active amplitude ramp for exact replay.
    pub fn reset(&mut self) {
        self.state = self.initial_seed;
        let target = self.amplitude.target();
        self.amplitude.snap(target);
        self.pink = [0.0; 3];
        self.brown = 0.0;
        self.previous_white = 0.0;
        self.previous_blue = 0.0;
    }

    /// Smoothly glide output amplitude over [`Self::ramp_frames`] frames without resetting filters.
    ///
    /// # Errors
    /// Returns [`StudioStreamError::InvalidAmplitude`] if `amplitude` is non-finite or outside `[0, 1]`.
    pub fn set_amplitude(&mut self, amplitude: f64) -> Result<(), StudioStreamError> {
        if !amplitude.is_finite() || !(0.0..=1.0).contains(&amplitude) {
            return Err(StudioStreamError::InvalidAmplitude);
        }
        self.amplitude.set_target(amplitude, self.ramp_frames);
        Ok(())
    }

    /// Fill `out` in place with shaped mono samples without heap allocation.
    ///
    /// # Errors
    /// Returns [`StudioStreamError::TooManyFrames`] when `out.len() > MAX_STUDIO_BLOCK_FRAMES`.
    pub fn generate_into(&mut self, out: &mut [f32]) -> Result<(), StudioStreamError> {
        if out.len() > MAX_STUDIO_BLOCK_FRAMES {
            return Err(StudioStreamError::TooManyFrames);
        }
        for dst in out.iter_mut() {
            let amplitude = self.amplitude.next_sample();
            let mut state = self.state;
            state ^= state << 13;
            state ^= state >> 17;
            state ^= state << 5;
            self.state = state;
            let white = f64::from(state) / 2_147_483_648.0 - 1.0;
            let shaped = match self.color {
                NoiseColor::White => white,
                NoiseColor::Pink => {
                    self.pink[0] = self.pink_poles[0] * self.pink[0] + white * self.pink_gains[0];
                    self.pink[1] = self.pink_poles[1] * self.pink[1] + white * self.pink_gains[1];
                    self.pink[2] = self.pink_poles[2] * self.pink[2] + white * self.pink_gains[2];
                    (self.pink[0] + self.pink[1] + self.pink[2] + white * 0.1848) * 0.11
                }
                NoiseColor::Brown => {
                    self.brown =
                        (self.brown * self.brown_pole + white * self.brown_gain).clamp(-1.0, 1.0);
                    self.brown
                }
                NoiseColor::Blue => {
                    let value = (white - self.previous_white) * 0.5;
                    self.previous_white = white;
                    value
                }
                NoiseColor::Violet => {
                    let blue = white - self.previous_white;
                    let value = (blue - self.previous_blue) * 0.25;
                    self.previous_white = white;
                    self.previous_blue = blue;
                    value
                }
            };
            *dst = (shaped * amplitude) as f32;
        }
        Ok(())
    }
}

impl StereoBlockProcessor for StudioNoiseCore {
    fn process_block(&mut self, left: &mut [f32], right: &mut [f32]) {
        let len = left.len().min(right.len());
        let mut offset = 0;
        while offset < len {
            let chunk = (len - offset).min(MAX_STUDIO_BLOCK_FRAMES);
            let _ = self.generate_into(&mut left[offset..offset + chunk]);
            right[offset..offset + chunk].copy_from_slice(&left[offset..offset + chunk]);
            offset += chunk;
        }
    }

    fn reset(&mut self) {
        StudioNoiseCore::reset(self);
    }
}

/// Validated configuration for [`VelvetPinkCore`].
#[derive(Debug, Clone, Copy, PartialEq)]
#[cfg_attr(feature = "serde", derive(Serialize, Deserialize))]
pub struct VelvetPinkCoreConfig {
    /// Audio clock in hertz ($\text{Hz}$, `8_000..=192_000`).
    pub sample_rate_hz: u32,
    /// Spectral slope exponent $\alpha \in [0, 2]$ ($1/f^\alpha$, dimensionless).
    pub alpha: f64,
    /// Resonant bandpass centre frequency in hertz ($\text{Hz}$, `40..=min(8000, 0.45 * fs)`).
    pub center_hz: f64,
    /// Bandpass quality factor $Q \in [0.5, 24.0]$ (dimensionless).
    pub q_factor: f64,
    /// Velvet impulse density in impulses per second ($\text{Hz}$, `100..=min(8000, fs)`).
    pub velvet_density_hz: f64,
    /// Velvet-vs-white excitation blend in `[0.0, 1.0]` (dimensionless).
    pub velvet_mix: f64,
    /// Linear output gain ($\ge 0$, dimensionless).
    pub gain: f64,
    /// Deterministic 32-bit PRNG seed.
    pub seed: u32,
}

#[derive(Debug, Clone, Copy)]
struct VelvetChannelState {
    white_rng: Mulberry32,
    velvet_rng: Mulberry32,
    hist: [f64; KASDIN_ORDER],
    bp: Biquad,
    cell_offset: usize,
    cell_sign: f64,
}

impl VelvetChannelState {
    fn new(seed: u32, bp: Biquad) -> Self {
        Self {
            white_rng: Mulberry32::new(seed ^ 0xA5A5_5A5A),
            velvet_rng: Mulberry32::new(seed ^ 0x3C6E_F35F),
            hist: [0.0; KASDIN_ORDER],
            bp,
            cell_offset: 0,
            cell_sign: 1.0,
        }
    }

    #[inline]
    fn step(
        &mut self,
        in_cell: usize,
        grid: usize,
        velvet_scale: f64,
        white_scale: f64,
        velvet_mix: f64,
        ar: &[f64; KASDIN_ORDER],
    ) -> f64 {
        if in_cell == 0 {
            let u_pos = self.velvet_rng.next_unit_f64();
            let sign_bits = self.velvet_rng.next_u32();
            self.cell_offset =
                (libm::round(u_pos * (grid.saturating_sub(1)) as f64) as usize).min(grid - 1);
            self.cell_sign = if (sign_bits & 1) == 0 {
                velvet_scale
            } else {
                -velvet_scale
            };
        }
        let velvet_sample = if in_cell == self.cell_offset {
            self.cell_sign
        } else {
            0.0
        };
        let white_sample = (2.0 * self.white_rng.next_unit_f64() - 1.0) * white_scale;
        let excitation = (1.0 - velvet_mix) * white_sample + velvet_mix * velvet_sample;
        let mut frac = excitation;
        for (coeff, past) in ar.iter().zip(self.hist.iter()) {
            frac -= coeff * past;
        }
        self.hist.copy_within(0..KASDIN_ORDER - 1, 1);
        self.hist[0] = frac;
        self.bp.step(frac)
    }
}

/// Real-time stereo Kasdin (1995) $1/f^\alpha$ + Välimäki et al. (2013) velvet-noise bandpass kernel.
///
/// Generates decorrelated stereo narrowband velvet-pink streams with zero heap allocation
/// per block, suitable for DAW and `AudioWorklet` callbacks.
#[derive(Debug, Clone, Copy)]
pub struct VelvetPinkCore {
    initial_seed: u32,
    grid: usize,
    velvet_scale: f64,
    white_scale: f64,
    velvet_mix: f64,
    gain: f64,
    ar: [f64; KASDIN_ORDER],
    left: VelvetChannelState,
    right: VelvetChannelState,
    sample_index: u64,
}

impl VelvetPinkCore {
    /// Return the total number of frames rendered since construction or last reset.
    #[must_use]
    pub const fn sample_index(&self) -> u64 {
        self.sample_index
    }

    /// Construct a real-time stereo narrowband velvet-pink stream from a validated config.
    ///
    /// Returns `None` if any parameter lies outside its physical or Nyquist bounds.
    #[must_use]
    pub fn new(cfg: VelvetPinkCoreConfig) -> Option<Self> {
        if !(8_000..=192_000).contains(&cfg.sample_rate_hz) {
            return None;
        }
        let max_center = (0.45 * f64::from(cfg.sample_rate_hz)).min(8_000.0);
        let max_density = f64::from(cfg.sample_rate_hz).min(8_000.0);
        if !cfg.alpha.is_finite()
            || !(0.0..=2.0).contains(&cfg.alpha)
            || !cfg.center_hz.is_finite()
            || !(40.0..=max_center).contains(&cfg.center_hz)
            || !cfg.q_factor.is_finite()
            || !(0.5..=24.0).contains(&cfg.q_factor)
            || !cfg.velvet_density_hz.is_finite()
            || !(100.0..=max_density).contains(&cfg.velvet_density_hz)
            || !cfg.velvet_mix.is_finite()
            || !(0.0..=1.0).contains(&cfg.velvet_mix)
            || !cfg.gain.is_finite()
            || cfg.gain < 0.0
        {
            return None;
        }
        let raw_grid = libm::round(f64::from(cfg.sample_rate_hz) / cfg.velvet_density_hz) as usize;
        let grid = if raw_grid == 0 { 1 } else { raw_grid };
        let bp = bandpass_biquad(cfg.sample_rate_hz, cfg.center_hz, cfg.q_factor);
        Some(Self {
            initial_seed: cfg.seed,
            grid,
            velvet_scale: libm::sqrt(grid as f64),
            white_scale: libm::sqrt(3.0),
            velvet_mix: cfg.velvet_mix,
            gain: cfg.gain,
            ar: kasdin_ar_coeffs(cfg.alpha),
            left: VelvetChannelState::new(cfg.seed, bp),
            right: VelvetChannelState::new(cfg.seed ^ 0x9E37_79B9, bp),
            sample_index: 0,
        })
    }
}

impl StereoBlockProcessor for VelvetPinkCore {
    fn process_block(&mut self, left: &mut [f32], right: &mut [f32]) {
        let grid_u64 = self.grid as u64;
        for (l, r) in left.iter_mut().zip(right.iter_mut()) {
            let in_cell = (self.sample_index % grid_u64) as usize;
            let sl = self.left.step(
                in_cell,
                self.grid,
                self.velvet_scale,
                self.white_scale,
                self.velvet_mix,
                &self.ar,
            );
            let sr = self.right.step(
                in_cell,
                self.grid,
                self.velvet_scale,
                self.white_scale,
                self.velvet_mix,
                &self.ar,
            );
            self.sample_index = self.sample_index.wrapping_add(1);
            *l = (sl * self.gain).clamp(-0.999_9, 0.999_9) as f32;
            *r = (sr * self.gain).clamp(-0.999_9, 0.999_9) as f32;
        }
    }

    fn reset(&mut self) {
        let mut bp = self.left.bp;
        bp.reset();
        self.left = VelvetChannelState::new(self.initial_seed, bp);
        self.right = VelvetChannelState::new(self.initial_seed ^ 0x9E37_79B9, bp);
        self.sample_index = 0;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn studio_noise_pink_scales_poles_with_sample_rate() {
        let (p44, g44) = kellet_coefficients_for_rate_f64(44_100);
        let (p192, g192) = kellet_coefficients_for_rate_f64(192_000);
        assert_eq!(p44, KELLET_POLES_44K1_F64);
        assert_eq!(g44, KELLET_GAINS_44K1_F64);
        for i in 0..3 {
            // Higher sample rate pushes poles closer to unity to keep physical cutoff Hz invariant.
            assert!(p192[i] > p44[i] && p192[i] < 1.0);
            let expected = libm::pow(p44[i], 44_100.0 / 192_000.0);
            assert!((p192[i] - expected).abs() < 1e-15);
            assert!(g192[i] > 0.0 && g192[i] < g44[i]);
        }

        let mut s44 = StudioNoiseCore::with_sample_rate(42, NoiseColor::Pink, 1.0, 44_100)
            .expect("44.1 kHz stream");
        let mut s192 = StudioNoiseCore::with_sample_rate(42, NoiseColor::Pink, 1.0, 192_000)
            .expect("192 kHz stream");
        let mut b44 = [0.0_f32; 256];
        let mut b192 = [0.0_f32; 256];
        s44.generate_into(&mut b44).expect("44.1 kHz pink");
        s192.generate_into(&mut b192).expect("192 kHz pink");
        assert_ne!(b44, b192);
        assert_eq!(s192.sample_rate(), 192_000);
        assert_eq!(
            StudioNoiseCore::with_sample_rate(42, NoiseColor::Pink, 1.0, 0).unwrap_err(),
            StudioStreamError::InvalidSampleRate
        );
    }

    #[test]
    fn brown_leaky_hpf_prevents_dc_rail_pinning_across_rates() {
        let mut n_buf = [0.0_f32; 48_000];
        let mut s_buf = [0.0_f32; 48_000];
        for sr in [8_000_u32, 44_100, 48_000, 192_000] {
            let mut nc = NoiseCore::with_sample_rate(42, sr);
            let mut sc = StudioNoiseCore::with_sample_rate(42, NoiseColor::Brown, 1.0, sr)
                .expect("brown studio");
            let mut n_clips = 0usize;
            let mut s_clips = 0usize;
            let mut n_sum = 0.0_f64;
            let mut s_sum = 0.0_f64;
            let mut n_sq = 0.0_f64;
            let mut s_sq = 0.0_f64;
            // Render a consistent 6-second physical duration at every sample rate.
            let total = (sr as usize) * 6;
            let mut remaining = total;
            while remaining > 0 {
                let chunk = remaining.min(n_buf.len());
                nc.generate_into(NoiseColor::Brown, 1.0, &mut n_buf[..chunk]);
                sc.generate_into(&mut s_buf[..chunk]).expect("brown block");
                for (&nv, &sv) in n_buf[..chunk].iter().zip(s_buf[..chunk].iter()) {
                    if nv.abs() >= 0.999_999 {
                        n_clips += 1;
                    }
                    if sv.abs() >= 0.999_999 {
                        s_clips += 1;
                    }
                    n_sum += f64::from(nv);
                    s_sum += f64::from(sv);
                    n_sq += f64::from(nv) * f64::from(nv);
                    s_sq += f64::from(sv) * f64::from(sv);
                }
                remaining -= chunk;
            }
            let n_mean = (n_sum / total as f64).abs();
            let s_mean = (s_sum / total as f64).abs();
            let n_rms = libm::sqrt(n_sq / total as f64);
            let s_rms = libm::sqrt(s_sq / total as f64);
            assert_eq!(n_clips, 0, "NoiseCore brown pinned at sr={sr}");
            assert_eq!(s_clips, 0, "StudioNoiseCore brown pinned at sr={sr}");
            assert!(
                n_mean < 0.03,
                "NoiseCore brown DC drift={n_mean} at sr={sr}"
            );
            assert!(
                s_mean < 0.03,
                "StudioNoiseCore brown DC drift={s_mean} at sr={sr}"
            );
            assert!(
                (0.12..=0.22).contains(&n_rms),
                "NoiseCore brown rms={n_rms} out of rate-invariant band at sr={sr}"
            );
            assert!(
                (0.12..=0.22).contains(&s_rms),
                "StudioNoiseCore brown rms={s_rms} out of rate-invariant band at sr={sr}"
            );
        }
    }

    #[test]
    fn velvet_pink_sample_index_is_64bit_and_crosses_u32_max_without_wrap() {
        let mut velvet = VelvetPinkCore::new(VelvetPinkCoreConfig {
            sample_rate_hz: 192_000,
            alpha: 1.0,
            center_hz: 400.0,
            q_factor: 2.0,
            velvet_density_hz: 2_000.0,
            velvet_mix: 0.7,
            gain: 0.25,
            seed: 7,
        })
        .expect("valid 192 kHz velvet config");
        assert_eq!(core::mem::size_of_val(&velvet.sample_index), 8);
        assert_eq!(velvet.grid, 96);
        // Position 4 frames before u32::MAX (which is 6.21 h at 192 kHz; 2^32 % 96 = 64 != 0).
        let start = u64::from(u32::MAX) - 3;
        velvet.sample_index = start;
        let mut l = [0.0_f32; 16];
        let mut r = [0.0_f32; 16];
        velvet.process_block(&mut l, &mut r);
        assert_eq!(velvet.sample_index(), start + 16);
        assert!(velvet.sample_index() > u64::from(u32::MAX));
        assert!(l.iter().all(|v| v.is_finite()) && r.iter().all(|v| v.is_finite()));
    }
}
