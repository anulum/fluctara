# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-Protocol Entrainment Compat Cross-User Authorisation Tests
"""Two-token authorisation tests for /api/v2/phase14/*.

The entrainment session and cross-modal sync state are process-global behind
the global ``AuthMiddleware``. Before the owner-namespacing fix they lived in a
single dict shared by every caller, so any authenticated account's
``/session/start`` clobbered another account's active session, biofeedback
readings from different accounts co-mingled into one dict (moving the shared
derived entrainment/coherence scores), and ``/session/status`` and
``/sync/status`` leaked another account's active protocol, biofeedback-derived
score and sync configuration. These tests pin the boundary: each caller drives
and observes only their own session and sync state, and a caller who never
started a session sees the idle default.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.multiprotocolentrainmentcompat as entrainment_module
from fluctara.api.v1.privacy import reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

_P = "/api/v2/phase14"


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Start each test with no sessions and an isolated rights store."""
    entrainment_module._sessions.clear()
    entrainment_module._syncs.clear()
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    yield
    reset_rights_store()


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


def _start(client: TestClient, uid: str, protocol: str) -> None:
    r = client.post(f"{_P}/session/start", json={"protocol": protocol}, headers=_auth(uid))
    assert r.status_code == 200


def _biofeedback(client: TestClient, uid: str, source: str, value: float) -> None:
    """Record ``uid``'s reading, granting the ``PUR-BIOMETRIC`` choice it needs first."""
    granted = client.post(
        "/api/v1/privacy/consent",
        json={"purpose": "PUR-BIOMETRIC", "granted": True},
        headers=_auth(uid),
    )
    assert granted.status_code == 200, granted.text
    r = client.post(
        f"{_P}/biofeedback", json={"source": source, "value": value}, headers=_auth(uid)
    )
    assert r.status_code == 200


class TestSessionConfinement:
    def test_foreign_caller_sees_idle_not_owners_session(self, app_client: TestClient) -> None:
        _start(app_client, "alice", "sleep_onset")
        _biofeedback(app_client, "alice", "hrv", 7.0)
        r = app_client.get(f"{_P}/session/status", headers=_auth("mallory"))
        assert r.status_code == 200
        body = r.json()
        # A caller with no session of their own sees the idle default, not
        # alice's active protocol or her biofeedback-derived score.
        assert body["active"] is False
        assert body["protocol"] is None
        assert body["entrainment_score"] == 0.0

    def test_foreign_start_does_not_clobber_owner(self, app_client: TestClient) -> None:
        _start(app_client, "alice", "sleep_onset")
        _start(app_client, "bob", "focus_peak")
        # Alice keeps her own protocol; bob keeps his.
        alice = app_client.get(f"{_P}/session/status", headers=_auth("alice")).json()
        bob = app_client.get(f"{_P}/session/status", headers=_auth("bob")).json()
        assert alice["active"] is True and alice["protocol"] == "sleep_onset"
        assert bob["active"] is True and bob["protocol"] == "focus_peak"

    def test_foreign_stop_does_not_end_owners_session(self, app_client: TestClient) -> None:
        _start(app_client, "alice", "sleep_onset")
        app_client.post(f"{_P}/session/stop", headers=_auth("mallory"))
        alice = app_client.get(f"{_P}/session/status", headers=_auth("alice")).json()
        assert alice["active"] is True


class TestBiofeedbackConfinement:
    def test_foreign_biofeedback_does_not_move_owner_score(self, app_client: TestClient) -> None:
        _start(app_client, "alice", "sleep_onset")
        _biofeedback(app_client, "alice", "hrv", 7.0)
        before = app_client.get(f"{_P}/session/status", headers=_auth("alice")).json()
        # Bob writes his own biofeedback with a very different value.
        _biofeedback(app_client, "bob", "eeg", 0.0)
        after = app_client.get(f"{_P}/session/status", headers=_auth("alice")).json()
        assert after["entrainment_score"] == before["entrainment_score"]
        # Bob's own derived score reflects only his own reading.
        bob = app_client.get(f"{_P}/session/status", headers=_auth("bob")).json()
        assert bob["entrainment_score"] != before["entrainment_score"]


class TestSyncConfinement:
    def test_foreign_sync_config_does_not_bleed_to_owner(self, app_client: TestClient) -> None:
        app_client.post(f"{_P}/sync/mode", json={"mode": "phase_locked"}, headers=_auth("bob"))
        app_client.post(f"{_P}/sync/frequency", json={"frequency": 40.0}, headers=_auth("bob"))
        # Alice, who set nothing, still observes the default sync configuration.
        alice = app_client.get(f"{_P}/sync/status", headers=_auth("alice")).json()
        assert alice["mode"] == "free_running"
        assert alice["master_frequency_hz"] == 10.0
        # Bob observes his own configuration.
        bob = app_client.get(f"{_P}/sync/status", headers=_auth("bob")).json()
        assert bob["mode"] == "phase_locked"
        assert bob["master_frequency_hz"] == 40.0


class TestAggregateStatusScoping:
    def test_status_reflects_only_the_callers_own_session(self, app_client: TestClient) -> None:
        _start(app_client, "alice", "focus_peak")
        alice = app_client.get(f"{_P}/status", headers=_auth("alice")).json()
        mallory = app_client.get(f"{_P}/status", headers=_auth("mallory")).json()
        assert alice["components"]["entrainment_coordinator"]["state"] == "running"
        assert alice["components"]["entrainment_coordinator"]["session_active"] is True
        assert mallory["components"]["entrainment_coordinator"]["state"] == "idle"
        assert mallory["components"]["entrainment_coordinator"]["session_active"] is False


class TestUnauthenticated:
    def test_session_start_requires_authentication(self, app_client: TestClient) -> None:
        r = app_client.post(f"{_P}/session/start", json={"protocol": "focus_peak"})
        assert r.status_code == 401

    def test_session_status_requires_authentication(self, app_client: TestClient) -> None:
        r = app_client.get(f"{_P}/session/status")
        assert r.status_code == 401

    def test_sync_status_requires_authentication(self, app_client: TestClient) -> None:
        r = app_client.get(f"{_P}/sync/status")
        assert r.status_code == 401
