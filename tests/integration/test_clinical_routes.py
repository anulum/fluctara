# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fastapi.testclient import TestClient

import fluctara.api.v1.clinical as clinical_mod
import fluctara.api.v1.intelligence as intelligence_mod
from fluctara.clinical.outcomes import OutcomeTracker
from fluctara.intelligence.recommender import ProtocolRecommender
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _fresh_client():
    clinical_mod._tracker = OutcomeTracker(":memory:")
    intelligence_mod._tracker = clinical_mod._tracker
    intelligence_mod._recommender = ProtocolRecommender()
    c = TestClient(create_app())
    _tok = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_tok}"
    return c


def test_record_outcome():
    client = _fresh_client()
    r = client.post(
        "/api/v1/clinical/record",
        json={"protocol_id": "instant_calm", "duration_s": 600.0, "evs_grade": "B"},
    )
    assert r.status_code == 200
    assert r.json()["protocol_id"] == "instant_calm"


def test_list_outcomes():
    client = _fresh_client()
    client.post(
        "/api/v1/clinical/record",
        json={"protocol_id": "instant_calm", "duration_s": 300.0},
    )
    r = client.get("/api/v1/clinical/outcomes")
    assert r.status_code == 200
    assert len(r.json()["outcomes"]) == 1


def test_fhir_resource():
    client = _fresh_client()
    rec = client.post(
        "/api/v1/clinical/record",
        json={"protocol_id": "x", "duration_s": 100.0},
    ).json()
    r = client.get(f"/api/v1/clinical/fhir/{rec['session_id']}")
    assert r.status_code == 200
    assert r.json()["resourceType"] == "Observation"


def test_compliance():
    client = _fresh_client()
    r = client.get("/api/v1/clinical/compliance")
    assert r.status_code == 200
    assert r.json()["total_sessions"] == 0


def test_recommend_empty_history():
    client = _fresh_client()
    r = client.get("/api/v1/intelligence/recommend")
    assert r.status_code == 200
    assert len(r.json()["recommendations"]) >= 1


def test_insights_not_found():
    client = _fresh_client()
    r = client.get("/api/v1/intelligence/insights/nonexistent")
    assert r.status_code == 404
