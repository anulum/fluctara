// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Shared Stateful Phase-Continuous Audio Synthesizer

//! Single canonical stateful binaural and isochronic audio synthesizer shared by
//! both native host bindings (`fluctara-host-core`) and WebAssembly (`fluctara-wasm`).
//!
//! All phase accumulators, 12 ms linear parameter smoothers, and empty-block
//! continuity rules live in this single implementation so native C99, UniFFI,
//! and browser WebAssembly targets stay bit-for-bit identical without duplicating
//! state logic.
//!
//! **Empty-block contract:** generating zero frames (`num_frames == 0` / empty
//! destination slice) is strictly a state-preserving no-op: oscillator phases,
//! initialization flags, and parameter ramps are left untouched so the next
//! non-empty block is 0-ULP identical to a freshly constructed synthesizer.

#![forbid(unsafe_code)]

use fluctara_dsp_core::{LinearParameterRamp, studio_parameter_ramp_frames};

use crate::binaural::{BinauralGenerator, BinauralParameterRamps};
use crate::isochronic::{IsochronicGenerator, IsochronicParameterRamps};

/// Canonical stateful binaural and isochronic DSP synthesizer with 12 ms zipper-free glides.
pub struct StatefulAudioSynthesizer {
    sample_rate: u32,
    ramp_frames: usize,
    binaural: BinauralGenerator,
    isochronic: IsochronicGenerator,
    binaural_phase_l: u32,
    binaural_phase_r: u32,
    binaural_initialized: bool,
    binaural_ramps: BinauralParameterRamps,
    isochronic_carrier_phase: f64,
    isochronic_pulse_cycle: f64,
    isochronic_initialized: bool,
    isochronic_ramps: IsochronicParameterRamps,
}

