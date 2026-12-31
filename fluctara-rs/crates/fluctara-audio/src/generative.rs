// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Generative AI Soundscapes

//! ONNX model adapter for generative soundscape blocks.
//!
//! The engine runs a server-selected ONNX model whose graph takes one float
//! tensor named `input` with shape `[1, latent_dim]` and returns one float
//! tensor named `output`. It never substitutes audio: a missing or unloadable
//! model, an invalid latent, an inference failure, or output that is empty or
//! non-finite is returned as an error. Output length and sample rate are not
//! checked here; callers compare them with the duration they requested.

use ort::session::Session;
use ort::value::Value;
use serde::{Deserialize, Serialize};
use std::path::Path;

/// Model location and tensor contract of one generative engine.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GenerativeConfig {
    /// Filesystem path of the ONNX model, chosen by the server, never a client.
    pub model_path: String,
    /// Width of the `[1, latent_dim]` float input tensor.
    pub latent_dim: usize,
    /// Sample rate in hertz that callers expect the model output to use.
    pub sample_rate: u32,
}

/// One loaded ONNX session, or the record that no usable model was found.
pub struct GenerativeEngine {
    session: Option<Session>,
    config: GenerativeConfig,
}

impl GenerativeEngine {
    /// Construct an engine without an expected SHA-256 digest.
    ///
    /// Unverified ONNX model files are never loaded, so this constructor always
    /// leaves no session. Use [`GenerativeEngine::with_sha256`] to verify a
    /// model against a pinned 64-character SHA-256 hex digest before loading.
    pub fn new(config: GenerativeConfig) -> Self {
        Self::with_sha256(config, "")
    }

    /// Verify the model file against `expected_sha256` and load it once from memory.
    ///
    /// A missing, unreadable, oversized, mismatched, or malformed file, or an
    /// environment that cannot be built, leaves no session. Construction never
    /// fails. Without a session every [`generate`](Self::generate) call returns
    /// `Err("Generative model is unavailable")`.
    pub fn with_sha256(config: GenerativeConfig, expected_sha256: &str) -> Self {
        let session =
            fluctara_onnx::load_verified_session(Path::new(&config.model_path), expected_sha256)
                .ok();

        Self { session, config }
    }

    /// Run the model once on a latent vector and return its samples.
    ///
    /// # Errors
    ///
    /// Returns a message when no model is loaded, the latent contains non-finite
    /// values or does not have `latent_dim` elements, inference fails, the graph
    /// has no float `output` tensor, or that tensor is empty or non-finite.
    pub fn generate(&mut self, latent: Vec<f32>) -> Result<Vec<f32>, String> {
        let Some(ref mut session) = self.session else {
            return Err("Generative model is unavailable".to_string());
        };

        if latent.iter().any(|value| !value.is_finite()) {
            return Err("Generative input values must be finite".to_string());
        }
        // Tensor construction refuses a latent whose length differs from latent_dim.
        let input_value = Value::from_array((vec![1, self.config.latent_dim], latent))
            .map_err(|error| format!("Generative input shape is invalid: {error}"))?;
        let outputs = session
            .run(vec![("input", input_value)])
            .map_err(|error| error.to_string())?;
        let output = outputs
            .get("output")
            .ok_or("Generative output is missing")?;
        let output_tensor = output
            .try_extract_tensor::<f32>()
            .map_err(|error| error.to_string())?;
        let samples = output_tensor.1.to_vec();
        if samples.is_empty() || samples.iter().any(|value| !value.is_finite()) {
            return Err("Generative output contains no valid audio".to_string());
        }
        Ok(samples)
    }

    /// Condition latent space based on entrainment frequencies.
    /// Each element is `sin(frequency * (index + 1) * phase)`, alternating carrier
    /// and beat in hertz. `phase` is a raw conditioning scalar, not a sample
    /// timestamp or oscillator phase schedule. Values are unchecked; this
    /// deterministic mapping does not establish model training or output meaning.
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

    /// Absolute path of a committed contract fixture built by
    /// `tests/fixtures/generative_onnx_models.py`.
    fn fixture(name: &str) -> String {
        format!(
            "{}/../../../tests/fixtures/generative/{name}",
            env!("CARGO_MANIFEST_DIR")
        )
    }

    /// SHA-256 hex digest of a committed fixture file.
    fn fixture_sha256(name: &str) -> String {
        use sha2::{Digest, Sha256};
        let bytes = std::fs::read(fixture(name)).expect("committed fixture exists");
        hex::encode(Sha256::digest(&bytes))
    }

    /// Engine over one fixture graph with its verified SHA-256 digest and 16-element latent.
    fn engine(name: &str) -> GenerativeEngine {
        GenerativeEngine::with_sha256(
            GenerativeConfig {
                model_path: fixture(name),
                latent_dim: 16,
                sample_rate: 8_000,
            },
            &fixture_sha256(name),
        )
    }

    #[test]
    fn valid_model_returns_its_exact_bounded_output() {
        let mut engine = engine("tile_tanh.onnx");
        let latent = engine.create_latent(400.0, 10.0, 0.25);
        #[cfg(target_arch = "x86_64")]
        if !std::is_x86_feature_detected!("avx2") {
            assert_eq!(
                engine.generate(latent).unwrap_err(),
                "Generative model is unavailable"
            );
            return;
        }
        let expected: Vec<f32> = (0..50)
            .flat_map(|_| latent.iter().map(|value| value.tanh()))
            .collect();
        let samples = engine
            .generate(latent.clone())
            .expect("valid fixture renders");
        assert_eq!(samples.len(), 800);
        for (actual, wanted) in samples.iter().zip(&expected) {
            assert!((actual - wanted).abs() <= 1e-6, "{actual} != {wanted}");
        }
        assert!(samples.iter().any(|value| *value != 0.0));
        assert_eq!(engine.generate(latent), Ok(samples));
    }

