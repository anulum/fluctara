# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.scpn.bridge import HAS_RUST
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.skipif(not HAS_RUST, reason="Rust engine not built")

_test_token = create_token("test", _AUTH_SECRET)

_app = None


def _fresh_client():
    global _app
    if _app is None:
        _app = create_app()
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_test_token}"
    return c


def test_scpn_init():
    client = _fresh_client()
    resp = client.post("/api/v1/scpn/init")
    assert resp.status_code == 200
    assert resp.json()["status"] == "initialized"


def test_scpn_step():
    client = _fresh_client()
    client.post("/api/v1/scpn/init")
    resp = client.post("/api/v1/scpn/step", params={"n_steps": 5})
    assert resp.status_code == 200
    data = resp.json()
    assert data["snapshot"]["step_count"] == 5
    assert "beat_hz" in data["audio_mapping"]


def test_scpn_state():
    client = _fresh_client()
    client.post("/api/v1/scpn/init")
    client.post("/api/v1/scpn/step", params={"n_steps": 1})
    resp = client.get("/api/v1/scpn/state")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["theta"]) == 16
    assert data["step_count"] == 1


def test_scpn_audio():
    client = _fresh_client()
    client.post("/api/v1/scpn/init")
    resp = client.get("/api/v1/scpn/audio")
    assert resp.status_code == 200
    assert "entrainment_intensity" in resp.json()


def test_scpn_sec():
    client = _fresh_client()
    client.post("/api/v1/scpn/init")
    client.post("/api/v1/scpn/step", params={"n_steps": 1})
    resp = client.get("/api/v1/scpn/sec")
    assert resp.status_code == 200
    data = resp.json()
    assert "v" in data
    assert "coherence_score" in data


def test_scpn_reset():
    client = _fresh_client()
    client.post("/api/v1/scpn/init")
    resp = client.post("/api/v1/scpn/reset")
    assert resp.status_code == 200
    assert resp.json()["status"] == "reset"
