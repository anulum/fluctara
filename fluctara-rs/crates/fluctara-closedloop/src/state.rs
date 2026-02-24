// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available

//! Session state machine for closed-loop feedback.
//!
//! States: Idle → Calibrating → Running ⇄ Adapting → Cooldown → Idle.

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SessionState {
    Idle,
    Calibrating,
    Running,
    Adapting,
    Cooldown,
    Paused,
    Error,
}

#[derive(Debug, Clone)]
pub struct SessionStateMachine {
    state: SessionState,
    elapsed_in_state_s: f64,
    calibration_duration_s: f64,
    cooldown_duration_s: f64,
}

impl SessionStateMachine {
    pub fn new(calibration_duration_s: f64, cooldown_duration_s: f64) -> Self {
        Self {
            state: SessionState::Idle,
            elapsed_in_state_s: 0.0,
            calibration_duration_s,
            cooldown_duration_s,
        }
    }

    pub fn state(&self) -> SessionState {
        self.state
    }

    pub fn elapsed_in_state(&self) -> f64 {
        self.elapsed_in_state_s
    }

    /// Advance time and auto-transition timed states.
    pub fn tick(&mut self, dt_s: f64) {
        self.elapsed_in_state_s += dt_s;

        match self.state {
            SessionState::Calibrating if self.elapsed_in_state_s >= self.calibration_duration_s => {
                self.transition(SessionState::Running);
            }
            SessionState::Cooldown if self.elapsed_in_state_s >= self.cooldown_duration_s => {
                self.transition(SessionState::Idle);
            }
            _ => {}
        }
    }

    pub fn start(&mut self) {
        if self.state == SessionState::Idle {
            self.transition(SessionState::Calibrating);
        }
    }

    pub fn begin_adaptation(&mut self) {
        if self.state == SessionState::Running {
            self.transition(SessionState::Adapting);
        }
    }

    pub fn finish_adaptation(&mut self) {
        if self.state == SessionState::Adapting {
            self.transition(SessionState::Running);
        }
    }

    pub fn stop(&mut self) {
        if self.state == SessionState::Running || self.state == SessionState::Adapting {
            self.transition(SessionState::Cooldown);
        }
    }

    pub fn pause(&mut self) {
        if self.state == SessionState::Running || self.state == SessionState::Adapting {
            self.transition(SessionState::Paused);
        }
    }

    pub fn resume(&mut self) {
        if self.state == SessionState::Paused {
            self.transition(SessionState::Running);
        }
    }

    pub fn error(&mut self) {
        self.transition(SessionState::Error);
    }

    pub fn reset(&mut self) {
        self.transition(SessionState::Idle);
    }

    fn transition(&mut self, new_state: SessionState) {
        self.state = new_state;
        self.elapsed_in_state_s = 0.0;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_initial_state_idle() {
        let sm = SessionStateMachine::new(10.0, 5.0);
        assert_eq!(sm.state(), SessionState::Idle);
    }

    #[test]
    fn test_start_goes_to_calibrating() {
        let mut sm = SessionStateMachine::new(10.0, 5.0);
        sm.start();
        assert_eq!(sm.state(), SessionState::Calibrating);
    }

    #[test]
    fn test_calibration_auto_transitions() {
        let mut sm = SessionStateMachine::new(10.0, 5.0);
        sm.start();
        sm.tick(11.0);
        assert_eq!(sm.state(), SessionState::Running);
    }

    #[test]
    fn test_adaptation_cycle() {
        let mut sm = SessionStateMachine::new(0.0, 5.0);
        sm.start();
        sm.tick(1.0); // auto-transition from 0-duration calibration
        assert_eq!(sm.state(), SessionState::Running);
        sm.begin_adaptation();
        assert_eq!(sm.state(), SessionState::Adapting);
        sm.finish_adaptation();
        assert_eq!(sm.state(), SessionState::Running);
    }

    #[test]
    fn test_stop_and_cooldown() {
        let mut sm = SessionStateMachine::new(0.0, 5.0);
        sm.start();
        sm.tick(1.0);
        sm.stop();
        assert_eq!(sm.state(), SessionState::Cooldown);
        sm.tick(6.0);
        assert_eq!(sm.state(), SessionState::Idle);
    }

    #[test]
    fn test_pause_resume() {
        let mut sm = SessionStateMachine::new(0.0, 5.0);
        sm.start();
        sm.tick(1.0);
        sm.pause();
        assert_eq!(sm.state(), SessionState::Paused);
        sm.resume();
        assert_eq!(sm.state(), SessionState::Running);
    }

    #[test]
    fn test_error_and_reset() {
        let mut sm = SessionStateMachine::new(10.0, 5.0);
        sm.start();
        sm.error();
        assert_eq!(sm.state(), SessionState::Error);
        sm.reset();
        assert_eq!(sm.state(), SessionState::Idle);
    }

    #[test]
    fn test_invalid_transitions_ignored() {
        let mut sm = SessionStateMachine::new(10.0, 5.0);
        // Can't begin adaptation from Idle
        sm.begin_adaptation();
        assert_eq!(sm.state(), SessionState::Idle);
        // Can't stop from Idle
        sm.stop();
        assert_eq!(sm.state(), SessionState::Idle);
    }
}
