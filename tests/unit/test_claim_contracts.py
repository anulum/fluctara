# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Claim Contract Tests
"""Public contract validation and canonical lifecycle identity."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ValidationError

from fluctara.claims.contracts import (
    ClaimCorrection,
    ClaimLifecycleRevision,
    ClaimPromotion,
    ClaimRevocation,
    ClaimSubmission,
    claim_record_digest,
)

NOW = datetime(2026, 8, 26, 12, tzinfo=UTC)
DIGEST = f"sha256:{'a' * 64}"
MAC = "b" * 64


def _submission(**changes: object) -> dict[str, object]:
    body: dict[str, object] = {
        "idempotency_key": "submit-1",
        "statement": "This measured output is under review.",
        "origin": "evidence_review",
        "intended_use": "product_claim",
        "stage": "speculative",
        "source": {
            "source_id": "research-record-1",
            "source_version": "1",
            "source_sha256": DIGEST,
        },
        "evidence": ({"graph_id": "graph-1", "graph_revision": 1, "graph_sha256": DIGEST},),
        "expires_at": NOW + timedelta(days=30),
    }
    body.update(changes)
    return body


def _revision(**changes: object) -> dict[str, object]:
    body = {
        "schema": "fluctara.claim-lifecycle.v1",
        "claim_id": "claim-1",
        "revision": 1,
        "owner_id": "owner-1",
        "statement": "This measured output is under review.",
        "origin": "evidence_review",
        "intended_use": "product_claim",
        "stage": "speculative",
        "disposition": "active",
        "source": _submission()["source"],
        "evidence": _submission()["evidence"],
        "expires_at": NOW + timedelta(days=30),
        "recorded_at": NOW,
        "action": "submit",
        "reason": None,
        "reviewer_id": None,
        "reviewer_kind": None,
        "previous_record_sha256": None,
        "record_sha256": DIGEST,
        "integrity_mac": MAC,
    }
    body.update(changes)
    return body


def test_submission_normalises_time_and_requires_stable_evidence() -> None:
    """The public submission rejects ambiguity and canonicalises timestamps."""

    submission = ClaimSubmission.model_validate(_submission())
    assert submission.expires_at.tzinfo is UTC
    with pytest.raises(ValidationError, match="statement must be normalized"):
        ClaimSubmission.model_validate(_submission(statement=" padded "))
    with pytest.raises(ValidationError, match="UTC offset"):
        ClaimSubmission.model_validate(_submission(expires_at=datetime(2026, 9, 1)))
    duplicate = _submission()
    evidence = duplicate["evidence"]
    assert isinstance(evidence, list | tuple)
    duplicate["evidence"] = tuple(evidence) * 2
    with pytest.raises(ValidationError, match="unique and ascending"):
        ClaimSubmission.model_validate(duplicate)


def test_review_requests_reject_unnormalized_or_naive_values() -> None:
    """Promotion, correction and revocation keep exact human-entered text."""

    evidence = _submission()["evidence"]
    promotion = ClaimPromotion.model_validate(
        {
            "expected_revision": 1,
            "target_stage": "exploratory",
            "evidence": evidence,
            "reason": "Evidence reviewed",
            "expires_at": NOW + timedelta(days=10),
            "reviewer_kind": "accountable_human",
        }
    )
    assert promotion.expires_at.tzinfo is UTC
    with pytest.raises(ValidationError, match="reason must be normalized"):
        ClaimPromotion.model_validate({**promotion.model_dump(), "reason": " bad "})
    with pytest.raises(ValidationError, match="UTC offset"):
        ClaimPromotion.model_validate(
            {**promotion.model_dump(), "expires_at": datetime(2026, 9, 1)}
        )

    correction = ClaimCorrection.model_validate(
        {
            "expected_revision": 1,
            "statement": "Corrected statement",
            "intended_use": "evidence_statement",
            "evidence": evidence,
            "reason": "Corrected source",
            "expires_at": NOW + timedelta(days=10),
        }
    )
    assert correction.expires_at.tzinfo is UTC
    for field in ("statement", "reason"):
        with pytest.raises(ValidationError, match="correction text must be normalized"):
            ClaimCorrection.model_validate({**correction.model_dump(), field: " bad "})
    with pytest.raises(ValidationError, match="UTC offset"):
        ClaimCorrection.model_validate(
            {**correction.model_dump(), "expires_at": datetime(2026, 9, 1)}
        )

    assert ClaimRevocation(expected_revision=1, reason="Withdrawn").reason == "Withdrawn"
    with pytest.raises(ValidationError, match="reason must be normalized"):
        ClaimRevocation(expected_revision=1, reason=" withdrawn ")


def test_revision_lineage_actions_and_expiry_are_closed() -> None:
    """Revision records bind lineage, action reasons and human reviewer fields."""

    initial = ClaimLifecycleRevision.model_validate(
        _revision(expires_at=datetime(2000, 1, 1, tzinfo=UTC))
    )
    assert initial.expired is True
    assert initial.model_dump(by_alias=True)["schema"] == "fluctara.claim-lifecycle.v1"
    with pytest.raises(ValidationError, match="lineage is inconsistent"):
        ClaimLifecycleRevision.model_validate(_revision(previous_record_sha256=DIGEST))
    with pytest.raises(ValidationError, match="include a UTC offset"):
        ClaimLifecycleRevision.model_validate(_revision(recorded_at=datetime(2026, 8, 26)))
    with pytest.raises(ValidationError, match="requires reviewer"):
        ClaimLifecycleRevision.model_validate(
            _revision(revision=2, previous_record_sha256=DIGEST, action="promote", reason="ok")
        )
    promoted = ClaimLifecycleRevision.model_validate(
        _revision(
            revision=2,
            previous_record_sha256=DIGEST,
            action="promote",
            reason="ok",
            reviewer_id="reviewer",
            reviewer_kind="accountable_human",
        )
    )
    assert promoted.reviewer_id == "reviewer"
    with pytest.raises(ValidationError, match="reserved for promotion"):
        ClaimLifecycleRevision.model_validate(
            _revision(reviewer_id="reviewer", reviewer_kind="accountable_human")
        )
    with pytest.raises(ValidationError, match="reason-free first revision"):
        ClaimLifecycleRevision.model_validate(_revision(reason="unexpected"))
    with pytest.raises(ValidationError, match="require a reason"):
        ClaimLifecycleRevision.model_validate(
            _revision(revision=2, previous_record_sha256=DIGEST, action="correct")
        )


UNREPRESENTABLE_UTC = ("9999-12-31T23:59:59-14:00", "0001-01-01T00:00:00+01:00")


def _request_payloads(expires_at: str) -> dict[type[BaseModel], dict[str, object]]:
    evidence = _submission()["evidence"]
    return {
        ClaimSubmission: _submission(expires_at=expires_at),
        ClaimPromotion: {
            "expected_revision": 1,
            "target_stage": "exploratory",
            "evidence": evidence,
            "reason": "Evidence reviewed",
            "expires_at": expires_at,
            "reviewer_kind": "accountable_human",
        },
        ClaimCorrection: {
            "expected_revision": 1,
            "statement": "Corrected statement",
            "intended_use": "evidence_statement",
            "evidence": evidence,
            "reason": "Corrected source",
            "expires_at": expires_at,
        },
    }


@pytest.mark.parametrize("instant", UNREPRESENTABLE_UTC)
def test_timestamps_without_a_utc_form_are_field_errors(instant: str) -> None:
    """An offset instant outside the UTC range is a field error, never an OverflowError."""

    for model, payload in _request_payloads(instant).items():
        with pytest.raises(ValidationError, match="outside the representable UTC range") as caught:
            model.model_validate(payload)
        assert caught.value.errors()[0]["loc"] == ("expires_at",)
    for field in ("expires_at", "recorded_at"):
        with pytest.raises(ValidationError, match="outside the representable UTC range"):
            ClaimLifecycleRevision.model_validate(_revision(**{field: instant}))


def test_timestamps_at_the_edge_of_the_utc_range_are_kept() -> None:
    """The last and first representable UTC instants still validate unchanged."""

    latest = ClaimSubmission.model_validate(_submission(expires_at="9999-12-31T23:59:59+00:00"))
    assert latest.expires_at == datetime(9999, 12, 31, 23, 59, 59, tzinfo=UTC)
    earliest = ClaimLifecycleRevision.model_validate(
        _revision(recorded_at="0001-01-01T01:00:00+01:00")
    )
    assert earliest.recorded_at == datetime(1, 1, 1, tzinfo=UTC)


def test_canonical_digest_and_published_schema_match_runtime_record() -> None:
    """The checked-in JSON Schema validates the real serialized contract."""

    body = _revision()
    body.pop("record_sha256")
    body.pop("integrity_mac")
    first = claim_record_digest(body)
    second = claim_record_digest(dict(reversed(tuple(body.items()))))
    assert first == second
    with pytest.raises(TypeError, match="must be aware"):
        claim_record_digest({"at": datetime(2026, 8, 26)})
    with pytest.raises(TypeError, match="unsupported canonical claim value"):
        claim_record_digest({"unsupported": object()})
    assert claim_record_digest(
        {"model": ClaimRevocation(expected_revision=1, reason="reason")}
    ).startswith("sha256:")

    record = ClaimLifecycleRevision.model_validate(_revision())
    schema = json.loads(
        (Path(__file__).parents[2] / "schemas/fluctara.claim-lifecycle.v1.schema.json").read_text()
    )
    Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER).validate(
        record.model_dump(mode="json", by_alias=True)
    )
