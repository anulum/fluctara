// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Snapshot

/// One scored analysis window, with every term that produced the score.
///
/// The four terms are published alongside the total deliberately: the score is
/// a weighted sum of quantities that mean different things, and a reader who
/// only sees the total cannot tell which of them carried it.
#[derive(Debug, Clone)]
pub struct EVSSnapshot {
    /// The frequency the session is targeting, in hertz, as set by the caller.
    pub target_hz: f64,
    /// Lowercase name of the band `target_hz` falls in.
    pub target_band: String,
    /// Power in the target band over this window, in the square of the input's
    /// units. Absolute, so it is comparable only against the baseline below and
    /// only when both were measured on the same electrode and gain.
    pub target_band_power: f64,
    /// Power in the same band during the baseline, or `0.0` when no baseline
    /// was taken. A zero here forces `relative_increase` to zero and so removes
    /// forty of the hundred points a session can score.
    pub baseline_band_power: f64,
    /// `(target − baseline) / baseline`, floored at zero, or zero without a
    /// baseline. Never negative: a band that fell below baseline is reported
    /// the same as one that did not move.
    pub relative_increase: f64,
    /// Strongest frequency found inside the target band, in hertz.
    ///
    /// When no peak can be found this holds `target_hz` itself, which makes
    /// `peak_alignment` exactly 1. Absent evidence therefore scores as perfect
    /// alignment rather than as no evidence.
    pub spectral_peak_hz: f64,
    /// How close the spectral peak sits to the target, as `1 −` the distance
    /// in units of the band's width, floored at zero. Reads 1 both for a peak
    /// exactly on target and for a window where no peak was found.
    pub peak_alignment: f64,
    /// Target-band power as a fraction of the total across all five bands.
    /// Bounded by how wide the target band is relative to the others, so its
    /// achievable maximum differs between targets.
    pub band_dominance: f64,
    /// Stability of the **score**, not of the signal: `1 −` the standard
    /// deviation of the recent EVS scores divided by 30, clamped to `[0, 1]`,
    /// and 0.5 until at least two scores exist. It is self-referential — a
    /// steadily low score earns a high value here.
    pub temporal_consistency: f64,
    /// The weighted total on a 0-to-100 scale: 40 points of
    /// `relative_increase` (saturating at a doubling), 30 of `peak_alignment`,
    /// 20 of `band_dominance` and 10 of `temporal_consistency`. The weights are
    /// design choices, not fitted coefficients.
    pub evs_score: f64,
    /// How much of the score to trust, in `[0, 1]`: how many rolling scores
    /// exist relative to the configured minimum, times `signal_quality`. The
    /// first factor is elapsed time, so confidence grows on any input at all.
    pub confidence: f64,
    /// Whether `evs_score` reached 50 and `confidence` reached 0.6. Both
    /// thresholds are fixed constants, and neither the flag nor the score is
    /// evidence that entrainment occurred.
    pub is_verified: bool,
    /// Heuristic quality of the window's samples, in `[0, 1]`. It gates
    /// `confidence` but not `evs_score`, so a poor window still produces a full
    /// score, marked as less trustworthy.
    pub signal_quality: f64,
    /// The five band powers, and the SMR sub-band, as fractions of the total
    /// for this window.
    pub band_powers_relative: BandPowersRelative,
}

/// The five EEG band powers, each as a fraction of the window's total, and the
/// SMR sub-band as a fraction of the same total.
///
/// The five are fractions of one total, so they sum to one and cannot all rise
/// together: an increase in one band here always means a relative decrease
/// elsewhere, even when the absolute power of every band went up. SMR overlaps
/// alpha and beta and is not part of that sum.
#[derive(Debug, Clone)]
pub struct BandPowersRelative {
    /// Delta, [0.5, 4) Hz.
    pub delta: f64,
    /// Theta, [4, 8) Hz.
    pub theta: f64,
    /// Alpha, [8, 13) Hz.
    pub alpha: f64,
    /// Beta, [13, 30) Hz.
    pub beta: f64,
    /// Gamma, [30, 100] Hz.
    pub gamma: f64,
    /// Sensorimotor rhythm, [12, 15] Hz, overlapping alpha and beta.
    pub smr: f64,
}

/// Diagnostic report recorded on each [`EVSScorer::finalize_baseline`](crate::EVSScorer::finalize_baseline) call.
///
/// Counts how many baseline windows were evaluated, accepted as artefact-free,
/// and rejected for non-finite samples, excess amplitude, or excess kurtosis.
/// When `accepted` is `false`, `refusal_reason` carries a caller-safe explanation
/// and any previously stored baseline remains unchanged.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BaselineReport {
    /// Total baseline windows evaluated (`0` when fewer than one second was collected).
    pub evaluated_windows: usize,
    /// Number of artefact-free baseline windows averaged into the baseline.
    pub accepted_windows: usize,
    /// Number of baseline windows rejected as artefacts.
    pub rejected_windows: usize,
    /// Whether the baseline met the minimum clean-window requirement and was stored.
    pub accepted: bool,
    /// Caller-safe refusal reason when `accepted` is `false`, or `None` when accepted.
    pub refusal_reason: Option<String>,
}

/// Aggregate of every snapshot a session produced.
#[derive(Debug, Clone)]
pub struct EVSSessionSummary {
    /// Session length in seconds, as reported by the caller. It is not derived
    /// from the snapshots and nothing checks the two against each other.
    pub total_duration_s: f64,
    /// Mean EVS across the snapshots, or zero when there were none.
    pub avg_evs_score: f64,
    /// Highest single EVS. A peak is one window, and one window is roughly
    /// eight seconds under the default configuration.
    pub peak_evs_score: f64,
    /// Verified snapshots as a percentage of **snapshots**, not of elapsed
    /// time.
    ///
    /// A window rejected as an artifact produces no snapshot, so it leaves the
    /// denominator as well as the numerator. A session that was mostly artifact
    /// can therefore report a high percentage and earn a high
    /// `verification_grade` from the few windows that survived. Read this
    /// against `artifact_count` and `total_snapshots`, never alone.
    pub time_verified_pct: f64,
    /// Mean confidence across the snapshots.
    pub avg_confidence: f64,
    /// How many snapshots were produced. Artifact-rejected windows are not
    /// counted here; `artifact_count` holds those.
    pub total_snapshots: usize,
    /// How many of those snapshots had `is_verified` set.
    pub verified_snapshots: usize,
    /// How many windows were discarded as artifacts over the session.
    pub artifact_count: usize,
    /// `A` to `F` from `time_verified_pct` in twenty-point steps, and so
    /// inheriting that field's denominator: it grades the windows that survived
    /// artifact rejection, not the session.
    pub verification_grade: char,
}

pub fn verification_grade(time_verified_pct: f64) -> char {
    if time_verified_pct >= 80.0 {
        'A'
    } else if time_verified_pct >= 60.0 {
        'B'
    } else if time_verified_pct >= 40.0 {
        'C'
    } else if time_verified_pct >= 20.0 {
        'D'
    } else {
        'F'
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn grade_boundaries() {
        assert_eq!(verification_grade(100.0), 'A');
        assert_eq!(verification_grade(80.0), 'A');
        assert_eq!(verification_grade(79.9), 'B');
        assert_eq!(verification_grade(60.0), 'B');
        assert_eq!(verification_grade(59.9), 'C');
        assert_eq!(verification_grade(40.0), 'C');
        assert_eq!(verification_grade(39.9), 'D');
        assert_eq!(verification_grade(20.0), 'D');
        assert_eq!(verification_grade(19.9), 'F');
        assert_eq!(verification_grade(0.0), 'F');
    }
}
