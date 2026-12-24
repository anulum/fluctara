# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — fNIRS Authorisation Tests
"""Two-token authorisation tests for /api/v1/fnirs/*.

fNIRS connected devices, recording sessions and neurofeedback trainings are
private per-user biometric records. These tests assert that the acting owner is
taken from the bearer token, that every by-id read/mutation and every listing is
confined to the owner (a foreign object is indistinguishable from a missing one,
constant 404, no existence oracle), and that the stateless analysis calculators
and static catalogues stay intentionally shared across callers.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any, cast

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


_app = create_app()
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
    """Each test starts from an empty fNIRS store (isolated StaticPool database)."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _connect(client: TestClient, device: str = "sensai") -> str:
    r = client.post("/api/v1/fnirs/device/connect", json={"device": device})
    assert r.status_code == 200, r.text
    return cast("str", r.json()["id"])


def _start_session(client: TestClient, device: str = "sensai") -> str:
    r = client.post("/api/v1/fnirs/session/start", json={"device": device})
    assert r.status_code == 200, r.text
    return cast("str", r.json()["id"])


def _start_training(client: TestClient, session_id: str) -> str:
    r = client.post(
        "/api/v1/fnirs/training/start",
        json={"session_id": session_id, "protocol": "focus_training", "difficulty": 3},
    )
    assert r.status_code == 200, r.text
    return cast("str", r.json()["id"])


class TestDeviceOwnerConfinement:
    def test_owner_bound_from_token_not_body(self, app: FastAPI, alice: TestClient) -> None:
        # Even when the body carries a foreign user_id, the owner is the caller.
        r = alice.post(
            "/api/v1/fnirs/device/connect",
            json={"device": "sensai", "user_id": "someone_else"},
        )
        assert r.status_code == 200
        assert r.json()["user_id"] == "alice"

    def test_foreign_status_is_not_found(self, app: FastAPI, alice: TestClient) -> None:
        did = _connect(alice)
        bob = _as(app, "bob")
        assert bob.get(f"/api/v1/fnirs/device/{did}/status").status_code == 404
        # Byte-identical to a genuinely missing device.
        assert bob.get("/api/v1/fnirs/device/does_not_exist/status").status_code == 404
        # The owner still reads it.
        owner = alice.get(f"/api/v1/fnirs/device/{did}/status")
        assert owner.status_code == 200
        assert owner.json()["user_id"] == "alice"

    def test_listing_scoped_to_owner(self, app: FastAPI, alice: TestClient) -> None:
        did = _connect(alice)
        bob = _as(app, "bob")
        bob_devices = bob.get("/api/v1/fnirs/device/list").json()["devices"]
        assert all(d["id"] != did for d in bob_devices)
        alice_devices = alice.get("/api/v1/fnirs/device/list").json()["devices"]
        assert any(d["id"] == did for d in alice_devices)
        # The plural alias is scoped identically.
        assert all(d["id"] != did for d in bob.get("/api/v1/fnirs/devices").json()["devices"])

    def test_foreign_disconnect_is_not_found(self, app: FastAPI, alice: TestClient) -> None:
        did = _connect(alice)
        bob = _as(app, "bob")
        assert bob.delete(f"/api/v1/fnirs/device/{did}/disconnect").status_code == 404
        assert bob.post(f"/api/v1/fnirs/device/{did}/disconnect").status_code == 404
        # The device survived both rejected attempts; the owner disconnects it.
        assert alice.delete(f"/api/v1/fnirs/device/{did}/disconnect").status_code == 200


