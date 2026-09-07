// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Config

/// Acquisition and scoring parameters for an [`EVSScorer`](crate::EVSScorer).
///
/// Nothing here is validated. The scorer reads these as given, so a rate that
/// does not match the hardware, or a threshold in the wrong unit, produces a
/// confident score rather than an error.
pub struct EVSConfig {
    /// Sample rate of the incoming signal, in hertz. Taken as declared: it is
    /// not derived from sample timestamps and a disagreement with the actual
    /// rate shifts every frequency the scorer reports.
    pub sample_rate: f64,
    /// Requested analysis window, in seconds. The FFT window is this rounded
    /// **up** to a power of two, so the window actually analysed is longer than
    /// requested — with the defaults, 8 seconds rather than 5. See
    /// [`Self::window_size`].
    pub window_seconds: f64,
    /// How often a snapshot may be produced, in milliseconds. This throttles
    /// output; it does not change how much history each snapshot covers, which
    /// is always the full window.
    pub update_interval_ms: u32,
    /// How many rolling scores are needed before confidence stops being
    /// discounted. It counts scores already produced, not signal quality, so
    /// confidence rises with elapsed time on any input.
    pub min_samples_for_score: usize,
    /// Amplitude above which a window is discarded as an artifact, in
    /// microvolts. A discarded window produces no snapshot at all, which also
    /// removes it from the denominator of the session's verified percentage.
    pub artifact_threshold_uv: f64,
}

impl Default for EVSConfig {
    fn default() -> Self {
        Self {
            sample_rate: 256.0,
            window_seconds: 5.0,
            update_interval_ms: 500,
            min_samples_for_score: 3,
            artifact_threshold_uv: 150.0,
        }
    }
}

impl EVSConfig {
    /// FFT window size in samples: `sample_rate × window_seconds`, rounded up
    /// to the next power of two.
    ///
    /// The rounding is what the FFT requires, and it means the analysed window
    /// is longer than the configured one by up to a factor of two. The default
    /// 5 seconds at 256 Hz is 1 280 samples and becomes 2 048 — an 8-second
    /// window. Every snapshot therefore describes more history than
    /// `window_seconds` suggests.
    pub fn window_size(&self) -> usize {
        let raw = (self.sample_rate * self.window_seconds) as usize;
        raw.next_power_of_two()
    }

    /// How many samples must arrive between snapshots, at least one.
    ///
    /// Truncated rather than rounded, so a rate and interval that do not divide
    /// evenly produce snapshots slightly faster than the configured interval.
    pub fn samples_per_update(&self) -> usize {
        let n = (self.sample_rate * self.update_interval_ms as f64 / 1000.0) as usize;
        n.max(1)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_window_size() {
        let cfg = EVSConfig::default();
        assert_eq!(cfg.window_size(), 2048);
    }

    #[test]
    fn default_samples_per_update() {
        let cfg = EVSConfig::default();
        assert_eq!(cfg.samples_per_update(), 128);
    }
}
