// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Per-Sample Parameter Ramps and De-Click Slews

//! Deterministic per-sample linear parameter smoothers and click-free gain slews.
//!
//! Abrupt amplitude or frequency discontinuities shorter than ~5–10 ms emit audible
//! broadband step clicks (Zölzer 2011, *DAFX: Digital Audio Effects*, 2nd ed., Wiley).
//! [`LinearParameterRamp`] provides an exact-endpoint linear ramp with zero drift once
//! settled, while [`DeclickSlew`] provides a stereo gain/mute slew wrapper implementing
//! [`crate::StereoBlockProcessor`].

use crate::processor::StereoBlockProcessor;

/// Default per-sample linear ramp duration for live parameter changes, in seconds ($\text{s}$).
///
/// Twelve milliseconds exceeds the ~5–10 ms click threshold for abrupt gain or carrier
/// jumps while remaining responsive to real-time closed-loop updates (Zölzer 2011).
pub const STUDIO_PARAMETER_RAMP_SECONDS: f64 = 0.012;

/// Default noise-stream amplitude ramp length in sample frames (`12 ms` at `48 kHz`).
pub const DEFAULT_STUDIO_NOISE_RAMP_FRAMES: usize = 576;

/// Compute the default per-sample linear ramp length in sample frames for `sample_rate` ($\text{Hz}$).
#[must_use]
#[inline]
pub fn studio_parameter_ramp_frames(sample_rate: u32) -> usize {
    let frames = libm::round(STUDIO_PARAMETER_RAMP_SECONDS * f64::from(sample_rate)) as usize;
    if frames == 0 { 1 } else { frames }
}

/// Deterministic per-sample linear parameter smoother with exact endpoint landing.
///
/// Holds `current == target` with zero floating-point drift once `remaining` reaches zero,
/// so constant-parameter renders preserve bit-exact arithmetic.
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

    /// Retarget toward `target` linearly over `ramp_frames` samples (clamped to at least `1`).
    ///
    /// Calling with the already-active target leaves any in-progress ramp untouched.
    #[inline]
    pub fn set_target(&mut self, target: f64, ramp_frames: usize) {
        if target == self.target {
            return;
        }
        let frames = if ramp_frames == 0 { 1 } else { ramp_frames };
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

/// Real-time stereo de-click gain slew applying a per-sample [`LinearParameterRamp`] in place.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct DeclickSlew {
    initial_gain: f64,
    ramp_frames: usize,
    gain: LinearParameterRamp,
}

impl DeclickSlew {
    /// Construct a settled de-click gain slew at `initial_gain` with default `ramp_frames`.
    #[must_use]
    pub const fn new(initial_gain: f64, ramp_frames: usize) -> Self {
        let clamped_frames = if ramp_frames == 0 { 1 } else { ramp_frames };
        Self {
            initial_gain,
            ramp_frames: clamped_frames,
            gain: LinearParameterRamp::new(initial_gain),
        }
    }

    /// Construct a de-click gain slew sized to [`STUDIO_PARAMETER_RAMP_SECONDS`] at `sample_rate` ($\text{Hz}$).
    #[must_use]
    pub fn for_sample_rate(initial_gain: f64, sample_rate: u32) -> Self {
        Self::new(initial_gain, studio_parameter_ramp_frames(sample_rate))
    }

    /// Smoothly glide the stereo gain toward finite `target_gain` over `ramp_frames`.
    ///
    /// Non-finite targets are ignored without modifying state.
    pub fn set_target_gain(&mut self, target_gain: f64) {
        if target_gain.is_finite() {
            self.gain.set_target(target_gain, self.ramp_frames);
        }
    }

    /// Return the current smoothed linear gain without advancing.
    #[must_use]
    pub const fn current_gain(&self) -> f64 {
        self.gain.current()
    }
}

impl StereoBlockProcessor for DeclickSlew {
    fn process_block(&mut self, left: &mut [f32], right: &mut [f32]) {
        for (l, r) in left.iter_mut().zip(right.iter_mut()) {
            let g = self.gain.next_sample();
            *l = (f64::from(*l) * g) as f32;
            *r = (f64::from(*r) * g) as f32;
        }
    }

    fn reset(&mut self) {
        self.gain.snap(self.initial_gain);
    }
}
