// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Real-Time Oscillator, Phase Accumulator, and Tonal Stream Kernels

//! Allocation-free phase accumulators, binaural, isochronic, and Studio tonal block kernels.
//!
//! All transcendentals use pure-Rust [`libm`] so phase-continuous audio streams produce
//! deterministic output across `x86_64`, `aarch64`, and `wasm32`.
//!
//! ### References
//!
//! - Oster, G. (1973). Auditory beats in the brain. *Scientific American* 229(4):94–102.
//! - Smith, J. O. (2007). *Mathematics of the Discrete Fourier Transform (DFT) with Audio
//!   Applications* (2nd ed.), W3K Publishing (phase-accumulator oscillator synthesis).
//! - Zölzer, U. (2011). *DAFX: Digital Audio Effects* (2nd ed.), Wiley (parameter smoothing).

use core::f64::consts::{PI, TAU};
use core::fmt;

use crate::processor::StereoBlockProcessor;
use crate::ramp::{LinearParameterRamp, studio_parameter_ramp_frames};

/// Largest frame span admitted in a single bounded Studio stream block call.
pub const MAX_STUDIO_BLOCK_FRAMES: usize = 65_536;

/// Error returned when a stream declaration or block bound fails before state advances.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum StudioStreamError {
    /// Tonal rates, phases, clock, or envelope parameters are invalid.
    InvalidTonalConfiguration,
    /// Sample rate lies outside the supported Studio clock range (`8_000..=192_000` Hz).
    InvalidSampleRate,
    /// Amplitude is non-finite or outside `[0.0, 1.0]`.
    InvalidAmplitude,
    /// One call requested more than [`MAX_STUDIO_BLOCK_FRAMES`] frames.
    TooManyFrames,
}

impl fmt::Display for StudioStreamError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str(match self {
            Self::InvalidTonalConfiguration => "Invalid Studio tonal configuration",
            Self::InvalidSampleRate => "Studio sample_rate must lie in 8000..=192000",
            Self::InvalidAmplitude => "Studio amplitude must be finite and within zero to one",
            Self::TooManyFrames => "Studio stream block exceeds 65536 frames",
        })
    }
}

impl core::error::Error for StudioStreamError {}

/// Wrapping 32-bit fixed-point phase accumulator ($\theta \in [0, 2\pi)$ mapped onto `u32`).
///
/// One full cycle corresponds to $2^{32}$ ticks, avoiding long-duration floating-point
/// phase-wrap drift (Smith 2007).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct PhaseAccumulator32 {
    phase: u32,
}

impl PhaseAccumulator32 {
    /// Construct from an initial phase in radians ($\text{rad}$).
    #[must_use]
    pub fn from_radians(phase_rad: f64) -> Self {
        let wrapped = wrap_tau(phase_rad);
        Self {
            phase: ((wrapped / TAU) * 4_294_967_296.0) as u32,
        }
    }

    /// Construct from a raw 32-bit phase word.
    #[must_use]
    pub const fn from_raw(raw: u32) -> Self {
        Self { phase: raw }
    }

    /// Return the raw 32-bit phase word.
    #[must_use]
    pub const fn raw(self) -> u32 {
        self.phase
    }

    /// Convert frequency `hz` ($\text{Hz}$) at `sample_rate` ($\text{Hz}$) to a 32-bit phase step.
    #[must_use]
    #[inline]
    pub fn increment_for_hz(hz: f64, sample_rate: u32) -> u32 {
        ((hz / f64::from(sample_rate)) * 4_294_967_296.0) as u32
    }

    /// Return the current phase in radians ($\text{rad} \in [0, 2\pi)$).
    #[must_use]
    #[inline]
    pub fn radians(self) -> f64 {
        (f64::from(self.phase) / 4_294_967_296.0) * TAU
    }

    /// Advance by one sample with `increment` and return the previous phase in radians ($\text{rad}$).
    #[inline]
    pub fn next_radians(&mut self, increment: u32) -> f64 {
        let current = self.radians();
        self.phase = self.phase.wrapping_add(increment);
        current
    }
}

