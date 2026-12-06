// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Device Bench Contract Unit Tests
//! Unit tests for `crate::device_bench`, including shared fixture digest parity
//! with Python and `LslStreamCapture` validation.

use super::*;

const CAPTURE_DIGEST: &str =
    "sha256:c7d9ead07a2817d920d6e437ce5f75288f6b0738fac953c97283eeca792d0ab3";
const RECORD_DIGEST: &str =
    "sha256:8eb3feea8231da17b5c711e824c5e34c2382797e784ff0e36fd81599395b7760";
const INVENTORY_DIGEST: &str =
    "sha256:582647238df0117f97a61d0aa13397cf59e098aa94ec39bc775545f3ea18c375";

fn capture() -> DeviceSessionCapture {
    serde_json::from_str(include_str!(
        "../../../../tests/fixtures/device_session_capture_v1.json"
    ))
    .expect("shared capture fixture")
}

fn record() -> DeviceBenchRecord {
    serde_json::from_str(include_str!(
        "../../../../tests/fixtures/device_bench_record_v1.json"
    ))
    .expect("shared record fixture")
}

fn inventory() -> DeviceUnitInventory {
    serde_json::from_str(include_str!(
        "../../../../tests/fixtures/device_unit_inventory_v1.json"
    ))
    .expect("shared inventory fixture")
}

fn resealed(mut record: DeviceBenchRecord) -> DeviceBenchRecord {
    record.record_sha256 = device_bench_record_digest(&record).expect("record digest");
    record
}

fn resealed_capture(mut capture: DeviceSessionCapture) -> DeviceSessionCapture {
    capture.capture_sha256 = device_session_capture_digest(&capture).expect("capture digest");
    capture
}

fn sample_lsl_stream() -> LslStreamCapture {
    LslStreamCapture {
        name: "LabEEG".into(),
        source_id: "lab-eeg-01".into(),
        stream_type: "EEG".into(),
        rate_numerator_hz: 256,
        rate_denominator: 1,
        manufacturer: Some("BioLab".into()),
        model: Some("LabEEG".into()),
        channels: vec![
            LslCapturedChannel {
                channel_id: "fp1".into(),
                label: "Fp1".into(),
                measure_id: "eeg.potential".into(),
                unit_ucum: "uV".into(),
                scale_exponent: 6,
                unit_warning_code: None,
            },
            LslCapturedChannel {
                channel_id: "fp2".into(),
                label: "Fp2".into(),
                measure_id: "eeg.potential".into(),
                unit_ucum: "uV".into(),
                scale_exponent: 6,
                unit_warning_code: None,
            },
        ],
    }
}

fn invalid_message(result: Result<(), DeviceBenchError>) -> String {
    match result {
        Err(DeviceBenchError::Invalid(message)) => message,
        other => panic!("expected an invalid contract, got {other:?}"),
    }
}

#[test]
fn shared_capture_validates_with_the_python_digest() {
    let capture = capture();
    capture.validate().expect("valid shared capture");
    assert_eq!(capture.capture_sha256, CAPTURE_DIGEST);
    assert_eq!(
        device_session_capture_digest(&capture).expect("capture digest"),
        CAPTURE_DIGEST
    );
    let canonical = canonical_device_bench_json(&capture).expect("canonical capture");
    assert!(!canonical.contains("lsl_stream"));
    let decoded: DeviceSessionCapture =
        serde_json::from_str(&canonical).expect("canonical capture decodes");
    assert_eq!(decoded, capture);
}

