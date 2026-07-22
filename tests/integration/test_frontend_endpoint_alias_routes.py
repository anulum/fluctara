# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Frontend Endpoint Alias Routes
"""Focused checks for frontend-facing method aliases added to native v1 routes."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_coach_frontend_get_debrief_alias(client: TestClient) -> None:
    started = client.post("/api/v1/coach/start", json={"user_id": "frontend_coach"})
    session_id = started.json()["session_id"]

    response = client.get(f"/api/v1/coach/{session_id}/debrief")
    assert response.status_code == 200
    assert response.json()["session_id"] == session_id


def test_knowledge_frontend_post_search_alias(client: TestClient) -> None:
    response = client.post("/api/v1/knowledge/search", json={"query": "entrainment"})
    assert response.status_code == 200
    assert isinstance(response.json(), list)


def test_voice_frontend_post_suggest_alias(client: TestClient) -> None:
    response = client.post("/api/v1/voice/suggest", json={"text": "relax"})
    assert response.status_code == 200
    assert "suggestions" in response.json()


def test_profile_frontend_get_export_alias(client: TestClient) -> None:
    response = client.get("/api/v1/profile/export")
    assert response.status_code == 200
    assert response.json()["format"] == "json"


def test_protocolgen_frontend_blueprint_status_alias(client: TestClient) -> None:
    created = client.post(
        "/api/v1/protocolgen/blueprints",
        json={"goal": "focus", "user_id": "frontend_protocolgen"},
    )
    blueprint_id = created.json()["blueprint_id"]

    response = client.get(f"/api/v1/protocolgen/blueprints/{blueprint_id}/status")
    assert response.status_code == 200
    assert response.json()["blueprint_id"] == blueprint_id


def test_predictive_frontend_user_metrics_alias(client: TestClient) -> None:
    response = client.get("/api/v1/predictive/metrics/frontend_predictive")
    assert response.status_code == 200
    assert "metrics" in response.json()


def test_webxr_frontend_audio_sources_alias(client: TestClient) -> None:
    created = client.post("/api/v1/webxr/sessions", json={"session_type": "immersive_vr"})
    session_id = created.json()["session_id"]

    response = client.get(f"/api/v1/webxr/sessions/{session_id}/audio-sources")
    assert response.status_code == 200
    assert "audio_sources" in response.json()


def test_cosmic_frontend_chart_alias(client: TestClient) -> None:
    response = client.get("/api/v1/cosmic/chart")
    assert response.status_code == 200
    assert "disclaimer" in response.json()


def test_fnirs_frontend_get_aliases(client: TestClient) -> None:
    for path in (
        "/api/v1/fnirs/analyze/hemodynamics",
        "/api/v1/fnirs/analyze/signal-quality",
        "/api/v1/fnirs/analyze/activation",
        "/api/v1/fnirs/analyze/laterality",
        "/api/v1/fnirs/mapping/activation",
        "/api/v1/fnirs/mapping/heatmap",
    ):
        response = client.get(path)
        assert response.status_code == 200, path
