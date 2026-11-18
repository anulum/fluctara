# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme Route Tests
"""Real authenticated catalogue routes, operator checks, BOLA, and replay."""

from __future__ import annotations

import json
from collections.abc import Iterator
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

FIXTURE = Path("tests/fixtures/programme_catalogue_v1.json")
API = "/api/v1/programmes"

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
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


def _as(user_id: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _operator(monkeypatch: pytest.MonkeyPatch, user_id: str = "alice-programmes") -> TestClient:
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", user_id)
    return _as(user_id)


def test_complete_catalogue_round_trip_and_deterministic_export(
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
) -> None:
    alice = _operator(monkeypatch)
    created = alice.post(API, json=examples["programme_create"])
    assert created.status_code == 201
    programme = created.json()
    assert alice.post(API, json=examples["programme_create"]).json() == programme

    version = alice.post(
        f"{API}/{programme['programme_id']}/versions",
        json=examples["version_create"],
    )
    assert version.status_code == 201
    active = alice.post(
        f"{API}/{programme['programme_id']}/versions/1.0.0/transitions",
        json={
            "idempotency_key": "programme.transition.route.1",
            "expected_revision": 2,
            "target": "active",
            "reason": "local metadata approved",
        },
    )
    assert active.status_code == 200
    assert active.json()["lifecycle"] == "active"

    asset = alice.post(
        f"{API}/{programme['programme_id']}/assets",
        json=examples["asset_create"],
    )
    assert asset.status_code == 201
    sku = alice.post(
        f"{API}/{programme['programme_id']}/skus",
        json=examples["sku_create"],
    )
    assert sku.status_code == 201
    assert sku.json()["local_only"] is True
    assert sku.json()["provider_product_created"] is False
    assert sku.json()["provider_price_created"] is False

    collection = alice.post(f"{API}/collections", json=examples["collection_create"])
    assert collection.status_code == 201
    membership = alice.put(
        f"{API}/collections/{collection.json()['collection_id']}/members",
        json={
            "idempotency_key": "programme.collection.members.route.1",
            "expected_revision": 1,
            "members": [
                {
                    "position": 1,
                    "programme_id": programme["programme_id"],
                    "version": "1.0.0",
                }
            ],
        },
    )
    assert membership.status_code == 200
    assert membership.json()["revision"] == 2

    assert alice.get(API).json()[0]["revision"] == 5
    assert alice.get(f"{API}/{programme['programme_id']}").status_code == 200
    assert alice.get(f"{API}/{programme['programme_id']}/versions").json() == [active.json()]
    assert alice.get(f"{API}/{programme['programme_id']}/versions/1.0.0").json() == active.json()
    assert alice.get(f"{API}/{programme['programme_id']}/assets").json() == [asset.json()]
    assert alice.get(f"{API}/{programme['programme_id']}/skus").json() == [sku.json()]
    assert alice.get(f"{API}/assets").json() == [asset.json()]
    assert alice.get(f"{API}/skus").json() == [sku.json()]
    assert alice.get(f"{API}/collections").json() == [membership.json()]
    assert (
        alice.get(f"{API}/collections/{collection.json()['collection_id']}").json()
        == membership.json()
    )
    assert len(alice.get(f"{API}/audit").json()) == 7
    first_export = alice.get(f"{API}/export")
    second_export = alice.get(f"{API}/export")
    assert first_export.status_code == 200
    assert first_export.json() == second_export.json()
    assert len(first_export.json()["audit"]) == 7


def test_mutations_require_operator_role_and_authentication(examples: dict[str, Any]) -> None:
    assert TestClient(_app).post(API, json=examples["programme_create"]).status_code == 401
    assert _as("ordinary-user").post(API, json=examples["programme_create"]).status_code == 403


def test_owner_scope_hides_foreign_and_missing_objects(
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
) -> None:
    alice = _operator(monkeypatch)
    programme_id = alice.post(API, json=examples["programme_create"]).json()["programme_id"]
    bob = _as("bob-programmes")
    assert bob.get(f"{API}/{programme_id}").status_code == 404
    assert bob.get(f"{API}/programme.missing").status_code == 404
    assert bob.get(API).json() == []
    assert bob.get(f"{API}/export").json()["programmes"] == []


def test_stale_revision_invalid_transition_and_key_reuse_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
) -> None:
    alice = _operator(monkeypatch)
    programme_id = alice.post(API, json=examples["programme_create"]).json()["programme_id"]
    stale = dict(examples["version_create"])
    stale["expected_revision"] = 99
    assert alice.post(f"{API}/{programme_id}/versions", json=stale).status_code == 409

    draft = alice.post(
        f"{API}/{programme_id}/versions",
        json=examples["version_create"],
    )
    assert draft.status_code == 201
    invalid = alice.post(
        f"{API}/{programme_id}/versions/1.0.0/transitions",
        json={
            "idempotency_key": "programme.transition.invalid.route.1",
            "expected_revision": 2,
            "target": "superseded",
            "reason": "missing replacement",
        },
    )
    assert invalid.status_code == 422

    withdrawn = alice.post(
        f"{API}/{programme_id}/versions/1.0.0/transitions",
        json={
            "idempotency_key": "programme.transition.withdraw.route.1",
            "expected_revision": 2,
            "target": "withdrawn",
            "reason": "retired before publication",
        },
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json()["lifecycle"] == "withdrawn"
    restart = alice.post(
        f"{API}/{programme_id}/versions/1.0.0/transitions",
        json={
            "idempotency_key": "programme.transition.restart.route.1",
            "expected_revision": 3,
            "target": "active",
            "reason": "withdrawn versions remain immutable",
        },
    )
    assert restart.status_code == 422
    assert restart.json()["detail"] == "transition withdrawn->active is not allowed"

    reused = dict(examples["programme_create"])
    reused["title"] = "Changed title"
    assert alice.post(API, json=reused).status_code == 409


def test_missing_nested_routes_and_mutation_errors_map_consistently(
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
) -> None:
    alice = _operator(monkeypatch)
    missing = "programme.missing"
    assert alice.get(f"{API}/{missing}/versions").status_code == 404
    assert alice.get(f"{API}/{missing}/versions/1.0.0").status_code == 404
    assert alice.get(f"{API}/{missing}/assets").status_code == 404
    assert alice.get(f"{API}/{missing}/skus").status_code == 404
    assert alice.get(f"{API}/collections/collection.missing").status_code == 404
    assert (
        alice.post(f"{API}/{missing}/versions", json=examples["version_create"]).status_code == 404
    )
    assert alice.post(f"{API}/{missing}/assets", json=examples["asset_create"]).status_code == 404
    assert alice.post(f"{API}/{missing}/skus", json=examples["sku_create"]).status_code == 404
    assert (
        alice.post(
            f"{API}/{missing}/versions/1.0.0/transitions",
            json={
                "idempotency_key": "missing.transition.route.1",
                "expected_revision": 1,
                "target": "active",
                "reason": "missing",
            },
        ).status_code
        == 404
    )
    assert (
        alice.put(
            f"{API}/collections/collection.missing/members",
            json={
                "idempotency_key": "missing.collection.members.route.1",
                "expected_revision": 1,
                "members": [],
            },
        ).status_code
        == 404
    )

    collection = alice.post(f"{API}/collections", json=examples["collection_create"])
    assert collection.status_code == 201
    changed = dict(examples["collection_create"])
    changed["title"] = "Changed"
    assert alice.post(f"{API}/collections", json=changed).status_code == 409


def test_programme_refusals_answer_their_authored_sentence_and_change_nothing(
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
) -> None:
    """Each programme refusal class answers its own sentence over HTTP and leaves the catalogue.

    Not found is 404, a stale revision or reused idempotency key is 409, a lifecycle rule is
    422; the exact authored text is the whole response, and the deterministic export is
    unchanged after every refusal.
    """
    alice = _operator(monkeypatch)
    programme_id = alice.post(API, json=examples["programme_create"]).json()["programme_id"]
    versions = f"{API}/{programme_id}/versions"
    assert alice.post(versions, json=examples["version_create"]).status_code == 201
    collection = alice.post(f"{API}/collections", json=examples["collection_create"])
    members = f"{API}/collections/{collection.json()['collection_id']}/members"

    def refused(response: Any, status: int, detail: str) -> None:
        assert (response.status_code, response.json()) == (status, {"detail": detail})

    def transition(version: str, revision: int, **body: Any) -> Any:
        return alice.post(
            f"{versions}/{version}/transitions",
            json={"expected_revision": revision, "reason": "route refusal probe", **body},
        )

    draft = alice.get(f"{API}/export").json()
    refused(alice.get(f"{API}/programme.missing"), 404, "programme not found")
    refused(alice.get(f"{versions}/9.9.9"), 404, "programme version not found")
    refused(
        alice.get(f"{API}/collections/collection.missing"), 404, "programme collection not found"
    )
    stale = {
        **examples["version_create"],
        "idempotency_key": "programme.version.stale",
        "version": "1.1.0",
        "expected_revision": 1,
    }
    refused(alice.post(versions, json=stale), 409, "expected revision 1, current revision is 2")
    reused = {**examples["programme_create"], "title": "A different title"}
    refused(
        alice.post(API, json=reused), 409, "idempotency key was reused for a different mutation"
    )
    refused(
        transition(
            "1.0.0",
            2,
            idempotency_key="programme.transition.skip",
            target="superseded",
            superseded_by_version="1.0.1",
        ),
        422,
        "transition draft->superseded is not allowed",
    )
    draft_member = {
        "idempotency_key": "programme.collection.draft-member",
        "expected_revision": 1,
        "members": [{"position": 1, "programme_id": programme_id, "version": "1.0.0"}],
    }
    refused(
        alice.put(members, json=draft_member),
        422,
        "new collection revisions may reference only active versions",
    )
    assert alice.get(f"{API}/export").json() == draft

    activate = transition("1.0.0", 2, idempotency_key="programme.transition.on", target="active")
    assert activate.status_code == 200
    successor = {**stale, "idempotency_key": "programme.version.successor", "expected_revision": 3}
    assert alice.post(versions, json=successor).status_code == 201
    ready = alice.get(f"{API}/export").json()
    refused(
        transition(
            "1.0.0",
            4,
            idempotency_key="programme.transition.self",
            target="superseded",
            superseded_by_version="1.0.0",
        ),
        422,
        "a version cannot supersede itself",
    )
    refused(
        transition(
            "1.0.0",
            4,
            idempotency_key="programme.transition.draft-successor",
            target="superseded",
            superseded_by_version="1.1.0",
        ),
        422,
        "superseding version must already be active",
    )
    assert alice.get(f"{API}/export").json() == ready

    withdrawn = transition(
        "1.1.0", 4, idempotency_key="programme.transition.off", target="withdrawn"
    )
    assert withdrawn.status_code == 200
    retired = alice.get(f"{API}/export").json()
    late_asset = {
        **examples["asset_create"],
        "idempotency_key": "programme.asset.retired",
        "asset_id": "asset.alpha.retired",
        "version": "1.1.0",
        "expected_revision": 5,
    }
    refused(
        alice.post(f"{API}/{programme_id}/assets", json=late_asset),
        422,
        "retired versions cannot accept new assets",
    )
    assert alice.get(f"{API}/export").json() == retired
