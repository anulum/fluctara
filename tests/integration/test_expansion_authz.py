# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Expansion Authorisation Tests
"""Two-token authorisation tests for /api/v1/expansion/*.

An expansion session records a person's clinical protocol run (pain/PTSD/
addiction, with logged pain and anxiety scores). These tests assert that the
owner is taken from the bearer token, that every by-id read/mutation and the
session listing is confined to the owner (a foreign session is indistinguishable
from a missing one, constant 404, no existence oracle), and that the protocol
catalogue and stateless audio-parameter calculator stay intentionally shared.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.expansion as expansion_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def app() -> object:
    return create_app()


@pytest.fixture(scope="module")
def alice(app: object) -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token('alice', _AUTH_SECRET)}"
    return c


def _as(app: object, uid: str) -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_engine() -> None:
    """Each test starts from a fresh in-memory engine (module-global singleton)."""
    expansion_module._inmem = None


def _start(client: TestClient, protocol: str = "ptsd_bilateral") -> str:
    r = client.post("/api/v1/expansion/sessions/start", json={"protocol": protocol})
    assert r.status_code == 200, r.text
    return r.json()["session_id"]


class TestSessionOwnerConfinement:
    def test_owner_bound_from_token(self, app: object, alice: TestClient) -> None:
        r = alice.post("/api/v1/expansion/sessions/start", json={"protocol": "pain_gate"})
        assert r.status_code == 200
        assert r.json()["user_id"] == "alice"

    def test_foreign_read_is_not_found(self, app: object, alice: TestClient) -> None:
        sid = _start(alice)
        bob = _as(app, "bob")
        assert bob.get(f"/api/v1/expansion/sessions/{sid}").status_code == 404
        # Byte-identical to a genuinely missing session.
        assert bob.get("/api/v1/expansion/sessions/does_not_exist").status_code == 404
        owner = alice.get(f"/api/v1/expansion/sessions/{sid}")
        assert owner.status_code == 200
        assert owner.json()["user_id"] == "alice"

    def test_foreign_score_writes_are_not_found(self, app: object, alice: TestClient) -> None:
        sid = _start(alice)
        bob = _as(app, "bob")
        assert (
            bob.post(f"/api/v1/expansion/sessions/{sid}/pain", json={"score": 1.0}).status_code
            == 404
        )
        assert (
            bob.post(f"/api/v1/expansion/sessions/{sid}/anxiety", json={"score": 1.0}).status_code
            == 404
        )
        # The clinical record is untouched by the rejected writes.
        body = alice.get(f"/api/v1/expansion/sessions/{sid}").json()
        assert body["pain_scores"] == []
        assert body["anxiety_scores"] == []
        # The owner logs their own scores.
        assert (
            alice.post(f"/api/v1/expansion/sessions/{sid}/pain", json={"score": 8.0}).status_code
            == 200
        )
        assert (
            alice.post(f"/api/v1/expansion/sessions/{sid}/anxiety", json={"score": 9.0}).status_code
            == 200
        )

    def test_foreign_stop_is_not_found(self, app: object, alice: TestClient) -> None:
        sid = _start(alice)
        bob = _as(app, "bob")
        assert (
            bob.post(
                f"/api/v1/expansion/sessions/{sid}/stop", params={"notes": "tampered"}
            ).status_code
            == 404
        )
        # Still running (and un-annotated) for the owner after the rejected stop.
        assert alice.get(f"/api/v1/expansion/sessions/{sid}").json()["ended_at"] is None
        stopped = alice.post(f"/api/v1/expansion/sessions/{sid}/stop", params={"notes": "done"})
        assert stopped.status_code == 200
        assert stopped.json()["outcome_notes"] == "done"

    def test_listing_scoped_to_owner(self, app: object, alice: TestClient) -> None:
        sid = _start(alice)
        bob = _as(app, "bob")
        assert bob.get("/api/v1/expansion/sessions").json()["sessions"] == []
        alice_sessions = alice.get("/api/v1/expansion/sessions").json()["sessions"]
        assert any(s["session_id"] == sid for s in alice_sessions)


class TestSharedProtocolCatalogue:
    """The protocol catalogue and the audio-parameter calculator are shared."""

    def test_catalogue_and_calculator_shared(self, app: object) -> None:
        bob = _as(app, "bob")
        assert bob.get("/api/v1/expansion/protocols").status_code == 200
        assert bob.get("/api/v1/expansion/protocols/pain_gate").status_code == 200
        assert bob.get("/api/v1/expansion/protocols/nonexistent").status_code == 404
        assert (
            bob.post("/api/v1/expansion/protocols/pain_gate/params?intensity=0.5").status_code
            == 200
        )


class TestAuth:
    def test_scoped_routes_require_a_token(self, app: object) -> None:
        anon = TestClient(app)
        assert (
            anon.post(
                "/api/v1/expansion/sessions/start", json={"protocol": "pain_gate"}
            ).status_code
            == 401
        )
        assert anon.get("/api/v1/expansion/sessions").status_code == 401
        assert anon.get("/api/v1/expansion/sessions/xyz").status_code == 401
        assert (
            anon.post("/api/v1/expansion/sessions/xyz/pain", json={"score": 1.0}).status_code == 401
        )
        assert (
            anon.post("/api/v1/expansion/sessions/xyz/anxiety", json={"score": 1.0}).status_code
            == 401
        )
        assert anon.post("/api/v1/expansion/sessions/xyz/stop").status_code == 401
