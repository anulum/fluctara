# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Claim Policy Tests
"""Complete public promotion-firewall policy proof."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from fluctara.claims.contracts import (
    ClaimEvidenceStage,
    ClaimIntendedUse,
    ClaimLifecycleRevision,
    ClaimOrigin,
    ReviewerKind,
)
from fluctara.claims.policy import (
    ClaimPolicyViolation,
    corrected_stage,
    validate_build_eligibility,
    validate_initial_claim,
    validate_promotion,
)

NOW = datetime(2026, 8, 26, 12, tzinfo=UTC)
DIGEST = f"sha256:{'a' * 64}"


def _claim(**changes: object) -> ClaimLifecycleRevision:
    body: dict[str, object] = {
        "schema": "fluctara.claim-lifecycle.v1",
        "claim_id": "claim-1",
        "revision": 1,
        "owner_id": "owner",
        "statement": "Product statement",
        "origin": "evidence_review",
        "intended_use": "product_claim",
        "stage": "speculative",
        "disposition": "active",
        "source": {"source_id": "source", "source_version": "1", "source_sha256": DIGEST},
        "evidence": ({"graph_id": "graph", "graph_revision": 1, "graph_sha256": DIGEST},),
        "expires_at": NOW + timedelta(days=30),
        "recorded_at": NOW,
        "action": "submit",
        "reason": None,
        "reviewer_id": None,
        "reviewer_kind": None,
        "previous_record_sha256": None,
        "record_sha256": DIGEST,
        "integrity_mac": "b" * 64,
    }
    body.update(changes)
    return ClaimLifecycleRevision.model_validate(body)


@pytest.mark.parametrize(
    ("origin", "use", "stage"),
    [
        ("cultural_record", "cultural_context", "cultural"),
        ("experimental_lab", "exploratory_hypothesis", "exploratory"),
        ("evidence_review", "evidence_statement", "speculative"),
        ("evidence_review", "product_claim", "speculative"),
    ],
)
def test_valid_initial_claim_classes(origin: str, use: str, stage: str) -> None:
    """Each sanctioned origin begins at its conservative fixed stage."""

    validate_initial_claim(
        ClaimOrigin(origin),
        ClaimIntendedUse(use),
        ClaimEvidenceStage(stage),
    )


@pytest.mark.parametrize(
    ("origin", "use", "stage", "message"),
    [
        ("cultural_record", "product_claim", "cultural", "fixed uses"),
        ("experimental_lab", "exploratory_hypothesis", "measured", "fixed uses"),
        ("evidence_review", "product_claim", "measured", "begin as speculative"),
        ("evidence_review", "cultural_context", "speculative", "evidence or product"),
        ("evidence_review", "health_recommendation", "speculative", "outside current"),
    ],
)
def test_invalid_initial_claim_classes(
    origin: str,
    use: str,
    stage: str,
    message: str,
) -> None:
    """Relabelled cultural, Lab, health and pre-promoted content fail closed."""

    with pytest.raises(ClaimPolicyViolation, match=message):
        validate_initial_claim(
            ClaimOrigin(origin),
            ClaimIntendedUse(use),
            ClaimEvidenceStage(stage),
        )


def test_promotions_are_adjacent_human_clear_and_live() -> None:
    """The lifecycle advances one evidence stage only after accountable review."""

    stages = ["speculative", "exploratory", "measured", "analysed", "replicated"]
    targets = ["exploratory", "measured", "analysed", "replicated", "product_supported"]
    for stage, target in zip(stages, targets, strict=True):
        validate_promotion(
            _claim(stage=stage),  # type: ignore[arg-type]
            ClaimEvidenceStage(target),
            ReviewerKind.ACCOUNTABLE_HUMAN,
            evidence_clear=True,
            expires_at=NOW + timedelta(days=40),
            now=NOW,
        )

    cases = [
        (
            _claim(
                origin="cultural_record",
                intended_use="cultural_context",
                stage="cultural",
            ),
            "exploratory",
            "accountable_human",
            True,
            NOW + timedelta(days=1),
            "cannot be promoted",
        ),
        (
            _claim(disposition="revoked"),
            "exploratory",
            "accountable_human",
            True,
            NOW + timedelta(days=1),
            "inactive or expired",
        ),
        (
            _claim(expires_at=NOW),
            "exploratory",
            "accountable_human",
            True,
            NOW + timedelta(days=1),
            "inactive or expired",
        ),
        (
            _claim(),
            "exploratory",
            "automated_system",
            True,
            NOW + timedelta(days=1),
            "accountable human",
        ),
        (
            _claim(),
            "exploratory",
            "accountable_human",
            False,
            NOW + timedelta(days=1),
            "missing, withdrawn",
        ),
        (_claim(), "exploratory", "accountable_human", True, NOW, "future"),
        (
            _claim(stage="cultural"),
            "exploratory",
            "accountable_human",
            True,
            NOW + timedelta(days=1),
            "stage is invalid",
        ),
        (
            _claim(stage="product_supported"),
            "product_supported",
            "accountable_human",
            True,
            NOW + timedelta(days=1),
            "cannot be promoted further",
        ),
        (_claim(), "measured", "accountable_human", True, NOW + timedelta(days=1), "exactly one"),
        (
            _claim(stage="replicated", intended_use="evidence_statement"),
            "product_supported",
            "accountable_human",
            True,
            NOW + timedelta(days=1),
            "declared product claim",
        ),
    ]
    for current, target, reviewer, clear, expiry, message in cases:
        with pytest.raises(ClaimPolicyViolation, match=message):
            validate_promotion(
                current,
                ClaimEvidenceStage(target),
                ReviewerKind(reviewer),
                evidence_clear=clear,
                expires_at=expiry,
                now=NOW,
            )


@pytest.mark.parametrize(
    ("origin", "use", "expected"),
    [
        ("cultural_record", "cultural_context", "cultural"),
        ("experimental_lab", "exploratory_hypothesis", "exploratory"),
        ("evidence_review", "evidence_statement", "speculative"),
        ("evidence_review", "product_claim", "speculative"),
    ],
)
def test_corrections_reset_to_conservative_stage(origin: str, use: str, expected: str) -> None:
    """Corrected text never inherits a higher evidence maturity."""

    assert corrected_stage(ClaimOrigin(origin), ClaimIntendedUse(use)).value == expected


@pytest.mark.parametrize(
    ("origin", "use", "message"),
    [
        ("cultural_record", "product_claim", "remain cultural"),
        ("experimental_lab", "product_claim", "remain hypotheses"),
        ("evidence_review", "cultural_context", "evidence or product"),
        ("evidence_review", "health_recommendation", "outside current"),
    ],
)
def test_invalid_corrections_fail_closed(origin: str, use: str, message: str) -> None:
    """A correction cannot cross the immutable origin/use firewall."""

    with pytest.raises(ClaimPolicyViolation, match=message):
        corrected_stage(ClaimOrigin(origin), ClaimIntendedUse(use))


def test_build_eligibility_requires_current_product_supported_evidence() -> None:
    """Cultural, Lab, health, non-product, immature, revoked and expired claims fail."""

    valid = _claim(stage="product_supported")
    validate_build_eligibility(valid, now=NOW)
    cases = [
        (
            _claim(
                origin="cultural_record",
                intended_use="cultural_context",
                stage="cultural",
            ),
            "cannot authorize",
        ),
        (_claim(intended_use="health_recommendation"), "outside current"),
        (_claim(intended_use="evidence_statement"), "declared product"),
        (_claim(stage="replicated"), "product-supported"),
        (_claim(stage="product_supported", disposition="revoked"), "revoked or expired"),
        (_claim(stage="product_supported", expires_at=NOW), "revoked or expired"),
    ]
    for claim, message in cases:
        with pytest.raises(ClaimPolicyViolation, match=message):
            validate_build_eligibility(claim, now=NOW)
