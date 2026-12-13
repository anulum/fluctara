# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Chakra Assessment Session Cross-User Authorisation Tests
"""Two-token authorisation tests for /api/v1/analytics/session/*.

A chakra assessment session is stamped with its creator's account id at
``/start``. Before the ownership fix every other route resolved the session
by its path ``session_id`` alone, behind the global ``AuthMiddleware`` but
without reading the caller: any authenticated account could read another's
session (notes, outcomes, ratings, biofeedback logs) via ``GET /{id}``, end
and overwrite it via ``/{id}/end``, and append logs via ``/{id}/log/*``.
These tests pin the boundary — a foreign session id is indistinguishable
from a missing one (404, no existence oracle).
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_E = "/api/v1/analytics/session"


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    """Use the registered routes without default credentials."""
    return TestClient(create_app())


@pytest.fixture
def alice_session(app_client: TestClient, grant_biometrics: Callable[[str], None]) -> str:
    """Grant both subjects permission so ownership alone controls log access."""
    grant_biometrics("alice")
    grant_biometrics("bob")
    return _start_alice(app_client)


def _auth(uid: str) -> dict[str, str]:
    """Sign requests for a specific account."""
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


def _alice_log_count(client: TestClient, sid: str) -> int:
    """Read the owner’s log count through the session route."""
    session = client.get(f"{_E}/{sid}", headers=_auth("alice")).json()["session"]
    return len(session["logs"])


def _start_alice(client: TestClient) -> str:
    """Start, populate and close a private session for Alice."""
    r = client.post(
        f"{_E}/start",
        params={"preset_id": "chakra-a", "goal": "balance"},
        headers=_auth("alice"),
    )
    assert r.status_code == 200
    sid: str = r.json()["session"]["session_id"]
    reading = client.post(
        f"{_E}/{sid}/log/biofeedback",
        json={"hrv_coherence": 0.82, "brain_state": "calm", "arousal": 0.22},
        headers=_auth("alice"),
    )
    assert reading.status_code == 200
    ended = client.post(
        f"{_E}/{sid}/end",
        params={"rating": 5, "notes": "alice private note", "outcomes": "balanced"},
        headers=_auth("alice"),
    )
    assert ended.status_code == 200
    return sid


class TestReadConfinement:
    """Verify that only the owner sees session details."""

    def test_foreign_read_returns_404(self, app_client: TestClient, alice_session: str) -> None:
        """Hide a completed session from a second account."""
        sid = alice_session
        assert app_client.get(f"{_E}/{sid}", headers=_auth("bob")).status_code == 404

    def test_owner_reads_own_session(self, app_client: TestClient, alice_session: str) -> None:
        """Keep notes available to the owner after closure."""
        sid = alice_session
        r = app_client.get(f"{_E}/{sid}", headers=_auth("alice"))
        assert r.status_code == 200
        session = r.json()["session"]
        assert session["user_id"] == "alice"
        assert session["notes"] == "alice private note"


class TestEndConfinement:
    """Protect the original session outcome."""

    def test_foreign_end_does_not_overwrite_another_users_session(
        self, app_client: TestClient, alice_session: str
    ) -> None:
        """Check ownership before revealing the terminal status."""
        sid = alice_session
        r = app_client.post(
            f"{_E}/{sid}/end",
            params={"rating": 1, "notes": "bob tampered", "outcomes": "hijacked"},
            headers=_auth("bob"),
        )
        assert r.status_code == 404
        alice = app_client.get(f"{_E}/{sid}", headers=_auth("alice")).json()["session"]
        assert alice["notes"] == "alice private note"
        assert alice["rating"] == 5


class TestLogConfinement:
    """Protect logs against writes from other accounts."""

    def test_foreign_log_does_not_append_to_another_users_session(
        self, app_client: TestClient, alice_session: str
    ) -> None:
        """Refuse all four foreign log types without modifying the list."""
        sid = alice_session
        before = _alice_log_count(app_client, sid)
        for path, params in (
            (f"{_E}/{sid}/log/chakra", {"chakra_num": 7, "duration_secs": 3.0}),
            (f"{_E}/{sid}/log/frequency", {"carrier_freq": 396.0, "beat_freq": 7.83}),
            (f"{_E}/{sid}/log/scpn", {"layers": "1,2,3"}),
        ):
            assert app_client.post(path, params=params, headers=_auth("bob")).status_code == 404
        reading = {"hrv_coherence": 0.1, "brain_state": "tense"}
        assert (
            app_client.post(
                f"{_E}/{sid}/log/biofeedback", json=reading, headers=_auth("bob")
            ).status_code
            == 404
        )
        assert _alice_log_count(app_client, sid) == before


class TestMissingIsIndistinguishable:
    """Keep lookup failures uniform."""

    def test_foreign_and_missing_both_return_404(
        self, app_client: TestClient, alice_session: str
    ) -> None:
        """Compare private and absent session responses."""
        sid = alice_session
        foreign = app_client.get(f"{_E}/{sid}", headers=_auth("bob"))
        missing = app_client.get(f"{_E}/does-not-exist", headers=_auth("bob"))
        assert foreign.status_code == missing.status_code == 404


class TestUnauthenticated:
    """Require a signed account for session access."""

    def test_start_requires_authentication(self, app_client: TestClient) -> None:
        """Reject anonymous creation."""
        assert app_client.post(f"{_E}/start").status_code == 401

    def test_get_requires_authentication(self, app_client: TestClient) -> None:
        """Reject anonymous lookup."""
        assert app_client.get(f"{_E}/anything").status_code == 401
