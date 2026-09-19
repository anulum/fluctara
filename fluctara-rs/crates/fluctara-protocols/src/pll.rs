// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Pll

//! Digital Phase-Locked Loop with PI controller and frequency tracker.
//!
//! Maintains phase coherence across modalities (audio, visual, haptic, EEG).
//! The PLL uses a proportional-integral controller with bandwidth limiting.
//! The frequency tracker uses phase unwrapping over a sliding window.

use std::collections::VecDeque;
use std::f64::consts::PI;

const TWO_PI: f64 = 2.0 * PI;

/// Wrap a phase error into (−π, π].
#[inline]
fn wrap_phase(error: f64) -> f64 {
    let e = (error + PI) % TWO_PI;
    if e < 0.0 { e + TWO_PI - PI } else { e - PI }
}

/// Digital PLL with PI controller and bandwidth limiting.
///
/// ```
/// use fluctara_protocols::pll::PhaseLockLoop;
///
/// let mut pll = PhaseLockLoop::new(0.3, 0.05, 1.0);
/// let correction = pll.update(1.0, 0.9, 0.02);
/// assert!(correction.abs() < 1.0);
/// ```
pub struct PhaseLockLoop {
    kp: f64,
    ki: f64,
    bandwidth: f64,
    integral: f64,
}

impl PhaseLockLoop {
    /// Build a loop with proportional gain `kp`, integral gain `ki`, and a
    /// correction limit of `bandwidth` radians.
    ///
    /// No gain is validated and no stability condition is checked: a `kp` or
    /// `ki` large for the caller's step size oscillates rather than locks, and
    /// the only thing standing between that and an unbounded correction is the
    /// `bandwidth` clamp.
    pub fn new(kp: f64, ki: f64, bandwidth: f64) -> Self {
        Self {
            kp,
            ki,
            bandwidth,
            integral: 0.0,
        }
    }

    /// Compute phase correction given target and actual phase.
    ///
    /// Returns a correction value clamped to ±bandwidth.
    pub fn update(&mut self, target_phase: f64, actual_phase: f64, dt: f64) -> f64 {
        let error = wrap_phase(target_phase - actual_phase);
        self.integral = (self.integral + error * dt).clamp(-PI, PI);
        let correction = self.kp * error + self.ki * self.integral;
        correction.clamp(-self.bandwidth, self.bandwidth)
    }

    /// Clear the accumulated integral term.
    ///
    /// Use this when the input is discontinuous — a new source, a resumed
    /// session — because the integral otherwise carries error from before the
    /// break into the corrections after it.
    pub fn reset(&mut self) {
        self.integral = 0.0;
    }

    /// Return the accumulated integral term, in radian-seconds.
    ///
    /// Exposed for diagnosis: the term is clamped to `±π`, so one resting at
    /// that bound means the loop has been asking for a correction it is not
    /// allowed to make.
    pub fn integral(&self) -> f64 {
        self.integral
    }
}

/// Frequency estimator via phase unwrapping over a sliding window.
///
/// ```
/// use fluctara_protocols::pll::FrequencyTracker;
///
/// let mut ft = FrequencyTracker::new(20);
/// for i in 0..10 {
///     let t = i as f64 * 0.02;
///     let phase = (2.0 * std::f64::consts::PI * 10.0 * t) % (2.0 * std::f64::consts::PI);
///     ft.add(phase, t);
/// }
/// let freq = ft.estimate().unwrap();
/// assert!((freq - 10.0).abs() < 1.0);
/// ```
pub struct FrequencyTracker {
    window: usize,
    samples: VecDeque<(f64, f64)>, // (timestamp, phase)
}

impl FrequencyTracker {
    /// Build a tracker retaining the most recent `window` samples.
    ///
    /// The window sets both the noise averaging and the lag: an estimate spans
    /// the whole window, so it reports the average frequency over that span
    /// rather than the current one.
    pub fn new(window: usize) -> Self {
        Self {
            window,
            samples: VecDeque::with_capacity(window),
        }
    }

    /// Record a phase in radians observed at `timestamp` in seconds, evicting
    /// the oldest sample once the window is full.
    ///
    /// Timestamps are stored as given and never sorted. Unwrapping assumes
    /// samples arrive in order and that consecutive phases advance by less than
    /// π — out-of-order arrival, or sampling slower than twice the frequency
    /// being tracked, aliases into a confidently wrong estimate.
    pub fn add(&mut self, phase: f64, timestamp: f64) {
        if self.samples.len() >= self.window {
            self.samples.pop_front();
        }
        self.samples.push_back((timestamp, phase));
    }

    /// Estimate frequency in Hz from accumulated phase samples.
    ///
    /// Returns `None` if fewer than 3 samples or time span is too short.
    pub fn estimate(&self) -> Option<f64> {
        if self.samples.len() < 3 {
            return None;
        }

        // Unwrap phases
        let phases: Vec<f64> = self.samples.iter().map(|(_, p)| *p).collect();
        let mut unwrapped = Vec::with_capacity(phases.len());
        unwrapped.push(phases[0]);
        for i in 1..phases.len() {
            let diff = wrap_phase(phases[i] - phases[i - 1]);
            unwrapped.push(unwrapped[i - 1] + diff);
        }

        let dt = self.samples.back()?.0 - self.samples.front()?.0;
        if dt < 1e-6 {
            return None;
        }

        let total_phase = unwrapped.last()? - unwrapped.first()?;
        Some(total_phase / (TWO_PI * dt))
    }

    /// Return how many samples are currently retained, at most the window size.
    pub fn len(&self) -> usize {
        self.samples.len()
    }

