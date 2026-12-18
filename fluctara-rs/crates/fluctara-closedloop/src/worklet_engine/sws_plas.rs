// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Closed-Loop Slow-Wave Sleep PLAS State

//! Slow-wave sleep up-state phase-locked acoustic stimulation state: the burst
//! envelope, the two-pulse train and its refractory and pause guards.

use super::wrap_tau;
use core::f64::consts::{PI, TAU};

/// Default `50 ms` pink-noise burst duration in seconds for Slow-Wave Sleep `PLAS`.
pub const SWS_PLAS_BURST_SECONDS: f64 = 0.050;

/// Default `5 ms` raised-cosine onset/offset edge in seconds for Slow-Wave Sleep `PLAS`.
pub const SWS_PLAS_EDGE_SECONDS: f64 = 0.005;

#[derive(Debug, Clone)]
pub(super) struct SwsPlasState {
    pub(super) target_phase_rad: f64,
    pub(super) min_amplitude_uv: f64,
    pub(super) refractory_s: f64,
    pub(super) pause_s: f64,
    pub(super) max_pulses_per_train: u32,
    pub(super) pulses_in_train: u32,
    pub(super) cooldown_remaining_samples: usize,
    pub(super) burst_total_samples: usize,
    pub(super) burst_edge_samples: usize,
    pub(super) burst_cursor: usize,
    pub(super) burst_active: bool,
    pub(super) prev_phase_err: Option<f64>,
    pub(super) burst_count: u64,
}

impl SwsPlasState {
    pub(super) fn new(sample_rate: u32) -> Self {
        let sr = f64::from(sample_rate);
        let burst_total_samples = ((SWS_PLAS_BURST_SECONDS * sr).round() as usize).max(4);
        let burst_edge_samples = ((SWS_PLAS_EDGE_SECONDS * sr).round() as usize)
            .max(1)
            .min(burst_total_samples / 2);
        Self {
            target_phase_rad: wrap_tau(TAU - 0.35),
            min_amplitude_uv: 15.0,
            refractory_s: 0.80,
            pause_s: 2.35,
            max_pulses_per_train: 2,
            pulses_in_train: 0,
            cooldown_remaining_samples: 0,
            burst_total_samples,
            burst_edge_samples,
            burst_cursor: 0,
            burst_active: false,
            prev_phase_err: None,
            burst_count: 0,
        }
    }

    pub(super) fn reset(&mut self) {
        self.pulses_in_train = 0;
        self.cooldown_remaining_samples = 0;
        self.burst_cursor = 0;
        self.burst_active = false;
        self.prev_phase_err = None;
        self.burst_count = 0;
    }

    /// Count one sample through the train guard and start a burst at an up-state crossing.
    ///
    /// A burst starts when admitted, idle, out of the guard, loud enough, and the phase error
    /// crosses zero upwards by less than half a cycle since the previous admitted sample.
    pub(super) fn observe_sample(
        &mut self,
        admitted: bool,
        amplitude: f64,
        phase_err: f64,
        refractory_samples: usize,
        pause_samples: usize,
    ) {
        if self.cooldown_remaining_samples > 0 {
            self.cooldown_remaining_samples -= 1;
        }

        if admitted
            && !self.burst_active
            && self.cooldown_remaining_samples == 0
            && amplitude >= self.min_amplitude_uv
            && let Some(prev_err) = self.prev_phase_err
            && prev_err < 0.0
            && phase_err >= 0.0
            && (phase_err - prev_err) < PI
        {
            self.start_burst(refractory_samples, pause_samples);
        }
        self.prev_phase_err = if admitted { Some(phase_err) } else { None };
    }

    /// Start a burst and arm the refractory guard, or the pause after the train's last pulse.
    fn start_burst(&mut self, refractory_samples: usize, pause_samples: usize) {
        self.burst_active = true;
        self.burst_cursor = 0;
        self.pulses_in_train += 1;
        self.burst_count += 1;
        if self.pulses_in_train >= self.max_pulses_per_train {
            self.pulses_in_train = 0;
            self.cooldown_remaining_samples = pause_samples;
        } else {
            self.cooldown_remaining_samples = refractory_samples;
        }
    }

    /// Move the burst envelope on by one sample, ending the burst after its last sample.
    pub(super) fn advance_burst(&mut self) {
        if self.burst_active {
            self.burst_cursor += 1;
            if self.burst_cursor >= self.burst_total_samples {
                self.burst_active = false;
            }
        }
    }

    #[inline]
    pub(super) fn burst_window(&self) -> f64 {
        if !self.burst_active || self.burst_cursor >= self.burst_total_samples {
            return 0.0;
        }
        let n = self.burst_cursor;
        let total = self.burst_total_samples;
        let edge = self.burst_edge_samples;
        if n < edge {
            0.5 * (1.0 - libm::cos(PI * (n as f64) / (edge as f64)))
        } else if n >= total - edge {
            let rem = total - 1 - n;
            0.5 * (1.0 - libm::cos(PI * (rem as f64) / (edge as f64)))
        } else {
            1.0
        }
    }
}
