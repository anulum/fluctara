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

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app: FastAPI = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(scope="module")
def app() -> FastAPI:
    return _app


@pytest.fixture(scope="module")
def alice(app: FastAPI) -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token('alice', _AUTH_SECRET)}"
    return c


def _as(app: FastAPI, uid: str) -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_engine() -> Iterator[None]:
    """Each test starts from an empty expansion store (isolated StaticPool database)."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _start(client: TestClient, protocol: str = "ptsd_bilateral") -> str:
    r = client.post("/api/v1/expansion/sessions/start", json={"protocol": protocol})
    assert r.status_code == 200, r.text
    return str(r.json()["session_id"])


class TestSessionOwnerConfinement:
    def test_owner_bound_from_token(self, app: FastAPI, alice: TestClient) -> None:
        r = alice.post("/api/v1/expansion/sessions/start", json={"protocol": "pain_gate"})
        assert r.status_code == 200
        assert r.json()["user_id"] == "alice"

    def test_foreign_read_is_not_found(self, app: FastAPI, alice: TestClient) -> None:
        sid = _start(alice)
        bob = _as(app, "bob")
        assert bob.get(f"/api/v1/expansion/sessions/{sid}").status_code == 404
        # Byte-identical to a genuinely missing session.
        assert bob.get("/api/v1/expansion/sessions/does_not_exist").status_code == 404
        owner = alice.get(f"/api/v1/expansion/sessions/{sid}")
        assert owner.status_code == 200
        assert owner.json()["user_id"] == "alice"

    def test_foreign_score_writes_are_not_found(self, app: FastAPI, alice: TestClient) -> None:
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

    def test_foreign_stop_is_not_found(self, app: FastAPI, alice: TestClient) -> None:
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

    def test_listing_scoped_to_owner(self, app: FastAPI, alice: TestClient) -> None:
        sid = _start(alice)
        bob = _as(app, "bob")
        assert bob.get("/api/v1/expansion/sessions").json()["sessions"] == []
        alice_sessions = alice.get("/api/v1/expansion/sessions").json()["sessions"]
        assert any(s["session_id"] == sid for s in alice_sessions)


class TestSharedProtocolCatalogue:
    """The protocol catalogue and the audio-parameter calculator are shared."""

    def test_catalogue_lists_all_six_protocols(self, app: FastAPI) -> None:
        bob = _as(app, "bob")
        r = bob.get("/api/v1/expansion/protocols")
        assert r.status_code == 200
        protocols = r.json()["protocols"]
        assert {p["id"] for p in protocols} == {
            "pain_gate",
            "psychedelic_support",
            "addiction_recovery",
            "ptsd_bilateral",
            "autism_sensory",
            "parkinson_gait",
        }
        # Every catalogue entry carries the full PROTOCOL_INFO record.
        pain = next(p for p in protocols if p["id"] == "pain_gate")
        assert pain["name"] == "Pain Gate Protocol"
        assert pain["frequency_range"] == [4.0, 10.0]
        assert pain["duration_minutes"] == 25
        assert "Melzack & Wall, Science 1965" in pain["references"]

    def test_get_protocol_found_and_missing(self, app: FastAPI) -> None:
        bob = _as(app, "bob")
        r = bob.get("/api/v1/expansion/protocols/parkinson_gait")
        assert r.status_code == 200
        body = r.json()
        assert body["id"] == "parkinson_gait"
        assert body["name"] == "Parkinson Gait Entrainment"
        assert body["frequency_range"] == [1.5, 3.0]
        assert bob.get("/api/v1/expansion/protocols/nonexistent").status_code == 404

    def test_audio_params_computed_from_protocol_range(self, app: FastAPI) -> None:
        bob = _as(app, "bob")
        r = bob.post("/api/v1/expansion/protocols/pain_gate/params?intensity=0.5")
        assert r.status_code == 200
        # target = low + (high - low) * intensity = 4.0 + 6.0 * 0.5
        assert r.json() == {
            "protocol": "pain_gate",
            "target_frequency_hz": 7.0,
            "carrier_frequency_hz": 200.0,
            "intensity": 0.5,
            "duration_minutes": 25,
        }

    def test_audio_params_unknown_protocol_reports_error(self, app: FastAPI) -> None:
        bob = _as(app, "bob")
        r = bob.post("/api/v1/expansion/protocols/nonexistent/params?intensity=0.5")
        assert r.status_code == 200
        assert r.json() == {"error": "unknown protocol"}


class TestAuth:
    def test_scoped_routes_require_a_token(self, app: FastAPI) -> None:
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
