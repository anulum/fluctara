# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Qualification Contract Tests
"""Structural and cryptographic qualification-contract tests."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any, cast

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import ValidationError

from fluctara.contracts.qualification import (
    DetachedSignature,
    QualificationClaim,
    QualificationClaimCreate,
    QualificationEvidence,
    QualificationStatus,
    canonical_qualification_json,
)

FIXTURE = Path("tests/fixtures/qualification_claim_v1_examples.json")


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


def test_shared_claim_hash_and_canonical_serialization(examples: dict[str, Any]) -> None:
    claim = QualificationClaim.model_validate(examples["draft_claim"])
    assert claim.verify_hash()
    assert json.loads(canonical_qualification_json(claim)) == examples["draft_claim"]
    assert claim.status is QualificationStatus.DRAFT


def test_target_requires_exact_software_and_signal_tuple(
    examples: dict[str, Any],
) -> None:
    request = dict(examples["create_request"])
    target = dict(request["target"])
    target["firmware_version"] = ""
    request["target"] = target
    with pytest.raises(ValidationError, match="firmware_version"):
        QualificationClaimCreate.model_validate(request)

    target["firmware_version"] = "1.2.3"
    target["measure_ids"] = []
    target["actuator_ids"] = []
    with pytest.raises(ValidationError, match="measure or actuator"):
        QualificationClaimCreate.model_validate({**request, "target": target})


def test_adverse_and_corrective_evidence_are_fail_closed(
    examples: dict[str, Any],
) -> None:
    adverse = dict(examples["adverse_evidence"])
    adverse.pop("severity")
    with pytest.raises(ValidationError, match="severity"):
        QualificationEvidence.model_validate(adverse)

    corrective = dict(examples["corrective_evidence"])
    corrective["resolves_evidence_ids"] = []
    with pytest.raises(ValidationError, match="resolved evidence"):
        QualificationEvidence.model_validate(corrective)


def test_detached_ed25519_signature_authenticates_digest() -> None:
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    digest = "ab" * 32
    signature = private_key.sign(bytes.fromhex(digest))
    proof = DetachedSignature(
        key_id="test.key",
        public_key_b64=base64.b64encode(public_key).decode(),
        signature_b64=base64.b64encode(signature).decode(),
        signed_sha256=digest,
    )
    assert proof.signed_sha256 == digest

    bad = proof.model_dump()
    bad["signed_sha256"] = "cd" * 32
    with pytest.raises(ValidationError, match="signature is invalid"):
        DetachedSignature.model_validate(bad)


def test_connected_is_not_a_qualification_status() -> None:
    with pytest.raises(ValueError):
        QualificationStatus("connected")
