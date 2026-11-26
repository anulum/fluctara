// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Microtonal Cultural & Mathematical Tuning Lattices

//! Microtonal cultural and mathematical tuning lattices badged honestly
//! with `cultural_tradition` / `mathematics` provenance.
//!
//! Covers:
//! - Exact rational sets: 5-limit Ptolemaic Just Intonation (`12` classes, `2/1`),
//!   3-limit Pythagorean (`12` classes, `2/1`), 22-Shruti Indian classical (`22`
//!   degrees, `2/1`), and just Bohlen–Pierce tritave (`13` degrees, `3/1`).
//! - Theoretical/representative reference-cent models (living intonation varies
//!   across ensembles and regions): Maqam Rast / Hijaz / Bayati (24-TET notation),
//!   Javanese Pelog (representative 7-tone cent model after Kunst 1973 /
//!   Surjodiningrat et al. 1993), and idealised equidistant 5-tone Slendro (`240 c`).
//!
//! Uses pure `libm` arithmetic so frequency and cent outputs are bit-identical
//! across `x86_64` and `wasm32`.

/// Supported microtonal cultural and mathematical tuning lattices.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TuningLatticeKind {
    /// 12-class 5-limit Ptolemaic Just Intonation (octave `2/1`).
    FiveLimitJust,
    /// 12-class 3-limit Pythagorean tuning (octave `2/1`).
    Pythagorean,
    /// 22-Shruti classical Indian 5-limit microtonal lattice (octave `2/1`).
    Shruti22,
    /// Arabic Maqam Rast (7 degrees with neutral 3rd `350 c` and neutral 7th `1050 c`).
    MaqamRast,
    /// Arabic Maqam Hijaz (7 degrees with `300 c` augmented second).
    MaqamHijaz,
    /// Arabic Maqam Bayati (7 degrees with `150 c` neutral second).
    MaqamBayati,
    /// Javanese 7-tone Pelog scale reference cents (octave `2/1`).
    Pelog,
    /// Javanese 5-tone Slendro reference cents (octave `2/1`).
    Slendro,
    /// 13-step just Bohlen–Pierce lattice repeating at the tritave (`3/1 = 1901.955 c`).
    BohlenPierce,
}

/// Canonical 12-class 5-limit Ptolemaic ratios `(num, den)`.
pub const FIVE_LIMIT_JUST_FRACTIONS: [(u32, u32); 12] = [
    (1, 1),
    (16, 15),
    (9, 8),
    (6, 5),
    (5, 4),
    (4, 3),
    (45, 32),
    (3, 2),
    (8, 5),
    (5, 3),
    (9, 5),
    (15, 8),
];

/// Canonical 12-class 3-limit Pythagorean ratios `(num, den)`.
pub const PYTHAGOREAN_FRACTIONS: [(u32, u32); 12] = [
    (1, 1),
    (256, 243),
    (9, 8),
    (32, 27),
    (81, 64),
    (4, 3),
    (729, 512),
    (3, 2),
    (128, 81),
    (27, 16),
    (16, 9),
    (243, 128),
];

/// Canonical 22-Shruti Indian classical 5-limit rational ratios `(num, den)`.
pub const SHRUTI_22_FRACTIONS: [(u32, u32); 22] = [
    (1, 1),
    (256, 243),
    (16, 15),
    (10, 9),
    (9, 8),
    (32, 27),
    (6, 5),
    (5, 4),
    (81, 64),
    (4, 3),
    (27, 20),
    (45, 32),
    (729, 512),
    (3, 2),
    (128, 81),
    (8, 5),
    (5, 3),
    (27, 16),
    (16, 9),
    (9, 5),
    (15, 8),
    (243, 128),
];

/// Canonical 13-step just Bohlen–Pierce tritave (`3:1`) rational ratios `(num, den)`.
pub const BOHLEN_PIERCE_FRACTIONS: [(u32, u32); 13] = [
    (1, 1),
    (27, 25),
    (25, 21),
    (9, 7),
    (7, 5),
    (75, 49),
    (5, 3),
    (9, 5),
    (49, 25),
    (15, 7),
    (7, 3),
    (63, 25),
    (25, 9),
];

