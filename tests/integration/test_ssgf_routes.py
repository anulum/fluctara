# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ssgf Routes

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.scpn.ssgf import _HAS_RUST
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")

_test_token = create_token("test", _AUTH_SECRET)

_app = None


def _fresh_client() -> TestClient:
    global _app
    if _app is None:
        _app = create_app()
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_test_token}"
    return c


def test_ssgf_init() -> None:
    client = _fresh_client()
    resp = client.post("/api/v1/ssgf/init")
    assert resp.status_code == 200
    assert resp.json()["status"] == "initialized"


def test_ssgf_step() -> None:
    client = _fresh_client()
    client.post("/api/v1/ssgf/init")
    resp = client.post("/api/v1/ssgf/step", params={"n_outer": 2})
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["logs"]) == 2
    assert "audio_mapping" in data


def test_ssgf_state() -> None:
    client = _fresh_client()
    client.post("/api/v1/ssgf/init")
    resp = client.get("/api/v1/ssgf/state")
    assert resp.status_code == 200
    data = resp.json()
    assert "r_global" in data
    assert "step_count" in data


def test_ssgf_audio() -> None:
    client = _fresh_client()
    client.post("/api/v1/ssgf/init")
    resp = client.get("/api/v1/ssgf/audio")
    assert resp.status_code == 200


def test_ssgf_reset() -> None:
    client = _fresh_client()
    client.post("/api/v1/ssgf/init")
    resp = client.post("/api/v1/ssgf/reset")
    assert resp.status_code == 200
    assert resp.json()["status"] == "reset"


def test_state_lazily_constructs_bridge_when_uninitialised() -> None:
    # A read endpoint hit before /init (fresh-process state: the module
    # singleton is None) exercises the lazy _get_bridge() branch that builds a
    # default bridge on first use rather than 500-ing.
    import fluctara.api.v1.ssgf as ssgf_routes

    ssgf_routes._bridge = None
    client = _fresh_client()
    resp = client.get("/api/v1/ssgf/state")
    assert resp.status_code == 200
    assert ssgf_routes._bridge is not None
    data = resp.json()
    assert "r_global" in data
    assert "step_count" in data
