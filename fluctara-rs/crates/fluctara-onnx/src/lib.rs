// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Process-Wide ONNX Runtime Environment & Weight Integrity

//! The one ONNX Runtime environment every Fluctara crate builds sessions on,
//! paired with fail-closed SHA-256 weight verification for biosignal inference.
//!
//! `ort` 2.0.0-rc.15 requires an [`Environment`] for every session builder and
//! allows one environment per process: a second `ort::init().build()` fails even
//! after the first was dropped, and `ort` has no public accessor for the active
//! one. A crate that built its own environment would therefore lose every session
//! after the first engine in a process — the Python extension loads the audio and
//! language-model engines together and may create several of each. [`environment`]
//! builds the environment once and returns the same one to every caller.
//!
//! [`verify_model_sha256`] and [`load_verified_session`] refuse missing, non-regular,
//! oversized, or SHA-256-tampered model weights before handing any bytes to ONNX
//! Runtime, and [`BiosignalRuntimeBackend`] explicitly distinguishes verified ONNX
//! inference from deterministic rule-based DSP fallback (e.g., causal `SleepCueGate`).
//!
//! Only the crates that run ONNX models depend on this crate, so `ort` stays out
//! of every other crate's dependency graph.

#![deny(missing_docs)]
#![forbid(unsafe_code)]

use std::fs::File;
use std::io::Read;
use std::path::Path;
use std::sync::OnceLock;

use ort::environment::Environment;
use ort::session::Session;
use sha2::{Digest, Sha256};
use thiserror::Error;

/// Maximum admitted ONNX model file size in bytes (`512 MiB`) for bounded verification reads.
pub const MAX_ONNX_MODEL_BYTES: u64 = 512 * 1024 * 1024;

static ENVIRONMENT: OnceLock<Result<Environment, String>> = OnceLock::new();

/// Execution backend selected for deterministic biosignal inference.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BiosignalRuntimeBackend {
    /// Verified SHA-256 ONNX model loaded on the process-wide ONNX Runtime environment.
    OnnxVerified,
    /// Deterministic rule-based causal DSP fallback when no verified ONNX model is loaded.
    RuleBasedFallback,
}

impl BiosignalRuntimeBackend {
    /// Stable snake_case backend identifier.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::OnnxVerified => "onnx_verified",
            Self::RuleBasedFallback => "rule_based_fallback",
        }
    }
}

/// Fail-closed integrity and loading errors for ONNX model weights.
#[derive(Debug, Error)]
pub enum OnnxIntegrityError {
    /// Expected SHA-256 digest was not a valid 64-character lowercase/uppercase hex string.
    #[error("expected_sha256_hex must be exactly 64 hexadecimal characters")]
    InvalidExpectedDigest,
    /// Model path could not be inspected or opened.
    #[error("failed to read ONNX model file: {0}")]
    Io(#[from] std::io::Error),
    /// Model path was not a regular file (e.g. directory or special device).
    #[error("ONNX model path is not a regular file")]
    NotRegularFile,
    /// Model file was empty or exceeded [`MAX_ONNX_MODEL_BYTES`].
    #[error("ONNX model size {actual} bytes outside admitted bounds 1..={max}")]
    SizeOutOfBounds {
        /// Observed byte length.
        actual: u64,
        /// Maximum admitted byte length.
        max: u64,
    },
    /// Computed SHA-256 digest did not match the pinned expected digest.
    #[error("ONNX model SHA-256 mismatch: expected {expected}, computed {actual}")]
    DigestMismatch {
        /// Normalised lowercase expected hex digest.
        expected: String,
        /// Computed lowercase hex digest.
        actual: String,
    },
    /// Process-wide ONNX Runtime environment or session construction failed.
    #[error("ONNX Runtime error: {0}")]
    Runtime(String),
}

/// Return the process ONNX Runtime environment, building it on first use.
///
/// # Errors
///
/// Refuses x86-64 hosts without AVX2 before entering the bundled runtime.
/// Caches the refusal or initialisation error for subsequent callers.
pub fn environment() -> Result<&'static Environment, String> {
    ENVIRONMENT
        .get_or_init(|| {
            // The bundled ONNX NodeProto constructor uses AVX2 even when parsing a graph.
            #[cfg(target_arch = "x86_64")]
            if !std::is_x86_feature_detected!("avx2") {
                return Err("ONNX Runtime requires AVX2 on x86-64".to_owned());
            }
            ort::init().build().map_err(|error| error.to_string())
        })
        .as_ref()
        .map_err(Clone::clone)
}

