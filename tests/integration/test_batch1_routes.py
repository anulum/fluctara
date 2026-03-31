# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Batch1 Routes
"""Route-level tests for Batch 1 ORM-wired APIs: content, sleep, predictive, protocols."""

from __future__ import annotations

# --- Content ---


def test_content_list(client):
    r = client.get("/api/v1/content/items")
    assert r.status_code == 200
    assert "items" in r.json()


def test_content_categories(client):
    r = client.get("/api/v1/content/categories")
    assert r.status_code == 200
    assert isinstance(r.json(), (dict, list))


def test_content_featured(client):
    r = client.get("/api/v1/content/featured")
    assert r.status_code == 200
    assert isinstance(r.json(), (dict, list))


def test_content_create_playlist(client):
    r = client.post(
        "/api/v1/content/playlists",
        json={"user_id": "u1", "title": "My Mix", "content_ids": []},
    )
    assert r.status_code == 200
    assert r.json()["title"] == "My Mix"


def test_content_get_playlists(client):
    r = client.get("/api/v1/content/playlists")
    assert r.status_code == 200
    assert isinstance(r.json(), (dict, list))


# --- Sleep ---


def test_sleep_start(client):
    r = client.post("/api/v1/sleep/sessions/start?target_stage=n3")
    assert r.status_code == 200
    assert "session_id" in r.json()


def test_sleep_update_stage(client):
    start = client.post("/api/v1/sleep/sessions/start")
    sid = start.json()["session_id"]
    r = client.post(
        f"/api/v1/sleep/sessions/{sid}/stage",
        json={"stage": "n2", "duration_min": 10.0},
    )
    assert r.status_code == 200
    assert isinstance(r.json(), (dict, list))


def test_sleep_stop(client):
    start = client.post("/api/v1/sleep/sessions/start")
    sid = start.json()["session_id"]
    r = client.post(f"/api/v1/sleep/sessions/{sid}/stop")
    assert r.status_code == 200
    assert isinstance(r.json(), (dict, list))


def test_sleep_circadian_profile(client):
    r = client.post(
        "/api/v1/sleep/circadian/profile",
        json={"user_id": "u1", "chronotype": "early"},
    )
    assert r.status_code == 200
    assert isinstance(r.json(), (dict, list))


def test_sleep_dream_start(client):
    r = client.post("/api/v1/sleep/dreams/start?protocol=lucid_induction")
    assert r.status_code == 200
    assert "session_id" in r.json()


# --- Predictive ---


def test_predictive_record_metric(client):
    r = client.post(
        "/api/v1/predictive/metrics",
        json={"user_id": "u1", "metric_type": "heart_rate", "value": 72.0},
    )
    assert r.status_code == 200
    assert isinstance(r.json(), (dict, list))


def test_predictive_get_metrics(client):
    r = client.get("/api/v1/predictive/metrics/u1")
    assert r.status_code == 200
    assert isinstance(r.json(), (dict, list))


def test_predictive_trend(client):
    r = client.get("/api/v1/predictive/trends/u1/heart_rate")
    assert r.status_code == 200
    assert "trend" in r.json()


def test_predictive_risk(client):
    r = client.post("/api/v1/predictive/risk/u1")
    assert r.status_code == 200
    assert isinstance(r.json(), (dict, list))


def test_predictive_create_intervention(client):
    r = client.post(
        "/api/v1/predictive/interventions",
        json={"user_id": "u1", "name": "Sleep program"},
    )
    assert r.status_code == 200
    assert isinstance(r.json(), (dict, list))


def test_predictive_forecast(client):
    r = client.get("/api/v1/predictive/forecast/u1/heart_rate")
    assert r.status_code == 200
    assert isinstance(r.json(), (dict, list))


# --- Protocols ---


def test_protocols_info(client):
    r = client.get("/api/v1/protocols/info/gamma")
    assert r.status_code == 200
    assert isinstance(r.json(), (dict, list))


def test_protocols_start_session(client):
    r = client.post(
        "/api/v1/protocols/sessions/start",
        json={"protocol_type": "gamma"},
    )
    assert r.status_code == 200
    assert "session_id" in r.json()


def test_protocols_list_sessions(client):
    r = client.get("/api/v1/protocols/sessions")
    assert r.status_code == 200
    assert isinstance(r.json(), (dict, list))