    #[test]
    fn engines_in_one_process_share_the_onnx_environment() {
        // ort allows one environment per process, so a second engine only loads
        // its model when both build sessions on the same shared environment.
        let mut first = engine("tile_tanh.onnx");
        let mut second = engine("tile_tanh.onnx");
        let latent = vec![0.25; 16];
        #[cfg(target_arch = "x86_64")]
        if !std::is_x86_feature_detected!("avx2") {
            for session in [&mut first, &mut second] {
                assert_eq!(
                    session.generate(latent.clone()).unwrap_err(),
                    "Generative model is unavailable"
                );
            }
            return;
        }
        let samples = first
            .generate(latent.clone())
            .expect("first engine renders");
        assert_eq!(second.generate(latent), Ok(samples));
    }

    #[test]
    fn invalid_latent_is_refused_before_inference() {
        let mut engine = engine("tile_tanh.onnx");
        let mut non_finite = vec![0.0; 16];
        #[cfg(target_arch = "x86_64")]
        if !std::is_x86_feature_detected!("avx2") {
            assert_eq!(
                engine.generate(vec![f32::NAN; 16]).unwrap_err(),
                "Generative model is unavailable"
            );
            assert_eq!(
                engine.generate(vec![0.0; 15]).unwrap_err(),
                "Generative model is unavailable"
            );
            return;
        }
        non_finite[3] = f32::NAN;
        assert_eq!(
            engine.generate(non_finite),
            Err("Generative input values must be finite".to_string())
        );
        let short = engine.generate(vec![0.0; 15]).unwrap_err();
        assert!(
            short.starts_with("Generative input shape is invalid: "),
            "{short}"
        );
    }

    #[test]
    fn model_outputs_that_are_not_audio_are_refused() {
        let latent = vec![0.5; 16];
        #[cfg(target_arch = "x86_64")]
        if !std::is_x86_feature_detected!("avx2") {
            for name in [
                "log_zero.onnx",
                "empty_output.onnx",
                "renamed_output.onnx",
                "renamed_input.onnx",
                "double_output.onnx",
            ] {
                assert_eq!(
                    engine(name).generate(latent.clone()).unwrap_err(),
                    "Generative model is unavailable"
                );
            }
            return;
        }
        for name in ["log_zero.onnx", "empty_output.onnx"] {
            assert_eq!(
                engine(name).generate(latent.clone()),
                Err("Generative output contains no valid audio".to_string()),
                "{name}"
            );
        }
        assert_eq!(
            engine("renamed_output.onnx").generate(latent.clone()),
            Err("Generative output is missing".to_string())
        );
        for name in ["renamed_input.onnx", "double_output.onnx"] {
            let failure = engine(name).generate(latent.clone()).unwrap_err();
            assert!(
                !failure.is_empty() && !failure.starts_with("Generative"),
                "{name}: {failure}"
            );
        }
    }

    #[test]
    fn unreadable_model_file_leaves_no_session() {
        let path = fixture("not_a_model.onnx");
        assert!(Path::new(&path).exists());
        assert_eq!(
            engine("not_a_model.onnx").generate(vec![0.0; 16]),
            Err("Generative model is unavailable".to_string())
        );
    }

    #[test]
    fn test_missing_model_does_not_fabricate_audio() {
        let cfg = GenerativeConfig {
            model_path: "non_existent.onnx".to_string(),
            latent_dim: 128,
            sample_rate: 44100,
        };
        let mut engine = GenerativeEngine::new(cfg);
        assert_eq!(
            engine.generate(vec![0.0; 128]),
            Err("Generative model is unavailable".to_string())
        );
    }

    #[test]
    fn missing_or_wrong_digest_refuses_valid_model() {
        let mut unverified = GenerativeEngine::new(GenerativeConfig {
            model_path: fixture("tile_tanh.onnx"),
            latent_dim: 16,
            sample_rate: 8_000,
        });
        assert_eq!(
            unverified.generate(vec![0.25; 16]),
            Err("Generative model is unavailable".to_string())
        );
        for digest in [String::new(), "0".repeat(64)] {
            let mut engine = GenerativeEngine::with_sha256(
                GenerativeConfig {
                    model_path: fixture("tile_tanh.onnx"),
                    latent_dim: 16,
                    sample_rate: 8_000,
                },
                &digest,
            );
            assert_eq!(
                engine.generate(vec![0.25; 16]),
                Err("Generative model is unavailable".to_string())
            );
        }
    }

    #[test]
    fn single_byte_tampered_model_file_is_refused() {
        let genuine_digest = fixture_sha256("tile_tanh.onnx");
        let mut bytes = std::fs::read(fixture("tile_tanh.onnx")).expect("fixture bytes");
        let last = bytes.len() - 1;
        bytes[last] ^= 0x01;
        let tampered_path = std::env::temp_dir().join(format!(
            "fluctara_generative_tampered_{}.onnx",
            std::process::id()
        ));
        std::fs::write(&tampered_path, &bytes).expect("write tampered copy");
        let mut engine = GenerativeEngine::with_sha256(
            GenerativeConfig {
                model_path: tampered_path.to_string_lossy().into_owned(),
                latent_dim: 16,
                sample_rate: 8_000,
            },
            &genuine_digest,
        );
        let _ = std::fs::remove_file(&tampered_path);
        assert_eq!(
            engine.generate(vec![0.25; 16]),
            Err("Generative model is unavailable".to_string())
        );
    }
}
