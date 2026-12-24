// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Local LLM Engine (Arcane Sapience)

//! Compatibility facade for a future local ONNX language-model runtime.
//!
//! [`ArcaneSapienceEngine`] attempts to open an ONNX session when the supplied
//! path exists, but [`ArcaneSapienceEngine::generate_response`] currently
//! returns deterministic formatted text and never tokenizes input or executes
//! the session. It must not be represented as model inference.
//!
//! Sessions are built on the process-wide ONNX Runtime environment from
//! `fluctara_onnx`, which the audio engine shares. A missing path, an
//! environment or builder failure, or a model-load error produces the fallback
//! mode rather than an error. Inputs are interpolated into returned strings
//! without semantic, factual, medical, or privacy validation.

// This crate measures zero undocumented public items, so the ratchet becomes a
// denial here: a scope that reaches zero closes permanently rather than staying
// a figure someone has to re-check. The surface is small enough that keeping it
// closed costs nothing, and the facade below is exactly the kind of code where
// an undocumented item would be read as working inference.
#![deny(missing_docs)]

use ort::session::Session;
use std::path::Path;

/// Facade holding an optional ONNX session and the path it was asked to load.
///
/// The session is `None` whenever the path was absent, no session could be
/// built, or the model failed to commit, and all of those reach this state
/// without an error being reported.
/// A held session is not evidence that inference happens: nothing tokenizes
/// input or runs the session today, so the two states differ only in which
/// deterministic string [`ArcaneSapienceEngine::generate_response`] returns.
pub struct ArcaneSapienceEngine {
    session: Option<Session>,
    _model_path: String,
}

impl ArcaneSapienceEngine {
    /// Create the compatibility facade and attempt to load `model_path`.
    ///
    /// A missing path, an ONNX Runtime environment or session builder that cannot
    /// be created, or a failed model commit selects fallback mode.
    pub fn new(model_path: &str) -> Self {
        let session = if Path::new(model_path).exists() {
            fluctara_onnx::environment()
                .ok()
                .and_then(|environment| Session::builder(environment).ok())
                .and_then(|mut builder| builder.commit_from_file(model_path).ok())
        } else {
            None
        };

        Self {
            session,
            _model_path: model_path.to_string(),
        }
    }

    /// Return a deterministic acknowledgement or fallback string.
    ///
    /// This method does not perform model inference. The system prompt is
    /// currently ignored; the other strings are included verbatim in the
    /// response and therefore may contain sensitive data.
    pub fn generate_response(
        &self,
        _system_prompt: &str,
        user_message: &str,
        biometric_context: &str,
    ) -> String {
        let Some(ref _session) = self.session else {
            // Fallback if no local ONNX model is found
            return format!(
                "[Fallback] Processing context: {}. Received: {}",
                biometric_context, user_message
            );
        };

        // In a full implementation, this would involve tokenizing the input strings,
        // passing the tensor to the ONNX session, and detokenizing the output tensor.
        // For this bridge integration, we simulate the inference pass.

        format!(
            "[Arcane Sapience] Acknowledged: {}. Biometrics: {}",
            user_message, biometric_context
        )
    }
}

#[cfg(test)]
mod tests {
    use super::ArcaneSapienceEngine;
    use fluctara_audio::{GenerativeConfig, GenerativeEngine};

    /// A committed ONNX graph; the facade loads it but never runs it.
    fn model() -> String {
        format!(
            "{}/../../../tests/fixtures/generative/tile_tanh.onnx",
            env!("CARGO_MANIFEST_DIR")
        )
    }

    #[test]
    fn missing_model_selects_the_fallback_reply() {
        let engine = ArcaneSapienceEngine::new("missing-model.onnx");
        assert_eq!(
            engine.generate_response("system", "hello", "hr 60"),
            "[Fallback] Processing context: hr 60. Received: hello"
        );
    }

    #[test]
    fn unreadable_model_selects_the_fallback_reply() {
        let path = format!("{}/Cargo.toml", env!("CARGO_MANIFEST_DIR"));
        let engine = ArcaneSapienceEngine::new(&path);
        assert!(
            engine
                .generate_response("", "hello", "")
                .starts_with("[Fallback]")
        );
    }

    #[test]
    fn audio_and_language_engines_share_one_onnx_environment() {
        // ort allows one environment per process; both engines load their model
        // only because they build sessions on the same shared environment.
        let mut audio = GenerativeEngine::new(GenerativeConfig {
            model_path: model(),
            latent_dim: 16,
            sample_rate: 8_000,
        });
        let language = ArcaneSapienceEngine::new(&model());
        #[cfg(target_arch = "x86_64")]
        if !std::is_x86_feature_detected!("avx2") {
            assert_eq!(
                audio.generate(vec![0.25; 16]).unwrap_err(),
                "Generative model is unavailable"
            );
            assert_eq!(
                language.generate_response("system", "hello", "hr 60"),
                "[Fallback] Processing context: hr 60. Received: hello"
            );
            return;
        }
        assert!(audio.generate(vec![0.25; 16]).is_ok());
        assert_eq!(
            language.generate_response("system", "hello", "hr 60"),
            "[Arcane Sapience] Acknowledged: hello. Biometrics: hr 60"
        );
    }
}
