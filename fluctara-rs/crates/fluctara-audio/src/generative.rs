// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Generative AI Soundscapes

use ort::session::Session;
use ort::value::Value;
use serde::{Deserialize, Serialize};
use std::path::Path;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GenerativeConfig {
    pub model_path: String,
    pub latent_dim: usize,
    pub sample_rate: u32,
}

pub struct GenerativeEngine {
    session: Option<Session>,
    config: GenerativeConfig,
}

impl GenerativeEngine {
    pub fn new(config: GenerativeConfig) -> Self {
        let session = if Path::new(&config.model_path).exists() {
            Session::builder()
                .unwrap()
                .commit_from_file(&config.model_path)
                .ok()
        } else {
            None
        };

        Self { session, config }
    }

    /// Generate audio block conditioned by a latent vector.
    pub fn generate(&mut self, latent: Vec<f32>) -> Vec<f32> {
        let Some(ref mut session) = self.session else {
            return vec![0.0; 1024];
        };

        let input_value = Value::from_array((vec![1, self.config.latent_dim], latent)).unwrap();
        let outputs = session.run(vec![("input", input_value)]).unwrap();
        let output_tensor = outputs["output"].try_extract_tensor::<f32>().unwrap();

        output_tensor.1.to_vec()
    }

    /// Condition latent space based on entrainment frequencies.
    pub fn create_latent(&self, carrier_hz: f64, beat_hz: f64, phase: f64) -> Vec<f32> {
        let mut latent = vec![0.0f32; self.config.latent_dim];
        for (i, sample) in latent.iter_mut().enumerate() {
            let freq = if i % 2 == 0 { carrier_hz } else { beat_hz };
            *sample = (freq * (i + 1) as f64 * phase).sin() as f32;
        }
        latent
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_latent_creation() {
        let cfg = GenerativeConfig {
            model_path: "missing.onnx".to_string(),
            latent_dim: 16,
            sample_rate: 44100,
        };
        let engine = GenerativeEngine::new(cfg);
        let latent = engine.create_latent(400.0, 10.0, 0.5);
        assert_eq!(latent.len(), 16);
        // Verify deterministic mapping
        let latent2 = engine.create_latent(400.0, 10.0, 0.5);
        assert_eq!(latent, latent2);
    }

    #[test]
    fn test_fallback_without_model() {
        let cfg = GenerativeConfig {
            model_path: "non_existent.onnx".to_string(),
            latent_dim: 128,
            sample_rate: 44100,
        };
        let mut engine = GenerativeEngine::new(cfg);
        let samples = engine.generate(vec![0.0; 128]);
        assert_eq!(samples.len(), 1024);
        assert!(samples.iter().all(|&s| s == 0.0));
    }
}
