# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every refusal of the v1 qualification contract
"""Each qualification rule refuses one precise mutation of the shared fixtures.

Timestamps, detached signatures, target tuples, evidence semantics, claim
mutations, transition requests and the canonical wire form each refuse their own
fault, with their own message, and accept the variants they bound.
"""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from fluctara.contracts.qualification import (
    DetachedSignature,
    QualificationAuditEvent,
    QualificationClaim,
    QualificationClaimCreate,
    QualificationEvidence,
    QualificationEvidenceAppend,
    QualificationStatus,
    QualificationTarget,
    QualificationTransitionRequest,
    canonical_qualification_json,
)

EXAMPLES: dict[str, Any] = json.loads(
    Path("tests/fixtures/qualification_claim_v1_examples.json").read_text(encoding="utf-8")
)
SCHEMA = Path("schemas/fluctara.qualification.v1.schema.json")
MEASURE_SCHEMA = Path("schemas/fluctara.measure-qualification.v1.schema.json")
TARGET: dict[str, Any] = EXAMPLES["create_request"]["target"]
DATASET: dict[str, Any] = EXAMPLES["create_request"]["evidence"][0]
NEGATIVE: dict[str, Any] = EXAMPLES["negative_evidence"]
ADVERSE: dict[str, Any] = EXAMPLES["adverse_evidence"]
CORRECTIVE: dict[str, Any] = EXAMPLES["corrective_evidence"]
VERSION_FIELDS = (
    "firmware_version",
    "operating_system_version",
    "application_version",
    "protocol_version",
)


def _signature(digest: str) -> dict[str, str]:
    """Return a real detached Ed25519 signature over ``digest``."""
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return {
        "key_id": "test.key",
        "public_key_b64": base64.b64encode(public_key).decode(),
        "signature_b64": base64.b64encode(private_key.sign(bytes.fromhex(digest))).decode(),
        "signed_sha256": digest,
    }


@pytest.mark.parametrize("field", VERSION_FIELDS)
@pytest.mark.parametrize("blank", [" ", "\t", " \n "])
def test_target_versions_refuse_whitespace_only_text(field: str, blank: str) -> None:
    """A whitespace-only version is not an exact version, as the Rust contract holds."""
    with pytest.raises(ValidationError, match="version must contain a non-whitespace character"):
        QualificationTarget.model_validate({**TARGET, field: blank})


def test_json_schema_accepts_the_fixture_and_refuses_whitespace_only_versions() -> None:
    """The structural schema holds the shared claim and the same version rule."""
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    draft = EXAMPLES["draft_claim"]
    assert list(validator.iter_errors(draft)) == []
    for field in VERSION_FIELDS:
        blank = {**draft, "target": {**draft["target"], field: " \t"}}
        assert [error.validator for error in validator.iter_errors(blank)] == ["pattern"]


@pytest.mark.parametrize(
    ("path", "definition"),
    [
        (SCHEMA, "target"),
        (MEASURE_SCHEMA, "QualificationTarget"),
    ],
)
def test_every_schema_embedding_the_target_refuses_whitespace_only_versions(
    path: Path, definition: str
) -> None:
    """Both published schemas that carry the target tuple apply the same version rule."""
    schema = json.loads(path.read_text(encoding="utf-8"))
    validator = Draft202012Validator({"$ref": f"#/$defs/{definition}", "$defs": schema["$defs"]})
    assert list(validator.iter_errors(TARGET)) == []
    for field in VERSION_FIELDS:
        errors = list(validator.iter_errors({**TARGET, field: "\u3000"}))
        assert [error.validator for error in errors] == ["pattern"]


def test_target_versions_keep_their_exact_text() -> None:
    """A version with surrounding space is kept verbatim; it is still an exact value."""
    target = QualificationTarget.model_validate({**TARGET, "firmware_version": " 1.2.3"})
    assert target.firmware_version == " 1.2.3"


@pytest.mark.parametrize("field", ["site_ids", "measure_ids", "actuator_ids"])
@pytest.mark.parametrize("values", [["b.id", "a.id"], ["a.id", "a.id"]])
def test_target_identifier_tuples_are_unique_and_ascending(field: str, values: list[str]) -> None:
    """Descending or duplicated tuple members are refused for every identifier tuple."""
    with pytest.raises(
        ValidationError, match="target identifier tuples must be unique and ascending"
    ):
        QualificationTarget.model_validate({**TARGET, field: values})


def test_target_accepts_an_actuator_only_or_measure_only_tuple() -> None:
    """Either a measure or an actuator alone qualifies a tuple."""
    assert QualificationTarget.model_validate({**TARGET, "measure_ids": []}).actuator_ids == (
        "audio.left",
    )
    assert QualificationTarget.model_validate({**TARGET, "actuator_ids": []}).measure_ids == (
        "eeg.raw",
    )


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ("public_key_b64", "detached Ed25519 signature is invalid"),
        ("signature_b64", "detached Ed25519 signature is invalid"),
    ],
)
def test_detached_signatures_refuse_text_that_is_not_base64(field: str, message: str) -> None:
    """Characters outside the base64 alphabet are refused, not silently dropped."""
    proof = _signature("ab" * 32)
    proof[field] = "!" * len(proof[field])
    with pytest.raises(ValidationError, match=message):
        DetachedSignature.model_validate(proof)


