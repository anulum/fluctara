// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Loopback timing qualification report

//! Canonical SHA-256-bound timing-qualification report and analysis bundle serialisation for loopback results.

use super::*;
use sha2::{Digest, Sha256};

fn sha256_hex(bytes: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(bytes);
    hex::encode(hasher.finalize())
}

fn validate_utc_iso_seconds(value: &str, field: &str) -> Result<(), LoopbackQualError> {
    let bytes = value.as_bytes();
    if bytes.len() != 20
        || bytes[4] != b'-'
        || bytes[7] != b'-'
        || bytes[10] != b'T'
        || bytes[13] != b':'
        || bytes[16] != b':'
        || bytes[19] != b'Z'
    {
        return Err(LoopbackQualError::InvalidMetadata(format!(
            "{field} must be UTC ISO-8601 YYYY-MM-DDTHH:MM:SSZ"
        )));
    }
    for &idx in &[0usize, 1, 2, 3, 5, 6, 8, 9, 11, 12, 14, 15, 17, 18] {
        if !bytes[idx].is_ascii_digit() {
            return Err(LoopbackQualError::InvalidMetadata(format!(
                "{field} must be UTC ISO-8601 YYYY-MM-DDTHH:MM:SSZ"
            )));
        }
    }
    Ok(())
}

fn nearest_rank_p95_u64(values: &[u64]) -> Option<u64> {
    if values.is_empty() {
        return None;
    }
    let mut ordered = values.to_vec();
    ordered.sort_unstable();
    let idx = (libm::ceil(0.95 * (ordered.len() as f64)) as usize).saturating_sub(1);
    Some(ordered[idx.min(ordered.len() - 1)])
}

/// Derive the canonical `exact_setup_ref` identifier for one loopback setup.
pub fn loopback_exact_setup_ref(
    output_device_label: &str,
    sample_rate_hz: u32,
    probe_kind: LoopbackProbeKind,
) -> String {
    let preimage = format!(
        "{}\0{}\0{}",
        output_device_label.trim(),
        sample_rate_hz,
        probe_kind.as_str()
    );
    let hash16 = &sha256_hex(preimage.as_bytes())[..16];
    let probe_slug = match probe_kind {
        LoopbackProbeKind::GolayPair2048 => "golay2048",
        LoopbackProbeKind::Mls2047 => "mls2047",
    };
    format!("audio.loopback:{probe_slug}:{sample_rate_hz}hz:{hash16}")
}

