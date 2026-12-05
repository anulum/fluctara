# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Contract Tests
"""Shared-fixture, digest, derivation and refusal tests for the device bench contracts.

The literal digests were computed from the written canonical-JSON rule by a
standalone script, independently of the production module, and the Rust mirror
asserts the same literals.
"""

from __future__ import annotations

import base64
import hashlib
import importlib
import json
import struct
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from pydantic import ValidationError

from fluctara.contracts.device_bench import (
    DEVICE_BENCH_RECORD_SCHEMA_V1,
    DEVICE_SESSION_CAPTURE_SCHEMA_V1,
    DEVICE_UNIT_INVENTORY_SCHEMA_V1,
    BenchCheck,
    BenchVerdict,
    CaptureAuthority,
    CheckOutcome,
    DeviceBenchRecord,
    DeviceSessionCapture,
    DeviceUnitInventory,
    canonical_device_bench_json,
    derive_verdict,
    device_bench_record_digest,
    device_session_capture_digest,
    device_unit_inventory_digest,
    parse_device_bench_contract,
)

ROOT = Path(__file__).parents[2]
CAPTURE_FIXTURE = ROOT / "tests/fixtures/device_session_capture_v1.json"
RECORD_FIXTURE = ROOT / "tests/fixtures/device_bench_record_v1.json"
SCHEMA = ROOT / "schemas/fluctara.device-bench.v1.schema.json"
CAPTURE_DIGEST = "sha256:c7d9ead07a2817d920d6e437ce5f75288f6b0738fac953c97283eeca792d0ab3"
RECORD_DIGEST = "sha256:8eb3feea8231da17b5c711e824c5e34c2382797e784ff0e36fd81599395b7760"
ZERO = "sha256:" + "0" * 64


def _payload(path: Path) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))