/// Wrapping double-precision phase accumulator maintained in `[0, 2π)` ($\text{rad}$).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct PhaseAccumulator64 {
    phase_rad: f64,
}

impl PhaseAccumulator64 {
    /// Construct from an initial phase in radians ($\text{rad}$), wrapped into `[0, 2π)`.
    #[must_use]
    pub fn new(phase_rad: f64) -> Self {
        Self {
            phase_rad: wrap_tau(phase_rad),
        }
    }

    /// Return the current wrapped phase in radians ($\text{rad} \in [0, 2\pi)$).
    #[must_use]
    #[inline]
    pub const fn radians(self) -> f64 {
        self.phase_rad
    }

    /// Advance by `delta_rad` ($\text{rad}$) and return the pre-step phase in radians.
    #[inline]
    pub fn advance(&mut self, delta_rad: f64) -> f64 {
        let current = self.phase_rad;
        self.phase_rad = wrap_tau(current + delta_rad);
        current
    }
}

#[inline]
fn wrap_tau(rad: f64) -> f64 {
    let rem = libm::fmod(rad, TAU);
    if rem < 0.0 {
        let shifted = rem + TAU;
        if shifted >= TAU { 0.0 } else { shifted }
    } else {
        rem
    }
}

/// Frozen oscillator and envelope input matching the browser tonal `AudioWorklet` config.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct StudioTonalConfig {
    /// Authored clock in frames per second ($\text{Hz}$, `8_000..=192_000`).
    pub sample_rate: u32,
    /// Left carrier frequency in hertz ($\text{Hz}$, positive and $\le f_s / 2$).
    pub left_hz: f64,
    /// Right carrier frequency in hertz ($\text{Hz}$, positive and $\le f_s / 2$).
    pub right_hz: f64,
    /// Pulse phase rate in hertz ($\text{Hz}$); retained even when the envelope is disabled.
    pub pulse_hz: f64,
    /// Per-channel carrier linear amplitude in `[0.0, 1.0]`.
    pub amplitude: f64,
    /// Whether the raised-cosine duty-cycle envelope multiplies the carrier.
    pub isochronic: bool,
    /// Pulse on-time fraction in `(0.0, 1.0)` when `isochronic` is enabled.
    pub duty_cycle: f64,
    /// Requested raised-cosine edge length in sample frames, clamped to half the pulse on-time.
    pub edge_samples: u32,
    /// Wrapped `[left, right, pulse]` phases in radians ($\text{rad} \in [0, 2\pi)$) at frame 0.
    pub initial_phase: [f64; 3],
}

/// Allocation-free phase-continuous stereo tonal generator with per-sample parameter smoothing.
#[derive(Debug, Clone, Copy)]
pub struct StudioTonalCore {
    config: StudioTonalConfig,
    phase: [f64; 3],
    ramp_frames: usize,
    left_hz: LinearParameterRamp,
    right_hz: LinearParameterRamp,
    pulse_hz: LinearParameterRamp,
    amplitude: LinearParameterRamp,
}

impl StudioTonalCore {
    /// Validate the complete declaration before constructing mutable phase custody.
    ///
    /// # Errors
    /// Returns [`StudioStreamError::InvalidTonalConfiguration`] or
    /// [`StudioStreamError::InvalidAmplitude`] on out-of-range or non-finite inputs.
    pub fn new(config: StudioTonalConfig) -> Result<Self, StudioStreamError> {
        let rate = f64::from(config.sample_rate);
        if !(8_000..=192_000).contains(&config.sample_rate)
            || !config.left_hz.is_finite()
            || !config.right_hz.is_finite()
            || !config.pulse_hz.is_finite()
            || config.left_hz <= 0.0
            || config.right_hz <= 0.0
            || config.left_hz > rate / 2.0
            || config.right_hz > rate / 2.0
            || !(0.0..=rate / 2.0).contains(&config.pulse_hz)
            || !config.duty_cycle.is_finite()
            || !(0.0..=1.0).contains(&config.duty_cycle)
            || (config.isochronic && (config.duty_cycle == 0.0 || config.duty_cycle == 1.0))
            || config
                .initial_phase
                .iter()
                .any(|value| !value.is_finite() || !(0.0..TAU).contains(value))
        {
            return Err(StudioStreamError::InvalidTonalConfiguration);
        }
        if !config.amplitude.is_finite() || !(0.0..=1.0).contains(&config.amplitude) {
            return Err(StudioStreamError::InvalidAmplitude);
        }
        let ramp_frames = studio_parameter_ramp_frames(config.sample_rate);
        Ok(Self {
            phase: config.initial_phase,
            ramp_frames,
            left_hz: LinearParameterRamp::new(config.left_hz),
            right_hz: LinearParameterRamp::new(config.right_hz),
            pulse_hz: LinearParameterRamp::new(config.pulse_hz),
            amplitude: LinearParameterRamp::new(config.amplitude),
            config,
        })
    }

