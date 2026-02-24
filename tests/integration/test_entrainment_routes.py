# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.entrainment.engine import HAS_RUST
from fluctara.server import create_app

pytestmark = pytest.mark.skipif(not HAS_RUST, reason="Rust engine not built")

client = TestClient(create_app())


def test_list_protocols():
    r = client.get("/api/v1/entrainment/protocols")
    assert r.status_code == 200
    protos = r.json()["protocols"]
    assert len(protos) == 6


def test_brainwave_bands():
    r = client.get("/api/v1/entrainment/bands")
    assert r.status_code == 200
    bands = r.json()["bands"]
    assert len(bands) == 6


def test_classify_frequency():
    r = client.post("/api/v1/entrainment/classify", json={"hz": 10.0})
    assert r.status_code == 200
    assert r.json()["band"] == "alpha"


def test_classify_out_of_range():
    r = client.post("/api/v1/entrainment/classify", json={"hz": 150.0})
    assert r.status_code == 200
    assert r.json()["band"] is None


def test_start_session():
    r = client.post("/api/v1/entrainment/start", json={"protocol_id": "deep_focus"})
    assert r.status_code == 200
    data = r.json()
    assert data["state"] == "running"
    assert data["protocol_id"] == "deep_focus"
    assert data["category"] == "focus"


def test_tick_and_snapshot():
    client.post("/api/v1/entrainment/start", json={"protocol_id": "instant_calm"})
    r = client.post("/api/v1/entrainment/tick", json={"dt_s": 30.0})
    assert r.status_code == 200
    assert r.json()["state"] == "running"
    assert r.json()["progress"] > 0

    r = client.get("/api/v1/entrainment/snapshot")
    assert r.status_code == 200
    snap = r.json()["snapshot"]
    assert snap is not None
    assert snap["beat_hz"] > 0


def test_pause_resume_stop():
    client.post("/api/v1/entrainment/start", json={"protocol_id": "instant_calm"})
    r = client.post("/api/v1/entrainment/pause")
    assert r.json()["state"] == "paused"
    r = client.post("/api/v1/entrainment/resume")
    assert r.json()["state"] == "running"
    r = client.post("/api/v1/entrainment/stop")
    assert r.json()["state"] == "idle"


def test_current_target():
    client.post("/api/v1/entrainment/start", json={"protocol_id": "instant_calm"})
    r = client.get("/api/v1/entrainment/target")
    assert r.status_code == 200
    target = r.json()["target"]
    assert target["band"] == "alpha"


def test_invalid_protocol():
    r = client.post(
        "/api/v1/entrainment/start",
        json={"protocol_id": "nonexistent"},
    )
    assert r.status_code == 400