impl StatefulAudioSynthesizer {
    /// Construct a validated stateful synthesizer bound to `sample_rate_hz`.
    ///
    /// # Errors
    /// Returns an error string when `sample_rate_hz` is zero.
    pub fn try_new(sample_rate_hz: u32) -> Result<Self, &'static str> {
        let binaural = BinauralGenerator::try_new(sample_rate_hz)?;
        let isochronic = IsochronicGenerator::try_new(sample_rate_hz)?;
        Ok(Self {
            sample_rate: sample_rate_hz,
            ramp_frames: studio_parameter_ramp_frames(sample_rate_hz),
            binaural,
            isochronic,
            binaural_phase_l: 0,
            binaural_phase_r: 0,
            binaural_initialized: false,
            binaural_ramps: BinauralParameterRamps {
                carrier_hz: LinearParameterRamp::new(0.0),
                beat_hz: LinearParameterRamp::new(0.0),
                amplitude: LinearParameterRamp::new(0.0),
            },
            isochronic_carrier_phase: 0.0,
            isochronic_pulse_cycle: 0.0,
            isochronic_initialized: false,
            isochronic_ramps: IsochronicParameterRamps {
                carrier_hz: LinearParameterRamp::new(0.0),
                pulse_hz: LinearParameterRamp::new(0.0),
                amplitude: LinearParameterRamp::new(0.0),
            },
        })
    }

    /// Construct a stateful synthesizer bound to `sample_rate_hz`.
    ///
    /// # Panics
    /// Panics when `sample_rate_hz` is zero. Prefer [`Self::try_new`] at FFI boundaries.
    #[must_use]
    pub fn new(sample_rate_hz: u32) -> Self {
        Self::try_new(sample_rate_hz).expect("sample_rate must be > 0")
    }

    /// Return the configured sample rate in hertz.
    #[must_use]
    pub fn sample_rate(&self) -> u32 {
        self.sample_rate
    }

    /// Reset all oscillator phases and parameter smoothers to time zero.
    pub fn reset(&mut self) {
        self.binaural_phase_l = 0;
        self.binaural_phase_r = 0;
        self.binaural_initialized = false;
        self.binaural_ramps.carrier_hz.snap(0.0);
        self.binaural_ramps.beat_hz.snap(0.0);
        self.binaural_ramps.amplitude.snap(0.0);
        self.isochronic_carrier_phase = 0.0;
        self.isochronic_pulse_cycle = 0.0;
        self.isochronic_initialized = false;
        self.isochronic_ramps.carrier_hz.snap(0.0);
        self.isochronic_ramps.pulse_hz.snap(0.0);
        self.isochronic_ramps.amplitude.snap(0.0);
    }

    /// Generate phase-continuous interleaved stereo binaural PCM (`L, R, …`) into `out_interleaved`.
    ///
    /// An empty buffer is a strict state-preserving no-op. Returns `Err` when `out_interleaved.len()`
    /// is odd.
    pub fn generate_binaural_into(
        &mut self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        out_interleaved: &mut [f32],
    ) -> Result<(), &'static str> {
        if !out_interleaved.len().is_multiple_of(2) {
            return Err("interleaved stereo buffer must have even length");
        }
        let num_frames = out_interleaved.len() / 2;
        if num_frames == 0 {
            return Ok(());
        }
        let mut left = vec![0.0_f32; num_frames];
        let mut right = vec![0.0_f32; num_frames];
        let amp_f64 = f64::from(amplitude);
        if !self.binaural_initialized {
            self.binaural_ramps.carrier_hz.snap(carrier_hz);
            self.binaural_ramps.beat_hz.snap(beat_hz);
            self.binaural_ramps.amplitude.snap(amp_f64);
            self.binaural_initialized = true;
        } else {
            if carrier_hz.is_finite() {
                self.binaural_ramps
                    .carrier_hz
                    .set_target(carrier_hz, self.ramp_frames);
            }
            if beat_hz.is_finite() {
                self.binaural_ramps
                    .beat_hz
                    .set_target(beat_hz, self.ramp_frames);
            }
            if amp_f64.is_finite() {
                self.binaural_ramps
                    .amplitude
                    .set_target(amp_f64, self.ramp_frames);
            }
        }
        self.binaural.generate_into_stateful_smoothed(
            &mut self.binaural_ramps,
            &mut self.binaural_phase_l,
            &mut self.binaural_phase_r,
            &mut left,
            &mut right,
        );
        for i in 0..num_frames {
            out_interleaved[i * 2] = left[i];
            out_interleaved[i * 2 + 1] = right[i];
        }
        Ok(())
    }

    /// Generate `num_frames` of phase-continuous interleaved stereo binaural PCM as a `Vec<f32>`.
    ///
    /// Zero frames returns an empty vector without mutating synthesizer state.
    #[must_use]
    pub fn generate_binaural_vec(
        &mut self,
        carrier_hz: f64,
        beat_hz: f64,
        amplitude: f32,
        num_frames: usize,
    ) -> Vec<f32> {
        if num_frames == 0 {
            return Vec::new();
        }
        let mut interleaved = vec![0.0_f32; num_frames.saturating_mul(2)];
        let _ = self.generate_binaural_into(carrier_hz, beat_hz, amplitude, &mut interleaved);
        interleaved
    }

    /// Generate phase-continuous mono isochronic PCM into `out_mono`.
    ///
    /// An empty buffer is a strict state-preserving no-op.
    pub fn generate_isochronic_into(
        &mut self,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        out_mono: &mut [f32],
    ) {
        if out_mono.is_empty() {
            return;
        }
        out_mono.fill(0.0);
        if !pulse_hz.is_finite() || pulse_hz <= 0.0 || !carrier_hz.is_finite() {
            return;
        }
        let amp_f64 = f64::from(amplitude);
        if !self.isochronic_initialized {
            self.isochronic_ramps.carrier_hz.snap(carrier_hz);
            self.isochronic_ramps.pulse_hz.snap(pulse_hz);
            self.isochronic_ramps.amplitude.snap(amp_f64);
            self.isochronic_initialized = true;
        } else {
            self.isochronic_ramps
                .carrier_hz
                .set_target(carrier_hz, self.ramp_frames);
            self.isochronic_ramps
                .pulse_hz
                .set_target(pulse_hz, self.ramp_frames);
            if amp_f64.is_finite() {
                self.isochronic_ramps
                    .amplitude
                    .set_target(amp_f64, self.ramp_frames);
            }
        }
        self.isochronic.generate_into_stateful_smoothed(
            &mut self.isochronic_ramps,
            duty_cycle,
            220,
            &mut self.isochronic_carrier_phase,
            &mut self.isochronic_pulse_cycle,
            out_mono,
        );
    }

    /// Generate `num_frames` of phase-continuous mono isochronic PCM as a `Vec<f32>`.
    ///
    /// Zero frames returns an empty vector without mutating synthesizer state.
    #[must_use]
    pub fn generate_isochronic_vec(
        &mut self,
        carrier_hz: f64,
        pulse_hz: f64,
        amplitude: f32,
        duty_cycle: f64,
        num_frames: usize,
    ) -> Vec<f32> {
        if num_frames == 0 {
            return Vec::new();
        }
        let mut mono = vec![0.0_f32; num_frames];
        self.generate_isochronic_into(carrier_hz, pulse_hz, amplitude, duty_cycle, &mut mono);
        mono
    }
}

#[cfg(test)]
mod tests {
    use super::StatefulAudioSynthesizer;

    #[test]
    fn empty_block_is_a_strict_state_preserving_noop_for_binaural_and_isochronic() {
        let mut fresh = StatefulAudioSynthesizer::new(48_000);
        let mut probed = StatefulAudioSynthesizer::new(48_000);

        // Calling zero frames with unrelated parameters must NOT initialize glides or advance phase.
        assert!(probed.generate_binaural_vec(999.0, 42.0, 0.9, 0).is_empty());
        assert!(
            probed
                .generate_isochronic_vec(999.0, 20.0, 0.9, 0.5, 0)
                .is_empty()
        );

        let fresh_bin = fresh.generate_binaural_vec(200.0, 10.0, 0.4, 64);
        let probed_bin = probed.generate_binaural_vec(200.0, 10.0, 0.4, 64);
        assert_eq!(
            fresh_bin.iter().map(|v| v.to_bits()).collect::<Vec<_>>(),
            probed_bin.iter().map(|v| v.to_bits()).collect::<Vec<_>>(),
        );
        assert!(fresh_bin.iter().any(|v| v.abs() > 0.1));

        let fresh_iso = fresh.generate_isochronic_vec(220.0, 8.0, 0.5, 0.5, 64);
        let probed_iso = probed.generate_isochronic_vec(220.0, 8.0, 0.5, 0.5, 64);
        assert_eq!(
            fresh_iso.iter().map(|v| v.to_bits()).collect::<Vec<_>>(),
            probed_iso.iter().map(|v| v.to_bits()).collect::<Vec<_>>(),
        );
        assert!(fresh_iso.iter().any(|v| v.abs() > 0.05));
    }
}
