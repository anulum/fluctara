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
from fluctara.scpn.ssgf import HAS_RUST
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


def test_ssgf_init():
    client = _fresh_client()
    resp = client.post("/api/v1/ssgf/init")
    assert resp.status_code == 200
    assert resp.json()["status"] == "initialized"


def test_ssgf_step():
    client = _fresh_client()
    client.post("/api/v1/ssgf/init")
    resp = client.post("/api/v1/ssgf/step", params={"n_outer": 2})
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["logs"]) == 2
    assert "audio_mapping" in data


def test_ssgf_state():
    client = _fresh_client()
    client.post("/api/v1/ssgf/init")
    resp = client.get("/api/v1/ssgf/state")
    assert resp.status_code == 200
    data = resp.json()
    assert "r_global" in data
    assert "step_count" in data


def test_ssgf_audio():
    client = _fresh_client()
    client.post("/api/v1/ssgf/init")
    resp = client.get("/api/v1/ssgf/audio")
    assert resp.status_code == 200


def test_ssgf_reset():
    client = _fresh_client()
    client.post("/api/v1/ssgf/init")
    resp = client.post("/api/v1/ssgf/reset")
    assert resp.status_code == 200
    assert resp.json()["status"] == "reset"