/// Build a canonical, SHA-256-digest-bound `fluctara.timing-qualification.v1` JSON report
/// (`phase = "loopback"`) matching Python `fluctara.timing.analysis.build_loopback_upper_bound_report`
/// byte-for-byte.
pub fn build_loopback_timing_report_json(
    result: &LoopbackQualificationResult,
    output_device_label: &str,
    observed_at_utc: &str,
    expires_at_utc: &str,
    environment_tag: &str,
) -> Result<String, LoopbackQualError> {
    let trimmed_label = output_device_label.trim();
    if trimmed_label.is_empty() || trimmed_label.len() > 64 {
        return Err(LoopbackQualError::InvalidMetadata(
            "output_device_label must be 1..=64 non-empty characters".into(),
        ));
    }
    if environment_tag.trim().is_empty() || environment_tag.len() > 128 {
        return Err(LoopbackQualError::InvalidMetadata(
            "environment_tag must be 1..=128 non-empty characters".into(),
        ));
    }
    validate_utc_iso_seconds(observed_at_utc, "observed_at_utc")?;
    validate_utc_iso_seconds(expires_at_utc, "expires_at_utc")?;
    if expires_at_utc <= observed_at_utc {
        return Err(LoopbackQualError::InvalidMetadata(
            "expires_at_utc must strictly follow observed_at_utc".into(),
        ));
    }
    if result.per_run_latencies_ms.is_empty() {
        return Err(LoopbackQualError::InvalidMetadata(
            "per_run_latencies_ms must be non-empty".into(),
        ));
    }

    let exact_setup_ref =
        loopback_exact_setup_ref(trimmed_label, result.sample_rate_hz, result.probe_kind);
    let base_revision_sha256 = sha256_hex(BASE_REVISION_TAG);
    let analysis_code_sha256 = sha256_hex(ANALYSIS_CODE_TAG);
    let environment_sha256 = sha256_hex(environment_tag.trim().as_bytes());

    let snr_ok = result.min_pslr_db >= LOOPBACK_MIN_PSLR_DB;
    let trace_count = result.per_run_latencies_ms.len() as u64;
    let alignment_uncertainty_ms = loopback_alignment_uncertainty_ms(result.sample_rate_hz);
    let latencies_ns: Vec<u64> = if snr_ok {
        result
            .per_run_latencies_ms
            .iter()
            .map(|&ms| libm::ceil((ms.max(0.0) + alignment_uncertainty_ms) * 1_000_000.0) as u64)
            .collect()
    } else {
        Vec::new()
    };
    let uncertainty_ns: u64 =
        libm::ceil(result.jitter_ms.max(0.0).max(alignment_uncertainty_ms) * 1_000_000.0) as u64;

    let report_id_preimage = format!(
        "{exact_setup_ref}\0{observed_at_utc}\0{expires_at_utc}\0{environment_sha256}\0{snr_ok}\0{uncertainty_ns}\0{}",
        latencies_ns
            .iter()
            .map(u64::to_string)
            .collect::<Vec<_>>()
            .join(",")
    );
    let report_id = format!(
        "timing-report.loopback.{}",
        &sha256_hex(report_id_preimage.as_bytes())[..24]
    );

    let stage_names = [
        "sensor_to_frame",
        "clock_correction",
        "controller",
        "protocol_compile",
        "scheduler",
        "actuator",
        "physical_output",
        "delivery_receipt",
    ];

    let mut thresholds = Vec::with_capacity(8);
    let mut stages = Vec::with_capacity(8);
    let mut actuator_exceeded = false;
    let mut any_insufficient = false;

    for (idx, &stage_name) in stage_names.iter().enumerate() {
        let is_actuator = stage_name == "actuator";
        let is_authoritative = idx <= 5; // sensor_to_frame ..= actuator
        let max_loss = if is_actuator { 0.0_f64 } else { 1.0_f64 };
        thresholds.push(serde_json::json!({
            "maximum_absolute_drift_ppb": 0u64,
            "maximum_buffering_ns": 0u64,
            "maximum_latency_ns": LOOPBACK_MAX_LATENCY_NS,
            "maximum_loss_fraction": max_loss,
            "maximum_stall_ns": 0u64,
            "maximum_uncertainty_ns": LOOPBACK_MAX_UNCERTAINTY_NS,
            "minimum_observations": 1u64,
            "stage": stage_name,
        }));

        if is_actuator && snr_ok {
            let max_lat = latencies_ns.iter().copied().max();
            let p95_lat = nearest_rank_p95_u64(&latencies_ns);
            let mut failures: Vec<&str> = Vec::new();
            if let Some(m) = max_lat
                && m > LOOPBACK_MAX_LATENCY_NS
            {
                failures.push("maximum latency exceeds the prespecified stage threshold");
            }
            if uncertainty_ns > LOOPBACK_MAX_UNCERTAINTY_NS {
                failures.push("maximum uncertainty exceeds the prespecified stage threshold");
            }
            let state = if failures.is_empty() {
                "within_budget"
            } else {
                actuator_exceeded = true;
                "exceeds_budget"
            };
            stages.push(serde_json::json!({
                "detected_faults": 0u64,
                "inferred_count": 0u64,
                "limitations": failures,
                "loss_fraction": 0.0_f64,
                "maximum_absolute_drift_ppb": serde_json::Value::Null,
                "maximum_buffering_ns": 0u64,
                "maximum_latency_ns": max_lat,
                "maximum_stall_ns": 0u64,
                "maximum_uncertainty_ns": uncertainty_ns,
                "measured_count": trace_count,
                "observation_count": trace_count,
                "p95_latency_ns": p95_lat,
                "stage": stage_name,
                "state": state,
                "unavailable_count": 0u64,
                "undetected_faults": 0u64,
            }));
        } else {
            let mut failures: Vec<&str> = Vec::new();
            if is_actuator {
                // snr_ok == false: loss_fraction = 1.0 > threshold.maximum_loss_fraction (0.0)
                failures.push("trace loss exceeds the prespecified stage threshold");
            }
            let mut limitations: Vec<&str> = Vec::new();
            if !is_authoritative {
                limitations.push("loopback evidence does not observe this physical boundary");
            }
            limitations.push("available observations do not meet the prespecified minimum");
            limitations.push("one or more traces lack an available stage interval");

            let state = if !failures.is_empty() && is_authoritative {
                actuator_exceeded = true;
                let mut combined = failures;
                combined.extend(limitations);
                limitations = combined;
                "exceeds_budget"
            } else {
                any_insufficient = true;
                "insufficient_evidence"
            };

            stages.push(serde_json::json!({
                "detected_faults": 0u64,
                "inferred_count": 0u64,
                "limitations": limitations,
                "loss_fraction": 1.0_f64,
                "maximum_absolute_drift_ppb": serde_json::Value::Null,
                "maximum_buffering_ns": 0u64,
                "maximum_latency_ns": serde_json::Value::Null,
                "maximum_stall_ns": 0u64,
                "maximum_uncertainty_ns": serde_json::Value::Null,
                "measured_count": 0u64,
                "observation_count": trace_count,
                "p95_latency_ns": serde_json::Value::Null,
                "stage": stage_name,
                "state": state,
                "unavailable_count": trace_count,
                "undetected_faults": 0u64,
            }));
        }
    }

    let mut total_limitations: Vec<&str> = Vec::new();
    if actuator_exceeded {
        total_limitations.push("one or more timing stages exceed their prespecified budget");
    }
    total_limitations.push("loopback evidence cannot qualify physical end-to-end delivery");
    if any_insufficient {
        total_limitations.push("one or more timing stages have insufficient evidence");
    }
    total_limitations
        .push("fault-injection coverage is incomplete: drift, stall, loss, buffering, clock_reset");

    let total_state = if actuator_exceeded {
        "exceeds_budget"
    } else {
        "insufficient_evidence"
    };

    let mut report_obj = serde_json::json!({
        "analysis_code_sha256": analysis_code_sha256,
        "base_revision": 1u64,
        "base_revision_sha256": base_revision_sha256,
        "budget": {
            "budget_id": LOOPBACK_ROUND_TRIP_UPPER_BOUND_BUDGET_ID,
            "maximum_total_latency_ns": LOOPBACK_MAX_LATENCY_NS,
            "maximum_total_uncertainty_ns": LOOPBACK_MAX_UNCERTAINTY_NS,
            "thresholds": thresholds,
        },
        "environment_sha256": environment_sha256,
        "exact_setup_ref": exact_setup_ref,
        "expires_at": expires_at_utc,
        "measure_qualification_id": LOOPBACK_ROUND_TRIP_UPPER_BOUND_MEASURE_ID,
        "observed_at": observed_at_utc,
        "phase": "loopback",
        "report_id": report_id,
        "schema": LOOPBACK_TIMING_SCHEMA_V1,
        "stages": stages,
        "total": {
            "limitations": total_limitations,
            "maximum_latency_ns": serde_json::Value::Null,
            "maximum_uncertainty_ns": serde_json::Value::Null,
            "p95_latency_ns": serde_json::Value::Null,
            "state": total_state,
        },
        "trace_count": trace_count,
    });

    // serde_json::Map uses BTreeMap by default (keys sorted lexicographically) with compact separators.
    let unsigned_canonical = serde_json::to_string(&report_obj).map_err(|e| {
        LoopbackQualError::InvalidMetadata(format!("report serialisation failed: {e}"))
    })?;
    let report_sha256 = sha256_hex(unsigned_canonical.as_bytes());
    if let serde_json::Value::Object(ref mut map) = report_obj {
        map.insert(
            "report_sha256".to_string(),
            serde_json::Value::String(report_sha256),
        );
    }
    serde_json::to_string(&report_obj).map_err(|e| {
        LoopbackQualError::InvalidMetadata(format!("report serialisation failed: {e}"))
    })
}

