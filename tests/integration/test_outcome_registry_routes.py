# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Outcome Registry Route Tests
"""Authenticated HTTP tests against the real relational outcome registry."""

from __future__ import annotations

import json
from collections.abc import Iterator
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base, OutcomeRegistryRevisionRecord
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

FIXTURE = Path("tests/fixtures/outcome_registry_v1_examples.json")

_ENGINE = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_Session = sessionmaker(bind=_ENGINE, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _Session()
    try:
        yield db
    finally:
        db.close()


_APP = create_app()
_APP.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(_ENGINE)
    Base.metadata.create_all(_ENGINE)
    yield


@pytest.fixture
def app() -> FastAPI:
    return _APP


def _client(app: FastAPI, user_id: str) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _payload() -> dict[str, Any]:
    examples = json.loads(FIXTURE.read_text())
    payload: dict[str, Any] = deepcopy(examples["self_regulation"])
    return payload


def _revision_payload(
    created: dict[str, Any],
    *,
    expected_revision: int = 1,
    context_of_use: str = "Revised non-clinical self-regulation research",
) -> dict[str, Any]:
    return {
        "expected_revision": expected_revision,
        "context_of_use": context_of_use,
        "outcomes": created["outcomes"],
        "analyses": created["analyses"],
        "provenance_refs": created["provenance_refs"],
    }


def test_authenticated_registry_lifecycle_and_owner_isolation(app: FastAPI) -> None:
    owner = _client(app, "owner.research")
    other = _client(app, "other.research")
    created_response = owner.post("/api/v1/outcome-registries", json=_payload())
    assert created_response.status_code == 201, created_response.text
    created = created_response.json()
    registry_id = created["registry_id"]

    assert created["schema"] == "fluctara.outcome-registry.v1"
    assert created["revision"] == 1
    assert owner.get(f"/api/v1/outcome-registries/{registry_id}").json() == created
    assert owner.get("/api/v1/outcome-registries").json() == [created]
    assert owner.get(
        "/api/v1/outcome-registries",
        params={"context_of_use": created["context_of_use"]},
    ).json() == [created]
    assert (
        owner.get("/api/v1/outcome-registries", params={"context_of_use": "Absent context"}).json()
        == []
    )
    assert other.get("/api/v1/outcome-registries").json() == []
    foreign = other.get(f"/api/v1/outcome-registries/{registry_id}")
    assert (foreign.status_code, foreign.json()) == (404, {"detail": "outcome registry not found"})

    revised_response = owner.post(
        f"/api/v1/outcome-registries/{registry_id}/revisions",
        json=_revision_payload(created),
    )
    assert revised_response.status_code == 201, revised_response.text
    revised = revised_response.json()
    assert revised["revision"] == 2
    assert revised["previous_revision_sha256"] == created["registry_sha256"]
    assert owner.get(f"/api/v1/outcome-registries/{registry_id}").json() == revised
    assert owner.get(f"/api/v1/outcome-registries/{registry_id}/history").json() == [
        created,
        revised,
    ]
    assert owner.get(f"/api/v1/outcome-registries/{registry_id}/integrity").json() == {
        "registry_id": registry_id,
        "valid": True,
    }


def test_authentication_validation_conflicts_and_absent_registry(app: FastAPI) -> None:
    anonymous = TestClient(app)
    assert anonymous.get("/api/v1/outcome-registries").status_code == 401

    owner = _client(app, "owner.research")
    payload = _payload()
    created_response = owner.post("/api/v1/outcome-registries", json=payload)
    assert created_response.status_code == 201
    created = created_response.json()
    registry_id = created["registry_id"]

    duplicate = owner.post("/api/v1/outcome-registries", json=payload)
    assert (duplicate.status_code, duplicate.json()) == (
        409,
        {"detail": "outcome registry id already exists"},
    )
    stale = owner.post(
        f"/api/v1/outcome-registries/{registry_id}/revisions",
        json=_revision_payload(created, expected_revision=2),
    )
    assert (stale.status_code, stale.json()) == (
        409,
        {"detail": "expected revision 2, current revision is 1"},
    )
    unchanged = owner.post(
        f"/api/v1/outcome-registries/{registry_id}/revisions",
        json=_revision_payload(created, context_of_use=created["context_of_use"]),
    )
    assert (unchanged.status_code, unchanged.json()) == (
        409,
        {"detail": "registry revision must change canonical content"},
    )
    invalid = deepcopy(payload)
    invalid["outcomes"] = []
    assert owner.post("/api/v1/outcome-registries", json=invalid).status_code == 422
    assert owner.get("/api/v1/outcome-registries", params={"context_of_use": ""}).status_code == 422

    absent = "registry.absent"
    for suffix in ("", "/history", "/integrity"):
        missing = owner.get(f"/api/v1/outcome-registries/{absent}{suffix}")
        assert (missing.status_code, missing.json()) == (
            404,
            {"detail": "outcome registry not found"},
        )
    missing_revision = owner.post(
        f"/api/v1/outcome-registries/{absent}/revisions",
        json=_revision_payload(created),
    )
    assert (missing_revision.status_code, missing_revision.json()) == (
        404,
        {"detail": "outcome registry not found"},
    )


def test_tampering_fails_closed_across_every_read_and_revision_route(app: FastAPI) -> None:
    owner = _client(app, "owner.research")
    created_response = owner.post("/api/v1/outcome-registries", json=_payload())
    assert created_response.status_code == 201
    created = created_response.json()
    registry_id = created["registry_id"]

    with _Session.begin() as db:
        db.execute(
            update(OutcomeRegistryRevisionRecord)
            .where(OutcomeRegistryRevisionRecord.registry_id == registry_id)
            .values(registry_json="{invalid")
        )

    assert owner.get("/api/v1/outcome-registries").status_code == 503
    assert owner.get(f"/api/v1/outcome-registries/{registry_id}").status_code == 503
    assert owner.get(f"/api/v1/outcome-registries/{registry_id}/history").status_code == 503
    assert owner.get(f"/api/v1/outcome-registries/{registry_id}/integrity").status_code == 503
    assert (
        owner.post(
            f"/api/v1/outcome-registries/{registry_id}/revisions",
            json=_revision_payload(created),
        ).status_code
        == 503
    )
