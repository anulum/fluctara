# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Registry Bridge Tests
"""A bench record becomes verification evidence for the qualification registry."""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from fluctara.contracts.device_bench import DeviceBenchRecord
from fluctara.contracts.qualification import EvidenceKind, EvidenceResult
from fluctara.devices.bench.registry_bridge import qualification_evidence

ROOT = Path(__file__).parents[2]
ZERO = "sha256:" + "0" * 64


def _record(verdict: str, *, signed: bool = False) -> DeviceBenchRecord:
    payload = cast(
        dict[str, Any],
        json.loads((ROOT / "tests/fixtures/device_bench_record_v1.json").read_text("utf-8")),
    )
    if verdict != "incomplete":
        payload["capture_authority"] = "live_hardware"
        payload["checks"][1].update(
            threshold={
                "comparator": "le",
                "limit": 50_000,
                "scale_exponent": -9,
                "source_id": "ti.ads1299.oscillator",
            },
            outcome="pass",
        )
    if verdict == "fail":
        payload["checks"][0]["measured"]["value"] = 125
        payload["checks"][0]["outcome"] = "fail"
    payload["verdict"] = verdict
    unsigned = dict(payload)
    unsigned["record_sha256"] = ZERO
    canonical = json.dumps(unsigned, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    payload["record_sha256"] = "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
    if signed:
        key = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
        signed_hex = payload["record_sha256"].removeprefix("sha256:")
        payload["signature"] = {
            "algorithm": "ed25519",
            "key_id": "bench.operator.fixture.key",
            "public_key_b64": base64.b64encode(
                key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
            ).decode(),
            "signature_b64": base64.b64encode(key.sign(bytes.fromhex(signed_hex))).decode(),
            "signed_sha256": signed_hex,
        }
    return DeviceBenchRecord.model_validate(payload)


@pytest.mark.parametrize(
    ("verdict", "result"),
    [
        ("pass", EvidenceResult.POSITIVE),
        ("fail", EvidenceResult.NEGATIVE),
        ("incomplete", EvidenceResult.INCONCLUSIVE),
    ],
)
def test_the_verdict_sets_the_evidence_result(verdict: str, result: EvidenceResult) -> None:
    """The verdict sets the evidence result."""
    record = _record(verdict)
    evidence = qualification_evidence(record)
    assert evidence.kind is EvidenceKind.VERIFICATION
    assert evidence.result is result
    assert evidence.artifact_sha256 == record.record_sha256.removeprefix("sha256:")
    assert evidence.evidence_id == "device-bench:" + evidence.artifact_sha256[:16]


def test_evidence_is_observed_at_the_evaluation_time_and_cites_the_record() -> None:
    """Evidence is observed at the evaluation time and cites the record."""
    record = _record("pass")
    evidence = qualification_evidence(record)
    # evaluated_at_utc_us = 1_796_334_600_000_000 us = 1_796_334_600 s after the epoch.
    assert evidence.observed_at == datetime.fromtimestamp(1_796_334_600, UTC)
    assert evidence.notes is not None
    assert record.record_id in evidence.notes
    assert "fluctara.bench.acceptance v1" in evidence.notes


def test_a_signed_record_carries_its_signature_into_the_evidence() -> None:
    """A signed record carries its signature into the evidence."""
    record = _record("pass", signed=True)
    evidence = qualification_evidence(record, evidence_id="bench-cyton-unit-1")
    assert evidence.evidence_id == "bench-cyton-unit-1"
    assert evidence.signature == record.signature