def _seal(payload: dict[str, Any], field: str) -> dict[str, Any]:
    """Recompute a digest from the written rule, independently of the module under test."""
    unsigned = dict(payload)
    unsigned[field] = ZERO
    canonical = json.dumps(unsigned, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    payload[field] = "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
    return payload


def _passing_live_record() -> dict[str, Any]:
    """Return the fixture record turned into live, sourced, all-pass evidence."""
    payload = _payload(RECORD_FIXTURE)
    payload["capture_authority"] = "live_hardware"
    payload["checks"][1].update(
        threshold={
            "comparator": "le",
            "limit": 50_000,
            "scale_exponent": -9,
            "source_id": "ti.ads1299.datasheet",
        },
        outcome="pass",
    )
    payload["verdict"] = "pass"
    payload["limitations"] = ["Signal-path tier only."]
    return _seal(payload, "record_sha256")


def test_shared_capture_round_trips_with_independent_digest() -> None:
    """Shared capture round trips with independent digest."""
    capture = parse_device_bench_contract(CAPTURE_FIXTURE.read_text(encoding="utf-8"))
    assert isinstance(capture, DeviceSessionCapture)
    assert capture.schema_id == DEVICE_SESSION_CAPTURE_SCHEMA_V1
    assert capture.capture_sha256 == CAPTURE_DIGEST
    assert device_session_capture_digest(capture) == CAPTURE_DIGEST
    assert parse_device_bench_contract(canonical_device_bench_json(capture)) == capture


def test_shared_record_round_trips_with_independent_digest() -> None:
    """Shared record round trips with independent digest."""
    record = parse_device_bench_contract(RECORD_FIXTURE.read_text(encoding="utf-8"))
    assert isinstance(record, DeviceBenchRecord)
    assert record.schema_id == DEVICE_BENCH_RECORD_SCHEMA_V1
    assert record.record_sha256 == RECORD_DIGEST
    assert device_bench_record_digest(record) == RECORD_DIGEST
    assert record.capture_sha256 == CAPTURE_DIGEST
    assert parse_device_bench_contract(canonical_device_bench_json(record)) == record


def test_packet_payload_decodes_the_recorded_brainflow_rows() -> None:
    """Packet payload decodes the recorded BrainFlow rows."""
    capture = parse_device_bench_contract(CAPTURE_FIXTURE.read_text(encoding="utf-8"))
    assert isinstance(capture, DeviceSessionCapture)
    raw = capture.packets[1].payload()
    # 24 rows x 2 samples of float64: 384 bytes; row 0 holds sample numbers 2 and 3,
    # row 1 holds 20 + 1 + column = 21.0 and 22.0.
    assert len(raw) == 384
    assert struct.unpack_from("<4d", raw, 0) == (2.0, 3.0, 21.0, 22.0)


def test_capture_digest_detects_tampered_payload() -> None:
    """Capture digest detects tampered payload."""
    payload = _payload(CAPTURE_FIXTURE)
    payload["packets"][1]["payload_b64"] = base64.b64encode(b"\x00" * 384).decode()
    with pytest.raises(ValidationError, match="capture digest is invalid"):
        DeviceSessionCapture.model_validate(payload)


def test_record_digest_detects_tampered_measurement() -> None:
    """Record digest detects tampered measurement."""
    payload = _payload(RECORD_FIXTURE)
    payload["checks"][1]["measured"]["value"] = 1
    with pytest.raises(ValidationError, match="record digest is invalid"):
        DeviceBenchRecord.model_validate(payload)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p["packets"][2].update(index=5), "packet indices must be contiguous"),
        (
            lambda p: p["packets"][2].update(host_receive_ns=1),
            "packet host receive times must not decrease",
        ),
        (lambda p: p["packets"][0].update(payload_b64="not base64!"), "strict base64"),
        # "QR==" decodes, but its canonical encoding is "QQ==": two producers would differ.
        (lambda p: p["packets"][0].update(payload_b64="QR=="), "strict base64"),
        (lambda p: p["target"].update(unit_serial_sha256="SN-12345"), "unit_serial_sha256"),
        (lambda p: p.update(tier="on_body"), "on_body evidence requires raw_custody_ref"),
        (
            lambda p: p.update(raw_custody_ref="custody.private.store"),
            "raw_custody_ref is only valid for on_body",
        ),
        (
            lambda p: p["lifecycle"][0].update(host_receive_ns=40_000_000),
            "lifecycle times must not decrease",
        ),
        (lambda p: p.update(packets=[]), "at least one packet"),
    ],
)
def test_capture_refuses_incoherent_evidence(mutate: Any, message: str) -> None:
    """Capture refuses incoherent evidence."""
    payload = _payload(CAPTURE_FIXTURE)
    mutate(payload)
    with pytest.raises(ValidationError, match=message):
        DeviceSessionCapture.model_validate(_seal(payload, "capture_sha256"))


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p["checks"][0].update(outcome="fail"), "outcome disagrees"),
        (lambda p: p["checks"][1].update(outcome="pass"), "outcome disagrees"),
        (lambda p: p["checks"][2].update(required=True), "cannot be required"),
        (
            lambda p: p["checks"][2].update(measured=p["checks"][0]["measured"]),
            "carry no measurement or threshold",
        ),
        (lambda p: p.update(limitations=["Same.", "Same."]), "limitations must be unique"),
        (
            lambda p: p["checks"][0]["threshold"].update(scale_exponent=-3),
            "threshold scale must match",
        ),
        (lambda p: p["checks"][0].update(measured=None), "measured value is required"),
        (lambda p: p["checks"][1].update(check_id=p["checks"][0]["check_id"]), "unique"),
        (lambda p: p.update(verdict="pass"), "verdict disagrees"),
    ],
)
def test_record_refuses_hand_set_outcomes(mutate: Any, message: str) -> None:
    """Record refuses hand set outcomes."""
    payload = _payload(RECORD_FIXTURE)
    mutate(payload)
    with pytest.raises(ValidationError, match=message):
        DeviceBenchRecord.model_validate(_seal(payload, "record_sha256"))


def test_live_sourced_all_pass_record_is_a_pass() -> None:
    """Live sourced all pass record is a pass."""
    record = DeviceBenchRecord.model_validate(_passing_live_record())
    assert record.verdict == "pass"


def test_synthetic_capture_can_never_pass() -> None:
    """Synthetic capture can never pass."""
    payload = _passing_live_record()
    payload["capture_authority"] = "synthetic_fixture"
    with pytest.raises(ValidationError, match="verdict disagrees"):
        DeviceBenchRecord.model_validate(_seal(payload, "record_sha256"))
    payload["verdict"] = "incomplete"
    assert DeviceBenchRecord.model_validate(_seal(payload, "record_sha256")).verdict == "incomplete"