/// Metadata passed alongside a captured loopback waveform when building a report bundle.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct LoopbackReportMeta {
    /// Human-readable output device label (1..=64 characters).
    pub output_device_label: String,
    /// UTC ISO-8601 whole-second observation timestamp (`YYYY-MM-DDTHH:MM:SSZ`).
    pub observed_at_utc: String,
    /// UTC ISO-8601 whole-second expiry timestamp (`YYYY-MM-DDTHH:MM:SSZ`).
    pub expires_at_utc: String,
    /// Non-empty runtime environment tag (e.g. `"browser-audio-loopback"`).
    pub environment_tag: String,
}

/// Correlate `recorded` (`f32`) and emit a JSON bundle containing both `result`
/// and the canonical SHA-256-bound `timing_report` (`fluctara.timing-qualification.v1`).
pub fn build_loopback_bundle_json(
    config: LoopbackProbeConfig,
    recorded: &[f32],
    meta: &LoopbackReportMeta,
) -> Result<String, LoopbackQualError> {
    let result = analyze_loopback_capture_f32(config, recorded)?;
    let report_json = build_loopback_timing_report_json(
        &result,
        &meta.output_device_label,
        &meta.observed_at_utc,
        &meta.expires_at_utc,
        &meta.environment_tag,
    )?;
    let report_value: serde_json::Value = serde_json::from_str(&report_json).map_err(|e| {
        LoopbackQualError::InvalidMetadata(format!("timing report parse failed: {e}"))
    })?;
    let bundle = serde_json::json!({
        "result": result,
        "timing_report": report_value,
    });
    serde_json::to_string(&bundle).map_err(|e| {
        LoopbackQualError::InvalidMetadata(format!("bundle serialisation failed: {e}"))
    })
}

/// Parse UTF-8 JSON [`LoopbackReportMeta`], correlate `recorded`, and return the JSON bundle.
pub fn analyze_loopback_bundle_from_meta_json(
    config: LoopbackProbeConfig,
    recorded: &[f32],
    meta_utf8: &[u8],
) -> Result<String, LoopbackQualError> {
    let meta: LoopbackReportMeta = serde_json::from_slice(meta_utf8)
        .map_err(|e| LoopbackQualError::InvalidMetadata(format!("invalid metadata JSON: {e}")))?;
    build_loopback_bundle_json(config, recorded, &meta)
}
