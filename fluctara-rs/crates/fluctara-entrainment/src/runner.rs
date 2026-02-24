// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available

use crate::phase::ProtocolPhase;
use crate::protocol::Protocol;
use crate::target::FrequencyTarget;

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum RunnerState {
    Idle,
    Running,
    Paused,
    Completed,
}

/// Current audio parameters interpolated from the protocol phase.
#[derive(Debug, Clone, Copy)]
pub struct PhaseSnapshot {
    pub phase_index: usize,
    pub beat_hz: f64,
    pub carrier_hz: f64,
    pub volume: f64,
    pub phase_elapsed_s: f64,
    pub phase_remaining_s: f64,
    pub session_elapsed_s: f64,
}

pub struct ProtocolRunner {
    protocol: Protocol,
    state: RunnerState,
    current_phase: usize,
    phase_elapsed_s: f64,
    session_elapsed_s: f64,
}

impl ProtocolRunner {
    pub fn new(protocol: Protocol) -> Self {
        Self {
            protocol,
            state: RunnerState::Idle,
            current_phase: 0,
            phase_elapsed_s: 0.0,
            session_elapsed_s: 0.0,
        }
    }

    pub fn state(&self) -> RunnerState {
        self.state
    }

    pub fn current_phase_index(&self) -> usize {
        self.current_phase
    }

    pub fn protocol_id(&self) -> &str {
        self.protocol.id
    }

    pub fn start(&mut self) {
        if self.state == RunnerState::Idle {
            self.state = RunnerState::Running;
            self.current_phase = 0;
            self.phase_elapsed_s = 0.0;
            self.session_elapsed_s = 0.0;
        }
    }

    pub fn pause(&mut self) {
        if self.state == RunnerState::Running {
            self.state = RunnerState::Paused;
        }
    }

    pub fn resume(&mut self) {
        if self.state == RunnerState::Paused {
            self.state = RunnerState::Running;
        }
    }

    pub fn stop(&mut self) {
        self.state = RunnerState::Idle;
        self.current_phase = 0;
        self.phase_elapsed_s = 0.0;
        self.session_elapsed_s = 0.0;
    }

    pub fn tick(&mut self, dt_s: f64) {
        if self.state != RunnerState::Running {
            return;
        }
        self.phase_elapsed_s += dt_s;
        self.session_elapsed_s += dt_s;

        while self.current_phase < self.protocol.phases.len() {
            let phase_dur = self.protocol.phases[self.current_phase].duration_s;
            if self.phase_elapsed_s < phase_dur {
                break;
            }
            self.phase_elapsed_s -= phase_dur;
            self.current_phase += 1;
        }

        if self.current_phase >= self.protocol.phases.len() {
            self.state = RunnerState::Completed;
        }
    }

    pub fn snapshot(&self) -> Option<PhaseSnapshot> {
        if self.state == RunnerState::Idle {
            return None;
        }
        let idx = self
            .current_phase
            .min(self.protocol.phases.len().saturating_sub(1));
        let phase = &self.protocol.phases[idx];

        let prev_target = if idx > 0 {
            self.protocol.phases[idx - 1].target
        } else {
            phase.target
        };

        let transition_time = self.protocol.transition_time_s;
        let t = phase.transition_factor(self.phase_elapsed_s, transition_time);

        let beat_hz = lerp(prev_target.exact_hz, phase.target.exact_hz, t);
        let carrier_hz = lerp(prev_target.carrier_hz, phase.target.carrier_hz, t);

        Some(PhaseSnapshot {
            phase_index: idx,
            beat_hz,
            carrier_hz,
            volume: phase.volume,
            phase_elapsed_s: self.phase_elapsed_s,
            phase_remaining_s: (phase.duration_s - self.phase_elapsed_s).max(0.0),
            session_elapsed_s: self.session_elapsed_s,
        })
    }

    pub fn current_phase_name(&self) -> Option<&str> {
        if self.state == RunnerState::Idle {
            return None;
        }
        let idx = self
            .current_phase
            .min(self.protocol.phases.len().saturating_sub(1));
        Some(self.protocol.phases[idx].name)
    }