class TestSessionOwnerConfinement:
    def test_foreign_get_is_not_found(
        self, app: FastAPI, alice: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        sid = _start_session(alice)
        bob = _as(app, "bob")
        assert bob.get(f"/api/v1/fnirs/session/{sid}").status_code == 404
        assert bob.get("/api/v1/fnirs/session/does_not_exist").status_code == 404
        owner = alice.get(f"/api/v1/fnirs/session/{sid}")
        assert owner.status_code == 200
        assert owner.json()["user_id"] == "alice"

    def test_foreign_stop_is_not_found(
        self, app: FastAPI, alice: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        sid = _start_session(alice)
        bob = _as(app, "bob")
        assert bob.post(f"/api/v1/fnirs/session/{sid}/stop").status_code == 404
        # Still running for the owner after the rejected stop.
        assert alice.get(f"/api/v1/fnirs/session/{sid}").json()["ended_at"] is None
        assert alice.post(f"/api/v1/fnirs/session/{sid}/stop").status_code == 200

    def test_active_listing_scoped_and_excludes_ended(
        self, app: FastAPI, alice: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        active_sid = _start_session(alice)
        ended_sid = _start_session(alice)
        alice.post(f"/api/v1/fnirs/session/{ended_sid}/stop")
        listed = alice.get("/api/v1/fnirs/session/active").json()["sessions"]
        ids = {s["id"] for s in listed}
        assert active_sid in ids
        assert ended_sid not in ids
        # A foreign caller sees none of alice's sessions (plural alias too).
        bob = _as(app, "bob")
        assert bob.get("/api/v1/fnirs/session/active").json()["sessions"] == []
        assert bob.get("/api/v1/fnirs/sessions/active").json()["sessions"] == []


class TestTrainingOwnerConfinement:
    def test_foreign_feedback_and_end_are_not_found(
        self, app: FastAPI, alice: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        sid = _start_session(alice)
        tid = _start_training(alice, sid)
        bob = _as(app, "bob")
        refused = bob.post(f"/api/v1/fnirs/training/{tid}/feedback", json={"values": {"hbo": 9.9}})
        assert refused.status_code == 403
        assert refused.json()["detail"]["reason"] == "missing_grant"
        grant_biometrics("bob")
        assert (
            bob.post(
                f"/api/v1/fnirs/training/{tid}/feedback", json={"values": {"hbo": 9.9}}
            ).status_code
            == 404
        )
        assert bob.post(f"/api/v1/fnirs/training/{tid}/end").status_code == 404
        # The owner drives their own training end-to-end.
        assert (
            alice.post(
                f"/api/v1/fnirs/training/{tid}/feedback", json={"values": {"hbo": 1.0}}
            ).status_code
            == 200
        )
        assert alice.post(f"/api/v1/fnirs/training/{tid}/end").status_code == 200


class TestSharedCalculatorsAndCatalogues:
    """Stateless calculators and static reference are shared across callers."""

    def test_analysis_calculators_shared(
        self, app: FastAPI, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("bob")
        bob = _as(app, "bob")
        assert (
            bob.post(
                "/api/v1/fnirs/analyze/hemodynamics",
                json={
                    "raw_intensities": [1.0, 1.1],
                    "baseline_intensities": [1.0, 1.0],
                },
            ).status_code
            == 200
        )
        assert (
            bob.post(
                "/api/v1/fnirs/analyze/activation",
                json={"baseline": 1.0, "current": 1.5},
            ).status_code
            == 200
        )

    def test_fusion_and_mapping_shared(
        self, app: FastAPI, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("bob")
        bob = _as(app, "bob")
        assert (
            bob.post("/api/v1/fnirs/fusion/analyze", json={"fnirs": {"hbo": 0.5}}).status_code
            == 200
        )
        assert (
            bob.post(
                "/api/v1/fnirs/mapping/activation", json={"channel_values": {"ch1": 0.5}}
            ).status_code
            == 200
        )

    def test_catalogues_shared(self, app: FastAPI) -> None:
        bob = _as(app, "bob")
        assert bob.get("/api/v1/fnirs/protocols").status_code == 200
        assert bob.get("/api/v1/fnirs/regions").status_code == 200
        assert bob.get("/api/v1/fnirs/info").status_code == 200
        assert bob.get("/api/v1/fnirs/device/supported").status_code == 200


class TestAuth:
    def test_scoped_routes_require_a_token(self, app: FastAPI) -> None:
        anon = TestClient(app)
        scoped = [
            ("get", "/api/v1/fnirs/device/xyz/status"),
            ("get", "/api/v1/fnirs/device/list"),
            ("get", "/api/v1/fnirs/devices"),
            ("delete", "/api/v1/fnirs/device/xyz/disconnect"),
            ("post", "/api/v1/fnirs/device/xyz/disconnect"),
            ("get", "/api/v1/fnirs/session/xyz"),
            ("post", "/api/v1/fnirs/session/xyz/stop"),
            ("get", "/api/v1/fnirs/session/active"),
            ("get", "/api/v1/fnirs/sessions/active"),
            ("post", "/api/v1/fnirs/training/xyz/end"),
        ]
        for method, path in scoped:
            r = getattr(anon, method)(path)
            assert r.status_code == 401, f"{method} {path} -> {r.status_code}"
        # Feedback also carries a body but must still be refused unauthenticated.
        assert (
            anon.post("/api/v1/fnirs/training/xyz/feedback", json={"values": {}}).status_code == 401
        )
