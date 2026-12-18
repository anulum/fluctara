// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Closed-Loop Trust Gate

//! Admission of closed-loop actuation from sensor packet quality, staleness, phase
//! variance and sensor ring overflow: `Admit`, a recoverable `Hold`, or a latched `Off`.
//!
//! [`ClosedLoopTrustGate`] is the real-time twin of the backend
//! `fluctara.closedloop.trust.ControlTrustGate`. Both are held to the shared vectors in
//! `tests/fixtures/closedloop_trust_vectors.json`.

use fluctara_signal::{DEFAULT_MAX_PHASE_VARIANCE_RAD2, RealtimeQualityFlag};

/// Numeric wire encoding of [`ClosedLoopTrustGate`] admission decisions.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u32)]
pub enum TrustAdmissionCode {
    /// Contiguous fresh sensor data admits closed-loop actuation.
    Admit = 0,
    /// Recoverable pause; output slews smoothly to silence until a contiguous packet arrives.
    Hold = 1,
    /// Latched refusal after sustained untrusted packets or staleness; requires explicit [`ClosedLoopTrustGate::reset`].
    Off = 2,
}

/// Real-time Rust twin of `fluctara.closedloop.trust.ControlTrustGate`.
#[derive(Debug, Clone)]
pub struct ClosedLoopTrustGate {
    max_consecutive_untrusted: u32,
    max_stale_ms: f64,
    max_phase_variance_rad2: f64,
    consecutive_untrusted: u32,
    last_admitted_ms: Option<f64>,
    latched_off: bool,
    phase_uncertainty_held: bool,
    ring_overflow_slots: u64,
}

impl Default for ClosedLoopTrustGate {
    fn default() -> Self {
        Self::new(3, 2_000.0)
    }
}

impl ClosedLoopTrustGate {
    /// Construct a trust gate with explicit consecutive-untrusted and staleness bounds.
    #[must_use]
    pub fn new(max_consecutive_untrusted: u32, max_stale_ms: f64) -> Self {
        Self {
            max_consecutive_untrusted: max_consecutive_untrusted.max(1),
            max_stale_ms: if max_stale_ms.is_finite() && max_stale_ms > 0.0 {
                max_stale_ms
            } else {
                2_000.0
            },
            max_phase_variance_rad2: DEFAULT_MAX_PHASE_VARIANCE_RAD2,
            consecutive_untrusted: 0,
            last_admitted_ms: None,
            latched_off: false,
            phase_uncertainty_held: false,
            ring_overflow_slots: 0,
        }
    }

    /// Return the configured posterior circular phase-variance ceiling ($\text{rad}^2$).
    #[must_use]
    pub const fn max_phase_variance_rad2(&self) -> f64 {
        self.max_phase_variance_rad2
    }

