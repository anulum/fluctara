# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Personalization Routes

from __future__ import annotations

from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_test_token = create_token("test", _AUTH_SECRET)

_app = None


def _fresh_client():
    global _app
    if _app is None:
        _app = create_app()
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_test_token}"
    return c


def test_personalize_default():
    client = _fresh_client()
    resp = client.post("/api/v1/personalization/personalize", json={"intent": "relaxation"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["beat_hz"] == 10.0
    assert len(data["phases"]) == 3


def test_personalize_with_profile():
    client = _fresh_client()
    resp = client.post(
        "/api/v1/personalization/personalize",
        json={
            "intent": "sleep",
            "duration_min": 20.0,
            "dosha": "vata",
            "iaf_hz": 9.5,
            "has_epilepsy": False,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["iaf_hz"] == 9.5
    assert data["carrier_hz"] == 396.0


def test_personalize_safety():
    client = _fresh_client()
    resp = client.post(
        "/api/v1/personalization/personalize",
        json={"intent": "focus", "has_pacemaker": True},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["has_contraindications"] is True
    assert data["max_intensity"] == 0.0


def test_research_presets_list():
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/research-presets")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 10
    assert "sleep_induction" in data


def test_validate_params():
    client = _fresh_client()
    resp = client.post(
        "/api/v1/personalization/validate", json={"carrier_hz": 300.0, "beat_hz": 10.0}
    )
    assert resp.status_code == 200
    assert resp.json()["valid"] is True


def test_validate_invalid_params():
    client = _fresh_client()
    resp = client.post(
        "/api/v1/personalization/validate", json={"carrier_hz": 50.0, "beat_hz": 50.0}
    )
    assert resp.status_code == 200
    assert resp.json()["valid"] is False


def test_contraindications_check():
    client = _fresh_client()
    resp = client.post(
        "/api/v1/personalization/contraindications",
        json={"conditions": {"active_seizure_disorder": True}},
    )
    assert resp.status_code == 200
    assert resp.json()["safe"] is False


def test_questionnaire_templates():
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/questionnaires")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2


def test_questionnaire_submit_and_retrieve():
    client = _fresh_client()
    submit_resp = client.post(
        "/api/v1/personalization/questionnaires/submit",
        json={
            "template_id": "pre_session_v1",
            "responses": {"mood_baseline": 7},
        },
    )
    assert submit_resp.status_code == 200
    qr_id = submit_resp.json()["id"]
    assert qr_id is not None
