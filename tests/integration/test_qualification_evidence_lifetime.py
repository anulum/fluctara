# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Qualification claim evidence deadlines
"""Exercise effective claim status and its audit trail across evidence deadlines."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from fluctara.api.v1 import qualification
from fluctara.db.deps import get_db
from fluctara.db.engine import get_session
from fluctara.db.models import QualificationAuditRecord
from fluctara.qualification.registry import QualificationRegistry

API = "/api/v1/qualification/claims"
FIXTURE = Path("tests/fixtures/qualification_claim_v1_examples.json")
DAY = timedelta(days=1)
pytestmark = pytest.mark.usefixtures("orm_tenant_storage")


@dataclass
class Decision:
    """Exercise one owner's real claim routes at a specified registry instant."""

    client: TestClient
    now: datetime
    examples: dict[str, Any]

    @property
    def url(self) -> str:
        """Return the path of the claim used throughout this test."""
        return f"{API}/{self.examples['create_request']['qualification_id']}"

    def positive(self, key: str, until: datetime | None = None) -> dict[str, Any]:
        """Keep the dataset from the published example and set the review window."""
        return {
            **self.examples["create_request"]["evidence"][0],
            "evidence_id": key,
            "observed_at": (self.now - DAY).isoformat(),
            "expires_at": until.isoformat() if until else None,
        }

    def transition(self, version: int, status: str, *ids: str) -> Response:
        """Make a versioned decision with explicit citations."""
        return self.client.post(
            f"{self.url}/transitions",
            json={
                "expected_version": version,
                "target_status": status,
                "reason_code": "operator.review",
                "evidence_ids": sorted(ids),
            },
        )

    def approve(
        self,
        evidence: list[dict[str, Any]],
        *ids: str,
        status: str = "qualified",
        expiry: datetime | None = None,
    ) -> dict[str, Any]:
        """Create the draft and review it before assigning an active status."""
        created = self.client.post(
            API,
            json={
                **self.examples["create_request"],
                "evidence": evidence,
                "limitations": ["Bench only"] if status == "limited" else [],
                "expires_at": expiry.isoformat() if expiry else None,
            },
        )
        assert created.status_code == 201, created.text
        review = self.transition(1, "under_review", *(item["evidence_id"] for item in evidence))
        assert review.status_code == 200, review.text
        active = self.transition(2, status, *ids)
        assert active.status_code == 200, active.text
        result: dict[str, Any] = active.json()
        return result

    def append(self, version: int, observation: dict[str, Any]) -> Response:
        """Append an observation without a new approval decision."""
        return self.client.post(
            f"{self.url}/evidence", json={"expected_version": version, "evidence": [observation]}
        )


@pytest.fixture
def decision(app: FastAPI, client: TestClient) -> Iterator[Decision]:
    """Bind the real registry clock while retaining authentication and per-request sessions."""
    exercise = Decision(client, datetime.now(UTC), json.loads(FIXTURE.read_text()))

    def registry(db: Session = Depends(get_db)) -> QualificationRegistry:
        """Read the decision instant once the route has acquired its database session."""
        return QualificationRegistry(db, now=lambda: exercise.now)

    assert qualification._registry not in app.dependency_overrides
    app.dependency_overrides[qualification._registry] = registry
    try:
        yield exercise
    finally:
        del app.dependency_overrides[qualification._registry]


@pytest.mark.parametrize("status", ["qualified", "limited"])
@pytest.mark.parametrize("via_filter", [False, True])
def test_only_the_approved_citations_can_keep_a_claim_active(
    decision: Decision, status: str, via_filter: bool
) -> None:
    """Ignore uncited positives from review or append and record the lapse exactly once."""
    deadline = decision.now + DAY
    decision.approve(
        [decision.positive("approved", deadline), decision.positive("uncited")],
        "approved",
        status=status,
    )
    added = decision.append(3, decision.positive("later"))
    assert added.status_code == 200, added.text
    before = added.json()
    decision.now = deadline - timedelta(microseconds=1)
    assert decision.client.get(decision.url).json() == before
    decision.now = deadline
    versions = f"{decision.url}/versions"
    audit = f"{decision.url}/audit"
    assert decision.client.get(versions).json()[-1] == before
    previous = decision.client.get(audit).json()
    assert len(previous) == 4
    if via_filter:
        assert decision.client.get(API, params={"status": status}).json() == []
        [after] = decision.client.get(API, params={"status": "suspended"}).json()
    else:
        after = decision.client.get(decision.url).json()
    assert after["status"] == "suspended"
    assert after["version"] == 5
    assert after["previous_claim_sha256"] == before["claim_sha256"]
    assert after["evidence"] == before["evidence"]
    assert after["limitations"] == before["limitations"]
    assert decision.client.get(API).json() == [after]
    assert decision.client.get(decision.url).json() == after
    assert decision.client.get(versions).json()[-2:] == [before, after]
    events = decision.client.get(audit).json()
    assert events[:-1] == previous
    event = events[-1]
    assert event["claim_version"] == after["version"]
    assert event["previous_event_sha256"] == previous[-1]["event_sha256"]
    assert event["from_status"] == status
    assert event["to_status"] == "suspended"
    assert event["operator_id"] == after["operator_id"] == "system.expiry"
    assert event["action"] == "automatic_suspension"
    assert event["reason_code"] == "positive_evidence_expired"
    assert event["evidence_ids"] == ["approved"]
    assert event["occurred_at"] == after["created_at"]
    with get_session() as db:
        registry = QualificationRegistry(db)
        assert registry.verify_audit_chain(before["operator_id"], before["qualification_id"])