#[test]
fn lsl_capture_requires_and_validates_lsl_stream_metadata() {
    let mut c = capture();
    c.payload_encoding = PayloadEncoding::LslChunkF64le;
    assert_eq!(
        invalid_message(resealed_capture(c.clone()).validate()),
        "lsl_chunk_f64le captures require lsl_stream"
    );

    c.lsl_stream = Some(sample_lsl_stream());
    let valid = resealed_capture(c.clone());
    valid.validate().expect("valid LSL capture");
    let canonical = canonical_device_bench_json(&valid).expect("canonical LSL JSON");
    assert!(canonical.contains("\"lsl_stream\":"));
    let round_trip: DeviceSessionCapture =
        serde_json::from_str(&canonical).expect("round-trip LSL capture");
    assert_eq!(round_trip, valid);

    // Non-LSL capture carrying lsl_stream must be refused.
    let mut non_lsl = capture();
    non_lsl.lsl_stream = Some(sample_lsl_stream());
    assert_eq!(
        invalid_message(resealed_capture(non_lsl).validate()),
        "lsl_stream is only valid for lsl_chunk_f64le captures"
    );

    // Duplicate channel_id inside lsl_stream must be refused.
    let mut dup = valid.clone();
    if let Some(stream) = dup.lsl_stream.as_mut() {
        stream.channels[1].channel_id = "fp1".into();
    }
    assert_eq!(
        invalid_message(resealed_capture(dup).validate()),
        "lsl_stream channel_ids must be unique"
    );

    // Empty channels list must be refused.
    let mut empty = valid.clone();
    if let Some(stream) = empty.lsl_stream.as_mut() {
        stream.channels.clear();
    }
    assert_eq!(
        invalid_message(resealed_capture(empty).validate()),
        "lsl_stream requires 1 to 1024 channels"
    );

    // Absent unit_warning_code is omitted from canonical JSON; present warning codes
    // serialise identically to Python and enforce unit/scale invariants.
    assert!(!canonical.contains("unit_warning_code"));
    let mut warned = valid;
    if let Some(stream) = warned.lsl_stream.as_mut() {
        stream.channels[0].scale_exponent = 0;
        stream.channels[0].unit_warning_code = Some(LslUnitWarningCode::LslUnitNotDeclared);
        stream.channels[1].unit_ucum = "1".into();
        stream.channels[1].scale_exponent = 0;
        stream.channels[1].unit_warning_code = Some(LslUnitWarningCode::LslUnitUnrecognised);
    }
    let valid_warned = resealed_capture(warned.clone());
    valid_warned.validate().expect("valid warned LSL capture");
    let warned_json = canonical_device_bench_json(&valid_warned).expect("warned JSON");
    assert!(warned_json.contains("\"unit_warning_code\":\"lsl_unit_not_declared\""));
    assert!(warned_json.contains("\"unit_warning_code\":\"lsl_unit_unrecognised\""));

    let mut bad_unrec = warned.clone();
    if let Some(stream) = bad_unrec.lsl_stream.as_mut() {
        stream.channels[1].unit_ucum = "uV".into();
    }
    assert_eq!(
        invalid_message(resealed_capture(bad_unrec).validate()),
        "lsl_unit_unrecognised requires unit_ucum '1' and scale_exponent 0"
    );

    let mut bad_not_decl = warned;
    if let Some(stream) = bad_not_decl.lsl_stream.as_mut() {
        stream.channels[0].scale_exponent = 6;
    }
    assert_eq!(
        invalid_message(resealed_capture(bad_not_decl).validate()),
        "lsl_unit_not_declared requires scale_exponent 0"
    );
}

#[test]
fn shared_record_validates_with_the_python_digest() {
    let record = record();
    record.validate().expect("valid shared record");
    assert_eq!(record.record_sha256, RECORD_DIGEST);
    assert_eq!(
        device_bench_record_digest(&record).expect("record digest"),
        RECORD_DIGEST
    );
    assert_eq!(record.capture_sha256, CAPTURE_DIGEST);
}

#[test]
fn tampered_capture_payload_fails_the_seal() {
    let mut capture = capture();
    capture.packets[1].payload_b64 = "AAAA".into();
    assert_eq!(
        invalid_message(capture.validate()),
        "capture digest is invalid"
    );
}

#[test]
fn non_canonical_base64_is_refused() {
    let mut capture = capture();
    // "QR==" decodes to one byte, but its canonical encoding is "QQ==".
    capture.packets[0].payload_b64 = "QR==".into();
    assert_eq!(
        invalid_message(capture.validate()),
        "payload_b64 must be strict base64"
    );
    assert!(is_canonical_base64("QQ=="));
    assert!(is_canonical_base64(""));
    assert!(!is_canonical_base64("QQ="));
    assert!(!is_canonical_base64("Q==="));
    assert!(!is_canonical_base64("QQ!="));
    assert!(!is_canonical_base64("QUJ="));
    assert!(is_canonical_base64("QUI="));
}

#[test]
fn on_body_evidence_requires_private_custody() {
    let mut capture = capture();
    capture.tier = EvidenceTier::OnBody;
    assert_eq!(
        invalid_message(capture.validate()),
        "on_body evidence requires raw_custody_ref"
    );
}

#[test]
fn synthetic_capture_can_never_pass() {
    let mut record = record();
    record.checks[1].threshold = Some(CitedThreshold {
        comparator: Comparator::Le,
        limit: 50_000,
        scale_exponent: -9,
        source_id: "ti.ads1299.datasheet".into(),
    });
    record.checks[1].outcome = CheckOutcome::Pass;
    record.verdict = BenchVerdict::Pass;
    let synthetic = resealed(record.clone());
    assert_eq!(
        invalid_message(synthetic.validate()),
        "record verdict disagrees with its checks"
    );
    record.capture_authority = CaptureAuthority::LiveHardware;
    resealed(record)
        .validate()
        .expect("live sourced all-pass record");
}

