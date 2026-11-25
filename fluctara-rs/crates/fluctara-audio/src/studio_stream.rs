// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Bounded ports of the procedural Studio player streams

//! Sample kernels matching the existing browser tonal and noise worklets.
//!
//! These are ports of the player's arithmetic, not replacements for the existing
//! wavetable generators. Scene timing, gain automation, crossfades, account
//! admission and output encoding remain with their orchestration owners.

use crate::NoiseColor;
use std::f64::consts::TAU;
use std::fmt;

/// Largest allocation accepted by a single stream call, in sample frames.
pub const MAX_STUDIO_BLOCK_FRAMES: usize = 65_536;

/// Default per-sample linear ramp duration for live parameter changes, in seconds.
///
/// Twelve milliseconds exceeds the ~5–10 ms click threshold for abrupt gain or
/// carrier jumps while remaining responsive to real-time closed-loop updates.
pub const STUDIO_PARAMETER_RAMP_SECONDS: f64 = 0.012;

/// Default noise-stream amplitude ramp length in sample frames (12 ms at 48 kHz).
pub const DEFAULT_STUDIO_NOISE_RAMP_FRAMES: usize = 576;

/// Compute the default per-sample linear ramp length in frames for `sample_rate` Hz.
#[must_use]
#[inline]
pub fn studio_parameter_ramp_frames(sample_rate: u32) -> usize {
    ((STUDIO_PARAMETER_RAMP_SECONDS * f64::from(sample_rate)).round() as usize).max(1)
}

/// Deterministic per-sample linear parameter smoother with exact endpoint landing.
///
/// Holds `current == target` with zero floating-point drift once `remaining`
/// reaches zero, so constant-parameter renders preserve bit-exact arithmetic.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct LinearParameterRamp {
    current: f64,
    target: f64,
    step: f64,
    remaining: usize,
}

impl LinearParameterRamp {
    /// Construct a settled ramp at `initial`.
    #[must_use]
    #[inline]
    pub const fn new(initial: f64) -> Self {
        Self {
            current: initial,
            target: initial,
            step: 0.0,
            remaining: 0,
        }
    }

    /// Snap immediately to `value` and cancel any active glide.
    #[inline]
    pub fn snap(&mut self, value: f64) {
        self.current = value;
        self.target = value;
        self.step = 0.0;
        self.remaining = 0;
    }

    /// Retarget toward `target` linearly over `ramp_frames` samples (clamped to at least 1).
    ///
    /// Calling with the already-active target leaves any in-progress ramp untouched.
    #[inline]
    pub fn set_target(&mut self, target: f64, ramp_frames: usize) {
        if target == self.target {
            return;
        }
        let frames = ramp_frames.max(1);
        self.target = target;
        self.remaining = frames;
        self.step = (target - self.current) / (frames as f64);
    }

    /// Advance by one sample and return the smoothed parameter value.
    #[inline]
    pub fn next_sample(&mut self) -> f64 {
        if self.remaining > 0 {
            self.remaining -= 1;
            if self.remaining == 0 {
                self.current = self.target;
            } else {
                self.current += self.step;
            }
        }
        self.current
    }

    /// Return the current smoothed parameter value without advancing.
    #[must_use]
    #[inline]
    pub const fn current(&self) -> f64 {
        self.current
    }

    /// Return the active target parameter value.
    #[must_use]
    #[inline]
    pub const fn target(&self) -> f64 {
        self.target
    }

    /// Return how many samples remain in the active glide (`0` when settled).
    #[must_use]
    #[inline]
    pub const fn remaining(&self) -> usize {
        self.remaining
    }
}

/// A stream declaration or allocation bound failed before state advanced.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum StudioStreamError {
    /// Tonal rates, phases, clock or envelope parameters are invalid.
    InvalidTonalConfiguration,
    /// Amplitude is non-finite or outside full scale.
    InvalidAmplitude,
    /// One call requested more than the bounded block allocation.
    TooManyFrames,
}

