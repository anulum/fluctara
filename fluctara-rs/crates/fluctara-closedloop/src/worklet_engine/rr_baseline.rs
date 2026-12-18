// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Closed-Loop Adaptive RR Baseline

//! Adaptive RR-interval baseline for the engine's cardiorespiratory sensor slots.
//!
//! A five-beat median warm-up seeds the baseline. Each later normal-to-normal beat
//! within the artefact gate updates a running mean. Five beats outside it, at least
//! three of them mutually consistent, re-seed the tracker, so a sustained heart-rate
//! shift is followed.

/// Running-mean window length (in valid cardiac beats) for adaptive RR baseline tracking.
///
/// After the 5-beat median warm-up ([`RR_BASELINE_WARMUP_BEATS`]), valid `[200, 3000] ms`
/// normal-to-normal beats update the exact arithmetic mean across the first `60` beats
/// (~1 minute) and thereafter a `1/60`-per-beat moving mean (~6× slower than the `0.10 Hz`
/// respiratory sinus arrhythmia cycle) so steady heart-rate drift is tracked without
/// cancelling respiratory modulation.
pub const RR_BASELINE_WINDOW_BEATS: u64 = 60;

/// Number of initial valid cardiac beats aggregated via median warm-up before switching to
/// the running-mean baseline tracker, shielding warm-up from single missed-peak artefacts.
pub const RR_BASELINE_WARMUP_BEATS: usize = 5;

/// Maximum relative beat-to-beat deviation (`±25%`) from the preceding normal RR interval
/// admitted into normal-to-normal RR baseline updates.
///
/// Follows standard HRV ectopic/missed-peak editing rules (Malik et al., Task Force of
/// ESC/NASPE, *Circulation* 93(5):1043–1065, 1996; Clifford GD, *Signal Processing Methods
/// for Heart Rate Variability*, Ch. 3, 2002; Lipponen & Tarvainen, *J. Med. Eng. Technol.*
/// 43(3):173–181, 2019). Gating against the preceding accepted normal RR interval rather
/// than the slow 60-beat mean admits large-amplitude `0.10 Hz` respiratory sinus arrhythmia
/// (up to `±35%` RR swings, where successive beats differ by `< 20%`) while rejecting single
/// or interleaved missed R-peaks and ectopic intervals. Five consecutive mutually consistent
/// beats outside the gate re-seed the tracker so genuine sustained heart-rate shifts never
/// lock out updates, and any in-gate normal beat resets the outlier run.
pub const RR_ARTEFACT_MAX_RELATIVE_DEVIATION: f64 = 0.25;

#[derive(Debug, Clone, Copy)]
pub(super) struct RrBaselineTracker {
    warmup: [f64; RR_BASELINE_WARMUP_BEATS],
    warmup_len: usize,
    mean_ms: f64,
    last_normal_ms: f64,
    count: u64,
    outliers: [f64; RR_BASELINE_WARMUP_BEATS],
    outlier_len: usize,
}

impl RrBaselineTracker {
    pub(super) const fn new() -> Self {
        Self {
            warmup: [0.0; RR_BASELINE_WARMUP_BEATS],
            warmup_len: 0,
            mean_ms: 0.0,
            last_normal_ms: 0.0,
            count: 0,
            outliers: [0.0; RR_BASELINE_WARMUP_BEATS],
            outlier_len: 0,
        }
    }

    pub(super) fn reset(&mut self) {
        self.warmup = [0.0; RR_BASELINE_WARMUP_BEATS];
        self.warmup_len = 0;
        self.mean_ms = 0.0;
        self.last_normal_ms = 0.0;
        self.count = 0;
        self.outliers = [0.0; RR_BASELINE_WARMUP_BEATS];
        self.outlier_len = 0;
    }

    pub(super) const fn baseline_ms(&self) -> Option<f64> {
        if self.count > 0 {
            Some(self.mean_ms)
        } else {
            None
        }
    }

