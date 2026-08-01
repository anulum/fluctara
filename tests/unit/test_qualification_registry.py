# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Qualification Registry Tests
"""Immutable history, owner scope, expiry, and transition safety tests."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.contracts.qualification import (
    QualificationClaimCreate,
    QualificationEvidence,
    QualificationEvidenceAppend,
    QualificationStatus,
    QualificationTransitionRequest,
)
from fluctara.db.models import Base, QualificationAuditRecord
from fluctara.qualification.registry import (
    QualificationConflictError,
    QualificationNotFoundError,
    QualificationRegistry,
    QualificationTransitionError,
)

FIXTURE = Path("tests/fixtures/qualification_claim_v1_examples.json")

_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


class Clock:
    def __init__(self) -> None:
        self.value = datetime(2026, 7, 30, 18, 30, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.value


@pytest.fixture()
def db() -> Iterator[Session]:
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    with _Session() as session:
        yield session


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


def _registry(db: Session, clock: Clock | None = None) -> QualificationRegistry:
    return QualificationRegistry(db, now=clock or Clock())


def _create(
    registry: QualificationRegistry,
    examples: dict[str, Any],
    *,
    owner: str = "alice",
) -> Any:
    return registry.create_claim(
        owner,
        f"{owner}.operator",
        QualificationClaimCreate.model_validate(examples["create_request"]),
    )


def _transition(
    registry: QualificationRegistry,
    claim: Any,
    target: QualificationStatus,
    *,
    evidence_ids: tuple[str, ...] = ("evidence.dataset.1",),
) -> Any:
    return registry.transition(
        "alice",
        "alice.operator",
        claim.qualification_id,
        QualificationTransitionRequest(
            expected_version=claim.version,
            target_status=target,
            reason_code=f"move.{target.value}",
            evidence_ids=evidence_ids,
        ),
    )


def test_positive_evidence_required_for_active_status(
    db: Session,
    examples: dict[str, Any],
) -> None:
    registry = _registry(db)
    draft = _create(registry, examples)
    with pytest.raises(QualificationTransitionError, match="requires evidence"):
        _transition(registry, draft, QualificationStatus.UNDER_REVIEW, evidence_ids=())
    review = _transition(registry, draft, QualificationStatus.UNDER_REVIEW)
    qualified = _transition(registry, review, QualificationStatus.QUALIFIED)
    assert qualified.status is QualificationStatus.QUALIFIED
    assert qualified.version == 3
    assert qualified.verify_hash()


def test_negative_evidence_is_retained_and_quarantines_active_claim(
    db: Session,
    examples: dict[str, Any],
) -> None:
    registry = _registry(db)
    draft = _create(registry, examples)
    review = _transition(registry, draft, QualificationStatus.UNDER_REVIEW)
    qualified = _transition(registry, review, QualificationStatus.QUALIFIED)
    suspended = registry.append_evidence(
        "alice",
        "alice.operator",
        qualified.qualification_id,
        QualificationEvidenceAppend(
            expected_version=qualified.version,
            evidence=(examples["negative_evidence"],),
        ),
    )
    assert suspended.status is QualificationStatus.SUSPENDED
    assert len(suspended.evidence) == 2
    versions = registry.list_versions("alice", suspended.qualification_id)
    assert versions[2].status is QualificationStatus.QUALIFIED
    assert versions[3].status is QualificationStatus.SUSPENDED
    assert registry.verify_audit_chain("alice", suspended.qualification_id)


def test_unresolved_negative_blocks_requalification_until_corrected(
    db: Session,
    examples: dict[str, Any],
) -> None:
    registry = _registry(db)
    draft = _create(registry, examples)
    review = _transition(registry, draft, QualificationStatus.UNDER_REVIEW)
    qualified = _transition(registry, review, QualificationStatus.QUALIFIED)
    suspended = registry.append_evidence(
        "alice",
        "alice.operator",
        qualified.qualification_id,
        QualificationEvidenceAppend(
            expected_version=qualified.version,
            evidence=(examples["negative_evidence"],),
        ),
    )
    review_again = _transition(
        registry,
        suspended,
        QualificationStatus.UNDER_REVIEW,
        evidence_ids=("evidence.negative.1",),
    )
    with pytest.raises(QualificationTransitionError, match="unresolved negative"):
        _transition(registry, review_again, QualificationStatus.QUALIFIED)
    corrected = registry.append_evidence(
        "alice",
        "alice.operator",
        review_again.qualification_id,
        QualificationEvidenceAppend(
            expected_version=review_again.version,
            evidence=(examples["corrective_evidence"],),
        ),
    )
    restored = _transition(
        registry,
        corrected,
        QualificationStatus.QUALIFIED,
        evidence_ids=("evidence.corrective.1", "evidence.dataset.1"),
    )
    assert restored.status is QualificationStatus.QUALIFIED
    assert {item.evidence_id for item in restored.evidence} == {
        "evidence.corrective.1",
        "evidence.dataset.1",
        "evidence.negative.1",
    }


def test_limited_status_requires_limitations_and_qualified_rejects_them(
    db: Session,
    examples: dict[str, Any],
) -> None:
    request = dict(examples["create_request"])
    request["limitations"] = ["site must be supervised"]
    registry = _registry(db)
    draft = registry.create_claim(
        "alice",
        "alice.operator",
        QualificationClaimCreate.model_validate(request),
    )
    review = _transition(registry, draft, QualificationStatus.UNDER_REVIEW)
    with pytest.raises(QualificationTransitionError, match="cannot carry"):
        _transition(registry, review, QualificationStatus.QUALIFIED)
    limited = _transition(registry, review, QualificationStatus.LIMITED)
    assert limited.limitations == ("site must be supervised",)


def test_owner_scope_and_optimistic_version_are_fail_closed(
    db: Session,
    examples: dict[str, Any],
) -> None:
    registry = _registry(db)
    draft = _create(registry, examples)
    with pytest.raises(QualificationNotFoundError):
        registry.get_claim("bob", draft.qualification_id)
    assert registry.list_claims("bob") == ()
    with pytest.raises(QualificationConflictError, match="expected version"):
        registry.transition(
            "alice",
            "alice.operator",
            draft.qualification_id,
            QualificationTransitionRequest(
                expected_version=99,
                target_status=QualificationStatus.UNDER_REVIEW,
                reason_code="stale",
                evidence_ids=("evidence.dataset.1",),
            ),
        )


def test_query_dimensions_and_automatic_expiry_are_audited(
    db: Session,
    examples: dict[str, Any],
) -> None:
    clock = Clock()
    registry = _registry(db, clock)
    draft = _create(registry, examples)
    assert registry.list_claims("alice", device_id="device.alpha") == (draft,)
    assert registry.list_claims("alice", measure_id="missing") == ()
    clock.value = datetime(2028, 1, 1, tzinfo=UTC)
    expired = registry.get_claim("alice", draft.qualification_id)
    assert expired.status is QualificationStatus.EXPIRED
    assert expired.version == 2
    assert registry.list_audit("alice", draft.qualification_id)[-1].action == "automatic_expiry"


def test_audit_chain_detects_tampering(db: Session, examples: dict[str, Any]) -> None:
    registry = _registry(db)
    draft = _create(registry, examples)
    assert registry.verify_audit_chain("alice", draft.qualification_id)
    row = db.query(QualificationAuditRecord).one()
    row.reason_code = "tampered"
    db.commit()
    assert not registry.verify_audit_chain("alice", draft.qualification_id)


def test_corrective_evidence_can_only_resolve_prior_harm(
    db: Session,
    examples: dict[str, Any],
) -> None:
    registry = _registry(db)
    draft = _create(registry, examples)
    invalid = dict(examples["corrective_evidence"])
    invalid["resolves_evidence_ids"] = ["evidence.dataset.1"]
    with pytest.raises(QualificationTransitionError, match="non-harmful"):
        registry.append_evidence(
            "alice",
            "alice.operator",
            draft.qualification_id,
            QualificationEvidenceAppend(
                expected_version=draft.version,
                evidence=(QualificationEvidence.model_validate(invalid),),
            ),
        )