    /// Report whether no samples are retained.
    pub fn is_empty(&self) -> bool {
        self.samples.is_empty()
    }

    /// Discard every retained sample.
    ///
    /// Necessary across a discontinuity in the source: unwrapping is a running
    /// sum over consecutive differences, so one gap in the series is absorbed
    /// into every estimate that follows it.
    pub fn clear(&mut self) {
        self.samples.clear();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pll_zero_error() {
        let mut pll = PhaseLockLoop::new(0.3, 0.05, 1.0);
        let c = pll.update(1.0, 1.0, 0.02);
        assert!(c.abs() < 1e-10);
    }

    #[test]
    fn pll_positive_error() {
        let mut pll = PhaseLockLoop::new(0.3, 0.05, 1.0);
        let c = pll.update(1.5, 1.0, 0.02);
        assert!(c > 0.0);
    }

    #[test]
    fn pll_negative_error() {
        let mut pll = PhaseLockLoop::new(0.3, 0.05, 1.0);
        let c = pll.update(1.0, 1.5, 0.02);
        assert!(c < 0.0);
    }

    #[test]
    fn pll_bandwidth_clamping() {
        let mut pll = PhaseLockLoop::new(10.0, 0.0, 0.5);
        let c = pll.update(PI, 0.0, 1.0);
        assert!((c.abs() - 0.5) < 1e-10);
    }

    #[test]
    fn pll_phase_wrapping() {
        let mut pll = PhaseLockLoop::new(0.3, 0.0, 10.0);
        // target=0.1, actual=TWO_PI-0.1 → error should be ~0.2 (wraps around)
        let c = pll.update(0.1, TWO_PI - 0.1, 0.02);
        assert!(c > 0.0);
        assert!(c < 0.3 * 0.3); // proportional to wrapped error
    }

    #[test]
    fn pll_integral_accumulates() {
        let mut pll = PhaseLockLoop::new(0.0, 1.0, 10.0);
        pll.update(1.0, 0.0, 0.1); // error=1.0, integral += 1.0*0.1
        assert!((pll.integral() - 0.1).abs() < 1e-10);
        pll.update(1.0, 0.0, 0.1); // integral += 1.0*0.1
        assert!((pll.integral() - 0.2).abs() < 1e-10);
    }

    #[test]
    fn pll_integral_clamps() {
        let mut pll = PhaseLockLoop::new(0.0, 1.0, 100.0);
        for _ in 0..1000 {
            pll.update(PI, 0.0, 1.0);
        }
        assert!(pll.integral() <= PI);
    }

    #[test]
    fn pll_reset() {
        let mut pll = PhaseLockLoop::new(0.3, 0.05, 1.0);
        pll.update(1.0, 0.0, 1.0);
        pll.reset();
        assert_eq!(pll.integral(), 0.0);
    }

    #[test]
    fn tracker_insufficient_samples() {
        let ft = FrequencyTracker::new(20);
        assert_eq!(ft.estimate(), None);

        let mut ft2 = FrequencyTracker::new(20);
        ft2.add(0.0, 0.0);
        ft2.add(0.1, 0.01);
        assert_eq!(ft2.estimate(), None); // only 2
    }

    #[test]
    fn tracker_10hz_signal() {
        let mut ft = FrequencyTracker::new(50);
        let freq = 10.0;
        for i in 0..30 {
            let t = i as f64 * 0.02; // 50 Hz sample rate
            let phase = (TWO_PI * freq * t) % TWO_PI;
            ft.add(phase, t);
        }
        let est = ft.estimate().expect("should estimate");
        assert!((est - 10.0).abs() < 0.5, "estimated {est}, expected 10.0");
    }

    #[test]
    fn tracker_40hz_signal() {
        let mut ft = FrequencyTracker::new(50);
        let freq = 40.0;
        for i in 0..100 {
            let t = i as f64 * 0.005; // 200 Hz sample rate
            let phase = (TWO_PI * freq * t) % TWO_PI;
            ft.add(phase, t);
        }
        let est = ft.estimate().expect("should estimate");
        assert!((est - 40.0).abs() < 1.0, "estimated {est}, expected 40.0");
    }

    #[test]
    fn tracker_zero_dt() {
        let mut ft = FrequencyTracker::new(20);
        ft.add(0.0, 0.0);
        ft.add(0.1, 0.0);
        ft.add(0.2, 0.0);
        assert_eq!(ft.estimate(), None); // dt=0
    }

    #[test]
    fn tracker_window_overflow() {
        let mut ft = FrequencyTracker::new(5);
        for i in 0..20 {
            ft.add(i as f64, i as f64);
        }
        assert_eq!(ft.len(), 5);
    }

    #[test]
    fn tracker_clear() {
        let mut ft = FrequencyTracker::new(20);
        ft.add(0.0, 0.0);
        ft.add(0.1, 0.01);
        ft.add(0.2, 0.02);
        ft.clear();
        assert!(ft.is_empty());
        assert_eq!(ft.estimate(), None);
    }

    #[test]
    fn wrap_phase_in_range() {
        assert!((wrap_phase(0.0)).abs() < 1e-10);
        assert!((wrap_phase(PI) - PI).abs() < 1e-10 || (wrap_phase(PI) + PI).abs() < 1e-10);
        assert!((wrap_phase(TWO_PI)).abs() < 1e-10);
        assert!((wrap_phase(-TWO_PI)).abs() < 1e-10);
    }

    #[test]
    fn wrap_phase_large_values() {
        let w = wrap_phase(100.0 * TWO_PI + 0.5);
        assert!((w - 0.5).abs() < 1e-6);
    }
}