#[test]
fn hand_set_check_outcome_is_refused() {
    let mut record = record();
    record.checks[0].outcome = CheckOutcome::Fail;
    record.verdict = BenchVerdict::Fail;
    assert_eq!(
        invalid_message(resealed(record).validate()),
        "check outcome disagrees with its measurement"
    );
}

#[test]
fn failed_replay_fails_the_record() {
    let mut record = record();
    record.replay_passed = Some(false);
    assert_eq!(
        invalid_message(resealed(record.clone()).validate()),
        "record verdict disagrees with its checks"
    );
    record.verdict = BenchVerdict::Fail;
    resealed(record)
        .validate()
        .expect("failed replay yields fail");
}

#[test]
fn unavailable_replay_keeps_the_record_incomplete() {
    let mut record = record();
    record.replay_receipt_sha256 = None;
    record.replay_passed = None;
    resealed(record.clone())
        .validate()
        .expect("fixture verdict is already incomplete");
    record.replay_passed = Some(true);
    assert_eq!(
        invalid_message(resealed(record).validate()),
        "replay receipt and result must be both present or both absent"
    );
}

#[test]
fn not_measured_checks_carry_no_measurement() {
    let mut record = record();
    record.checks[1].outcome = CheckOutcome::NotMeasured;
    assert_eq!(
        invalid_message(resealed(record.clone()).validate()),
        "not_measured checks carry no measurement"
    );
    record.checks[1].measured = None;
    resealed(record)
        .validate()
        .expect("an unmeasured required check keeps the record incomplete");
}

#[test]
fn signature_must_bind_the_record_digest() {
    let mut record = record();
    record.signature = Some(DetachedSignature {
        algorithm: "ed25519".into(),
        key_id: "bench.operator.fixture.key".into(),
        public_key_b64: "A".repeat(43) + "=",
        signature_b64: "A".repeat(86) + "==",
        signed_sha256: "0".repeat(64),
    });
    assert_eq!(
        invalid_message(record.validate()),
        "signature must cover record_sha256"
    );
    if let Some(signature) = record.signature.as_mut() {
        signature.signed_sha256 = RECORD_DIGEST.trim_start_matches("sha256:").into();
    }
    record.validate().expect("signature excluded from the seal");
}

#[test]
fn shared_inventory_validates_with_the_python_digest() {
    let entry = inventory();
    entry.validate().expect("valid shared inventory");
    assert_eq!(entry.entry_sha256, INVENTORY_DIGEST);
    assert_eq!(
        device_unit_inventory_digest(&entry).expect("inventory digest"),
        INVENTORY_DIGEST
    );
}

#[test]
fn inventory_dates_must_exist_in_the_calendar() {
    assert!(is_calendar_date("2024-02-29"));
    assert!(is_calendar_date("2000-02-29"));
    assert!(!is_calendar_date("1900-02-29"));
    assert!(!is_calendar_date("2026-02-30"));
    assert!(!is_calendar_date("2026-13-01"));
    assert!(!is_calendar_date("2026-12-1a"));
    assert!(!is_calendar_date("03.12.2026"));
    let mut entry = inventory();
    entry.received_on = "2026-02-30".into();
    entry.entry_sha256 = device_unit_inventory_digest(&entry).expect("digest");
    assert_eq!(
        invalid_message(entry.validate()),
        "received_on must be a calendar date"
    );
}

#[test]
fn tampered_inventory_fails_the_seal() {
    let mut entry = inventory();
    entry.supplier = "Someone else.".into();
    assert_eq!(
        invalid_message(entry.validate()),
        "inventory digest is invalid"
    );
}

#[test]
fn a_required_check_without_a_cited_limit_keeps_a_live_record_incomplete() {
    let checks = record().checks;
    assert!(checks[1].required);
    assert_eq!(checks[1].outcome, CheckOutcome::MeasuredOnly);
    let live = CaptureAuthority::LiveHardware;
    assert_eq!(
        derive_verdict(live, &checks[..1], Some(true)),
        BenchVerdict::Pass
    );
    assert_eq!(
        derive_verdict(live, &checks[..2], Some(true)),
        BenchVerdict::Incomplete
    );
}

#[test]
fn a_record_with_no_required_check_stays_incomplete() {
    let mut informational = record().checks[0].clone();
    informational.required = false;
    assert_eq!(informational.outcome, CheckOutcome::Pass);
    let live = CaptureAuthority::LiveHardware;
    assert_eq!(
        derive_verdict(live, &[informational], Some(true)),
        BenchVerdict::Incomplete
    );
    assert_eq!(
        derive_verdict(live, &[], Some(true)),
        BenchVerdict::Incomplete
    );
}

#[test]
fn unknown_schema_fails_closed() {
    let mut record = record();
    record.schema = "fluctara.device-bench-record.v2".into();
    assert!(matches!(
        record.validate(),
        Err(DeviceBenchError::UnsupportedSchema(_))
    ));
}