/// Read an ONNX model file bounded by [`MAX_ONNX_MODEL_BYTES`] and compute its lowercase SHA-256.
///
/// # Errors
/// Rejects unreadable paths, non-regular files, empty files, or files exceeding
/// [`MAX_ONNX_MODEL_BYTES`].
pub fn read_and_hash_model(path: &Path) -> Result<(Vec<u8>, String), OnnxIntegrityError> {
    let meta = std::fs::metadata(path)?;
    if !meta.is_file() {
        return Err(OnnxIntegrityError::NotRegularFile);
    }
    let len = meta.len();
    if len == 0 || len > MAX_ONNX_MODEL_BYTES {
        return Err(OnnxIntegrityError::SizeOutOfBounds {
            actual: len,
            max: MAX_ONNX_MODEL_BYTES,
        });
    }

    let mut file = File::open(path)?;
    let mut bytes = Vec::with_capacity(len as usize);
    let mut chunk = [0_u8; 65_536];
    let mut hasher = Sha256::new();
    let mut total: u64 = 0;
    loop {
        let n = file.read(&mut chunk)?;
        if n == 0 {
            break;
        }
        total = total.saturating_add(n as u64);
        if total > MAX_ONNX_MODEL_BYTES {
            return Err(OnnxIntegrityError::SizeOutOfBounds {
                actual: total,
                max: MAX_ONNX_MODEL_BYTES,
            });
        }
        hasher.update(&chunk[..n]);
        bytes.extend_from_slice(&chunk[..n]);
    }
    if bytes.is_empty() {
        return Err(OnnxIntegrityError::SizeOutOfBounds {
            actual: 0,
            max: MAX_ONNX_MODEL_BYTES,
        });
    }
    let digest_hex = hex::encode(hasher.finalize());
    Ok((bytes, digest_hex))
}

/// Verify that `path` is a bounded regular file whose SHA-256 matches `expected_sha256_hex`.
///
/// # Errors
/// Returns [`OnnxIntegrityError::InvalidExpectedDigest`] on malformed hex, or
/// [`OnnxIntegrityError::DigestMismatch`] on any single-byte tamper.
pub fn verify_model_sha256(
    path: &Path,
    expected_sha256_hex: &str,
) -> Result<String, OnnxIntegrityError> {
    let expected = normalise_sha256_hex(expected_sha256_hex)?;
    let (_bytes, actual) = read_and_hash_model(path)?;
    if !constant_time_eq_ascii(actual.as_bytes(), expected.as_bytes()) {
        return Err(OnnxIntegrityError::DigestMismatch { expected, actual });
    }
    Ok(actual)
}

/// Verify SHA-256 integrity of `path` and construct a deterministic ONNX Runtime [`Session`]
/// strictly from the verified in-memory bytes (eliminating TOCTOU races between hash and load).
///
/// # Errors
/// Fails closed before calling ONNX Runtime if the digest mismatches or the file is invalid,
/// or returns [`OnnxIntegrityError::Runtime`] if session construction fails.
pub fn load_verified_session(
    path: &Path,
    expected_sha256_hex: &str,
) -> Result<Session, OnnxIntegrityError> {
    let expected = normalise_sha256_hex(expected_sha256_hex)?;
    let (bytes, actual) = read_and_hash_model(path)?;
    if !constant_time_eq_ascii(actual.as_bytes(), expected.as_bytes()) {
        return Err(OnnxIntegrityError::DigestMismatch { expected, actual });
    }
    validate_onnx_model_proto_wire(&bytes)?;
    let env = environment().map_err(OnnxIntegrityError::Runtime)?;
    let builder = Session::builder(env).map_err(|e| OnnxIntegrityError::Runtime(e.to_string()))?;
    let mut builder = builder
        .with_intra_threads(1)
        .map_err(|e| OnnxIntegrityError::Runtime(e.to_string()))?;
    builder
        .commit_from_memory(&bytes)
        .map_err(|e| OnnxIntegrityError::Runtime(e.to_string()))
}