def test_failed_replay_or_required_check_fails_the_record() -> None:
    """Failed replay or required check fails the record."""
    payload = _passing_live_record()
    payload["replay_passed"] = False
    payload["verdict"] = "fail"
    assert DeviceBenchRecord.model_validate(_seal(payload, "record_sha256")).verdict == "fail"

    payload = _passing_live_record()
    payload["checks"][0]["measured"]["value"] = 125
    payload["checks"][0]["outcome"] = "fail"
    payload["verdict"] = "fail"
    assert DeviceBenchRecord.model_validate(_seal(payload, "record_sha256")).verdict == "fail"


def test_signature_must_authenticate_the_record_digest() -> None:
    """Signature must authenticate the record digest."""
    payload = _passing_live_record()
    key = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
    public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    signed_hex = payload["record_sha256"].removeprefix("sha256:")
    payload["signature"] = {
        "algorithm": "ed25519",
        "key_id": "bench.operator.fixture.key",
        "public_key_b64": base64.b64encode(public).decode(),
        "signature_b64": base64.b64encode(key.sign(bytes.fromhex(signed_hex))).decode(),
        "signed_sha256": signed_hex,
    }
    # The signature is excluded from the digest, so the seal is unchanged.
    assert DeviceBenchRecord.model_validate(payload).signature is not None

    other_hex = hashlib.sha256(b"another record").hexdigest()
    payload["signature"].update(
        signature_b64=base64.b64encode(key.sign(bytes.fromhex(other_hex))).decode(),
        signed_sha256=other_hex,
    )
    with pytest.raises(ValidationError, match="signature must cover record_sha256"):
        DeviceBenchRecord.model_validate(payload)


def test_parser_rejects_non_objects_and_unknown_schemas() -> None:
    """Parser rejects non objects and unknown schemas."""
    with pytest.raises(ValueError, match="must be a JSON object"):
        parse_device_bench_contract("[]")
    with pytest.raises(ValueError, match="unsupported device bench schema"):
        parse_device_bench_contract({"schema": "fluctara.device-bench-record.v2"})
    capture = parse_device_bench_contract(CAPTURE_FIXTURE.read_text(encoding="utf-8"))
    mapping = MappingProxyType(capture.model_dump(mode="json", by_alias=True))
    assert parse_device_bench_contract(mapping) == capture


def test_draft_2020_12_schema_validates_both_fixtures() -> None:
    """Draft 2020-12 schema validates both fixtures."""
    jsonschema = importlib.import_module("jsonschema")
    validator_type = cast(Any, jsonschema.Draft202012Validator)
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    validator_type.check_schema(schema)
    validator = validator_type(schema)
    validator.validate(_payload(CAPTURE_FIXTURE))
    validator.validate(_payload(RECORD_FIXTURE))
    validator.validate(_passing_live_record())
    broken = _payload(RECORD_FIXTURE)
    broken["verdict"] = "qualified"
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(broken)


def test_unavailable_replay_makes_a_record_incomplete_not_failed() -> None:
    # An LSL record before D3 has no replay receipt: it can neither pass nor fail on replay.
    """Unavailable replay makes a record incomplete not failed."""
    payload = _passing_live_record()
    payload["replay_receipt_sha256"] = None
    payload["replay_passed"] = None
    payload["verdict"] = "incomplete"
    assert DeviceBenchRecord.model_validate(_seal(payload, "record_sha256")).verdict == "incomplete"
    payload["verdict"] = "pass"
    with pytest.raises(ValidationError, match="verdict disagrees"):
        DeviceBenchRecord.model_validate(_seal(payload, "record_sha256"))


def test_replay_receipt_and_result_are_present_together() -> None:
    """Replay receipt and result are present together."""
    payload = _passing_live_record()
    payload["replay_receipt_sha256"] = None
    with pytest.raises(ValidationError, match="both present or both absent"):
        DeviceBenchRecord.model_validate(_seal(payload, "record_sha256"))


