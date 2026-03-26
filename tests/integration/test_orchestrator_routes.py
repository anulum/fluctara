# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fastapi.testclient import TestClient

import fluctara.api.v1.orchestrator as orch_mod
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sessions.orchestrator import SessionOrchestrator


def _fresh_client():
    orch_mod._orchestrator = SessionOrchestrator()
    c = TestClient(create_app())
    _tok = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_tok}"
    return c


def test_post_start():
    client = _fresh_client()
    r = client.post("/api/v1/orchestrator/start", json={"goal": "relax"})
    assert r.status_code == 200
    data = r.json()
    assert "session_id" in data
    assert data["state"] == "baseline"


def test_get_status():
    client = _fresh_client()
    r = client.get("/api/v1/orchestrator/status")
    assert r.status_code == 200
    data = r.json()
    assert data["state"] == "idle"


def test_post_abort():
    client = _fresh_client()
    client.post("/api/v1/orchestrator/start", json={"goal": "focus"})
    r = client.post("/api/v1/orchestrator/abort")
    assert r.status_code == 200
    data = r.json()
    assert data["state"] == "complete"
    assert data["aborted"] is True


def test_get_telemetry_empty():
    client = _fresh_client()
    r = client.get("/api/v1/orchestrator/telemetry")
    assert r.status_code == 200
    assert r.json()["events"] == []


def test_start_invalid_goal():
    client = _fresh_client()
    r = client.post("/api/v1/orchestrator/start", json={"goal": "invalid_goal"})
    assert r.status_code == 400


def test_start_conflict_when_already_running():
    client = _fresh_client()
    client.post("/api/v1/orchestrator/start", json={"goal": "relax"})
    r = client.post("/api/v1/orchestrator/start", json={"goal": "focus"})
    assert r.status_code == 409