    fn median_small(values: &[f64]) -> f64 {
        let n = values.len();
        debug_assert!((1..=RR_BASELINE_WARMUP_BEATS).contains(&n));
        if n == 1 {
            return values[0];
        }
        let mut sorted = [0.0_f64; RR_BASELINE_WARMUP_BEATS];
        sorted[..n].copy_from_slice(values);
        for i in 1..n {
            let key = sorted[i];
            let mut j = i;
            while j > 0 && sorted[j - 1] > key {
                sorted[j] = sorted[j - 1];
                j -= 1;
            }
            sorted[j] = key;
        }
        if n == 2 {
            // Hold beat 1 when beat 2 jumps >25% so a single beat-2 missed R-peak
            // does not drag the baseline before beat 3 breaks the tie.
            if (sorted[1] - sorted[0]) / sorted[0].max(1.0) > RR_ARTEFACT_MAX_RELATIVE_DEVIATION {
                return values[0];
            }
            return 0.5 * (sorted[0] + sorted[1]);
        }
        if n % 2 == 1 {
            sorted[n / 2]
        } else {
            0.5 * (sorted[n / 2 - 1] + sorted[n / 2])
        }
    }

    /// Extract the most recent normal beat from a 5-beat warm-up or re-seed window.
    ///
    /// Anchors on the sample closest to the window median (shielding against late-window
    /// artefacts) and walks forward accepting successive beats within ±25% so warm-up
    /// ending on a steep large-amplitude RSA slope hands off the latest normal RR rather
    /// than a 3-beat-stale median.
    fn latest_normal_from_window(values: &[f64; RR_BASELINE_WARMUP_BEATS], median: f64) -> f64 {
        let mut anchor_idx = 0_usize;
        let mut best_dist = (values[0] - median).abs();
        for (idx, &v) in values.iter().enumerate().skip(1) {
            let dist = (v - median).abs();
            if dist < best_dist {
                best_dist = dist;
                anchor_idx = idx;
            }
        }
        let mut last = values[anchor_idx];
        for &v in &values[anchor_idx + 1..] {
            if (v - last).abs() / last.max(1.0) <= RR_ARTEFACT_MAX_RELATIVE_DEVIATION {
                last = v;
            }
        }
        last
    }

    pub(super) fn observe(&mut self, ibi_ms: f64) {
        if !ibi_ms.is_finite() || !(200.0..=3_000.0).contains(&ibi_ms) {
            return;
        }
        if self.warmup_len < RR_BASELINE_WARMUP_BEATS {
            self.warmup[self.warmup_len] = ibi_ms;
            self.warmup_len += 1;
            self.mean_ms = Self::median_small(&self.warmup[..self.warmup_len]);
            self.count = self.warmup_len as u64;
            if self.warmup_len == RR_BASELINE_WARMUP_BEATS {
                self.last_normal_ms = Self::latest_normal_from_window(&self.warmup, self.mean_ms);
            }
            return;
        }
        let rel_dev = (ibi_ms - self.last_normal_ms).abs() / self.last_normal_ms.max(1.0);
        if rel_dev <= RR_ARTEFACT_MAX_RELATIVE_DEVIATION {
            self.outlier_len = 0;
            self.last_normal_ms = ibi_ms;
            self.count = self.count.saturating_add(1);
            let denom = self.count.min(RR_BASELINE_WINDOW_BEATS) as f64;
            self.mean_ms += (ibi_ms - self.mean_ms) / denom;
            return;
        }
        self.outliers[self.outlier_len] = ibi_ms;
        self.outlier_len += 1;
        if self.outlier_len == RR_BASELINE_WARMUP_BEATS {
            let med = Self::median_small(&self.outliers);
            let consistent = self
                .outliers
                .iter()
                .filter(|&&v| (v - med).abs() / med.max(1.0) <= RR_ARTEFACT_MAX_RELATIVE_DEVIATION)
                .count();
            if consistent >= 3 {
                self.mean_ms = med;
                self.last_normal_ms = Self::latest_normal_from_window(&self.outliers, med);
                self.count = RR_BASELINE_WARMUP_BEATS as u64;
            }
            self.outlier_len = 0;
        }
    }
}
