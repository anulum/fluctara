# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — AI Protocol-Gen Cross-User Authorisation Tests
"""Two-token authorisation tests for /api/v3/ai-gen/* blueprints + outcomes.

Blueprints and outcomes are stamped with the caller's account id at creation.
Before the ownership fix `GET /blueprints` and `GET /outcomes` returned every
account's records (or a chosen `?user_id=`), `GET /blueprints/{id}` /
`activate` / `archive` resolved a blueprint by id alone, and `POST /outcomes`
accepted any blueprint id — all behind the global ``AuthMiddleware``: an
authenticated account could enumerate and read another's blueprints (their
private generation context) and outcomes (ratings/notes), archive or activate
another's blueprint, and attach outcomes to it. These tests pin the boundary —
listings are caller-scoped and a foreign id folds into the same 404 (or
conflated 400 for activate) a missing one returns, with no existence oracle.
Templates are a deliberately shared, ownerless catalogue (not covered here).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.aigencompat as gen_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_E = "/api/v3/ai-gen"


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    gen_module._blueprints.clear()
    gen_module._templates.clear()
    gen_module._outcomes.clear()


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


def _alice_blueprint(client: TestClient, goal: str = "focus") -> str:
    r = client.post(
        f"{_E}/generate",
        json={"goal": goal, "context": {"mood": "alice-private"}},
        headers=_auth("alice"),
    )
    assert r.status_code == 200
    bp_id: str = r.json()["blueprint_id"]
    return bp_id


def _alice_outcome(client: TestClient, bp_id: str) -> None:
    r = client.post(
        f"{_E}/outcomes",
        json={"blueprint_id": bp_id, "rating": 5, "notes": "alice-private-note"},
        headers=_auth("alice"),
    )
    assert r.status_code == 200


class TestBlueprintListConfinement:
    def test_list_is_caller_scoped_not_global(self, app_client: TestClient) -> None:
        _alice_blueprint(app_client)
        r = app_client.get(f"{_E}/blueprints", headers=_auth("bob"))
        assert r.status_code == 200
        assert r.json()["count"] == 0
        assert r.json()["blueprints"] == []

    def test_user_id_query_cannot_reach_another_account(self, app_client: TestClient) -> None:
        _alice_blueprint(app_client)
        # Even naming alice explicitly, bob only ever sees his own (empty) set.
        r = app_client.get(f"{_E}/blueprints?user_id=alice", headers=_auth("bob"))
        assert r.json()["count"] == 0

    def test_owner_sees_own(self, app_client: TestClient) -> None:
        _alice_blueprint(app_client)
        r = app_client.get(f"{_E}/blueprints", headers=_auth("alice"))
        assert r.json()["count"] == 1
        assert r.json()["blueprints"][0]["user_id"] == "alice"


class TestBlueprintReadConfinement:
    def test_foreign_read_returns_404(self, app_client: TestClient) -> None:
        bp = _alice_blueprint(app_client)
        assert app_client.get(f"{_E}/blueprints/{bp}", headers=_auth("bob")).status_code == 404

    def test_owner_reads_own(self, app_client: TestClient) -> None:
        bp = _alice_blueprint(app_client)
        r = app_client.get(f"{_E}/blueprints/{bp}", headers=_auth("alice"))
        assert r.status_code == 200
        assert r.json()["context"] == {"mood": "alice-private"}

    def test_foreign_and_missing_both_404(self, app_client: TestClient) -> None:
        bp = _alice_blueprint(app_client)
        foreign = app_client.get(f"{_E}/blueprints/{bp}", headers=_auth("bob"))
        missing = app_client.get(f"{_E}/blueprints/bp_ghost", headers=_auth("bob"))
        assert foreign.status_code == missing.status_code == 404


class TestBlueprintMutationConfinement:
    def test_foreign_archive_refused_and_no_effect(self, app_client: TestClient) -> None:
        bp = _alice_blueprint(app_client)
        assert (
            app_client.post(f"{_E}/blueprints/{bp}/archive", headers=_auth("bob")).status_code
            == 404
        )
        # Alice's blueprint is untouched — still a draft she can archive herself.
        r = app_client.post(f"{_E}/blueprints/{bp}/archive", headers=_auth("alice"))
        assert r.status_code == 200
        assert r.json()["status"] == "archived"

    def test_foreign_activate_folds_into_conflated_400(self, app_client: TestClient) -> None:
        bp = _alice_blueprint(app_client)
        # Foreign draft is indistinguishable from missing / non-draft (all 400).
        assert (
            app_client.post(f"{_E}/blueprints/{bp}/activate", headers=_auth("bob")).status_code
            == 400
        )
        missing = app_client.post(f"{_E}/blueprints/bp_ghost/activate", headers=_auth("bob"))
        assert missing.status_code == 400
        # Alice's draft is still activatable by her — bob's call did not change it.
        r = app_client.post(f"{_E}/blueprints/{bp}/activate", headers=_auth("alice"))
        assert r.status_code == 200
        assert r.json()["status"] == "active"


class TestOutcomeConfinement:
    def test_outcome_list_is_caller_scoped(self, app_client: TestClient) -> None:
        _alice_outcome(app_client, _alice_blueprint(app_client))
        r = app_client.get(f"{_E}/outcomes", headers=_auth("bob"))
        assert r.status_code == 200
        assert r.json()["count"] == 0

    def test_owner_sees_own_outcome(self, app_client: TestClient) -> None:
        _alice_outcome(app_client, _alice_blueprint(app_client))
        r = app_client.get(f"{_E}/outcomes", headers=_auth("alice"))
        assert r.json()["count"] == 1
        assert r.json()["outcomes"][0]["notes"] == "alice-private-note"

    def test_foreign_cannot_record_outcome_on_another_blueprint(
        self, app_client: TestClient
    ) -> None:
        bp = _alice_blueprint(app_client)
        r = app_client.post(
            f"{_E}/outcomes",
            json={"blueprint_id": bp, "rating": 1, "notes": "bob"},
            headers=_auth("bob"),
        )
        assert r.status_code == 404


class TestUnauthenticated:
    def test_generate_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.post(f"{_E}/generate", json={"goal": "focus"}).status_code == 401

    def test_list_blueprints_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.get(f"{_E}/blueprints").status_code == 401

    def test_list_outcomes_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.get(f"{_E}/outcomes").status_code == 401

    def test_get_blueprint_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.get(f"{_E}/blueprints/bp_x").status_code == 401
