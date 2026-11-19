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

/// Bounded phase-continuous stereo generator with the player's per-frame arithmetic.
pub struct StudioTonalStream {
    config: StudioTonalConfig,
    phase: [f64; 3],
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
        Ok(Self {
            phase: config.initial_phase,
            config,
        })
    }

    /// Restore the exact declared initial phase without changing the frozen config.
    pub fn reset(&mut self) {
        self.phase = self.config.initial_phase;
    }

    /// Read wrapped left, right and pulse phases in radians after emitted frames.
    pub fn phase(&self) -> [f64; 3] {
        self.phase
    }

    /// Retune left carrier, right carrier, pulse rate, and amplitude without resetting phase.
    ///
    /// Applies the identical Nyquist and full-scale validation bounds as [`Self::new`];
    /// invalid arguments return an error without modifying the active configuration or phase.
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
            let envelope = if self.config.isochronic {
                self.envelope()
            } else {
                1.0
            };
            *l_dst = (self.phase[0].sin() * self.config.amplitude * envelope) as f32;
            *r_dst = (self.phase[1].sin() * self.config.amplitude * envelope) as f32;
            // Keep operation order equal to tonal-worklet.js, including modulo
            // after every sample rather than a duration-dependent phase shortcut.
            self.phase[0] = (self.phase[0] + TAU * self.config.left_hz / rate) % TAU;
            self.phase[1] = (self.phase[1] + TAU * self.config.right_hz / rate) % TAU;
            self.phase[2] = (self.phase[2] + TAU * self.config.pulse_hz / rate) % TAU;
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

    fn envelope(&self) -> f64 {
        let cycle = ((self.phase[2] / TAU) % 1.0 + 1.0) % 1.0;
        let duty = self.config.duty_cycle;
        let edge = (f64::from(self.config.edge_samples) / f64::from(self.config.sample_rate)
            * self.config.pulse_hz)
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
    amplitude: f64,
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
            amplitude,
            pink: [0.0; 3],
            brown: 0.0,
            previous_white: 0.0,
            previous_blue: 0.0,
        })
    }

    /// Restore both random and filter states so subsequent output replays exactly.
    pub fn reset(&mut self) {
        self.state = self.initial_seed;
        self.pink = [0.0; 3];
        self.brown = 0.0;
        self.previous_white = 0.0;
        self.previous_blue = 0.0;
    }

    /// Update output amplitude without resetting random or shaping filter state.
    pub fn set_amplitude(&mut self, amplitude: f64) -> Result<(), StudioStreamError> {
        if !amplitude.is_finite() || !(0.0..=1.0).contains(&amplitude) {
            return Err(StudioStreamError::InvalidAmplitude);
        }
        self.amplitude = amplitude;
        Ok(())
    }

    /// Fill `out` in place with shaped mono samples without heap allocation.
    pub fn generate_into(&mut self, out: &mut [f32]) -> Result<(), StudioStreamError> {
        if out.len() > MAX_STUDIO_BLOCK_FRAMES {
            return Err(StudioStreamError::TooManyFrames);
        }
        for dst in out.iter_mut() {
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
            *dst = (shaped * self.amplitude) as f32;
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
}
