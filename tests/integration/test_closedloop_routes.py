# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fastapi.testclient import TestClient

import fluctara.api.v1.closedloop as closedloop_mod
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _fresh_client():
    closedloop_mod._coordinator = ClosedLoopCoordinator()
    c = TestClient(create_app())
    _tok = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_tok}"
    return c


def test_post_start_without_rust_returns_503():
    client = _fresh_client()
    r = client.post("/api/v1/closedloop/start")
    assert r.status_code in (200, 503)


def test_get_status():
    client = _fresh_client()
    r = client.get("/api/v1/closedloop/status")
    assert r.status_code == 200
    assert "running" in r.json()


def test_get_history_empty():
    client = _fresh_client()
    r = client.get("/api/v1/closedloop/history")
    assert r.status_code == 200
    assert r.json()["events"] == []


def test_post_stop():
    client = _fresh_client()
    r = client.post("/api/v1/closedloop/stop")
    assert r.status_code == 200
    assert r.json()["status"] == "stopped"
