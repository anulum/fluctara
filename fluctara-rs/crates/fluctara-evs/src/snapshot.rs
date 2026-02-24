// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available

#[derive(Debug, Clone)]
pub struct EVSSnapshot {
    pub target_hz: f64,
    pub target_band: String,
    pub target_band_power: f64,
    pub baseline_band_power: f64,
    pub relative_increase: f64,
    pub spectral_peak_hz: f64,
    pub peak_alignment: f64,
    pub band_dominance: f64,
    pub temporal_consistency: f64,
    pub evs_score: f64,
    pub confidence: f64,
    pub is_verified: bool,
    pub signal_quality: f64,
    pub band_powers_relative: BandPowersRelative,
}

#[derive(Debug, Clone)]
pub struct BandPowersRelative {
    pub delta: f64,
    pub theta: f64,
    pub alpha: f64,
    pub beta: f64,
    pub gamma: f64,
}

#[derive(Debug, Clone)]
pub struct EVSSessionSummary {
    pub total_duration_s: f64,
    pub avg_evs_score: f64,
    pub peak_evs_score: f64,
    pub time_verified_pct: f64,
    pub avg_confidence: f64,
    pub total_snapshots: usize,
    pub verified_snapshots: usize,
    pub artifact_count: usize,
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
