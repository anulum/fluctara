// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Mapper

//! Biometric → audio parameter mapping.
//!
//! Converts HRV/EEG metrics into entrainment audio parameters.
//! Ported from CCW's biometric_closed_loop.py.

use fluctara_signal::hrv::HRVState;

/// The biometric readings one mapping step reads.
#[derive(Debug, Clone)]
pub struct BiometricSnapshot {
    /// Heart rate in beats per minute.
    pub heart_rate_bpm: f64,
    /// RMSSD of the R-R intervals in milliseconds.
    pub rmssd_ms: f64,
    /// Stress on 0–100; above 70 lowers the amplitude, below 30 raises it.
    pub stress_index: f64,
    /// Coherence on 0–1 (not the 0–100 `coherence_score` of the HRV analysis); sets the modulation depth.
    pub coherence_score: f64,
    /// Alpha-band power (the default 0.3 is a fraction of total power); not read by
    /// [`BiometricToAudioMapper::map`].
    pub alpha_power: f64,
    /// Individual alpha frequency in Hz; the beat frequency follows it in the deep-relaxation, relaxed,
    /// mild-stress and recovery states (moderate and high stress use a fixed 6 Hz).
    pub iaf_hz: f64,
    /// Autonomic state classified from the HRV; selects the beat-frequency rule.
    pub hrv_state: HRVState,
}

impl Default for BiometricSnapshot {
    fn default() -> Self {
        Self {
            heart_rate_bpm: 72.0,
            rmssd_ms: 40.0,
            stress_index: 50.0,
            coherence_score: 0.5,
            alpha_power: 0.3,
            iaf_hz: 10.0,
            hrv_state: HRVState::Balanced,
        }
    }
}

/// Entrainment audio parameters produced by the mapper, or used as its base.
#[derive(Debug, Clone)]
pub struct AudioParams {
    /// Beat (entrainment) frequency in Hz.
    pub beat_frequency_hz: f64,
    /// Carrier frequency in Hz.
    pub carrier_frequency_hz: f64,
    /// Output amplitude on 0–1; the mapper keeps it within 0.3–0.9 when it changes it.
    pub amplitude: f64,
    /// Modulation depth on 0–1; the mapper keeps it within 0.3–1.
    pub modulation_depth: f64,
}

impl Default for AudioParams {
    fn default() -> Self {
        Self {
            beat_frequency_hz: 10.0,
            carrier_frequency_hz: 200.0,
            amplitude: 0.7,
            modulation_depth: 1.0,
        }
    }
}

/// Maps a biometric snapshot to entrainment audio parameters around a base parameter set.
pub struct BiometricToAudioMapper {
    base_params: AudioParams,
}

impl BiometricToAudioMapper {
    /// Build a mapper whose balanced-state output and fallbacks come from `base_params`.
    pub fn new(base_params: AudioParams) -> Self {
        Self { base_params }
    }

    /// Map biometric state to audio parameters.
    ///
    /// Beat frequency: IAF for relaxation states, shifted for stress.
    /// Amplitude: reduced under high stress (comfort), boosted for deep relaxation.
    /// Carrier: stays near 200 Hz unless IAF is very low (then 150 Hz for theta work).
    pub fn map(&self, bio: &BiometricSnapshot) -> AudioParams {
        let beat_freq = match bio.hrv_state {
            HRVState::DeepRelaxation => bio.iaf_hz.clamp(4.0, 8.0), // theta
            HRVState::Relaxed => bio.iaf_hz.clamp(8.0, 13.0),       // alpha
            HRVState::Balanced => self.base_params.beat_frequency_hz,
            HRVState::MildStress => (bio.iaf_hz - 2.0).clamp(6.0, 10.0),
            HRVState::ModerateStress | HRVState::HighStress => 6.0, // theta for calming
            HRVState::Recovery => bio.iaf_hz.clamp(8.0, 12.0),
            HRVState::Unknown => self.base_params.beat_frequency_hz,
        };

        let amplitude = if bio.stress_index > 70.0 {
            (self.base_params.amplitude * 0.8).clamp(0.3, 0.9)
        } else if bio.stress_index < 30.0 {
            (self.base_params.amplitude * 1.1).clamp(0.3, 0.9)
        } else {
            self.base_params.amplitude
        };

        let carrier = if beat_freq < 6.0 {
            150.0
        } else {
            self.base_params.carrier_frequency_hz
        };

        // Modulation depth: higher coherence → deeper modulation
        let mod_depth = (0.5 + 0.5 * bio.coherence_score).clamp(0.3, 1.0);

        AudioParams {
            beat_frequency_hz: beat_freq,
            carrier_frequency_hz: carrier,
            amplitude,
            modulation_depth: mod_depth,
        }
    }
}

impl Default for BiometricToAudioMapper {
    fn default() -> Self {
        Self::new(AudioParams::default())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_default_mapping_balanced() {
        let mapper = BiometricToAudioMapper::default();
        let bio = BiometricSnapshot::default();
        let params = mapper.map(&bio);
        assert!((params.beat_frequency_hz - 10.0).abs() < 1e-10);
        assert!((params.carrier_frequency_hz - 200.0).abs() < 1e-10);
    }

    #[test]
    fn test_deep_relaxation_goes_theta() {
        let mapper = BiometricToAudioMapper::default();
        let bio = BiometricSnapshot {
            hrv_state: HRVState::DeepRelaxation,
            iaf_hz: 10.0,
            ..Default::default()
        };
        let params = mapper.map(&bio);
        assert!(params.beat_frequency_hz >= 4.0 && params.beat_frequency_hz <= 8.0);
    }

    #[test]
    fn test_high_stress_reduces_amplitude() {
        let mapper = BiometricToAudioMapper::default();
        let bio = BiometricSnapshot {
            stress_index: 85.0,
            ..Default::default()
        };
        let params = mapper.map(&bio);
        assert!(params.amplitude < 0.7);
    }

    #[test]
    fn test_high_stress_uses_theta() {
        let mapper = BiometricToAudioMapper::default();
        let bio = BiometricSnapshot {
            hrv_state: HRVState::HighStress,
            ..Default::default()
        };
        let params = mapper.map(&bio);
        assert!((params.beat_frequency_hz - 6.0).abs() < 1e-10);
    }

    #[test]
    fn test_low_beat_freq_lowers_carrier() {
        let mapper = BiometricToAudioMapper::default();
        let bio = BiometricSnapshot {
            hrv_state: HRVState::DeepRelaxation,
            iaf_hz: 4.5,
            ..Default::default()
        };
        let params = mapper.map(&bio);
        assert!((params.carrier_frequency_hz - 150.0).abs() < 1e-10);
    }

    #[test]
    fn test_coherence_affects_modulation() {
        let mapper = BiometricToAudioMapper::default();
        let low_coh = BiometricSnapshot {
            coherence_score: 0.1,
            ..Default::default()
        };
        let high_coh = BiometricSnapshot {
            coherence_score: 0.9,
            ..Default::default()
        };
        let p_low = mapper.map(&low_coh);
        let p_high = mapper.map(&high_coh);
        assert!(p_high.modulation_depth > p_low.modulation_depth);
    }

    #[test]
    fn test_low_stress_boosts_amplitude() {
        let mapper = BiometricToAudioMapper::default();
        let bio = BiometricSnapshot {
            stress_index: 20.0,
            ..Default::default()
        };
        let params = mapper.map(&bio);
        assert!(params.amplitude > 0.7);
    }
}