impl fmt::Display for StudioStreamError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str(match self {
            Self::InvalidTonalConfiguration => "Invalid Studio tonal configuration",
            Self::InvalidAmplitude => "Studio amplitude must be finite and within zero to one",
            Self::TooManyFrames => "Studio stream block exceeds 65536 frames",
        })
    }
}

impl std::error::Error for StudioStreamError {}

/// Frozen oscillator and envelope input, matching the browser processor config.
#[derive(Debug, Clone, Copy)]
pub struct StudioTonalConfig {
    /// Authored clock in samples per second, within 8000..=192000.
    pub sample_rate: u32,
    /// Left carrier frequency in hertz, positive and no greater than Nyquist.
    pub left_hz: f64,
    /// Right carrier frequency in hertz, positive and no greater than Nyquist.
    pub right_hz: f64,
    /// Pulse phase rate in hertz; retained even when the envelope is disabled.
    pub pulse_hz: f64,
    /// Per-channel carrier amplitude, finite and within zero to one.
    pub amplitude: f64,
    /// Whether the duty-cycle envelope multiplies the carrier.
    pub isochronic: bool,
    /// Pulse on-time fraction; strictly between zero and one for isochronic audio.
    pub duty_cycle: f64,
    /// Requested cosine edge length in frames, clamped to half the pulse on-time.
    pub edge_samples: u32,
    /// Wrapped left, right and pulse phases in radians at the first emitted frame.
    pub initial_phase: [f64; 3],
}

/// Bounded phase-continuous stereo generator with per-sample parameter smoothing.
pub struct StudioTonalStream {
    config: StudioTonalConfig,
    phase: [f64; 3],
    ramp_frames: usize,
    left_hz: LinearParameterRamp,
    right_hz: LinearParameterRamp,
    pulse_hz: LinearParameterRamp,
    amplitude: LinearParameterRamp,
}

impl StudioTonalStream {
    /// Validate the complete declaration before constructing mutable phase custody.
    pub fn new(config: StudioTonalConfig) -> Result<Self, StudioStreamError> {
        let rate = f64::from(config.sample_rate);
        if !(8000..=192000).contains(&config.sample_rate)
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

    /// Override the per-sample parameter ramp length in frames (clamped to at least 1).
    #[must_use]
    pub fn with_ramp_frames(mut self, ramp_frames: usize) -> Self {
        self.ramp_frames = ramp_frames.max(1);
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

    /// Read wrapped left, right and pulse phases in radians after emitted frames.
    pub fn phase(&self) -> [f64; 3] {
        self.phase
    }

    /// Retune left carrier, right carrier, pulse rate, and amplitude smoothly without phase jumps.
    ///
    /// Applies the identical Nyquist and full-scale validation bounds as [`Self::new`];
    /// invalid arguments return an error without modifying active targets, ramps, or phase.
    /// Changed values glide linearly per sample across [`Self::ramp_frames`] frames so
    /// amplitude or carrier updates introduce no step click or zipper noise.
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
    /// Invalid buffer lengths or mismatched channel slice lengths advance no state.
    pub fn generate_into(
        &mut self,
        left_out: &mut [f32],
        right_out: &mut [f32],
    ) -> Result<(), StudioStreamError> {
        if left_out.len() != right_out.len() {
            return Err(StudioStreamError::InvalidTonalConfiguration);
        }
        let frames = left_out.len();
        if frames > MAX_STUDIO_BLOCK_FRAMES {
            return Err(StudioStreamError::TooManyFrames);
        }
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
            *l_dst = (self.phase[0].sin() * amplitude * envelope) as f32;
            *r_dst = (self.phase[1].sin() * amplitude * envelope) as f32;
            // Keep operation order equal to tonal-worklet.js, including modulo
            // after every sample rather than a duration-dependent phase shortcut.
            self.phase[0] = (self.phase[0] + TAU * left_hz / rate) % TAU;
            self.phase[1] = (self.phase[1] + TAU * right_hz / rate) % TAU;
            self.phase[2] = (self.phase[2] + TAU * pulse_hz / rate) % TAU;
        }
        Ok(())
    }

    /// Emit a bounded consecutive stereo block; invalid lengths advance no state.
    pub fn generate(&mut self, frames: usize) -> Result<(Vec<f32>, Vec<f32>), StudioStreamError> {
        if frames > MAX_STUDIO_BLOCK_FRAMES {
            return Err(StudioStreamError::TooManyFrames);
        }
        let mut left = vec![0.0_f32; frames];
        let mut right = vec![0.0_f32; frames];
        self.generate_into(&mut left, &mut right)?;
        Ok((left, right))
    }

    fn envelope(&self, pulse_hz: f64) -> f64 {
        let cycle = ((self.phase[2] / TAU) % 1.0 + 1.0) % 1.0;
        let duty = self.config.duty_cycle;
        let edge = (f64::from(self.config.edge_samples) / f64::from(self.config.sample_rate)
            * pulse_hz)
            .min(duty * 0.5);
        if cycle >= duty {
            0.0
        } else if edge > 0.0 && cycle < edge {
            0.5 * (1.0 - (std::f64::consts::PI * cycle / edge).cos())
        } else if edge > 0.0 && cycle > duty - edge {
            0.5 * (1.0 - (std::f64::consts::PI * (duty - cycle) / edge).cos())
        } else {
            1.0
        }
    }
}

/// Seeded xorshift32 source matching the browser's noise worklet and f64 filters.
pub struct StudioNoiseStream {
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

impl StudioNoiseStream {
    /// Freeze colour/amplitude and use the player's nonzero fallback for seed zero.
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