/// Canonical quarter-tone Maqam Rast degree cents (`7` degrees).
pub const MAQAM_RAST_CENTS: [f64; 7] = [0.0, 200.0, 350.0, 500.0, 700.0, 900.0, 1050.0];
/// Canonical Maqam Hijaz degree cents (`7` degrees).
pub const MAQAM_HIJAZ_CENTS: [f64; 7] = [0.0, 100.0, 400.0, 500.0, 700.0, 800.0, 1000.0];
/// Canonical Maqam Bayati degree cents (`7` degrees).
pub const MAQAM_BAYATI_CENTS: [f64; 7] = [0.0, 150.0, 300.0, 500.0, 700.0, 800.0, 1000.0];
/// Reference Javanese 7-tone Pelog degree cents.
pub const PELOG_CENTS: [f64; 7] = [0.0, 120.0, 270.0, 540.0, 670.0, 785.0, 950.0];
/// Reference Javanese 5-tone Slendro degree cents.
pub const SLENDRO_CENTS: [f64; 5] = [0.0, 240.0, 480.0, 720.0, 960.0];

impl TuningLatticeKind {
    /// Parse a snake_case lattice identifier.
    ///
    /// # Errors
    /// Rejects unknown lattice identifiers.
    pub fn parse(name: &str) -> Result<Self, String> {
        match name {
            "five_limit_just" => Ok(Self::FiveLimitJust),
            "pythagorean" => Ok(Self::Pythagorean),
            "shruti_22" => Ok(Self::Shruti22),
            "maqam_rast" => Ok(Self::MaqamRast),
            "maqam_hijaz" => Ok(Self::MaqamHijaz),
            "maqam_bayati" => Ok(Self::MaqamBayati),
            "pelog" => Ok(Self::Pelog),
            "slendro" => Ok(Self::Slendro),
            "bohlen_pierce" => Ok(Self::BohlenPierce),
            other => Err(format!("unsupported_tuning_lattice:{other}")),
        }
    }

