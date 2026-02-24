// Fluctara Engine
// Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
// Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
// ORCID: https://orcid.org/0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// License: GNU AGPL v3 | Commercial licensing available

pub struct EVSConfig {
    pub sample_rate: f64,
    pub window_seconds: f64,
    pub update_interval_ms: u32,
    pub min_samples_for_score: usize,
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
    /// FFT window size, rounded up to the next power of 2.
    pub fn window_size(&self) -> usize {
        let raw = (self.sample_rate * self.window_seconds) as usize;
        raw.next_power_of_two()
    }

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
