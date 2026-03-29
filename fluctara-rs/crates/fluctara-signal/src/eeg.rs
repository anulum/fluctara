// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available

//! EEG band power extraction, peak frequency detection, artifact rejection.
//!
//! Ported from CCW's eeg_integration.py FFTProcessor + BandPower.

use crate::fft::FFTProcessor;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum BrainwaveBand {
    Delta,
    Theta,
    Alpha,
    Smr,
    Beta,
    Gamma,
}

impl BrainwaveBand {
    pub fn freq_range(self) -> (f64, f64) {
        match self {
            Self::Delta => (0.5, 4.0),
            Self::Theta => (4.0, 8.0),
            Self::Alpha => (8.0, 13.0),
            Self::Smr => (12.0, 15.0),
            Self::Beta => (15.0, 30.0),
            Self::Gamma => (30.0, 100.0),
        }
    }

    pub fn from_frequency(hz: f64) -> Self {
        if hz < 4.0 {
            Self::Delta
        } else if hz < 8.0 {
            Self::Theta
        } else if hz < 13.0 {
            Self::Alpha
        } else if hz < 15.0 {
            Self::Smr
        } else if hz < 30.0 {
            Self::Beta
        } else {
            Self::Gamma
        }
    }

    /// Primary bands (excluding SMR which overlaps Alpha/Beta).
    pub fn all() -> &'static [Self] {
        &[
            Self::Delta,
            Self::Theta,
            Self::Alpha,
            Self::Beta,
            Self::Gamma,
        ]
    }
}

#[derive(Debug, Clone)]
pub struct BandPower {
    pub delta: f64,
    pub theta: f64,
    pub alpha: f64,
    pub beta: f64,
    pub gamma: f64,
}

impl BandPower {
    pub fn total(&self) -> f64 {
        self.delta + self.theta + self.alpha + self.beta + self.gamma
    }

    pub fn relative(&self) -> BandPower {
        let total = self.total();
        if total < 1e-15 {
            return self.clone();
        }
        BandPower {
            delta: self.delta / total,
            theta: self.theta / total,
            alpha: self.alpha / total,
            beta: self.beta / total,
            gamma: self.gamma / total,
        }
    }

    pub fn dominant_band(&self) -> BrainwaveBand {
        let powers = [
            (self.delta, BrainwaveBand::Delta),
            (self.theta, BrainwaveBand::Theta),
            (self.alpha, BrainwaveBand::Alpha),
            (self.beta, BrainwaveBand::Beta),
            (self.gamma, BrainwaveBand::Gamma),
        ];
        powers
            .iter()
            .max_by(|a, b| a.0.partial_cmp(&b.0).unwrap_or(std::cmp::Ordering::Equal))
            .expect("powers array is never empty")
            .1
    }

    pub fn power_for_band(&self, band: BrainwaveBand) -> f64 {
        match band {
            BrainwaveBand::Delta => self.delta,
            BrainwaveBand::Theta => self.theta,
            BrainwaveBand::Alpha => self.alpha,
            BrainwaveBand::Smr => 0.0,
            BrainwaveBand::Beta => self.beta,
            BrainwaveBand::Gamma => self.gamma,
        }
    }
}

/// Artifact threshold: peak-to-peak > 150 µV (Welch 1967).
const ARTIFACT_THRESHOLD_UV: f64 = 150.0;

pub struct EEGProcessor {
    fft: FFTProcessor,
    sample_rate: f64,
}

impl EEGProcessor {
    pub fn new(sample_rate: f64, window_size: usize) -> Self {
        Self {
            fft: FFTProcessor::new(sample_rate, window_size),
            sample_rate,
        }
    }

    pub fn sample_rate(&self) -> f64 {
        self.sample_rate
    }

    /// Check for artifact contamination.
    pub fn has_artifact(&self, signal: &[f64]) -> bool {
        if signal.is_empty() {
            return false;
        }
        let min = signal.iter().cloned().reduce(f64::min).unwrap();
        let max = signal.iter().cloned().reduce(f64::max).unwrap();
        (max - min) > ARTIFACT_THRESHOLD_UV
    }

