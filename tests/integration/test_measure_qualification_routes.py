# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Measure Qualification Route Tests
"""Real authenticated V3 routes, operator checks, BOLA and integrity failure."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base, MeasureQualificationRevisionRecord
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.qualification_support import current_claim_request

FIXTURE = Path("tests/fixtures/measure_qualification_v1_examples.json")
BASE_FIXTURE = Path("tests/fixtures/qualification_claim_v1_examples.json")
API = "/api/v1/measure-qualifications"
BASE_API = "/api/v1/qualification/claims"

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
def _fresh_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    monkeypatch.delenv("FLUCTARA_OPERATOR_USERS", raising=False)
    yield


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    """Load the canonical measurement evidence and review requests for the route matrix."""
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def base_example() -> dict[str, Any]:
    """Load the prerequisite claim that each actual measurement pipeline references."""
    payload = json.loads(BASE_FIXTURE.read_text(encoding="utf-8"))
    return current_claim_request(payload["create_request"])


def _as(user_id: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _operator(monkeypatch: pytest.MonkeyPatch, user_id: str = "measure-operator") -> TestClient:
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", user_id)
    return _as(user_id)


def _create_pipeline(
    client: TestClient,
    examples: dict[str, Any],
    base_example: dict[str, Any],
) -> dict[str, Any]:
    base = client.post(BASE_API, json=base_example)
    assert base.status_code == 201
    request = dict(examples["create_request"])
    request["base_claim_version"] = base.json()["version"]
    request["base_claim_sha256"] = base.json()["claim_sha256"]
    created = client.post(API, json=request)
    assert created.status_code == 201
    return cast(dict[str, Any], created.json())


def test_complete_verification_route_round_trip(
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
    base_example: dict[str, Any],
) -> None:
    """Refuse an elapsed stage expiry, then verify and retain the pipeline and its history."""
    client = _operator(monkeypatch)
    templates = client.get(f"{API}/templates")
    assert templates.status_code == 200
    assert [item["stage"] for item in templates.json()] == [
        "verification",
        "analytical_validation",
        "clinical_validation",
    ]
    created = _create_pipeline(client, examples, base_example)
    aggregate_id = created["measure_qualification_id"]

    positive = {**examples["verification_positive"], "expires_at": base_example["expires_at"]}
    retained = client.post(
        f"{API}/{aggregate_id}/evidence",
        json={
            "expected_revision": 1,
            "evidence": [positive],
            "reviews": [examples["verification_review"]],
        },
    )
    assert retained.status_code == 200
    started = client.post(
        f"{API}/{aggregate_id}/transitions",
        json={
            "expected_revision": 2,
            "stage": "verification",
            "target_state": "in_progress",
        },
    )
    assert started.status_code == 200
    expired = client.post(
        f"{API}/{aggregate_id}/transitions",
        json={
            "expected_revision": 3,
            "stage": "verification",
            "target_state": "passed",
            "evidence_ids": ["measure-evidence.verification.positive"],
            "review_ids": ["measure-review.verification.engineering"],
            "expires_at": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
        },
    )
    assert expired.status_code == 422
    assert expired.json()["detail"] == "active stage requires a future expiry"
    assert client.get(f"{API}/{aggregate_id}").json() == started.json()
    assert len(client.get(f"{API}/{aggregate_id}/history").json()) == 3
    passed = client.post(
        f"{API}/{aggregate_id}/transitions",
        json={
            "expected_revision": 3,
            "stage": "verification",
            "target_state": "passed",
            "evidence_ids": ["measure-evidence.verification.positive"],
            "review_ids": ["measure-review.verification.engineering"],
            "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        },
    )
    assert passed.status_code == 200
    assert passed.json()["stages"][0]["state"] == "passed"
    assert client.get(f"{API}/{aggregate_id}").json() == passed.json()
    assert client.get(API).json() == [passed.json()]
    assert client.get(f"{API}?qualification_id={created['qualification_id']}").json() == [
        passed.json()
    ]
    assert client.get(f"{API}?context_of_use=missing").json() == []
    assert len(client.get(f"{API}/{aggregate_id}/history").json()) == 4
    assert client.get(f"{API}/{aggregate_id}/integrity").json() == {"valid": True}


def test_authentication_operator_gate_and_owner_scope(
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
    base_example: dict[str, Any],
) -> None:
    """Require an operator for writes and hide another account's pipeline and history."""
    assert TestClient(_app).get(f"{API}/templates").status_code == 401
    ordinary = _as("ordinary-measure-user")
    assert ordinary.post(API, json=examples["create_request"]).status_code == 403

    operator = _operator(monkeypatch)
    created = _create_pipeline(operator, examples, base_example)
    aggregate_id = created["measure_qualification_id"]
    outsider = _as("measure-outsider")
    assert outsider.get(API).json() == []
    for suffix in ("", "/history", "/integrity"):
        foreign = outsider.get(f"{API}/{aggregate_id}{suffix}")
        assert (foreign.status_code, foreign.json()) == (
            404,
            {"detail": "measure qualification not found"},
        )


def test_conflict_transition_and_integrity_errors_map_consistently(
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
    base_example: dict[str, Any],
) -> None:
    """Distinguish stale revisions, invalid transitions, absent claims and corrupted SQL."""
    client = _operator(monkeypatch)
    created = _create_pipeline(client, examples, base_example)
    aggregate_id = created["measure_qualification_id"]
    stale = client.post(
        f"{API}/{aggregate_id}/transitions",
        json={
            "expected_revision": 99,
            "stage": "verification",
            "target_state": "in_progress",
        },
    )
    assert (stale.status_code, stale.json()) == (
        409,
        {"detail": "expected revision 99, current revision is 1"},
    )
    invalid = client.post(
        f"{API}/{aggregate_id}/transitions",
        json={
            "expected_revision": 1,
            "stage": "verification",
            "target_state": "passed",
            "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        },
    )
    assert invalid.status_code == 422
    assert invalid.json()["detail"] == "transition not_evaluated->passed is not allowed"
    missing = client.post(
        API,
        json={
            **examples["create_request"],
            "measure_qualification_id": "measure-qualification.missing-base",
            "qualification_id": "qualification.missing",
        },
    )
    assert (missing.status_code, missing.json()) == (
        404,
        {"detail": "base qualification not found"},
    )
    missing_append = client.post(
        f"{API}/measure-qualification.missing/evidence",
        json={
            "expected_revision": 1,
            "evidence": [examples["verification_positive"]],
        },
    )
    assert (missing_append.status_code, missing_append.json()) == (
        404,
        {"detail": "measure qualification not found"},
    )

    with _Session() as db:
        db.execute(
            update(MeasureQualificationRevisionRecord)
            .where(MeasureQualificationRevisionRecord.measure_qualification_id == aggregate_id)
            .values(revision_json="{invalid")
        )
        db.commit()
    damaged = client.get(f"{API}/{aggregate_id}")
    assert damaged.status_code == 503
    assert damaged.json()["detail"] == "Measure qualification integrity check failed"
    assert client.get(API).status_code == 503