def test_detached_signatures_refuse_keys_and_signatures_of_the_wrong_length() -> None:
    """Base64 of the right width but the wrong decoded length is refused."""
    proof = _signature("ab" * 32)
    short_key = base64.b64encode(b"\x00" * 31).decode()
    assert len(short_key) == 44
    with pytest.raises(ValidationError, match="detached Ed25519 signature is invalid"):
        DetachedSignature.model_validate({**proof, "public_key_b64": short_key})
    long_signature = base64.b64encode(b"\x00" * 66).decode()
    assert len(long_signature) == 88
    with pytest.raises(ValidationError, match="detached Ed25519 signature is invalid"):
        DetachedSignature.model_validate({**proof, "signature_b64": long_signature})


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ({"observed_at": "2026-07-30T18:00:00"}, "observed_at must include a UTC offset"),
        ({"expires_at": "2026-08-30T18:00:00"}, "expires_at must include a UTC offset"),
        ({"expires_at": DATASET["observed_at"]}, "evidence expires_at must follow observed_at"),
        ({"expires_at": "2026-07-30T17:00:00Z"}, "evidence expires_at must follow observed_at"),
        (
            {"resolves_evidence_ids": ["evidence.b", "evidence.a"]},
            "resolves_evidence_ids must be unique and ascending",
        ),
        (
            {"resolves_evidence_ids": [DATASET["evidence_id"]]},
            "evidence cannot resolve itself",
        ),
        ({"severity": "mild"}, "severity is only valid for adverse evidence"),
        (
            {"resolves_evidence_ids": ["evidence.negative.1"]},
            "only corrective action evidence may resolve prior evidence",
        ),
    ],
)
def test_evidence_refuses_each_semantic_fault(mutation: dict[str, Any], message: str) -> None:
    """Each evidence rule refuses one mutation of the dataset evidence fixture."""
    with pytest.raises(ValidationError, match=message):
        QualificationEvidence.model_validate({**DATASET, **mutation})


def test_evidence_signature_must_sign_the_artifact_digest() -> None:
    """A valid signature over another digest does not authenticate this artifact."""
    with pytest.raises(ValidationError, match="signature digest must match artifact_sha256"):
        QualificationEvidence.model_validate({**DATASET, "signature": _signature("ab" * 32)})
    signed = QualificationEvidence.model_validate(
        {**DATASET, "signature": _signature(DATASET["artifact_sha256"])}
    )
    assert signed.signature is not None
    assert signed.signature.signed_sha256 == DATASET["artifact_sha256"]


def test_evidence_kinds_bind_their_result_and_resolution() -> None:
    """Adverse needs a negative result; corrective needs a positive one; both are accepted."""
    with pytest.raises(ValidationError, match="adverse evidence requires negative result"):
        QualificationEvidence.model_validate({**ADVERSE, "result": "inconclusive"})
    with pytest.raises(ValidationError, match="corrective action requires positive result"):
        QualificationEvidence.model_validate({**CORRECTIVE, "result": "negative"})
    assert QualificationEvidence.model_validate(ADVERSE).severity is not None
    assert QualificationEvidence.model_validate(CORRECTIVE).resolves_evidence_ids == (
        "evidence.negative.1",
    )
    assert QualificationEvidence.model_validate(NEGATIVE).severity is None


def test_timestamps_are_normalised_to_utc() -> None:
    """An offset timestamp is stored as the same instant in UTC."""
    evidence = QualificationEvidence.model_validate(
        {
            **DATASET,
            "observed_at": "2026-07-30T20:00:00+02:00",
            "expires_at": "2026-07-31T20:00:00+02:00",
        }
    )
    assert evidence.observed_at == datetime(2026, 7, 30, 18, tzinfo=UTC)
    assert evidence.observed_at.tzinfo is UTC
    assert evidence.expires_at == datetime(2026, 7, 31, 18, tzinfo=UTC)


@pytest.mark.parametrize(
    ("limitations", "message"),
    [
        (["  "], "limitations must contain 1 to 512 characters"),
        (["x" * 513], "limitations must contain 1 to 512 characters"),
        (["b", "a"], "limitations must be unique and ascending"),
        (["a ", " a"], "limitations must be unique and ascending"),
    ],
)
def test_claim_creation_refuses_blank_long_or_unordered_limitations(
    limitations: list[str], message: str
) -> None:
    """Limitations are stripped before their bounds and order are checked."""
    with pytest.raises(ValidationError, match=message):
        QualificationClaimCreate.model_validate(
            {**EXAMPLES["create_request"], "limitations": limitations}
        )


