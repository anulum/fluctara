// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum BrainwaveBand {
    Delta,
    Theta,
    Alpha,
    Smr,
    Beta,
    Gamma,
}

impl BrainwaveBand {
    pub fn range_hz(self) -> (f64, f64) {
        match self {
            Self::Delta => (0.5, 4.0),
            Self::Theta => (4.0, 8.0),
            Self::Alpha => (8.0, 13.0),
            Self::Smr => (12.0, 15.0),
            Self::Beta => (15.0, 30.0),
            Self::Gamma => (30.0, 100.0),
        }
    }

    pub fn center_hz(self) -> f64 {
        let (lo, hi) = self.range_hz();
        (lo + hi) * 0.5
    }

    pub fn name(self) -> &'static str {
        match self {
            Self::Delta => "delta",
            Self::Theta => "theta",
            Self::Alpha => "alpha",
            Self::Smr => "smr",
            Self::Beta => "beta",
            Self::Gamma => "gamma",
        }
    }

    pub fn from_frequency(hz: f64) -> Option<Self> {
        if hz < 0.5 {
            None
        } else if hz < 4.0 {
            Some(Self::Delta)
        } else if hz < 8.0 {
            Some(Self::Theta)
        } else if hz < 13.0 {
            Some(Self::Alpha)
        } else if hz < 15.0 {
            Some(Self::Smr)
        } else if hz < 30.0 {
            Some(Self::Beta)
        } else if hz <= 100.0 {
            Some(Self::Gamma)
        } else {
            None
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct FrequencyTarget {
    pub band: BrainwaveBand,
    pub exact_hz: f64,
    pub carrier_hz: f64,
}

impl FrequencyTarget {
    pub fn new(band: BrainwaveBand, exact_hz: f64, carrier_hz: f64) -> Self {
        Self {
            band,
            exact_hz,
            carrier_hz,
        }
    }

    pub fn from_band(band: BrainwaveBand) -> Self {
        Self {
            band,
            exact_hz: band.center_hz(),
            carrier_hz: 200.0,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn primary_band_ranges_ordered() {
        // SMR overlaps alpha/beta by design — check primary bands only
        let bands = [
            BrainwaveBand::Delta,
            BrainwaveBand::Theta,
            BrainwaveBand::Alpha,
            BrainwaveBand::Beta,
            BrainwaveBand::Gamma,
        ];
        for w in bands.windows(2) {
            let (_, hi_prev) = w[0].range_hz();
            let (lo_next, _) = w[1].range_hz();
            assert!(hi_prev <= lo_next);
        }
    }

    #[test]
    fn smr_overlaps_alpha_beta() {
        let (smr_lo, smr_hi) = BrainwaveBand::Smr.range_hz();
        let (_, alpha_hi) = BrainwaveBand::Alpha.range_hz();
        let (beta_lo, _) = BrainwaveBand::Beta.range_hz();
        assert!(smr_lo < alpha_hi);
        assert!(smr_hi >= beta_lo);
    }

    #[test]
    fn center_within_range() {
        for band in [
            BrainwaveBand::Delta,
            BrainwaveBand::Theta,
            BrainwaveBand::Alpha,
            BrainwaveBand::Beta,
            BrainwaveBand::Gamma,
        ] {
            let (lo, hi) = band.range_hz();
            let c = band.center_hz();
            assert!(
                c >= lo && c <= hi,
                "{:?} center {} not in [{}, {}]",
                band,
                c,
                lo,
                hi
            );
        }
    }

    #[test]
    fn from_frequency_classification() {
        assert_eq!(
            BrainwaveBand::from_frequency(2.0),
            Some(BrainwaveBand::Delta)
        );
        assert_eq!(
            BrainwaveBand::from_frequency(6.0),
            Some(BrainwaveBand::Theta)
        );
        assert_eq!(
            BrainwaveBand::from_frequency(10.0),
            Some(BrainwaveBand::Alpha)
        );
        assert_eq!(
            BrainwaveBand::from_frequency(13.5),
            Some(BrainwaveBand::Smr)
        );
        assert_eq!(
            BrainwaveBand::from_frequency(20.0),
            Some(BrainwaveBand::Beta)
        );
        assert_eq!(
            BrainwaveBand::from_frequency(40.0),
            Some(BrainwaveBand::Gamma)
        );
        assert_eq!(BrainwaveBand::from_frequency(0.1), None);
        assert_eq!(BrainwaveBand::from_frequency(150.0), None);
    }

    #[test]
    fn frequency_target_from_band() {
        let t = FrequencyTarget::from_band(BrainwaveBand::Alpha);
        assert_eq!(t.band, BrainwaveBand::Alpha);
        assert!((t.exact_hz - 10.5).abs() < 0.01);
        assert_eq!(t.carrier_hz, 200.0);
    }

    #[test]
    fn band_names() {
        assert_eq!(BrainwaveBand::Delta.name(), "delta");
        assert_eq!(BrainwaveBand::Gamma.name(), "gamma");
    }
}
