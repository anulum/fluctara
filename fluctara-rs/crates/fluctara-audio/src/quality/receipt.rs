// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Audio Quality Receipts

//! Canonical report receipts and integrity verification.

use sha2::{Digest, Sha256};

use super::contracts::{QUALITY_ALGORITHM, QUALITY_REPORT_SCHEMA, QualityReport};

fn sha256_hex(bytes: &[u8]) -> String {
    hex::encode(Sha256::digest(bytes))
}

pub(super) fn quality_report_payload(report: &QualityReport) -> Result<Vec<u8>, String> {
    let mut canonical = serde_json::to_value(report)
        .map_err(|error| format!("receipt serialization failed: {error}"))?;
    if let serde_json::Value::Object(fields) = &mut canonical {
        fields.remove("receipt_sha256");
    }
    fn canonicalize(value: &mut serde_json::Value) {
        match value {
            serde_json::Value::Number(number) if number.is_f64() => {
                if let Some(number) = number.as_f64() {
                    *value = serde_json::Value::String(format!("{number:.9}"));
                }
            }
            serde_json::Value::Array(values) => values.iter_mut().for_each(canonicalize),
            serde_json::Value::Object(values) => values.values_mut().for_each(canonicalize),
            _ => {}
        }
    }
    canonicalize(&mut canonical);
    serde_json::to_vec(&canonical)
        .map_err(|error| format!("canonical receipt serialization failed: {error}"))
}

pub(super) fn quality_report_digest(report: &QualityReport) -> Result<String, String> {
    Ok(sha256_hex(&quality_report_payload(report)?))
}

/// Check supported identifiers, pass/violation consistency and the canonical digest.
///
/// Floating-point report fields are formatted to nine decimal places before
/// hashing, so smaller changes can share a digest. This is a consistency check,
/// not a signed attestation: a caller able to replace a report can recompute it.
pub fn verify_quality_report(report: &QualityReport) -> bool {
    report.schema_version == QUALITY_REPORT_SCHEMA
        && report.algorithm == QUALITY_ALGORITHM
        && report.receipt_format == "sha256-canonical-json-rust-f64-9-v1"
        && report.passed == report.violations.is_empty()
        && quality_report_digest(report).is_ok_and(|digest| digest == report.receipt_sha256)
}
