# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Session Routes

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.sessions import set_store
from fluctara.db.sessions import SessionStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(autouse=True)
def _fresh_store():
    set_store(SessionStore())
    yield


_test_token = create_token("test", _AUTH_SECRET)


@pytest.fixture(scope="module")
def client():
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {_test_token}"
    return c


def test_create_session(client):
    resp = client.post("/api/v1/sessions", json={"protocol_id": "instant_calm"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["protocol_id"] == "instant_calm"
    assert "id" in data


def test_get_session(client):
    created = client.post("/api/v1/sessions", json={}).json()
    resp = client.get(f"/api/v1/sessions/{created['id']}")
    assert resp.status_code == 200
    assert resp.json()["id"] == created["id"]


def test_get_session_not_found(client):
    resp = client.get("/api/v1/sessions/nonexistent")
    assert resp.status_code == 404


def test_list_sessions(client):
    for _ in range(3):
        client.post("/api/v1/sessions", json={})
    resp = client.get("/api/v1/sessions")
    assert resp.status_code == 200
    assert len(resp.json()) == 3


def test_update_session(client):
    created = client.post("/api/v1/sessions", json={"protocol_id": "deep_focus"}).json()
    resp = client.patch(
        f"/api/v1/sessions/{created['id']}",
        json={"duration_s": 600.0, "evs_grade": "A", "evs_avg": 85.0},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["duration_s"] == 600.0
    assert data["evs_grade"] == "A"


def test_update_session_not_found(client):
    resp = client.patch("/api/v1/sessions/nonexistent", json={"duration_s": 1.0})
    assert resp.status_code == 404


def test_delete_session(client):
    created = client.post("/api/v1/sessions", json={}).json()
    resp = client.delete(f"/api/v1/sessions/{created['id']}")
    assert resp.status_code == 200
    assert resp.json()["status"] == "deleted"
    assert client.get(f"/api/v1/sessions/{created['id']}").status_code == 404


def test_delete_session_not_found(client):
    resp = client.delete("/api/v1/sessions/nonexistent")
    assert resp.status_code == 404


def test_create_with_state(client):
    resp = client.post(
        "/api/v1/sessions",
        json={"state": {"phase": "baseline", "step": 0}},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["state"]["phase"] == "baseline"