/// Resolve the deterministic biosignal inference backend fail-closed.
///
/// - When `model_path` is `None`, selects [`BiosignalRuntimeBackend::RuleBasedFallback`] (no ONNX
///   weights required).
/// - When `model_path` is `Some(path)`, `expected_sha256_hex` **must** be supplied and match the
///   file's SHA-256 digest, AND the verified bytes must construct a valid ONNX Runtime [`Session`]
///   via [`load_verified_session`]. Any missing digest, tamper, malformed ONNX payload, or runtime
///   load failure returns `Err(...)` rather than silently falling back.
///
/// # Errors
/// Returns [`OnnxIntegrityError::InvalidExpectedDigest`] when a model path is provided without a
/// valid 64-hex-character SHA-256 digest, [`OnnxIntegrityError::DigestMismatch`] / IO errors on
/// verification failure, or [`OnnxIntegrityError::Runtime`] when the verified bytes are not a valid
/// ONNX model or cannot be loaded into ONNX Runtime.
pub fn resolve_biosignal_backend(
    model_path: Option<&Path>,
    expected_sha256_hex: Option<&str>,
) -> Result<BiosignalRuntimeBackend, OnnxIntegrityError> {
    let Some(path) = model_path else {
        return Ok(BiosignalRuntimeBackend::RuleBasedFallback);
    };
    let expected = expected_sha256_hex.ok_or(OnnxIntegrityError::InvalidExpectedDigest)?;
    let _session = load_verified_session(path, expected)?;
    Ok(BiosignalRuntimeBackend::OnnxVerified)
}

fn read_protobuf_varint(bytes: &[u8], pos: &mut usize) -> Result<u64, OnnxIntegrityError> {
    let mut val = 0_u64;
    let mut shift = 0_u32;
    while *pos < bytes.len() {
        let b = bytes[*pos];
        *pos += 1;
        val |= u64::from(b & 0x7f) << shift;
        if (b & 0x80) == 0 {
            return Ok(val);
        }
        shift += 7;
        if shift >= 64 {
            return Err(OnnxIntegrityError::Runtime(
                "invalid ONNX ModelProto: varint overflow".into(),
            ));
        }
    }
    Err(OnnxIntegrityError::Runtime(
        "invalid ONNX ModelProto: truncated varint".into(),
    ))
}

fn validate_protobuf_message_wire(bytes: &[u8]) -> Result<(), OnnxIntegrityError> {
    let mut pos = 0_usize;
    while pos < bytes.len() {
        let tag = read_protobuf_varint(bytes, &mut pos)?;
        let field_no = tag >> 3;
        let wire_type = tag & 0x07;
        if field_no == 0 {
            return Err(OnnxIntegrityError::Runtime(
                "invalid ONNX ModelProto: zero field number".into(),
            ));
        }
        match wire_type {
            0 => {
                let _ = read_protobuf_varint(bytes, &mut pos)?;
            }
            1 => {
                if bytes.len() - pos < 8 {
                    return Err(OnnxIntegrityError::Runtime(
                        "invalid ONNX ModelProto: truncated 64-bit field".into(),
                    ));
                }
                pos += 8;
            }
            2 => {
                let len =
                    usize::try_from(read_protobuf_varint(bytes, &mut pos)?).map_err(|_| {
                        OnnxIntegrityError::Runtime(
                            "invalid ONNX ModelProto: length overflow".into(),
                        )
                    })?;
                if bytes.len() - pos < len {
                    return Err(OnnxIntegrityError::Runtime(
                        "invalid ONNX ModelProto: truncated length-delimited field".into(),
                    ));
                }
                pos += len;
            }
            5 => {
                if bytes.len() - pos < 4 {
                    return Err(OnnxIntegrityError::Runtime(
                        "invalid ONNX ModelProto: truncated 32-bit field".into(),
                    ));
                }
                pos += 4;
            }
            _ => {
                return Err(OnnxIntegrityError::Runtime(format!(
                    "invalid ONNX ModelProto: unsupported protobuf wire type {wire_type}"
                )));
            }
        }
    }
    Ok(())
}

