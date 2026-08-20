# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Entrainment Cross-User Authorisation Tests
"""Two-token authorisation tests for /api/v1/entrainment/*.

The entrainment session store is a process-global dict behind the global
``AuthMiddleware``. Before the owner-namespacing fix it was keyed only by the
client-chosen ``session_id`` (default ``"default"``), so any authenticated
account could read (snapshot/target), advance (tick), pause/resume or
stop+delete another account's live entrainment session, and every account that
omitted a session_id shared the one ``default`` engine. These tests pin the
boundary: a foreign ``session_id`` is indistinguishable from a missing one
within the caller's own namespace, the ``default`` bucket no longer co-mingles,
and the owner keeps full control of their own session.

They use real compiled protocol runners in the owner-namespaced store so the
authorisation boundary and session lifecycle are exercised together.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.entrainment as ent_mod
from fluctara.entrainment.runner import _HAS_RUST, ProtocolRunner
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_E = "/api/v1/entrainment"
pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="compiled Rust engine required")


@pytest.fixture(scope="module")
def app_client() -> Iterator[TestClient]:
    with TestClient(create_app()) as client:
        yield client


@pytest.fixture(autouse=True)
def reset_state() -> None:
    ent_mod._sessions.clear()


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


def _seed(user_id: str, session_id: str, protocol_id: str = "instant_calm") -> ProtocolRunner:
    """Place a running compiled session in the owner-namespaced store."""
    eng = ProtocolRunner(protocol_id)
    eng.start()
    ent_mod._sessions.setdefault(user_id, {})[session_id] = eng
    return eng


class TestSessionReadConfinement:
    def test_foreign_cannot_read_another_users_snapshot(self, app_client: TestClient) -> None:
        _seed("alice", "alice-sess")
        r = app_client.get(f"{_E}/snapshot/alice-sess", headers=_auth("mallory"))
        # Foreign session id is indistinguishable from a missing one.
        assert r.status_code == 404

    def test_foreign_cannot_read_another_users_target(self, app_client: TestClient) -> None:
        _seed("alice", "alice-sess")
        r = app_client.get(f"{_E}/target/alice-sess", headers=_auth("mallory"))
        assert r.status_code == 404

    def test_owner_reads_own_snapshot(self, app_client: TestClient) -> None:
        _seed("alice", "alice-sess")
        r = app_client.get(f"{_E}/snapshot/alice-sess", headers=_auth("alice"))
        assert r.status_code == 200
        snapshot = r.json()["snapshot"]
        assert snapshot["beat_hz"] == pytest.approx(10.0)
        assert snapshot["phase_index"] == 0


class TestSessionControlConfinement:
    def test_foreign_cannot_tick_another_users_session(self, app_client: TestClient) -> None:
        _seed("alice", "alice-sess")
        r = app_client.post(
            f"{_E}/tick", json={"session_id": "alice-sess", "dt_s": 1.0}, headers=_auth("mallory")
        )
        assert r.status_code == 404

    def test_foreign_cannot_pause_or_resume_another_users_session(
        self, app_client: TestClient
    ) -> None:
        _seed("alice", "alice-sess")
        assert (
            app_client.post(f"{_E}/pause/alice-sess", headers=_auth("mallory")).status_code == 404
        )
        assert (
            app_client.post(f"{_E}/resume/alice-sess", headers=_auth("mallory")).status_code == 404
        )

    def test_foreign_stop_is_a_no_op_and_leaves_owner_intact(self, app_client: TestClient) -> None:
        _seed("alice", "alice-sess")
        r = app_client.post(f"{_E}/stop/alice-sess", headers=_auth("mallory"))
        assert r.status_code == 404
        # Alice's session survives the cross-user stop attempt.
        assert (
            app_client.get(f"{_E}/snapshot/alice-sess", headers=_auth("alice")).status_code == 200
        )

    def test_owner_stops_own_session(self, app_client: TestClient) -> None:
        _seed("alice", "alice-sess")
        r = app_client.post(f"{_E}/stop/alice-sess", headers=_auth("alice"))
        assert r.status_code == 200
        assert r.json()["state"] == "stopped"
        # It is gone from the owner's namespace afterwards.
        assert (
            app_client.get(f"{_E}/snapshot/alice-sess", headers=_auth("alice")).status_code == 404
        )


class TestDefaultBucketConfinement:
    def test_default_bucket_does_not_co_mingle(self, app_client: TestClient) -> None:
        _seed("alice", "default")
        # Bob, who has started nothing, does not see alice's default session.
        assert app_client.get(f"{_E}/snapshot/default", headers=_auth("bob")).status_code == 404
        # Bob's own default is his alone.
        _seed("bob", "default", protocol_id="deep_focus")
        r = app_client.get(f"{_E}/target/default", headers=_auth("bob"))
        assert r.status_code == 200


class TestOwnerRestartReusesEngine:
    def test_restart_same_session_and_protocol_reuses_engine(self, app_client: TestClient) -> None:
        eng = _seed("alice", "s", protocol_id="instant_calm")
        r = app_client.post(
            f"{_E}/start",
            json={"session_id": "s", "protocol_id": "instant_calm"},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        assert r.json()["state"] == "running"
        # The existing engine was reused, not replaced.
        assert ent_mod._sessions["alice"]["s"] is eng


class TestUnauthenticated:
    def test_start_requires_authentication(self, app_client: TestClient) -> None:
        r = app_client.post(f"{_E}/start", json={"session_id": "s", "protocol_id": "instant_calm"})
        assert r.status_code == 401

    def test_snapshot_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.get(f"{_E}/snapshot/default").status_code == 401

    def test_tick_requires_authentication(self, app_client: TestClient) -> None:
        r = app_client.post(f"{_E}/tick", json={"session_id": "default", "dt_s": 1.0})
        assert r.status_code == 401
