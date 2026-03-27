# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

import math

import pytest
from fastapi.testclient import TestClient

from fluctara.evs.engine import HAS_RUST
from fluctara.platform.auth import create_token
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


def _alpha_voltages(n, sr=256.0, amplitude=30.0):
    return [amplitude * math.sin(2 * math.pi * 10.0 * i / sr) for i in range(n)]


def test_set_target():
    client = _fresh_client()
    r = client.post("/api/v1/evs/target", json={"hz": 10.0})
    assert r.status_code == 200
    assert r.json()["target_hz"] == 10.0


def test_baseline_flow():
    client = _fresh_client()
    r = client.post("/api/v1/evs/baseline/start")
    assert r.status_code == 200

    voltages = _alpha_voltages(512)
    r = client.post("/api/v1/evs/baseline/sample", json={"voltages": voltages})
    assert r.status_code == 200
    assert r.json()["samples_added"] == 512

    r = client.post("/api/v1/evs/baseline/finalize")
    assert r.status_code == 200
    bp = r.json()["baseline"]
    assert bp is not None
    assert "alpha" in bp


def test_session_start_stop():
    client = _fresh_client()
    r = client.post("/api/v1/evs/session/start", json={"hz": 10.0})
    assert r.status_code == 200
    assert r.json()["status"] == "running"

    r = client.post("/api/v1/evs/session/stop")
    assert r.status_code == 200
    summary = r.json()["summary"]
    assert "verification_grade" in summary


def test_add_samples_and_snapshot():
    client = _fresh_client()
    # Reset engine state
    client.post("/api/v1/evs/reset")

    # Baseline
    client.post("/api/v1/evs/baseline/start")
    client.post(
        "/api/v1/evs/baseline/sample",
        json={"voltages": _alpha_voltages(1280, amplitude=5.0)},
    )
    client.post("/api/v1/evs/baseline/finalize")

    # Start session
    client.post("/api/v1/evs/session/start", json={"hz": 10.0})

    # Feed samples in batches
    voltages = _alpha_voltages(2560, amplitude=50.0)
    r = client.post("/api/v1/evs/samples", json={"voltages": voltages})
    assert r.status_code == 200
    assert r.json()["samples_processed"] == 2560

    r = client.get("/api/v1/evs/snapshot")
    assert r.status_code == 200


def test_single_sample():
    client = _fresh_client()
    client.post("/api/v1/evs/reset")
    client.post("/api/v1/evs/target", json={"hz": 10.0})
    r = client.post("/api/v1/evs/sample", json={"voltage": 1.0})
    assert r.status_code == 200


def test_history():
    client = _fresh_client()
    r = client.get("/api/v1/evs/history", params={"n": 10})
    assert r.status_code == 200
    assert "history" in r.json()
    assert "count" in r.json()


def test_reset():
    client = _fresh_client()
    r = client.post("/api/v1/evs/reset")
    assert r.status_code == 200
    assert r.json()["status"] == "reset"