/// Fail-closed structural check confirming `bytes` is a well-formed ONNX `ModelProto` protobuf
/// carrying a valid `ir_version` (field 1) and well-formed non-empty `graph` (field 7).
fn validate_onnx_model_proto_wire(bytes: &[u8]) -> Result<(), OnnxIntegrityError> {
    if bytes.is_empty() {
        return Err(OnnxIntegrityError::Runtime(
            "invalid ONNX ModelProto: empty payload".into(),
        ));
    }
    let mut pos = 0_usize;
    let mut has_ir_version = false;
    let mut has_graph = false;
    while pos < bytes.len() {
        let tag = read_protobuf_varint(bytes, &mut pos)?;
        let field_no = tag >> 3;
        let wire_type = tag & 0x07;
        if field_no == 0 {
            return Err(OnnxIntegrityError::Runtime(
                "invalid ONNX ModelProto: zero field number".into(),
            ));
        }
        match wire_type {
            0 => {
                let v = read_protobuf_varint(bytes, &mut pos)?;
                if field_no == 1 {
                    if !(1..=32).contains(&v) {
                        return Err(OnnxIntegrityError::Runtime(format!(
                            "invalid ONNX ModelProto: unsupported ir_version {v}"
                        )));
                    }
                    has_ir_version = true;
                }
            }
            1 => {
                if bytes.len() - pos < 8 {
                    return Err(OnnxIntegrityError::Runtime(
                        "invalid ONNX ModelProto: truncated 64-bit field".into(),
                    ));
                }
                pos += 8;
            }
            2 => {
                let len =
                    usize::try_from(read_protobuf_varint(bytes, &mut pos)?).map_err(|_| {
                        OnnxIntegrityError::Runtime(
                            "invalid ONNX ModelProto: length overflow".into(),
                        )
                    })?;
                if bytes.len() - pos < len {
                    return Err(OnnxIntegrityError::Runtime(
                        "invalid ONNX ModelProto: truncated length-delimited field".into(),
                    ));
                }
                let slice = &bytes[pos..pos + len];
                if field_no == 7 && !slice.is_empty() {
                    validate_protobuf_message_wire(slice)?;
                    has_graph = true;
                }
                pos += len;
            }
            5 => {
                if bytes.len() - pos < 4 {
                    return Err(OnnxIntegrityError::Runtime(
                        "invalid ONNX ModelProto: truncated 32-bit field".into(),
                    ));
                }
                pos += 4;
            }
            _ => {
                return Err(OnnxIntegrityError::Runtime(format!(
                    "invalid ONNX ModelProto: unsupported protobuf wire type {wire_type}"
                )));
            }
        }
    }
    if !has_ir_version || !has_graph {
        return Err(OnnxIntegrityError::Runtime(
            "invalid ONNX ModelProto: missing required ir_version or graph".into(),
        ));
    }
    Ok(())
}

fn normalise_sha256_hex(input: &str) -> Result<String, OnnxIntegrityError> {
    let trimmed = input.trim();
    if trimmed.len() != 64 || !trimmed.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err(OnnxIntegrityError::InvalidExpectedDigest);
    }
    Ok(trimmed.to_ascii_lowercase())
}

