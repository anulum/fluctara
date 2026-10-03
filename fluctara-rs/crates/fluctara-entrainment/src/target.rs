// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Target

#[derive(Debug, Clone, Copy, PartialEq)]
/// Nominal catalogue frequency labels.
///
/// SMR overlaps alpha; classification uses disjoint intervals instead of these
/// nominal ranges. Labels do not establish an observed brain state or response.
pub enum BrainwaveBand {
    /// Nominal delta: 0.5–4 Hz.
    Delta,
    /// Nominal theta: 4–8 Hz.
    Theta,
    /// Nominal alpha: 8–13 Hz.
    Alpha,
    /// Nominal sensorimotor: 12–15 Hz; classified interval starts at 13 Hz.
    Smr,
    /// Nominal beta: 15–30 Hz.
    Beta,
    /// Nominal gamma: 30–100 Hz.
    Gamma,
}

impl BrainwaveBand {
    /// Return nominal (lower, upper) Hz endpoints, including overlapping SMR.
    ///
    /// These endpoints describe the label, not classifier membership.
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

    /// Return the arithmetic midpoint of the nominal interval in Hz.
    pub fn center_hz(self) -> f64 {
        let (lo, hi) = self.range_hz();
        (lo + hi) * 0.5
    }

    /// Borrow the static lowercase name; SMR is `"smr"`.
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

    /// Classify Hz: delta [0.5,4), theta [4,8), alpha [8,13),
    /// SMR [13,15), beta [15,30), gamma `[30,100]`.
    ///
    /// Return None outside these intervals, including NaN and either infinity.
    /// Alpha takes precedence below 13 Hz despite the overlapping nominal SMR.
    ///
    /// ```
    /// use fluctara_entrainment::BrainwaveBand as Band;
    /// for (hz, band) in [(0.5, Band::Delta), (4.0, Band::Theta),
    ///     (8.0, Band::Alpha), (13.0, Band::Smr), (15.0, Band::Beta),
    ///     (30.0, Band::Gamma), (100.0, Band::Gamma)] {
    ///     assert_eq!(Band::from_frequency(hz), Some(band));
    /// }
    /// assert_eq!(Band::from_frequency(12.5), Some(Band::Alpha));
    /// for hz in [0.49, 100.01, f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
    ///     assert_eq!(Band::from_frequency(hz), None);
    /// }
    /// ```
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
/// Declared band, beat frequency and carrier frequency.
///
/// No range/finiteness or band agreement is checked. Consumers must validate
/// frequencies for their renderer and intended use.
pub struct FrequencyTarget {
    /// Declared label, independent of the numeric frequency.
    pub band: BrainwaveBand,
    /// Requested beat/modulation frequency in Hz, unvalidated.
    pub exact_hz: f64,
    /// Requested carrier frequency in Hz, unvalidated.
    pub carrier_hz: f64,
}

impl FrequencyTarget {
    /// Store the supplied label and frequencies verbatim without validation.
    pub fn new(band: BrainwaveBand, exact_hz: f64, carrier_hz: f64) -> Self {
        Self {
            band,
            exact_hz,
            carrier_hz,
        }
    }

    /// Use the nominal band's arithmetic midpoint and a 200 Hz carrier.
    ///
    /// ```
    /// use fluctara_entrainment::{BrainwaveBand, FrequencyTarget};
    /// let target = FrequencyTarget::from_band(BrainwaveBand::Alpha);
    /// assert_eq!(target.exact_hz, 10.5);
    /// assert_eq!(target.carrier_hz, 200.0);
    /// let custom = FrequencyTarget::new(BrainwaveBand::Theta, 8.0, 174.0);
    /// assert_eq!(custom.band, BrainwaveBand::Theta);
    /// assert_eq!(BrainwaveBand::from_frequency(custom.exact_hz), Some(BrainwaveBand::Alpha));
    /// ```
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
