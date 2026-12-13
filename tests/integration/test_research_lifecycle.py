# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research API lifecycle
"""Verify the published research contract and study-specific data retrieval."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1 import research
from fluctara.db.engine import init_db, sqlite_url_for_path
from fluctara.middleware.auth import AuthMiddleware
from fluctara.platform.auth import get_auth_secret

_BASE = "/api/v1/research"


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> FastAPI:
    """Publish just the authenticated research router for its OpenAPI document."""
    init_db(sqlite_url_for_path(tmp_path_factory.mktemp("research-lifecycle") / "lifecycle.sqlite"))
    application = FastAPI()
    application.add_middleware(AuthMiddleware, secret=get_auth_secret())
    application.include_router(research.router)
    return application


def test_research_openapi(client: TestClient) -> None:
    """Expose listing limits and distinguish the complete study export."""
    schema = client.get("/openapi.json").raise_for_status().json()
    paths = schema["paths"]
    for methods in paths.values():
        for operation in methods.values():
            assert operation["description"].strip(), operation["operationId"]
    study = _BASE + "/studies/{study_id}"
    listing = paths[study + "/data"]["get"]["description"]
    assert "500 matching points from this study" in listing and "metric" in listing
    assert "50 newest owned studies matching" in paths[_BASE + "/studies"]["get"]["description"]
    assert "all owned studies" in paths[_BASE + "/dashboard"]["get"]["description"]
    assert "expiry date" in paths[study + "/irb"]["get"]["description"]
    assert "CSV" in paths[study + "/export"]["get"]["description"]
    models = schema["components"]["schemas"]
    approval = models["IRBRequest"]
    assert "expiry_date" in approval["required"] and "retain" in approval["description"]
    point = models["DataPointRequest"]
    assert "quality_score" in point["description"]
    quality = point["properties"]["quality_score"]
    assert quality["minimum"] == 0 and quality["maximum"] == quality["default"] == 1


def test_withdrawal_retains_study_history(client: TestClient) -> None:
    """Keep a withdrawn participant's observations in the right study and export."""
    studies = f"{_BASE}/studies"
    metadata = {"pi_id": "investigator", "institution_id": "institute"}
    first = client.post(studies, json={**metadata, "title": "Practice"}).raise_for_status().json()
    second = client.post(studies, json={**metadata, "title": "Follow-up"}).raise_for_status().json()
    study = f"{studies}/{first['study_id']}"
    other = f"{studies}/{second['study_id']}"
    status = {"new_status": "awaiting-review"}
    assert client.post(f"{study}/status", json=status).json()["status"] == status["new_status"]
    assert client.get(study).json()["status"] == status["new_status"]
    assert client.post(f"{studies}/absent/status", json=status).status_code == 404
    participant = client.post(f"{study}/participants", json={}).raise_for_status().json()
    pid = participant["participant_id"]
    for metric, value in (("duration", 12.5), ("rating", 4.0)):
        client.post(
            f"{study}/data", json={"participant_id": pid, "metric": metric, "value": value}
        ).raise_for_status()
    client.post(f"{_BASE}/participants/{pid}/withdraw").raise_for_status()
    [entry] = client.get(f"{study}/participants").raise_for_status().json()["participants"]
    assert entry == {**participant, "status": "withdrawn"}
    assert entry["participant_id"] == pid and entry["status"] == "withdrawn"
    assert client.get(f"{other}/participants").json()["participants"] == []
    [point] = (
        client.get(f"{study}/data", params={"metric": "rating"}).raise_for_status().json()["data"]
    )
    assert point["metric"] == "rating" and point["value"] == 4.0
    records = client.get(f"{study}/export").raise_for_status().json()["data"]
    assert {(r["participant_id"], r["metric"], r["value"]) for r in records} == {
        (pid, "rating", 4.0),
        (pid, "duration", 12.5),
    }
    assert client.get(f"{other}/export").json()["record_count"] == 0