@pytest.mark.parametrize("kind", ["negative_evidence", "adverse_evidence"])
def test_expired_correction_reopens_the_exact_retained_result(
    decision: Decision, kind: str
) -> None:
    """Expired harm still blocks an active claim once its last correction expires."""
    harm = decision.examples[kind] | {
        "observed_at": (decision.now - 3 * DAY).isoformat(),
        "expires_at": (decision.now - 2 * DAY).isoformat(),
    }
    correction = decision.examples["corrective_evidence"] | {
        "observed_at": (decision.now - DAY).isoformat(),
        "expires_at": (decision.now + DAY).isoformat(),
        "resolves_evidence_ids": [harm["evidence_id"]],
    }
    decision.approve([decision.positive("stable"), harm, correction], "stable")
    decision.now += DAY
    current = decision.client.get(decision.url).json()
    assert current["status"] == "suspended"
    event = decision.client.get(f"{decision.url}/audit").json()[-1]
    assert event["action"] == "automatic_suspension"
    assert event["reason_code"] == "correction_expired"
    assert event["evidence_ids"] == [harm["evidence_id"]]
    assert decision.transition(4, "under_review", "stable").status_code == 200
    assert decision.transition(5, "qualified", "stable").status_code == 422
    remedy = correction | {"evidence_id": "remedy", "expires_at": None}
    assert decision.append(5, remedy).status_code == 200
    assert decision.transition(6, "qualified", "stable").status_code == 200
    assert decision.client.get(decision.url).json()["status"] == "qualified"


@pytest.mark.parametrize("renew", [False, True])
def test_remaining_approved_support_is_enough(decision: Decision, renew: bool) -> None:
    """A second cited positive or a fresh approval can outlive the first citation."""
    deadline = decision.now + DAY
    observations = [decision.positive("early", deadline), decision.positive("stable")]
    if renew:
        decision.approve(observations, "early")
        decision.now = deadline
        assert decision.client.get(decision.url).json()["status"] == "suspended"
        assert decision.transition(4, "under_review", "stable").status_code == 200
        active = decision.transition(5, "qualified", "stable").json()
    else:
        active = decision.approve(observations, "early", "stable")
        decision.now = deadline
    assert active["status"] == "qualified"
    assert decision.client.get(decision.url).json() == active


@pytest.mark.parametrize("mutation", ["transition", "evidence"])
def test_stale_writer_sees_the_suspension_first(decision: Decision, mutation: str) -> None:
    """Materialise the lapse before a writer can rely on the previous version."""
    decision.approve([decision.positive("early", decision.now + DAY)], "early")
    decision.now += 2 * DAY
    if mutation == "transition":
        response = decision.transition(3, "revoked")
    else:
        response = decision.append(3, decision.positive("late"))
    assert response.status_code == 409
    current = decision.client.get(decision.url).json()
    assert current["status"] == "suspended"
    assert current["version"] == 4
    assert len(current["evidence"]) == 1


@pytest.mark.parametrize("revoked", [False, True])
def test_claim_deadline_and_revocation_take_priority(decision: Decision, revoked: bool) -> None:
    """Do not insert an intermediate suspension or revive a terminal claim."""
    deadline = decision.now + DAY
    decision.approve([decision.positive("early", deadline)], "early", expiry=deadline)
    if revoked:
        assert decision.transition(3, "revoked").status_code == 200
    decision.now = deadline
    current = decision.client.get(decision.url).json()
    assert current["status"] == ("revoked" if revoked else "expired")
    assert current["version"] == 4
    assert len(decision.client.get(f"{decision.url}/audit").json()) == 4


@pytest.mark.parametrize("damage", ["missing", "wrong_ids", "malformed", "wrong_shape"])
def test_damaged_approval_cannot_substitute_an_uncited_positive(
    decision: Decision, damage: str
) -> None:
    """Refuse to infer support or append an automatic version from a broken audit."""
    active = decision.approve(
        [decision.positive("early", decision.now + DAY), decision.positive("other")], "early"
    )
    with get_session() as db:
        approval = (
            (QualificationAuditRecord.owner_id == active["operator_id"])
            & (QualificationAuditRecord.qualification_id == active["qualification_id"])
            & (QualificationAuditRecord.claim_version == active["version"])
        )
        if damage == "missing":
            db.execute(delete(QualificationAuditRecord).where(approval))
        else:
            # An object has the same keys as the original citations but is not a list.
            stored = {"wrong_ids": '["other"]', "malformed": "[", "wrong_shape": '{"early":true}'}
            db.execute(
                update(QualificationAuditRecord)
                .where(approval)
                .values(evidence_ids_json=stored[damage])
            )
        db.commit()
    decision.now += DAY
    assert decision.client.get(decision.url).status_code == 409
    assert decision.client.get(API).status_code == 409
    assert decision.client.get(f"{decision.url}/versions").json()[-1] == active
    if damage in {"malformed", "wrong_shape"}:
        assert decision.client.get(f"{decision.url}/audit").status_code == 409
