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

#[cfg(feature = "serde")]
use serde::{Deserialize, Serialize};

use crate::biquad::{Biquad, bandpass_biquad};
use crate::oscillator::{MAX_STUDIO_BLOCK_FRAMES, StudioStreamError};
use crate::processor::StereoBlockProcessor;
use crate::ramp::{DEFAULT_STUDIO_NOISE_RAMP_FRAMES, LinearParameterRamp};

const KELLET_REF_SR: f64 = 44_100.0;
const KELLET_POLES_44K1: [f32; 3] = [0.99765, 0.96300, 0.57000];
const KELLET_GAINS_44K1: [f32; 3] = [0.0990460, 0.2965164, 1.0526913];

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
    /// Clamped integrated white noise with an approximate $1/f^2$ power slope.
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
/// preserving per-pole time constants and noise variance.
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
                for s in out.iter_mut() {
                    let white = self.rng.next_f64();
                    self.brown_acc = (self.brown_acc + white * 0.02).clamp(-1.0, 1.0);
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
    state: u32,
    color: NoiseColor,
    amplitude: LinearParameterRamp,
    ramp_frames: usize,
    pink: [f64; 3],
    brown: f64,
    previous_white: f64,
    previous_blue: f64,
}

impl StudioNoiseCore {
    /// Freeze colour and initial amplitude; seed `0` uses the nonzero fallback `0x6d2b_79f5`.
    ///
    /// # Errors
    /// Returns [`StudioStreamError::InvalidAmplitude`] if `amplitude` is non-finite or outside `[0, 1]`.
    pub fn new(seed: u32, color: NoiseColor, amplitude: f64) -> Result<Self, StudioStreamError> {
        if !amplitude.is_finite() || !(0.0..=1.0).contains(&amplitude) {
            return Err(StudioStreamError::InvalidAmplitude);
        }
        let initial_seed = if seed == 0 { 0x6d2b_79f5 } else { seed };
        Ok(Self {
            initial_seed,
            state: initial_seed,
            color,
            amplitude: LinearParameterRamp::new(amplitude),
            ramp_frames: DEFAULT_STUDIO_NOISE_RAMP_FRAMES,
            pink: [0.0; 3],
            brown: 0.0,
            previous_white: 0.0,
            previous_blue: 0.0,
        })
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
                    self.pink[0] = 0.99765 * self.pink[0] + white * 0.099046;
                    self.pink[1] = 0.963 * self.pink[1] + white * 0.2965164;
                    self.pink[2] = 0.57 * self.pink[2] + white * 1.0526913;
                    (self.pink[0] + self.pink[1] + self.pink[2] + white * 0.1848) * 0.11
                }
                NoiseColor::Brown => {
                    self.brown = (self.brown + white * 0.02).clamp(-1.0, 1.0);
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
    sample_index: usize,
}

impl VelvetPinkCore {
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
        for (l, r) in left.iter_mut().zip(right.iter_mut()) {
            let in_cell = self.sample_index % self.grid;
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