def test_claim_creation_strips_limitations_and_refuses_naive_expiry_and_repeated_evidence() -> None:
    """Creation keeps stripped limitations and refuses naive expiry or a repeated evidence id."""
    created = QualificationClaimCreate.model_validate(
        {**EXAMPLES["create_request"], "limitations": [" a", "b "]}
    )
    assert created.limitations == ("a", "b")
    with pytest.raises(ValidationError, match="expires_at must include a UTC offset"):
        QualificationClaimCreate.model_validate(
            {**EXAMPLES["create_request"], "expires_at": "2027-07-30T18:01:00"}
        )
    with pytest.raises(ValidationError, match="evidence ids must be unique"):
        QualificationClaimCreate.model_validate(
            {**EXAMPLES["create_request"], "evidence": [DATASET, DATASET]}
        )


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ({"evidence": [NEGATIVE, NEGATIVE]}, "appended evidence ids must be unique"),
        ({"limitations": [""]}, "limitations must contain 1 to 512 characters"),
        ({"limitations": ["y" * 513]}, "limitations must contain 1 to 512 characters"),
        ({"limitations": ["b", "a"]}, "limitations must be unique and ascending"),
        ({"limitations": ["a", "a "]}, "limitations must be unique and ascending"),
        ({"expires_at": "2027-07-30T18:01:00"}, "expires_at must include a UTC offset"),
        ({"evidence": []}, "at least 1 item"),
        ({"expected_version": 0}, "greater than or equal to 1"),
    ],
)
def test_evidence_append_refuses_each_fault(mutation: dict[str, Any], message: str) -> None:
    """An append needs a version, new unique evidence and well-formed limitations."""
    request = {"expected_version": 1, "evidence": [NEGATIVE], **mutation}
    with pytest.raises(ValidationError, match=message):
        QualificationEvidenceAppend.model_validate(request)


def test_evidence_append_accepts_ordered_limitations_or_none() -> None:
    """Ordered limitations are accepted and an omitted list keeps the claim's own."""
    kept = QualificationEvidenceAppend.model_validate(
        {"expected_version": 1, "evidence": [NEGATIVE]}
    )
    assert kept.limitations is None
    replaced = QualificationEvidenceAppend.model_validate(
        {
            "expected_version": 2,
            "evidence": [NEGATIVE, CORRECTIVE],
            "limitations": ["a", "b"],
            "expires_at": "2027-07-30T20:01:00+02:00",
        }
    )
    assert replaced.limitations == ("a", "b")
    assert replaced.expires_at == datetime(2027, 7, 30, 18, 1, tzinfo=UTC)


def test_transition_requests_name_evidence_in_ascending_order() -> None:
    """Transition evidence ids must be unique and ascending."""
    request = {"expected_version": 1, "target_status": "under_review", "reason_code": "review"}
    for evidence_ids in (["evidence.b", "evidence.a"], ["evidence.a", "evidence.a"]):
        with pytest.raises(ValidationError, match="evidence_ids must be unique and ascending"):
            QualificationTransitionRequest.model_validate({**request, "evidence_ids": evidence_ids})
    accepted = QualificationTransitionRequest.model_validate(
        {**request, "evidence_ids": ["evidence.a", "evidence.b"]}
    )
    assert accepted.target_status is QualificationStatus.UNDER_REVIEW


def test_claims_and_audit_events_refuse_naive_timestamps() -> None:
    """Claim and audit timestamps need an offset; an expiry-free claim is accepted."""
    draft = EXAMPLES["draft_claim"]
    with pytest.raises(ValidationError, match="timestamp must include a UTC offset"):
        QualificationClaim.model_validate({**draft, "created_at": "2026-07-30T18:00:00"})
    assert QualificationClaim.model_validate({**draft, "expires_at": None}).expires_at is None
    event = {
        "event_id": "event.1",
        "qualification_id": draft["qualification_id"],
        "claim_version": 1,
        "operator_id": "operator.1",
        "action": "claim_created",
        "to_status": "draft",
        "reason_code": "initial_draft",
        "occurred_at": "2026-07-30T18:00:00",
        "event_sha256": "5" * 64,
    }
    with pytest.raises(ValidationError, match="occurred_at must include a UTC offset"):
        QualificationAuditEvent.model_validate(event)
    eastern = timezone(timedelta(hours=-5))
    accepted = QualificationAuditEvent.model_validate(
        {**event, "occurred_at": datetime(2026, 7, 30, 13, tzinfo=eastern)}
    )
    assert accepted.occurred_at == datetime(2026, 7, 30, 18, tzinfo=UTC)


def test_canonical_wire_form_refuses_a_claim_whose_digest_does_not_match() -> None:
    """A claim edited after hashing is not serialised as canonical."""
    claim = QualificationClaim.model_validate(EXAMPLES["draft_claim"])
    edited = claim.model_copy(update={"operator_id": "operator.other"})
    assert claim.verify_hash()
    assert not edited.verify_hash()
    with pytest.raises(ValueError, match="qualification claim digest mismatch"):
        canonical_qualification_json(edited)