    /// Override the per-sample parameter ramp length in sample frames (clamped to at least `1`).
    #[must_use]
    pub const fn with_ramp_frames(mut self, ramp_frames: usize) -> Self {
        self.ramp_frames = if ramp_frames == 0 { 1 } else { ramp_frames };
        self
    }

    /// Return the configured parameter ramp length in sample frames.
    #[must_use]
    pub const fn ramp_frames(&self) -> usize {
        self.ramp_frames
    }

    /// Restore the exact declared initial phase and settle active parameter ramps.
    pub fn reset(&mut self) {
        self.phase = self.config.initial_phase;
        self.left_hz.snap(self.config.left_hz);
        self.right_hz.snap(self.config.right_hz);
        self.pulse_hz.snap(self.config.pulse_hz);
        self.amplitude.snap(self.config.amplitude);
    }

    /// Read wrapped `[left, right, pulse]` phases in radians ($\text{rad}$) after emitted frames.
    #[must_use]
    pub const fn phase(&self) -> [f64; 3] {
        self.phase
    }

    /// Retune left carrier, right carrier, pulse rate, and amplitude smoothly without phase jumps.
    ///
    /// # Errors
    /// Returns [`StudioStreamError`] without modifying state when any input is out of range.
    pub fn set_frequencies_and_amplitude(
        &mut self,
        left_hz: f64,
        right_hz: f64,
        pulse_hz: f64,
        amplitude: f64,
    ) -> Result<(), StudioStreamError> {
        let rate = f64::from(self.config.sample_rate);
        if !left_hz.is_finite()
            || !right_hz.is_finite()
            || !pulse_hz.is_finite()
            || left_hz <= 0.0
            || right_hz <= 0.0
            || left_hz > rate / 2.0
            || right_hz > rate / 2.0
            || !(0.0..=rate / 2.0).contains(&pulse_hz)
        {
            return Err(StudioStreamError::InvalidTonalConfiguration);
        }
        if !amplitude.is_finite() || !(0.0..=1.0).contains(&amplitude) {
            return Err(StudioStreamError::InvalidAmplitude);
        }
        self.config.left_hz = left_hz;
        self.config.right_hz = right_hz;
        self.config.pulse_hz = pulse_hz;
        self.config.amplitude = amplitude;
        self.left_hz.set_target(left_hz, self.ramp_frames);
        self.right_hz.set_target(right_hz, self.ramp_frames);
        self.pulse_hz.set_target(pulse_hz, self.ramp_frames);
        self.amplitude.set_target(amplitude, self.ramp_frames);
        Ok(())
    }

    /// Fill caller-provided stereo buffers in place without heap allocation.
    ///
    /// # Errors
    /// Returns [`StudioStreamError::InvalidTonalConfiguration`] on mismatched channel lengths,
    /// or [`StudioStreamError::TooManyFrames`] when `left_out.len() > MAX_STUDIO_BLOCK_FRAMES`.
    pub fn generate_into(
        &mut self,
        left_out: &mut [f32],
        right_out: &mut [f32],
    ) -> Result<(), StudioStreamError> {
        if left_out.len() != right_out.len() {
            return Err(StudioStreamError::InvalidTonalConfiguration);
        }
        if left_out.len() > MAX_STUDIO_BLOCK_FRAMES {
            return Err(StudioStreamError::TooManyFrames);
        }
        self.render_slice(left_out, right_out);
        Ok(())
    }

