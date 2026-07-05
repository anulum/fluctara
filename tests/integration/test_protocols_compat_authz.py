# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol Session Cross-User Authorisation Tests
"""Two-token authorisation tests for /api/v2/protocols/session/* sessions.

`POST /session/start/{protocol_id}` stamps the calling account onto the session
it mints (ignoring any vestigial `?user_id=` query — the token is authoritative).
Before the ownership fix the session read / advance / stop routes resolved a
session by its path id alone behind the global ``AuthMiddleware``: any
authenticated account could read another's session (its owner id + protocol +
phase state), advance or complete it, and stop it (tamper / DoS). These tests
pin the boundary — a foreign session id is indistinguishable from a missing one
(404, no existence oracle), a foreign account can neither advance nor stop
another's session, and the protocol catalogue stays open to any caller.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.protocolscompat as protocols_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_E = "/api/v2/protocols"


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    protocols_module._sessions.clear()


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


def _start(client: TestClient, uid: str, protocol: str = "alpha_relax") -> str:
    r = client.post(f"{_E}/session/start/{protocol}", headers=_auth(uid))
    assert r.status_code == 200
    session_id: str = r.json()["session_id"]
    return session_id


class TestSessionReadConfinement:
    def test_foreign_read_is_404(self, app_client: TestClient) -> None:
        sid = _start(app_client, "alice")
        r = app_client.get(f"{_E}/session/{sid}", headers=_auth("bob"))
        assert r.status_code == 404

    def test_owner_reads_own_session(self, app_client: TestClient) -> None:
        sid = _start(app_client, "alice")
        r = app_client.get(f"{_E}/session/{sid}", headers=_auth("alice"))
        assert r.status_code == 200
        assert r.json()["session_id"] == sid
        assert r.json()["user_id"] == "alice"

    def test_foreign_indistinguishable_from_missing(self, app_client: TestClient) -> None:
        sid = _start(app_client, "alice")
        foreign = app_client.get(f"{_E}/session/{sid}", headers=_auth("bob"))
        missing = app_client.get(f"{_E}/session/psess_missing", headers=_auth("bob"))
        # Same status, and each 404 detail is a pure echo of the caller's own
        # requested id — a foreign (real) session and a genuinely missing one
        # carry no server-state signal that would distinguish them.
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == {"detail": f"Session not found: {sid}"}
        assert missing.json() == {"detail": "Session not found: psess_missing"}


class TestSessionAdvanceConfinement:
    def test_foreign_advance_refused_and_no_effect(self, app_client: TestClient) -> None:
        sid = _start(app_client, "alice")
        r = app_client.post(f"{_E}/session/{sid}/next", headers=_auth("bob"))
        assert r.status_code == 404
        # alice's session is untouched — still at phase 0
        owner_view = app_client.get(f"{_E}/session/{sid}", headers=_auth("alice"))
        assert owner_view.json()["current_phase_index"] == 0
        assert owner_view.json()["status"] == "active"

    def test_owner_advances_own_session(self, app_client: TestClient) -> None:
        sid = _start(app_client, "alice")
        r = app_client.post(f"{_E}/session/{sid}/next", headers=_auth("alice"))
        assert r.status_code == 200
        assert r.json()["current_phase_index"] == 1


class TestSessionStopConfinement:
    def test_foreign_stop_refused_and_no_effect(self, app_client: TestClient) -> None:
        sid = _start(app_client, "alice")
        r = app_client.post(f"{_E}/session/{sid}/stop", headers=_auth("bob"))
        assert r.status_code == 404
        # alice's session is still active (not stopped by bob)
        owner_view = app_client.get(f"{_E}/session/{sid}", headers=_auth("alice"))
        assert owner_view.json()["status"] == "active"

    def test_owner_stops_own_session(self, app_client: TestClient) -> None:
        sid = _start(app_client, "alice")
        r = app_client.post(f"{_E}/session/{sid}/stop", headers=_auth("alice"))
        assert r.status_code == 200
        assert r.json()["status"] == "stopped"


class TestCatalogueStaysOpen:
    def test_catalogue_readable_by_any_caller(self, app_client: TestClient) -> None:
        # The protocol library is shared reference data — not per-user.
        r = app_client.get(f"{_E}/list", headers=_auth("bob"))
        assert r.status_code == 200
        assert r.json()["total"] >= 1


class TestUnauthenticated:
    def test_session_routes_require_a_token(self, app_client: TestClient) -> None:
        sid = _start(app_client, "alice")
        assert app_client.get(f"{_E}/session/{sid}").status_code == 401
        assert app_client.post(f"{_E}/session/{sid}/next").status_code == 401
        assert app_client.post(f"{_E}/session/{sid}/stop").status_code == 401
        assert app_client.post(f"{_E}/session/start/alpha_relax").status_code == 401