def test_a_required_check_that_could_not_be_measured_keeps_the_record_incomplete() -> None:
    """A required check that could not be measured keeps the record incomplete."""
    payload = _passing_live_record()
    payload["checks"][1].update(measured=None, outcome="not_measured")
    payload["verdict"] = "incomplete"
    assert DeviceBenchRecord.model_validate(_seal(payload, "record_sha256")).verdict == "incomplete"
    payload["checks"][1]["measured"] = {"value": 1, "scale_exponent": -9, "unit_ucum": "1"}
    with pytest.raises(ValidationError, match="not_measured checks carry no measurement"):
        DeviceBenchRecord.model_validate(_seal(payload, "record_sha256"))


def test_a_required_check_without_a_cited_limit_keeps_a_live_record_incomplete() -> None:
    """A required measured-only check, as on every unreferenced path, never lets a record pass."""
    sourced, unsourced, _ = DeviceBenchRecord.model_validate(_payload(RECORD_FIXTURE)).checks
    assert unsourced.required
    assert unsourced.outcome is CheckOutcome.MEASURED_ONLY
    live = CaptureAuthority.LIVE_HARDWARE
    assert derive_verdict(live, (sourced,), True) is BenchVerdict.PASS
    assert derive_verdict(live, (sourced, unsourced), True) is BenchVerdict.INCOMPLETE


def test_a_record_with_no_required_check_stays_incomplete() -> None:
    """Passing informational checks alone cannot make a live record pass."""
    sourced = DeviceBenchRecord.model_validate(_payload(RECORD_FIXTURE)).checks[0]
    informational = BenchCheck.model_validate(
        {**sourced.model_dump(mode="json"), "required": False}
    )
    assert informational.outcome is CheckOutcome.PASS
    live = CaptureAuthority.LIVE_HARDWARE
    assert derive_verdict(live, (informational,), True) is BenchVerdict.INCOMPLETE
    assert derive_verdict(live, (), True) is BenchVerdict.INCOMPLETE


INVENTORY_FIXTURE = ROOT / "tests/fixtures/device_unit_inventory_v1.json"
INVENTORY_DIGEST = "sha256:582647238df0117f97a61d0aa13397cf59e098aa94ec39bc775545f3ea18c375"


def test_shared_inventory_round_trips_with_independent_digest() -> None:
    """Shared inventory round trips with independent digest."""
    entry = parse_device_bench_contract(INVENTORY_FIXTURE.read_text(encoding="utf-8"))
    assert isinstance(entry, DeviceUnitInventory)
    assert entry.schema_id == DEVICE_UNIT_INVENTORY_SCHEMA_V1
    assert entry.entry_sha256 == INVENTORY_DIGEST
    assert device_unit_inventory_digest(entry) == INVENTORY_DIGEST
    assert parse_device_bench_contract(canonical_device_bench_json(entry)) == entry


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(received_on="2026-02-30"), "calendar date"),
        (lambda p: p.update(received_on="03.12.2026"), "received_on"),
        (lambda p: p.update(unit_serial_sha256="SN-12345"), "unit_serial_sha256"),
        (lambda p: p.update(acquisition="found"), "acquisition"),
    ],
)
def test_inventory_refuses_malformed_entries(mutate: Any, message: str) -> None:
    """Inventory refuses malformed entries."""
    payload = _payload(INVENTORY_FIXTURE)
    mutate(payload)
    with pytest.raises(ValidationError, match=message):
        DeviceUnitInventory.model_validate(_seal(payload, "entry_sha256"))


def test_inventory_digest_detects_tampering() -> None:
    """Inventory digest detects tampering."""
    payload = _payload(INVENTORY_FIXTURE)
    payload["supplier"] = "Someone else."
    with pytest.raises(ValidationError, match="inventory digest is invalid"):
        DeviceUnitInventory.model_validate(payload)


def test_schema_validates_the_inventory_fixture() -> None:
    """Schema validates the inventory fixture."""
    jsonschema = importlib.import_module("jsonschema")
    validator = cast(Any, jsonschema.Draft202012Validator)(
        json.loads(SCHEMA.read_text(encoding="utf-8"))
    )
    validator.validate(_payload(INVENTORY_FIXTURE))