    /// Return the stable snake_case identifier for this lattice.
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::FiveLimitJust => "five_limit_just",
            Self::Pythagorean => "pythagorean",
            Self::Shruti22 => "shruti_22",
            Self::MaqamRast => "maqam_rast",
            Self::MaqamHijaz => "maqam_hijaz",
            Self::MaqamBayati => "maqam_bayati",
            Self::Pelog => "pelog",
            Self::Slendro => "slendro",
            Self::BohlenPierce => "bohlen_pierce",
        }
    }

    /// Return the shared epistemic tier (`cultural_tradition` or `mathematics`).
    pub const fn evidence_tier(self) -> &'static str {
        match self {
            Self::FiveLimitJust | Self::Pythagorean | Self::BohlenPierce => "mathematics",
            Self::Shruti22
            | Self::MaqamRast
            | Self::MaqamHijaz
            | Self::MaqamBayati
            | Self::Pelog
            | Self::Slendro => "cultural_tradition",
        }
    }

    /// Return the equivalence period ratio (`2.0` octave, or `3.0` tritave for Bohlen–Pierce).
    pub const fn period_ratio(self) -> f64 {
        match self {
            Self::BohlenPierce => 3.0,
            _ => 2.0,
        }
    }

    /// Return the number of scale degrees within one period.
    pub const fn degree_count(self) -> usize {
        match self {
            Self::FiveLimitJust | Self::Pythagorean => 12,
            Self::Shruti22 => 22,
            Self::MaqamRast | Self::MaqamHijaz | Self::MaqamBayati | Self::Pelog => 7,
            Self::Slendro => 5,
            Self::BohlenPierce => 13,
        }
    }

    /// Return the exact frequency ratio within `[1.0, period_ratio)` for `degree_in_period`.
    ///
    /// # Errors
    /// Rejects indices `>= self.degree_count()`.
    pub fn step_ratio(self, degree_in_period: usize) -> Result<f64, String> {
        let count = self.degree_count();
        if degree_in_period >= count {
            return Err(format!(
                "degree {degree_in_period} out of range 0..{count} for {}",
                self.as_str()
            ));
        }
        let ratio = match self {
            Self::FiveLimitJust => {
                let (n, d) = FIVE_LIMIT_JUST_FRACTIONS[degree_in_period];
                f64::from(n) / f64::from(d)
            }
            Self::Pythagorean => {
                let (n, d) = PYTHAGOREAN_FRACTIONS[degree_in_period];
                f64::from(n) / f64::from(d)
            }
            Self::Shruti22 => {
                let (n, d) = SHRUTI_22_FRACTIONS[degree_in_period];
                f64::from(n) / f64::from(d)
            }
            Self::BohlenPierce => {
                let (n, d) = BOHLEN_PIERCE_FRACTIONS[degree_in_period];
                f64::from(n) / f64::from(d)
            }
            Self::MaqamRast => libm::pow(2.0, MAQAM_RAST_CENTS[degree_in_period] / 1200.0),
            Self::MaqamHijaz => libm::pow(2.0, MAQAM_HIJAZ_CENTS[degree_in_period] / 1200.0),
            Self::MaqamBayati => libm::pow(2.0, MAQAM_BAYATI_CENTS[degree_in_period] / 1200.0),
            Self::Pelog => libm::pow(2.0, PELOG_CENTS[degree_in_period] / 1200.0),
            Self::Slendro => libm::pow(2.0, SLENDRO_CENTS[degree_in_period] / 1200.0),
        };
        Ok(ratio)
    }

    /// Return all frequency ratios across one period `[0..degree_count)`.
    pub fn period_ratios(self) -> Vec<f64> {
        (0..self.degree_count())
            .map(|i| self.step_ratio(i).unwrap_or(1.0))
            .collect()
    }

    /// Return all cent offsets across one period `[0..degree_count)`.
    pub fn period_cents(self) -> Vec<f64> {
        self.period_ratios()
            .into_iter()
            .map(|r| 1200.0 * libm::log2(r))
            .collect()
    }

    /// Resolve an arbitrary signed `degree` (wrapping cleanly across octaves or tritaves)
    /// into an exact frequency in hertz anchored at `anchor_hz`.
    ///
    /// # Errors
    /// Rejects non-finite or out-of-range `anchor_hz` (`20.0..=8_000.0`).
    pub fn degree_frequency_hz(self, anchor_hz: f64, degree: i32) -> Result<f64, String> {
        if !anchor_hz.is_finite() || !(20.0..=8_000.0).contains(&anchor_hz) {
            return Err("anchor_hz must lie in 20.0..=8000.0".into());
        }
        let n = self.degree_count() as i32;
        let period_shift = degree.div_euclid(n);
        let in_period = degree.rem_euclid(n) as usize;
        let step = self.step_ratio(in_period)?;
        Ok(anchor_hz * step * libm::pow(self.period_ratio(), f64::from(period_shift)))
    }

    /// Return all supported lattice variants in deterministic order.
    pub const fn all() -> [Self; 9] {
        [
            Self::FiveLimitJust,
            Self::Pythagorean,
            Self::Shruti22,
            Self::MaqamRast,
            Self::MaqamHijaz,
            Self::MaqamBayati,
            Self::Pelog,
            Self::Slendro,
            Self::BohlenPierce,
        ]
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_tuning_lattice_is_strictly_ascending_and_exact_in_cents() {
        for lattice in TuningLatticeKind::all() {
            let ratios = lattice.period_ratios();
            let cents = lattice.period_cents();
            assert_eq!(ratios.len(), lattice.degree_count());
            assert!((ratios[0] - 1.0).abs() < 1e-15);
            assert!(cents[0].abs() < 1e-12);
            for w in ratios.windows(2) {
                assert!(
                    w[1] > w[0],
                    "lattice {} ratios not strictly ascending: {} <= {}",
                    lattice.as_str(),
                    w[1],
                    w[0]
                );
            }
            let last = *ratios.last().unwrap();
            assert!(last < lattice.period_ratio());
        }

        // Exact spot checks:
        // - 22-Shruti Panchama (degree 13) = 3/2 = 701.955000865 c
        let shruti_pa = TuningLatticeKind::Shruti22.period_cents()[13];
        assert!((shruti_pa - 701.955_000_865).abs() < 1e-6);

        // - Maqam Rast neutral 3rd = 350.0 c exactly
        let rast_3rd = TuningLatticeKind::MaqamRast.period_cents()[2];
        assert!((rast_3rd - 350.0).abs() < 1e-9);

        // - Bohlen-Pierce degree 13 wraps cleanly to exact 3:1 tritave (3 * anchor)
        let bp_tritave = TuningLatticeKind::BohlenPierce
            .degree_frequency_hz(220.0, 13)
            .expect("tritave");
        assert!((bp_tritave - 660.0).abs() < 1e-12);

        // - Negative degree wrapping (-1 from degree 0) produces anchor / period * top_ratio
        let pyth_neg1 = TuningLatticeKind::Pythagorean
            .degree_frequency_hz(440.0, -1)
            .expect("neg");
        assert!((pyth_neg1 - 440.0 * (243.0 / 128.0) * 0.5).abs() < 1e-11);
    }
}