    pub fn current_target(&self) -> Option<FrequencyTarget> {
        if self.state == RunnerState::Idle {
            return None;
        }
        let idx = self
            .current_phase
            .min(self.protocol.phases.len().saturating_sub(1));
        Some(self.protocol.phases[idx].target)
    }

    pub fn progress_fraction(&self) -> f64 {
        let total = self.protocol.total_duration_s();
        if total <= 0.0 {
            return 0.0;
        }
        (self.session_elapsed_s / total).clamp(0.0, 1.0)
    }

    fn _phase(&self) -> &ProtocolPhase {
        &self.protocol.phases[self.current_phase]
    }
}

fn lerp(a: f64, b: f64, t: f64) -> f64 {
    a + (b - a) * t
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::protocol::instant_calm;

    fn make_runner() -> ProtocolRunner {
        ProtocolRunner::new(instant_calm())
    }

    #[test]
    fn initial_state_idle() {
        let r = make_runner();
        assert_eq!(r.state(), RunnerState::Idle);
        assert!(r.snapshot().is_none());
    }

    #[test]
    fn start_produces_snapshot() {
        let mut r = make_runner();
        r.start();
        assert_eq!(r.state(), RunnerState::Running);
        let s = r.snapshot().unwrap();
        assert_eq!(s.phase_index, 0);
        assert!(s.beat_hz > 0.0);
    }

    #[test]
    fn tick_advances_within_phase() {
        let mut r = make_runner();
        r.start();
        r.tick(60.0);
        assert_eq!(r.state(), RunnerState::Running);
        assert_eq!(r.current_phase_index(), 0);
        let s = r.snapshot().unwrap();
        assert!((s.phase_elapsed_s - 60.0).abs() < 1e-10);
    }

    #[test]
    fn tick_advances_to_next_phase() {
        let mut r = make_runner();
        r.start();
        // instant_calm phase 0 = 120s, phase 1 = 360s
        r.tick(130.0);
        assert_eq!(r.current_phase_index(), 1);
        assert!((r.snapshot().unwrap().phase_elapsed_s - 10.0).abs() < 1e-10);
    }

    #[test]
    fn completes_after_all_phases() {
        let mut r = make_runner();
        r.start();
        let total = r.protocol.total_duration_s();
        r.tick(total + 1.0);
        assert_eq!(r.state(), RunnerState::Completed);
    }

    #[test]
    fn pause_and_resume() {
        let mut r = make_runner();
        r.start();
        r.tick(10.0);
        r.pause();
        assert_eq!(r.state(), RunnerState::Paused);
        r.tick(100.0);
        let s1 = r.snapshot().unwrap();
        r.resume();
        r.tick(5.0);
        let s2 = r.snapshot().unwrap();
        assert!((s2.session_elapsed_s - s1.session_elapsed_s - 5.0).abs() < 1e-10);
    }

    #[test]
    fn stop_resets() {
        let mut r = make_runner();
        r.start();
        r.tick(200.0);
        r.stop();
        assert_eq!(r.state(), RunnerState::Idle);
        assert_eq!(r.current_phase_index(), 0);
    }

    #[test]
    fn progress_fraction() {
        let mut r = make_runner();
        r.start();
        assert!((r.progress_fraction()).abs() < 1e-10);
        let total = r.protocol.total_duration_s();
        r.tick(total / 2.0);
        assert!((r.progress_fraction() - 0.5).abs() < 0.01);
    }

    #[test]
    fn transition_interpolates_frequency() {
        let mut r = make_runner();
        r.start();
        // Phase 0 target = 10.0 Hz alpha
        r.tick(125.0); // Into phase 1 by 5s, transition_time = 10s
        let s = r.snapshot().unwrap();
        assert_eq!(s.phase_index, 1);
        // Should be partway between 10.0 and 8.5
        assert!(s.beat_hz > 8.5 && s.beat_hz < 10.0);
    }

    #[test]
    fn current_phase_name() {
        let mut r = make_runner();
        assert!(r.current_phase_name().is_none());
        r.start();
        assert_eq!(r.current_phase_name(), Some("alpha_induction"));
    }

    #[test]
    fn protocol_id() {
        let r = make_runner();
        assert_eq!(r.protocol_id(), "instant_calm");
    }
}
