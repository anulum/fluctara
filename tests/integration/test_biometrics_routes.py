# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Biometrics Routes
"""Integration tests for biometrics API routes."""

from __future__ import annotations

import math

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    from fluctara.platform.auth import create_token
    from fluctara.server import _AUTH_SECRET, create_app

    c = TestClient(create_app())
    _tok = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_tok}"
    return c


def _registered_paths(app) -> set[str]:
    """Collect every route path, descending into nested router groups.

    Newer Starlette/FastAPI wrap included routers in container objects that
    carry their child routes in ``.routes`` instead of a flat ``.path``; walk
    recursively so the assertions hold regardless of the installed version.
    """
    paths: set[str] = set()

    def walk(routes) -> None:
        for route in routes:
            path = getattr(route, "path", None)
            if path is not None:
                paths.add(path)
            children = getattr(route, "routes", None) or getattr(
                getattr(route, "original_router", None), "routes", None
            )
            if children:
                walk(children)

    walk(app.routes)
    return paths


def test_routes_registered(client):
    routes = _registered_paths(client.app)
    assert "/api/v1/biometrics/hrv/add" in routes
    assert "/api/v1/biometrics/hrv/analyze" in routes
    assert "/api/v1/biometrics/eeg/band_powers" in routes
    assert "/api/v1/biometrics/loop/state" in routes


def test_hrv_add_returns_buffer_len(client):
    resp = client.post("/api/v1/biometrics/hrv/add", json={"rr_ms": 900.0})
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200
    assert "buffer_len" in resp.json()


def test_hrv_analyze_insufficient(client):
    resp = client.get("/api/v1/biometrics/hrv/analyze")
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200


def test_eeg_band_powers(client):
    signal = [math.sin(2.0 * math.pi * 10.0 * i / 256.0) for i in range(256)]
    resp = client.post("/api/v1/biometrics/eeg/band_powers", json={"signal": signal})
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200
    data = resp.json()
    assert "alpha" in data


def test_coherence_endpoint(client):
    s = [math.sin(2.0 * math.pi * 5.0 * i / 128.0) for i in range(128)]
    resp = client.post(
        "/api/v1/biometrics/coherence",
        json={"hrv_signal": s, "eeg_signal": s},
    )
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200
    assert resp.json()["coherence_index"] > 0.5


def test_loop_state_endpoint(client):
    resp = client.get("/api/v1/biometrics/loop/state")
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200
    assert resp.json()["state"] == "idle"


def test_loop_start_endpoint(client):
    resp = client.post("/api/v1/biometrics/loop/start")
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200


def test_rr_validation_rejects_too_low(client):
    resp = client.post("/api/v1/biometrics/hrv/add", json={"rr_ms": 50.0})
    assert resp.status_code == 422


def test_eeg_validation_rejects_short(client):
    resp = client.post("/api/v1/biometrics/eeg/band_powers", json={"signal": [1.0, 2.0]})
    assert resp.status_code == 422