fn constant_time_eq_ascii(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    let mut diff = 0_u8;
    for (&x, &y) in a.iter().zip(b.iter()) {
        diff |= x ^ y;
    }
    diff == 0
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    #[test]
    fn every_caller_receives_the_one_process_environment() {
        #[cfg(target_arch = "x86_64")]
        if !std::is_x86_feature_detected!("avx2") {
            for _ in 0..2 {
                assert_eq!(
                    environment().err().as_deref(),
                    Some("ONNX Runtime requires AVX2 on x86-64")
                );
            }
            return;
        }
        let first = environment().expect("the ONNX Runtime environment builds");
        let second = environment().expect("the environment is returned again");
        assert!(std::ptr::eq(first, second));
        let Err(refused) = ort::init().build() else {
            panic!("ort accepted a second environment in the process");
        };
        assert!(
            refused.to_string().contains("only one environment"),
            "{refused}"
        );
        Session::builder(first).expect("sessions build on the shared environment");
    }

    #[test]
    fn verify_model_sha256_accepts_exact_digest_and_refuses_single_byte_tamper() {
        let dir =
            std::env::temp_dir().join(format!("fluctara_onnx_sha_test_{}", std::process::id()));
        std::fs::create_dir_all(&dir).expect("mkdir");
        let model_path = dir.join("dummy.onnx");
        let payload = b"FLUCTARA-SYNTHETIC-ONNX-INTEGRITY-FIXTURE-V1";
        {
            let mut f = File::create(&model_path).expect("create");
            f.write_all(payload).expect("write");
        }
        let expected = hex::encode(Sha256::digest(payload));
        let verified = verify_model_sha256(&model_path, &expected).expect("exact digest matches");
        assert_eq!(verified, expected);

        // Flip 1 byte in file -> must fail closed with DigestMismatch!
        let mut tampered = payload.to_vec();
        tampered[0] ^= 0x01;
        {
            let mut f = File::create(&model_path).expect("overwrite");
            f.write_all(&tampered).expect("write tampered");
        }
        let err = load_verified_session(&model_path, &expected)
            .expect_err("1-byte tampered model must be refused before ONNX Runtime");
        assert!(matches!(err, OnnxIntegrityError::DigestMismatch { .. }));

        // Malformed hex digest -> InvalidExpectedDigest.
        let bad_hex = verify_model_sha256(&model_path, "not-a-sha256")
            .expect_err("malformed hex must be refused");
        assert!(matches!(bad_hex, OnnxIntegrityError::InvalidExpectedDigest));

        // Valid SHA-256 on non-ONNX ASCII bytes MUST be refused by load_verified_session AND
        // resolve_biosignal_backend (never silently accepts bogus bytes or falls back!).
        {
            let mut f = File::create(&model_path).expect("restore ascii");
            f.write_all(payload).expect("write ascii");
        }
        let non_onnx_err = resolve_biosignal_backend(Some(&model_path), Some(&expected))
            .expect_err("non-ONNX payload with matching SHA-256 must be refused");
        assert!(matches!(non_onnx_err, OnnxIntegrityError::Runtime(_)));

        // None model path explicitly selects deterministic rule-based fallback.
        assert_eq!(
            resolve_biosignal_backend(None, None).expect("none -> fallback"),
            BiosignalRuntimeBackend::RuleBasedFallback
        );

        let _ = std::fs::remove_dir_all(&dir);
    }

    fn minimal_valid_onnx_identity_model() -> Vec<u8> {
        fn push_field_bytes(buf: &mut Vec<u8>, tag: u8, payload: &[u8]) {
            buf.push(tag);
            buf.push(payload.len() as u8);
            buf.extend_from_slice(payload);
        }
        fn value_info(name: &[u8]) -> Vec<u8> {
            let dim = vec![0x08, 0x01]; // dim_value = 1
            let mut shape = Vec::new();
            push_field_bytes(&mut shape, 0x0a, &dim);
            let mut tensor = vec![0x08, 0x01]; // elem_type = FLOAT (1)
            push_field_bytes(&mut tensor, 0x12, &shape);
            let mut type_proto = Vec::new();
            push_field_bytes(&mut type_proto, 0x0a, &tensor);
            let mut vi = Vec::new();
            push_field_bytes(&mut vi, 0x0a, name);
            push_field_bytes(&mut vi, 0x12, &type_proto);
            vi
        }
        let mut node = Vec::new();
        push_field_bytes(&mut node, 0x0a, b"x");
        push_field_bytes(&mut node, 0x12, b"y");
        push_field_bytes(&mut node, 0x22, b"Identity");
        let mut graph = Vec::new();
        push_field_bytes(&mut graph, 0x0a, &node);
        push_field_bytes(&mut graph, 0x12, b"id");
        push_field_bytes(&mut graph, 0x5a, &value_info(b"x"));
        push_field_bytes(&mut graph, 0x62, &value_info(b"y"));
        let opset = vec![0x10, 0x0d]; // version = 13
        let mut model = vec![0x08, 0x07]; // ir_version = 7
        push_field_bytes(&mut model, 0x3a, &graph);
        push_field_bytes(&mut model, 0x42, &opset);
        model
    }

    #[test]
    fn validate_onnx_wire_refuses_unsupported_ir_version_and_missing_graph() {
        let dir =
            std::env::temp_dir().join(format!("fluctara_onnx_wire_test_{}", std::process::id()));
        std::fs::create_dir_all(&dir).expect("mkdir");

        // 1. Unsupported ir_version = 99 with a valid graph payload -> refused before ORT.
        let mut bad_ir = minimal_valid_onnx_identity_model();
        bad_ir[1] = 99;
        let bad_ir_path = dir.join("bad_ir.onnx");
        std::fs::write(&bad_ir_path, &bad_ir).expect("write bad_ir");
        let bad_ir_digest = hex::encode(Sha256::digest(&bad_ir));
        let err_ir = resolve_biosignal_backend(Some(&bad_ir_path), Some(&bad_ir_digest))
            .expect_err("ir_version=99 must be refused");
        assert!(
            matches!(err_ir, OnnxIntegrityError::Runtime(ref msg) if msg.contains("ir_version")),
            "expected ir_version refusal, got {err_ir:?}"
        );

        // 2. Well-formed protobuf carrying ir_version = 7 but missing graph (field 7) -> refused before ORT.
        let no_graph = vec![0x08, 0x07, 0x12, 0x04, b't', b'e', b's', b't'];
        let no_graph_path = dir.join("no_graph.onnx");
        std::fs::write(&no_graph_path, &no_graph).expect("write no_graph");
        let no_graph_digest = hex::encode(Sha256::digest(&no_graph));
        let err_graph = resolve_biosignal_backend(Some(&no_graph_path), Some(&no_graph_digest))
            .expect_err("protobuf without graph field must be refused");
        assert!(
            matches!(err_graph, OnnxIntegrityError::Runtime(ref msg) if msg.contains("graph")),
            "expected missing-graph refusal, got {err_graph:?}"
        );

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn resolve_biosignal_backend_loads_real_verified_onnx_identity_model() {
        let dir =
            std::env::temp_dir().join(format!("fluctara_onnx_id_test_{}", std::process::id()));
        std::fs::create_dir_all(&dir).expect("mkdir");
        let model_path = dir.join("identity.onnx");
        let bytes = minimal_valid_onnx_identity_model();
        {
            let mut f = File::create(&model_path).expect("create");
            f.write_all(&bytes).expect("write");
        }
        let digest = hex::encode(Sha256::digest(&bytes));
        let result = resolve_biosignal_backend(Some(&model_path), Some(&digest));
        let _ = std::fs::remove_dir_all(&dir);
        #[cfg(target_arch = "x86_64")]
        if !std::is_x86_feature_detected!("avx2") {
            assert!(
                matches!(result, Err(OnnxIntegrityError::Runtime(message)) if message.contains("AVX2"))
            );
            return;
        }
        assert_eq!(
            result.expect("valid verified model loads"),
            BiosignalRuntimeBackend::OnnxVerified
        );
    }
}