    /// Extract band powers from a single-channel EEG segment.
    pub fn band_powers(&self, signal: &[f64]) -> BandPower {
        let (freqs, power) = self.fft.power_spectrum(signal);
        BandPower {
            delta: self.fft.band_power(&freqs, &power, 0.5, 4.0),
            theta: self.fft.band_power(&freqs, &power, 4.0, 8.0),
            alpha: self.fft.band_power(&freqs, &power, 8.0, 13.0),
            beta: self.fft.band_power(&freqs, &power, 15.0, 30.0),
            gamma: self.fft.band_power(&freqs, &power, 30.0, 100.0),
        }
    }

    /// Find the peak frequency in the full EEG range (0.5-100 Hz).
    pub fn peak_frequency(&self, signal: &[f64]) -> Option<f64> {
        let (freqs, power) = self.fft.power_spectrum(signal);
        self.fft.peak_frequency(&freqs, &power, 0.5, 100.0)
    }

    /// Find peak frequency within a specific band.
    pub fn peak_in_band(&self, signal: &[f64], band: BrainwaveBand) -> Option<f64> {
        let (lo, hi) = band.freq_range();
        let (freqs, power) = self.fft.power_spectrum(signal);
        self.fft.peak_frequency(&freqs, &power, lo, hi)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::f64::consts::PI;

    fn alpha_signal(n: usize, sr: f64) -> Vec<f64> {
        (0..n)
            .map(|i| (2.0 * PI * 10.0 * i as f64 / sr).sin())
            .collect()
    }

    #[test]
    fn test_band_from_frequency() {
        assert_eq!(BrainwaveBand::from_frequency(2.0), BrainwaveBand::Delta);
        assert_eq!(BrainwaveBand::from_frequency(6.0), BrainwaveBand::Theta);
        assert_eq!(BrainwaveBand::from_frequency(10.0), BrainwaveBand::Alpha);
        assert_eq!(BrainwaveBand::from_frequency(13.5), BrainwaveBand::Smr);
        assert_eq!(BrainwaveBand::from_frequency(20.0), BrainwaveBand::Beta);
        assert_eq!(BrainwaveBand::from_frequency(40.0), BrainwaveBand::Gamma);
    }

    #[test]
    fn test_band_power_dominant() {
        let bp = BandPower {
            delta: 0.1,
            theta: 0.2,
            alpha: 0.5,
            beta: 0.15,
            gamma: 0.05,
        };
        assert_eq!(bp.dominant_band(), BrainwaveBand::Alpha);
    }

    #[test]
    fn test_band_power_relative_sums_to_one() {
        let bp = BandPower {
            delta: 1.0,
            theta: 2.0,
            alpha: 3.0,
            beta: 2.0,
            gamma: 1.0,
        };
        let rel = bp.relative();
        assert!((rel.total() - 1.0).abs() < 1e-10);
    }

    #[test]
    fn test_alpha_signal_dominant_band() {
        let signal = alpha_signal(256, 256.0);
        let proc = EEGProcessor::new(256.0, 256);
        let bp = proc.band_powers(&signal);
        assert_eq!(bp.dominant_band(), BrainwaveBand::Alpha);
    }

    #[test]
    fn test_peak_in_alpha_band() {
        let signal = alpha_signal(256, 256.0);
        let proc = EEGProcessor::new(256.0, 256);
        let peak = proc.peak_in_band(&signal, BrainwaveBand::Alpha).unwrap();
        assert!((peak - 10.0).abs() < 1.5);
    }

    #[test]
    fn test_artifact_detection() {
        let proc = EEGProcessor::new(256.0, 256);
        let clean: Vec<f64> = vec![10.0; 256];
        assert!(!proc.has_artifact(&clean));
        let mut artifact = clean.clone();
        artifact[0] = -100.0;
        artifact[1] = 100.0;
        assert!(proc.has_artifact(&artifact));
    }

    #[test]
    fn test_gamma_signal() {
        let signal: Vec<f64> = (0..256)
            .map(|i| (2.0 * PI * 40.0 * i as f64 / 256.0).sin())
            .collect();
        let proc = EEGProcessor::new(256.0, 256);
        let bp = proc.band_powers(&signal);
        assert_eq!(bp.dominant_band(), BrainwaveBand::Gamma);
    }
}