    /// Override the per-sample amplitude ramp length in frames (clamped to at least 1).
    #[must_use]
    pub fn with_ramp_frames(mut self, ramp_frames: usize) -> Self {
        self.ramp_frames = ramp_frames.max(1);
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
    pub fn set_amplitude(&mut self, amplitude: f64) -> Result<(), StudioStreamError> {
        if !amplitude.is_finite() || !(0.0..=1.0).contains(&amplitude) {
            return Err(StudioStreamError::InvalidAmplitude);
        }
        self.amplitude.set_target(amplitude, self.ramp_frames);
        Ok(())
    }

    /// Fill `out` in place with shaped mono samples without heap allocation.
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

    /// Emit mono samples duplicated by the caller into the player's stereo route.
    pub fn generate(&mut self, frames: usize) -> Result<Vec<f32>, StudioStreamError> {
        if frames > MAX_STUDIO_BLOCK_FRAMES {
            return Err(StudioStreamError::TooManyFrames);
        }
        let mut samples = vec![0.0_f32; frames];
        self.generate_into(&mut samples)?;
        Ok(samples)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn generate_into_matches_generate_and_retunes_without_phase_jump() {
        let cfg = StudioTonalConfig {
            sample_rate: 48_000,
            left_hz: 200.0,
            right_hz: 210.0,
            pulse_hz: 10.0,
            amplitude: 0.4,
            isochronic: true,
            duty_cycle: 0.5,
            edge_samples: 240,
            initial_phase: [0.3, 0.7, 0.1],
        };
        let mut alloc_stream = StudioTonalStream::new(cfg).expect("valid tonal config");
        let mut inplace_stream = StudioTonalStream::new(cfg).expect("valid tonal config");

        let (exp_l, exp_r) = alloc_stream.generate(128).expect("alloc generate");
        let mut got_l = [0.0_f32; 128];
        let mut got_r = [0.0_f32; 128];
        inplace_stream
            .generate_into(&mut got_l, &mut got_r)
            .expect("inplace generate");
        assert_eq!(exp_l.as_slice(), &got_l);
        assert_eq!(exp_r.as_slice(), &got_r);
        assert_eq!(alloc_stream.phase(), inplace_stream.phase());

        let phase_before = inplace_stream.phase();
        assert_eq!(
            inplace_stream.set_frequencies_and_amplitude(0.0, 210.0, 10.0, 0.4),
            Err(StudioStreamError::InvalidTonalConfiguration)
        );
        assert_eq!(
            inplace_stream.set_frequencies_and_amplitude(200.0, 210.0, 10.0, 1.5),
            Err(StudioStreamError::InvalidAmplitude)
        );
        assert_eq!(inplace_stream.phase(), phase_before);

        inplace_stream
            .set_frequencies_and_amplitude(205.0, 212.0, 7.0, 0.35)
            .expect("valid retune");
        assert_eq!(inplace_stream.phase(), phase_before);

        let mut bad_r = [0.0_f32; 64];
        assert_eq!(
            inplace_stream.generate_into(&mut got_l, &mut bad_r),
            Err(StudioStreamError::InvalidTonalConfiguration)
        );
    }

    #[test]
    fn noise_stream_generate_into_matches_generate_and_updates_amplitude() {
        let mut s1 = StudioNoiseStream::new(1234, NoiseColor::Pink, 0.5).expect("valid noise");
        let mut s2 = StudioNoiseStream::new(1234, NoiseColor::Pink, 0.5).expect("valid noise");
        let exp = s1.generate(128).expect("alloc noise");
        let mut got = [0.0_f32; 128];
        s2.generate_into(&mut got).expect("inplace noise");
        assert_eq!(exp.as_slice(), &got);

        assert_eq!(
            s2.set_amplitude(f64::NAN),
            Err(StudioStreamError::InvalidAmplitude)
        );
        s2.set_amplitude(0.25).expect("valid amplitude");
        s2.generate_into(&mut got).expect("inplace after retune");
        assert!(got.iter().any(|&v| v != 0.0));
    }

    #[test]
    fn tonal_amplitude_and_frequency_steps_ramp_without_discontinuity() {
        let sr = 48_000_u32;
        let ramp_frames = studio_parameter_ramp_frames(sr);
        assert_eq!(ramp_frames, 576);
        // Start right at sin(pi/2) = 1.0 so an unsmoothed 0.1 -> 0.9 amplitude jump
        // would produce an immediate ~0.8 sample click at the boundary.
        let cfg = StudioTonalConfig {
            sample_rate: sr,
            left_hz: 200.0,
            right_hz: 210.0,
            pulse_hz: 10.0,
            amplitude: 0.1,
            isochronic: false,
            duty_cycle: 0.5,
            edge_samples: 220,
            initial_phase: [
                std::f64::consts::FRAC_PI_2,
                std::f64::consts::FRAC_PI_2,
                0.0,
            ],
        };
        let mut stream = StudioTonalStream::new(cfg).expect("valid tonal config");
        assert_eq!(stream.ramp_frames(), ramp_frames);
        let (pre_l, _pre_r) = stream.generate(1).expect("pre block");
        let prev_sample = pre_l[0];

        stream
            .set_frequencies_and_amplitude(260.0, 272.0, 12.0, 0.9)
            .expect("valid retune");
        // Calling again with identical target must NOT restart or extend the ramp.
        let (chunk_a_l, _) = stream.generate(128).expect("chunk a");
        stream
            .set_frequencies_and_amplitude(260.0, 272.0, 12.0, 0.9)
            .expect("idempotent retune");
        let (chunk_b_l, _) = stream.generate(ramp_frames).expect("chunk b");

        let max_carrier_step = (TAU * 260.0 / f64::from(sr)) * 0.9;
        let max_amp_step = (0.9 - 0.1) / (ramp_frames as f64);
        let ramp_bound = (max_carrier_step + max_amp_step) as f32 + 1e-4;

        let boundary_jump = (chunk_a_l[0] - prev_sample).abs();
        assert!(
            boundary_jump <= ramp_bound,
            "boundary jump {boundary_jump} exceeded ramp bound {ramp_bound}"
        );
        // After ramp_frames samples total, amplitude must have converged to exact 0.9.
        let mut all = Vec::with_capacity(128 + ramp_frames);
        all.extend_from_slice(&chunk_a_l);
        all.extend_from_slice(&chunk_b_l);
        let settled_peak = all[ramp_frames..]
            .iter()
            .fold(0.0_f32, |acc, &s| acc.max(s.abs()));
        assert!(
            (settled_peak - 0.9).abs() < 0.01,
            "settled peak {settled_peak} did not converge to 0.9"
        );
        // Verify every consecutive delta through the transition respects the ramp bound.
        let worst_delta = all
            .windows(2)
            .map(|w| (w[1] - w[0]).abs())
            .fold(0.0_f32, f32::max);
        assert!(
            worst_delta <= ramp_bound,
            "worst_delta {worst_delta} exceeded ramp_bound {ramp_bound}"
        );
    }

    #[test]
    fn linear_parameter_ramp_lands_on_exact_target_bits() {
        // Non-dyadic step counts where repeated `current += step` accumulates IEEE-754 drift
        // and would fail exact equality without the final `remaining == 0` target landing.
        for &(start, target, frames) in &[
            (0.1_f64, 0.3_f64, 576_usize),
            (0.0_f64, 0.7_f64, 529_usize),
            (200.0_f64, 260.3_f64, 576_usize),
            (0.9_f64, 0.1_f64, 576_usize),
        ] {
            let mut ramp = LinearParameterRamp::new(start);
            ramp.set_target(target, frames);
            assert_eq!(ramp.remaining(), frames);
            for _ in 0..(frames - 1) {
                let _ = ramp.next_sample();
            }
            assert_eq!(ramp.remaining(), 1);
            assert_ne!(ramp.current().to_bits(), target.to_bits());
            let final_val = ramp.next_sample();
            assert_eq!(ramp.remaining(), 0);
            assert_eq!(
                final_val.to_bits(),
                target.to_bits(),
                "ramp {start} -> {target} over {frames} frames must land on exact target bits"
            );
            assert_eq!(ramp.current().to_bits(), target.to_bits());
            // Subsequent settled calls must keep exact target bits with zero drift.
            assert_eq!(ramp.next_sample().to_bits(), target.to_bits());
        }
    }

    #[test]
    fn noise_amplitude_step_ramps_smoothly_and_converges() {
        // Exercise StudioNoiseStream::new directly without `.with_ramp_frames(...)` so the
        // default 12 ms (576-frame at 48 kHz) ramp length is pinned.
        let mut ramped = StudioNoiseStream::new(9876, NoiseColor::White, 0.0).expect("valid noise");
        let ramp_frames = ramped.ramp_frames();
        assert_eq!(ramp_frames, DEFAULT_STUDIO_NOISE_RAMP_FRAMES);
        assert_eq!(ramp_frames, 576);
        let mut ref_unit =
            StudioNoiseStream::new(9876, NoiseColor::White, 1.0).expect("valid unit noise");

        ramped.set_amplitude(0.8).expect("retune noise");
        // Idempotent call mid-ramp does not reset progression.
        let first_half = ramped.generate(288).expect("first half");
        ramped.set_amplitude(0.8).expect("idempotent retune");
        let second_half = ramped.generate(ramp_frames).expect("second half");
        let unit = ref_unit
            .generate(288 + ramp_frames)
            .expect("unit reference");

        let mut combined = Vec::with_capacity(288 + ramp_frames);
        combined.extend_from_slice(&first_half);
        combined.extend_from_slice(&second_half);

        // First sample must be scaled by 0.8 / 576, not 0.8 (kills 1-frame snap mutations).
        let first_ratio = (combined[0] as f64) / (unit[0] as f64);
        assert!(
            (first_ratio - 0.8 / (ramp_frames as f64)).abs() < 1e-5,
            "first sample ratio {first_ratio}"
        );
        // Mid-ramp sample must sit near 0.4, well below target 0.8.
        let mid_idx = (ramp_frames / 2) - 1;
        let mid_ratio = (combined[mid_idx] as f64) / (unit[mid_idx] as f64);
        assert!(
            (mid_ratio - 0.4).abs() < 1e-4,
            "mid-ramp ratio {mid_ratio} != 0.4"
        );
        // After ramp_frames samples, scaling equals exact 0.8.
        for i in ramp_frames..combined.len() {
            if unit[i].abs() > 0.1 {
                let ratio = (combined[i] as f64) / (unit[i] as f64);
                assert!(
                    (ratio - 0.8).abs() < 1e-5,
                    "post-ramp sample {i} ratio {ratio} != 0.8"
                );
            }
        }
    }
}
