# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""End-to-end tests exercising the full Fluctara stack."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara import __version__
from fluctara.api.v1.sessions import set_store
from fluctara.db.sessions import SessionStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

try:
    import fluctara_engine  # noqa: F401

    HAS_RUST = True
except ImportError:
    HAS_RUST = False


@pytest.fixture(autouse=True)
def _fresh_session_store():
    set_store(SessionStore())
    yield


@pytest.fixture
def _auth_token():
    return create_token("test_user", _AUTH_SECRET)


@pytest.fixture
def client(_auth_token):
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {_auth_token}"
    return c


def test_health_returns_version(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["version"] == __version__


def test_session_lifecycle(client):
    created = client.post("/api/v1/sessions", json={"protocol_id": "e2e_test"}).json()
    sid = created["id"]
    assert created["protocol_id"] == "e2e_test"

    updated = client.patch(
        f"/api/v1/sessions/{sid}",
        json={"duration_s": 120.0, "evs_grade": "B", "evs_avg": 71.0},
    ).json()
    assert updated["duration_s"] == 120.0
    assert updated["evs_grade"] == "B"

    listing = client.get("/api/v1/sessions").json()
    assert any(s["id"] == sid for s in listing)

    resp = client.delete(f"/api/v1/sessions/{sid}")
    assert resp.status_code == 200

    assert client.get(f"/api/v1/sessions/{sid}").status_code == 404


@pytest.mark.skipif(not HAS_RUST, reason="Rust engine not built")
def test_audio_binaural_endpoint(client):
    resp = client.post(
        "/api/v1/audio/binaural",
        json={"carrier_hz": 400, "beat_hz": 10, "duration_s": 1.0},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "audio/wav"
    assert resp.content[:4] == b"RIFF"
    assert len(resp.content) > 44


@pytest.mark.skipif(not HAS_RUST, reason="Rust engine not built")
def test_entrainment_protocol_lifecycle(client):
    data = client.get("/api/v1/entrainment/protocols").json()
    protos = data["protocols"]
    assert len(protos) > 0

    resp = client.post(
        "/api/v1/entrainment/start",
        json={"protocol_id": protos[0]["id"]},
    )
    assert resp.status_code == 200
    assert resp.json()["state"] == "running"


def test_middleware_request_id(client):
    resp = client.get("/health")
    assert "x-request-id" in resp.headers


def test_cors_headers(client):
    resp = client.options(
        "/health",
        headers={
            "Origin": "https://fluctara.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert resp.headers.get("access-control-allow-origin") == "https://fluctara.com"