    fn render_slice(&mut self, left_out: &mut [f32], right_out: &mut [f32]) {
        let rate = f64::from(self.config.sample_rate);
        for (l_dst, r_dst) in left_out.iter_mut().zip(right_out.iter_mut()) {
            let left_hz = self.left_hz.next_sample();
            let right_hz = self.right_hz.next_sample();
            let pulse_hz = self.pulse_hz.next_sample();
            let amplitude = self.amplitude.next_sample();
            let envelope = if self.config.isochronic {
                self.envelope(pulse_hz)
            } else {
                1.0
            };
            *l_dst = (libm::sin(self.phase[0]) * amplitude * envelope) as f32;
            *r_dst = (libm::sin(self.phase[1]) * amplitude * envelope) as f32;
            self.phase[0] = libm::fmod(self.phase[0] + TAU * left_hz / rate, TAU);
            self.phase[1] = libm::fmod(self.phase[1] + TAU * right_hz / rate, TAU);
            self.phase[2] = libm::fmod(self.phase[2] + TAU * pulse_hz / rate, TAU);
        }
    }

    fn envelope(&self, pulse_hz: f64) -> f64 {
        let raw_cycle = libm::fmod(self.phase[2] / TAU, 1.0);
        let cycle = libm::fmod(raw_cycle + 1.0, 1.0);
        let duty = self.config.duty_cycle;
        let edge = (f64::from(self.config.edge_samples) / f64::from(self.config.sample_rate)
            * pulse_hz)
            .min(duty * 0.5);
        if cycle >= duty {
            0.0
        } else if edge > 0.0 && cycle < edge {
            0.5 * (1.0 - libm::cos(PI * cycle / edge))
        } else if edge > 0.0 && cycle > duty - edge {
            0.5 * (1.0 - libm::cos(PI * (duty - cycle) / edge))
        } else {
            1.0
        }
    }
}

impl StereoBlockProcessor for StudioTonalCore {
    fn process_block(&mut self, left: &mut [f32], right: &mut [f32]) {
        let len = left.len().min(right.len());
        self.render_slice(&mut left[..len], &mut right[..len]);
    }

    fn reset(&mut self) {
        StudioTonalCore::reset(self);
    }
}

/// Real-time allocation-free dichotic binaural beat oscillator (Oster 1973) with per-sample ramps.
///
/// Renders left at `carrier_hz` and right at `carrier_hz + beat_hz` using double-precision
/// wrapped phase accumulators and pure-Rust [`libm::sin`].
#[derive(Debug, Clone, Copy)]
pub struct BinauralCore {
    sample_rate: u32,
    inv_sr: f64,
    initial_carrier_hz: f64,
    initial_beat_hz: f64,
    initial_amplitude: f64,
    ramp_frames: usize,
    carrier_hz: LinearParameterRamp,
    beat_hz: LinearParameterRamp,
    amplitude: LinearParameterRamp,
    phase_l: PhaseAccumulator64,
    phase_r: PhaseAccumulator64,
}

