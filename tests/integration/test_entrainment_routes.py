# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Entrainment Routes

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.entrainment.engine import _HAS_RUST
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")

_test_token = create_token("test", _AUTH_SECRET)

_app = None


def _fresh_client():
    global _app
    if _app is None:
        _app = create_app()
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_test_token}"
    return c


def test_list_protocols():
    client = _fresh_client()
    r = client.get("/api/v1/entrainment/protocols")
    assert r.status_code == 200
    protos = r.json()["protocols"]
    assert len(protos) == 6


def test_brainwave_bands():
    client = _fresh_client()
    r = client.get("/api/v1/entrainment/bands")
    assert r.status_code == 200
    bands = r.json()["bands"]
    assert len(bands) == 6


def test_classify_frequency():
    client = _fresh_client()
    r = client.post("/api/v1/entrainment/classify", json={"hz": 10.0})
    assert r.status_code == 200
    assert r.json()["band"] == "alpha"


def test_classify_out_of_range():
    client = _fresh_client()
    r = client.post("/api/v1/entrainment/classify", json={"hz": 150.0})
    assert r.status_code == 200
    assert r.json()["band"] is None


def test_start_session():
    client = _fresh_client()
    r = client.post("/api/v1/entrainment/start", json={"protocol_id": "deep_focus"})
    assert r.status_code == 200
    data = r.json()
    assert data["state"] == "running"
    assert data["protocol_id"] == "deep_focus"
    assert data["category"] == "focus"


def test_tick_and_snapshot():
    client = _fresh_client()
    body = {"protocol_id": "instant_calm", "session_id": "test-snap"}
    client.post("/api/v1/entrainment/start", json=body)
    r = client.post(
        "/api/v1/entrainment/tick",
        json={"session_id": "test-snap", "dt_s": 30.0},
    )
    assert r.status_code == 200
    assert r.json()["state"] == "running"
    assert r.json()["progress"] > 0

    r = client.get("/api/v1/entrainment/snapshot/test-snap")
    assert r.status_code == 200
    snap = r.json()["snapshot"]
    assert snap is not None
    assert snap["beat_hz"] > 0


def test_pause_resume_stop():
    client = _fresh_client()
    body = {"protocol_id": "instant_calm", "session_id": "test-prs"}
    client.post("/api/v1/entrainment/start", json=body)
    r = client.post("/api/v1/entrainment/pause/test-prs")
    assert r.json()["state"] == "paused"
    r = client.post("/api/v1/entrainment/resume/test-prs")
    assert r.json()["state"] == "running"
    r = client.post("/api/v1/entrainment/stop/test-prs")
    assert r.json()["state"] == "stopped"


def test_current_target():
    client = _fresh_client()
    body = {"protocol_id": "instant_calm", "session_id": "test-tgt"}
    client.post("/api/v1/entrainment/start", json=body)
    r = client.get("/api/v1/entrainment/target/test-tgt")
    assert r.status_code == 200
    target = r.json()["target"]
    assert target["band"] == "alpha"


def test_invalid_protocol():
    client = _fresh_client()
    r = client.post(
        "/api/v1/entrainment/start",
        json={"protocol_id": "nonexistent"},
    )
    assert r.status_code == 400
