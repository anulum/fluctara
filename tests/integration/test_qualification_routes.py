# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Qualification Route Tests
"""Authenticated qualification lifecycle, query, and BOLA route tests."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.qualification_support import current_claim_request

FIXTURE = Path("tests/fixtures/qualification_claim_v1_examples.json")
API = "/api/v1/qualification"

_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


def _override_db() -> Iterator[Any]:
    with _Session() as db:
        yield db


_app = create_app()
_app.dependency_overrides[get_db] = _override_db


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    """Load the published examples with a current deadline for new drafts."""
    payload = cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))
    payload["create_request"] = current_claim_request(payload["create_request"])
    return payload


def _as(user_id: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def test_expired_request_leaves_the_claim_id_available(examples: dict[str, Any]) -> None:
    """Reject an expired draft before writing its first version or reserving its id."""
    alice = _as("alice-qualification")
    request = examples["create_request"]
    expired = {**request, "expires_at": (datetime.now(UTC) - timedelta(days=1)).isoformat()}
    refused = alice.post(f"{API}/claims", json=expired)
    assert (refused.status_code, refused.json()) == (
        422,
        {"detail": "claim expiry must be in the future"},
    )
    assert alice.get(f"{API}/claims").json() == []
    created = alice.post(f"{API}/claims", json=request)
    assert created.status_code == 201
    draft = created.json()
    assert draft["qualification_id"] == request["qualification_id"]
    assert draft["version"] == 1
    assert datetime.fromisoformat(draft["expires_at"]) == datetime.fromisoformat(
        request["expires_at"]
    )


def test_claim_query_transition_and_history_round_trip(examples: dict[str, Any]) -> None:
    alice = _as("alice-qualification")
    created = alice.post(f"{API}/claims", json=examples["create_request"])
    assert created.status_code == 201
    draft = created.json()
    claim_id = draft["qualification_id"]
    assert draft["status"] == "draft"
    assert alice.get(f"{API}/claims/{claim_id}").json() == draft
    assert alice.get(f"{API}/claims?device_id=device.alpha").json() == [draft]
    assert alice.get(f"{API}/claims?measure_id=missing").json() == []

    review = alice.post(
        f"{API}/claims/{claim_id}/transitions",
        json={
            "expected_version": 1,
            "target_status": "under_review",
            "reason_code": "operator.review",
            "evidence_ids": ["evidence.dataset.1"],
        },
    )
    assert review.status_code == 200
    qualified = alice.post(
        f"{API}/claims/{claim_id}/transitions",
        json={
            "expected_version": 2,
            "target_status": "qualified",
            "reason_code": "evidence.accepted",
            "evidence_ids": ["evidence.dataset.1"],
        },
    )
    assert qualified.status_code == 200
    assert qualified.json()["status"] == "qualified"
    assert len(alice.get(f"{API}/claims/{claim_id}/versions").json()) == 3
    audit = alice.get(f"{API}/claims/{claim_id}/audit").json()
    assert [event["action"] for event in audit] == [
        "claim_created",
        "status_transition",
        "status_transition",
    ]


def test_adverse_evidence_quarantines_qualified_claim(examples: dict[str, Any]) -> None:
    alice = _as("alice-qualification")
    claim_id = alice.post(f"{API}/claims", json=examples["create_request"]).json()[
        "qualification_id"
    ]
    for version, target in ((1, "under_review"), (2, "qualified")):
        response = alice.post(
            f"{API}/claims/{claim_id}/transitions",
            json={
                "expected_version": version,
                "target_status": target,
                "reason_code": f"move.{target}",
                "evidence_ids": ["evidence.dataset.1"],
            },
        )
        assert response.status_code == 200
    suspended = alice.post(
        f"{API}/claims/{claim_id}/evidence",
        json={
            "expected_version": 3,
            "evidence": [examples["adverse_evidence"]],
        },
    )
    assert suspended.status_code == 200
    assert suspended.json()["status"] == "suspended"
    assert suspended.json()["version"] == 4


def test_foreign_owner_and_missing_claims_are_indistinguishable(
    examples: dict[str, Any],
) -> None:
    alice = _as("alice-qualification")
    claim_id = alice.post(f"{API}/claims", json=examples["create_request"]).json()[
        "qualification_id"
    ]
    bob = _as("bob-qualification")
    for path in (claim_id, "qualification.missing"):
        missing = bob.get(f"{API}/claims/{path}")
        assert (missing.status_code, missing.json()) == (404, {"detail": "qualification not found"})
    assert bob.get(f"{API}/claims").json() == []


def test_stale_version_and_unsupported_escalation_fail_closed(
    examples: dict[str, Any],
) -> None:
    alice = _as("alice-qualification")
    claim_id = alice.post(f"{API}/claims", json=examples["create_request"]).json()[
        "qualification_id"
    ]
    stale = alice.post(
        f"{API}/claims/{claim_id}/transitions",
        json={
            "expected_version": 99,
            "target_status": "under_review",
            "reason_code": "stale",
            "evidence_ids": ["evidence.dataset.1"],
        },
    )
    assert (stale.status_code, stale.json()) == (
        409,
        {"detail": "expected version 99, current version is 1"},
    )
    direct = alice.post(
        f"{API}/claims/{claim_id}/transitions",
        json={
            "expected_version": 1,
            "target_status": "qualified",
            "reason_code": "skip.review",
            "evidence_ids": ["evidence.dataset.1"],
        },
    )
    assert (direct.status_code, direct.json()) == (
        422,
        {"detail": "transition draft->qualified is not allowed"},
    )


def test_routes_require_authentication(examples: dict[str, Any]) -> None:
    client = TestClient(_app)
    assert client.post(f"{API}/claims", json=examples["create_request"]).status_code == 401


def test_claim_create_conflict_and_missing_or_conflicting_subresources(
    examples: dict[str, Any],
) -> None:
    """Duplicate claim creation returns 409; absent/foreign versions, audit and evidence fail."""
    alice = _as("alice-qualification")
    bob = _as("bob-qualification")
    created = alice.post(f"{API}/claims", json=examples["create_request"])
    assert created.status_code == 201
    claim_id = created.json()["qualification_id"]

    duplicate = alice.post(f"{API}/claims", json=examples["create_request"])
    assert duplicate.status_code == 409

    for suffix in ("versions", "audit"):
        for path in (claim_id, "qualification.missing"):
            missing = bob.get(f"{API}/claims/{path}/{suffix}")
            assert (missing.status_code, missing.json()) == (
                404,
                {"detail": "qualification not found"},
            )

    evidence_payload = {
        "expected_version": 1,
        "evidence": [examples["adverse_evidence"]],
    }
    foreign_evidence = bob.post(f"{API}/claims/{claim_id}/evidence", json=evidence_payload)
    assert (foreign_evidence.status_code, foreign_evidence.json()) == (
        404,
        {"detail": "qualification not found"},
    )
    stale_evidence = alice.post(
        f"{API}/claims/{claim_id}/evidence",
        json={"expected_version": 99, "evidence": [examples["adverse_evidence"]]},
    )
    assert stale_evidence.status_code == 409