impl BinauralCore {
    /// Construct a phase-continuous stereo binaural core at `sample_rate` ($\text{Hz}$).
    ///
    /// Returns `None` if `sample_rate == 0`, frequencies are non-finite or violate Nyquist,
    /// or `amplitude` is non-finite or outside `[0.0, 1.0]`.
    #[must_use]
    pub fn new(sample_rate: u32, carrier_hz: f64, beat_hz: f64, amplitude: f64) -> Option<Self> {
        if sample_rate == 0 {
            return None;
        }
        let nyquist = 0.5 * f64::from(sample_rate);
        if !carrier_hz.is_finite()
            || !beat_hz.is_finite()
            || !amplitude.is_finite()
            || carrier_hz <= 0.0
            || carrier_hz > nyquist
            || carrier_hz + beat_hz <= 0.0
            || carrier_hz + beat_hz > nyquist
            || !(0.0..=1.0).contains(&amplitude)
        {
            return None;
        }
        Some(Self {
            sample_rate,
            inv_sr: 1.0 / f64::from(sample_rate),
            initial_carrier_hz: carrier_hz,
            initial_beat_hz: beat_hz,
            initial_amplitude: amplitude,
            ramp_frames: studio_parameter_ramp_frames(sample_rate),
            carrier_hz: LinearParameterRamp::new(carrier_hz),
            beat_hz: LinearParameterRamp::new(beat_hz),
            amplitude: LinearParameterRamp::new(amplitude),
            phase_l: PhaseAccumulator64::new(0.0),
            phase_r: PhaseAccumulator64::new(0.0),
        })
    }

    /// Smoothly retarget carrier ($\text{Hz}$), beat ($\text{Hz}$), and linear amplitude over `ramp_frames`.
    ///
    /// Returns `false` without mutating state if any target violates Nyquist or `[0, 1]`.
    pub fn set_targets(&mut self, carrier_hz: f64, beat_hz: f64, amplitude: f64) -> bool {
        let nyquist = 0.5 * f64::from(self.sample_rate);
        if !carrier_hz.is_finite()
            || !beat_hz.is_finite()
            || !amplitude.is_finite()
            || carrier_hz <= 0.0
            || carrier_hz > nyquist
            || carrier_hz + beat_hz <= 0.0
            || carrier_hz + beat_hz > nyquist
            || !(0.0..=1.0).contains(&amplitude)
        {
            return false;
        }
        self.carrier_hz.set_target(carrier_hz, self.ramp_frames);
        self.beat_hz.set_target(beat_hz, self.ramp_frames);
        self.amplitude.set_target(amplitude, self.ramp_frames);
        true
    }
}

impl StereoBlockProcessor for BinauralCore {
    fn process_block(&mut self, left: &mut [f32], right: &mut [f32]) {
        for (l, r) in left.iter_mut().zip(right.iter_mut()) {
            let c = self.carrier_hz.next_sample();
            let b = self.beat_hz.next_sample();
            let amp = self.amplitude.next_sample();
            let pl = self.phase_l.advance(TAU * c * self.inv_sr);
            let pr = self.phase_r.advance(TAU * (c + b) * self.inv_sr);
            *l = (amp * libm::sin(pl)) as f32;
            *r = (amp * libm::sin(pr)) as f32;
        }
    }

    fn reset(&mut self) {
        self.carrier_hz.snap(self.initial_carrier_hz);
        self.beat_hz.snap(self.initial_beat_hz);
        self.amplitude.snap(self.initial_amplitude);
        self.phase_l = PhaseAccumulator64::new(0.0);
        self.phase_r = PhaseAccumulator64::new(0.0);
    }
}

/// Real-time allocation-free isochronic pulse oscillator with raised-cosine edge smoothing.
#[derive(Debug, Clone, Copy)]
pub struct IsochronicCore {
    sample_rate: u32,
    inv_sr: f64,
    initial_carrier_hz: f64,
    initial_pulse_hz: f64,
    initial_amplitude: f64,
    duty_cycle: f64,
    edge_samples: usize,
    ramp_frames: usize,
    carrier_hz: LinearParameterRamp,
    pulse_hz: LinearParameterRamp,
    amplitude: LinearParameterRamp,
    carrier_phase: PhaseAccumulator64,
    pulse_cycle: f64,
}