    /// Update the posterior circular phase-variance ceiling ($\text{rad}^2$).
    ///
    /// # Errors
    ///
    /// Returns an error if `limit_rad2` is non-finite or non-positive.
    pub fn set_max_phase_variance_rad2(&mut self, limit_rad2: f64) -> Result<(), &'static str> {
        if !limit_rad2.is_finite() || limit_rad2 <= 0.0 {
            return Err("max_phase_variance_rad2 must be finite and strictly positive");
        }
        self.max_phase_variance_rad2 = limit_rad2;
        Ok(())
    }

    /// Return whether the gate is currently holding actuation due to elevated predicted phase variance.
    #[must_use]
    pub const fn is_phase_uncertainty_held(&self) -> bool {
        self.phase_uncertainty_held
    }

    /// Return whether the gate has latched [`TrustAdmissionCode::Off`].
    #[must_use]
    pub const fn is_off(&self) -> bool {
        self.latched_off
    }

    /// Return the cumulative count of dropped sensor ring slots observed since the last reset.
    #[must_use]
    pub const fn ring_overflow_slots(&self) -> u64 {
        self.ring_overflow_slots
    }

    /// Clear all trust counters and unlatch [`TrustAdmissionCode::Off`].
    pub fn reset(&mut self) {
        self.consecutive_untrusted = 0;
        self.last_admitted_ms = None;
        self.latched_off = false;
        self.phase_uncertainty_held = false;
        self.ring_overflow_slots = 0;
    }

    /// Clear any active phase-uncertainty hold without unlatching [`TrustAdmissionCode::Off`].
    pub fn clear_phase_uncertainty_hold(&mut self) {
        self.phase_uncertainty_held = false;
    }

    /// Evaluate predicted posterior circular phase variance $\sigma_\phi^2$ against the configured ceiling.
    ///
    /// When `phase_variance_rad2` is non-finite, negative, or exceeds [`Self::max_phase_variance_rad2`],
    /// the gate transitions to [`TrustAdmissionCode::Hold`] rather than admitting an inaccurate pulse.
    /// A latched [`TrustAdmissionCode::Off`] always dominates and is never cleared here.
    pub fn evaluate_phase_variance(&mut self, phase_variance_rad2: f64) -> TrustAdmissionCode {
        if self.latched_off {
            return TrustAdmissionCode::Off;
        }
        if !phase_variance_rad2.is_finite()
            || phase_variance_rad2 < 0.0
            || phase_variance_rad2 > self.max_phase_variance_rad2
        {
            self.phase_uncertainty_held = true;
            return TrustAdmissionCode::Hold;
        }
        self.phase_uncertainty_held = false;
        TrustAdmissionCode::Admit
    }

    /// Latch [`TrustAdmissionCode::Off`] when the lock-free sensor ring drops one or more slots.
    ///
    /// Any positive `dropped_slots` delta indicates a real-time stream discontinuity before the
    /// estimator saw those samples, so the gate latches `Off` until [`Self::reset`] is invoked.
    /// A zero delta carries no frame and delegates to [`Self::evaluate_silence`] at `now_ms`,
    /// latching `Off` once the stream exceeds `max_stale_ms` and never admitting on its own.
    pub fn report_ring_overflow(&mut self, dropped_slots: u32, now_ms: f64) -> TrustAdmissionCode {
        if dropped_slots > 0 {
            self.ring_overflow_slots = self
                .ring_overflow_slots
                .saturating_add(u64::from(dropped_slots));
            self.latched_off = true;
            return TrustAdmissionCode::Off;
        }
        self.evaluate_silence(now_ms)
    }

    /// Evaluate admission when no sensor frame has arrived at `now_ms`.
    ///
    /// Matches `fluctara.closedloop.trust.ControlTrustGate.evaluate_silence`: returns
    /// [`TrustAdmissionCode::Off`] when latched or stale beyond `max_stale_ms`, otherwise
    /// [`TrustAdmissionCode::Hold`]. Silence never admits on its own.
    pub fn evaluate_silence(&mut self, now_ms: f64) -> TrustAdmissionCode {
        if self.latched_off {
            return TrustAdmissionCode::Off;
        }
        if self.is_stale(now_ms) {
            self.latched_off = true;
            return TrustAdmissionCode::Off;
        }
        TrustAdmissionCode::Hold
    }

    /// Update trust state on an incoming sensor packet at `now_ms`.
    pub fn evaluate_packet(
        &mut self,
        quality_flag: RealtimeQualityFlag,
        now_ms: f64,
    ) -> TrustAdmissionCode {
        if self.latched_off {
            return TrustAdmissionCode::Off;
        }
        let safe_now = if now_ms.is_finite() { now_ms } else { 0.0 };
        if quality_flag == RealtimeQualityFlag::Normal {
            self.consecutive_untrusted = 0;
            self.last_admitted_ms = Some(safe_now);
            return TrustAdmissionCode::Admit;
        }
        self.consecutive_untrusted = self.consecutive_untrusted.saturating_add(1);
        if self.consecutive_untrusted > self.max_consecutive_untrusted || self.is_stale(safe_now) {
            self.latched_off = true;
            return TrustAdmissionCode::Off;
        }
        TrustAdmissionCode::Hold
    }

    /// Evaluate admission at the start of an audio render quantum at `now_ms`.
    pub fn evaluate_quantum(&mut self, now_ms: f64) -> TrustAdmissionCode {
        if self.latched_off {
            return TrustAdmissionCode::Off;
        }
        let Some(_last) = self.last_admitted_ms else {
            return TrustAdmissionCode::Hold;
        };
        if self.is_stale(now_ms) {
            self.latched_off = true;
            return TrustAdmissionCode::Off;
        }
        if self.consecutive_untrusted > 0 || self.phase_uncertainty_held {
            return TrustAdmissionCode::Hold;
        }
        TrustAdmissionCode::Admit
    }

    fn is_stale(&self, now_ms: f64) -> bool {
        let Some(last) = self.last_admitted_ms else {
            return false;
        };
        !now_ms.is_finite() || (now_ms - last) > self.max_stale_ms
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn trust_gate_matches_shared_python_rust_parity_vectors() {
        let raw = include_str!("../../../../../tests/fixtures/closedloop_trust_vectors.json");
        let doc: serde_json::Value = serde_json::from_str(raw).expect("valid parity vectors JSON");
        assert_eq!(
            doc["schema"].as_str(),
            Some("fluctara.closedloop-trust-parity-vectors.v1")
        );
        let scenarios = doc["scenarios"].as_array().expect("scenarios array");
        assert!(!scenarios.is_empty());

        for scenario in scenarios {
            let name = scenario["name"].as_str().expect("scenario name");
            let max_untrusted = scenario["max_consecutive_untrusted"]
                .as_u64()
                .expect("max_consecutive_untrusted") as u32;
            let max_stale_ms = scenario["max_stale_ms"].as_f64().expect("max_stale_ms");
            let mut gate = ClosedLoopTrustGate::new(max_untrusted, max_stale_ms);

            for (idx, ev) in scenario["events"]
                .as_array()
                .expect("events")
                .iter()
                .enumerate()
            {
                let op = ev["op"].as_str().expect("op");
                let actual = match op {
                    "packet" => {
                        let flag = match ev["quality"].as_str().expect("quality") {
                            "normal" => RealtimeQualityFlag::Normal,
                            "warning" => RealtimeQualityFlag::Warning,
                            "invalid" => RealtimeQualityFlag::Invalid,
                            other => panic!("unknown quality {other} in {name}[{idx}]"),
                        };
                        Some(gate.evaluate_packet(flag, ev["now_ms"].as_f64().expect("now_ms")))
                    }
                    "silence" => {
                        Some(gate.evaluate_silence(ev["now_ms"].as_f64().expect("now_ms")))
                    }
                    "ring_overflow" => Some(gate.report_ring_overflow(
                        ev["dropped_slots"].as_u64().expect("dropped_slots") as u32,
                        ev["now_ms"].as_f64().expect("now_ms"),
                    )),
                    "reset" => {
                        gate.reset();
                        None
                    }
                    other => panic!("unknown op {other} in {name}[{idx}]"),
                };
                if let Some(code) = actual {
                    let expected = match ev["expect"].as_str().expect("expect") {
                        "admit" => TrustAdmissionCode::Admit,
                        "hold" => TrustAdmissionCode::Hold,
                        "off" => TrustAdmissionCode::Off,
                        other => panic!("unknown expect {other} in {name}[{idx}]"),
                    };
                    assert_eq!(code, expected, "admission mismatch in {name}[{idx}]");
                }
                assert_eq!(
                    gate.is_off(),
                    ev["is_off"].as_bool().expect("is_off"),
                    "is_off mismatch in {name}[{idx}]"
                );
                assert_eq!(
                    gate.ring_overflow_slots(),
                    ev["overflow_slots"].as_u64().expect("overflow_slots"),
                    "overflow_slots mismatch in {name}[{idx}]"
                );
            }
        }
    }
}
