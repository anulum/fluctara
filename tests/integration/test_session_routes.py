# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Session Routes

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.sessions import set_store
from fluctara.db.sessions import SessionStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise recordings; the biometric choice has its own tests."""
    monkeypatch.setattr("fluctara.api.v1.sessions.require_biometric_choice", lambda user_id: None)


@pytest.fixture(autouse=True)
def _fresh_store() -> Iterator[None]:
    set_store(SessionStore())
    yield


_test_token = create_token("test", _AUTH_SECRET)


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {_test_token}"
    return c


def test_create_session(client: TestClient) -> None:
    resp = client.post("/api/v1/sessions", json={"protocol_id": "instant_calm"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["protocol_id"] == "instant_calm"
    assert "id" in data


def test_get_session(client: TestClient) -> None:
    created = client.post("/api/v1/sessions", json={}).json()
    resp = client.get(f"/api/v1/sessions/{created['id']}")
    assert resp.status_code == 200
    assert resp.json()["id"] == created["id"]


def test_get_session_not_found(client: TestClient) -> None:
    resp = client.get("/api/v1/sessions/nonexistent")
    assert resp.status_code == 404


def test_list_sessions(client: TestClient) -> None:
    for _ in range(3):
        client.post("/api/v1/sessions", json={})
    resp = client.get("/api/v1/sessions")
    assert resp.status_code == 200
    assert len(resp.json()) == 3


def test_update_session(client: TestClient) -> None:
    created = client.post("/api/v1/sessions", json={"protocol_id": "deep_focus"}).json()
    resp = client.patch(
        f"/api/v1/sessions/{created['id']}",
        json={"duration_s": 600.0, "evs_grade": "A", "evs_avg": 85.0},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["duration_s"] == 600.0
    assert data["evs_grade"] == "A"


def test_update_session_not_found(client: TestClient) -> None:
    resp = client.patch("/api/v1/sessions/nonexistent", json={"duration_s": 1.0})
    assert resp.status_code == 404


def test_delete_session(client: TestClient) -> None:
    created = client.post("/api/v1/sessions", json={}).json()
    resp = client.delete(f"/api/v1/sessions/{created['id']}")
    assert resp.status_code == 200
    assert resp.json()["status"] == "deleted"
    assert client.get(f"/api/v1/sessions/{created['id']}").status_code == 404


def test_delete_session_not_found(client: TestClient) -> None:
    resp = client.delete("/api/v1/sessions/nonexistent")
    assert resp.status_code == 404


def test_create_with_state(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/sessions",
        json={"state": {"phase": "baseline", "step": 0}},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["state"]["phase"] == "baseline"


# ── Cross-user isolation (IDOR regression) ───────────────────────────
# A session and its recording carry biometrics (HRV, heart rate, EEG); one
# account must never list, read, mutate or delete another account's.

_intruder = {"Authorization": f"Bearer {create_token('intruder', _AUTH_SECRET)}"}


def test_list_returns_only_own_sessions(client: TestClient) -> None:
    own = client.post("/api/v1/sessions", json={}).json()
    client.post("/api/v1/sessions", json={}, headers=_intruder)
    listed = client.get("/api/v1/sessions").json()
    ids = {s["id"] for s in listed}
    assert ids == {own["id"]}


def test_cannot_read_another_users_session(client: TestClient) -> None:
    created = client.post("/api/v1/sessions", json={}).json()
    resp = client.get(f"/api/v1/sessions/{created['id']}", headers=_intruder)
    assert resp.status_code == 404


def test_cannot_delete_another_users_session(client: TestClient) -> None:
    created = client.post("/api/v1/sessions", json={}).json()
    resp = client.delete(f"/api/v1/sessions/{created['id']}", headers=_intruder)
    assert resp.status_code == 404
    # The owner still has it.
    assert client.get(f"/api/v1/sessions/{created['id']}").status_code == 200


def test_cannot_update_another_users_session(client: TestClient) -> None:
    created = client.post("/api/v1/sessions", json={}).json()
    resp = client.patch(
        f"/api/v1/sessions/{created['id']}",
        json={"duration_s": 1.0},
        headers=_intruder,
    )
    assert resp.status_code == 404


def test_cannot_touch_another_users_recording(client: TestClient) -> None:
    created = client.post("/api/v1/sessions", json={}).json()
    sid = created["id"]
    client.post(
        f"/api/v1/sessions/{sid}/recording",
        json={"samples": [{"t_s": 0.0, "evs_score": 70.0, "heart_rate": 64.0}]},
    )
    # Every recording route is blocked for a non-owner.
    assert client.get(f"/api/v1/sessions/{sid}/recording", headers=_intruder).status_code == 404
    assert (
        client.get(f"/api/v1/sessions/{sid}/recording/summary", headers=_intruder).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/sessions/{sid}/recording",
            json={"samples": [{"t_s": 1.0}]},
            headers=_intruder,
        ).status_code
        == 404
    )
    assert client.delete(f"/api/v1/sessions/{sid}/recording", headers=_intruder).status_code == 404
    # The owner's biometric telemetry is untouched.
    own = client.get(f"/api/v1/sessions/{sid}/recording").json()
    assert own["sample_count"] == 1


def test_unauthenticated_list_is_rejected() -> None:
    anon = TestClient(create_app())
    assert anon.get("/api/v1/sessions").status_code == 401