impl IsochronicCore {
    /// Construct a phase-continuous isochronic pulse core at `sample_rate` ($\text{Hz}$).
    ///
    /// Returns `None` on zero clock, invalid/Nyquist-exceeding frequencies, `duty_cycle`
    /// outside `(0, 1)`, or `amplitude` outside `[0, 1]`.
    #[must_use]
    pub fn new(
        sample_rate: u32,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f64,
        duty_cycle: f64,
        edge_samples: usize,
    ) -> Option<Self> {
        if sample_rate == 0 {
            return None;
        }
        let nyquist = 0.5 * f64::from(sample_rate);
        if !carrier_hz.is_finite()
            || !pulse_hz.is_finite()
            || !amplitude.is_finite()
            || !duty_cycle.is_finite()
            || carrier_hz <= 0.0
            || carrier_hz > nyquist
            || pulse_hz <= 0.0
            || pulse_hz > nyquist
            || !(0.0..=1.0).contains(&amplitude)
            || !(0.0 < duty_cycle && duty_cycle < 1.0)
        {
            return None;
        }
        Some(Self {
            sample_rate,
            inv_sr: 1.0 / f64::from(sample_rate),
            initial_carrier_hz: carrier_hz,
            initial_pulse_hz: pulse_hz,
            initial_amplitude: amplitude,
            duty_cycle,
            edge_samples,
            ramp_frames: studio_parameter_ramp_frames(sample_rate),
            carrier_hz: LinearParameterRamp::new(carrier_hz),
            pulse_hz: LinearParameterRamp::new(pulse_hz),
            amplitude: LinearParameterRamp::new(amplitude),
            carrier_phase: PhaseAccumulator64::new(0.0),
            pulse_cycle: 0.0,
        })
    }

    /// Render mono samples in place with zero heap allocation.
    pub fn process_mono(&mut self, out: &mut [f32]) {
        let dt = self.inv_sr;
        for dst in out.iter_mut() {
            let carrier = self.carrier_hz.next_sample();
            let pulse = self.pulse_hz.next_sample();
            let amp = self.amplitude.next_sample();
            let pulse_period = 1.0 / pulse;
            let on_time = pulse_period * self.duty_cycle;
            let half_edge = ((self.edge_samples as f64) * dt).min(on_time * 0.5);
            let cycle_pos = self.pulse_cycle * pulse_period;
            let envelope = if cycle_pos >= on_time {
                0.0
            } else if half_edge > 0.0 && cycle_pos < half_edge {
                0.5 * (1.0 - libm::cos(PI * cycle_pos / half_edge))
            } else if half_edge > 0.0 && cycle_pos > on_time - half_edge {
                0.5 * (1.0 - libm::cos(PI * (on_time - cycle_pos) / half_edge))
            } else {
                1.0
            };
            let phase = self.carrier_phase.advance(TAU * carrier * dt);
            self.pulse_cycle = libm::fmod(self.pulse_cycle + pulse * dt, 1.0);
            *dst = (amp * envelope * libm::sin(phase)) as f32;
        }
    }

    /// Smoothly retarget carrier ($\text{Hz}$), pulse rate ($\text{Hz}$), and linear amplitude.
    pub fn set_targets(&mut self, carrier_hz: f64, pulse_hz: f64, amplitude: f64) -> bool {
        let nyquist = 0.5 * f64::from(self.sample_rate);
        if !carrier_hz.is_finite()
            || !pulse_hz.is_finite()
            || !amplitude.is_finite()
            || carrier_hz <= 0.0
            || carrier_hz > nyquist
            || pulse_hz <= 0.0
            || pulse_hz > nyquist
            || !(0.0..=1.0).contains(&amplitude)
        {
            return false;
        }
        self.carrier_hz.set_target(carrier_hz, self.ramp_frames);
        self.pulse_hz.set_target(pulse_hz, self.ramp_frames);
        self.amplitude.set_target(amplitude, self.ramp_frames);
        true
    }
}

impl StereoBlockProcessor for IsochronicCore {
    fn process_block(&mut self, left: &mut [f32], right: &mut [f32]) {
        let len = left.len().min(right.len());
        self.process_mono(&mut left[..len]);
        right[..len].copy_from_slice(&left[..len]);
    }

    fn reset(&mut self) {
        self.carrier_hz.snap(self.initial_carrier_hz);
        self.pulse_hz.snap(self.initial_pulse_hz);
        self.amplitude.snap(self.initial_amplitude);
        self.carrier_phase = PhaseAccumulator64::new(0.0);
        self.pulse_cycle = 0.0;
    }
}
