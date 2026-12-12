# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Blueprint duration across generation routes
"""Check the public schedule and the copy retrieved in a later request."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1 import generationcompat, protocolgen
from fluctara.middleware.auth import AuthMiddleware
from fluctara.platform.auth import get_auth_secret


@pytest.fixture
def app() -> FastAPI:
    """Mount the two generation routers with the normal authentication and database."""
    application = FastAPI()
    application.add_middleware(AuthMiddleware, secret=get_auth_secret())
    application.include_router(protocolgen.router)
    application.include_router(generationcompat.router)
    return application


def test_generated_schedule_survives_a_second_request(client: TestClient) -> None:
    """Check profile boundaries, the saved schedule and a shared weighted template."""
    root = "/api/v1/protocolgen"
    response = client.post(f"{root}/blueprints", json={"goal": "focus", "duration_seconds": 103})
    assert response.status_code == 200
    plan = response.json()
    assert [s["duration_seconds"] for s in plan["stages"]] == [10, 26, 26, 31, 10]
    saved = client.get(f"{root}/blueprints/{plan['blueprint_id']}")
    assert saved.status_code == 200
    assert saved.json()["stages"] == plan["stages"]

    template = client.post(
        f"{root}/templates",
        json={
            "name": "Unequal",
            "goal": "sleep",
            "stages": [{"duration_seconds": 1}, {"duration_seconds": 2}],
        },
    )
    assert template.status_code == 200
    weighted = client.post(
        "/quick-generate",
        json={"template_id": template.json()["template_id"], "duration_seconds": 103},
    )
    assert weighted.status_code == 200
    blueprint = weighted.json()["blueprint"]
    assert blueprint["goal"] == "sleep"
    assert [s["duration_seconds"] for s in blueprint["stages"]] == [34, 69]


def test_preset_duration_in_minutes_matches_the_generated_schedule(client: TestClient) -> None:
    """Keep the rounded request length when a preset uses fractional minutes."""
    response = client.post("/generate-preset", json={"goal": "focus", "duration_minutes": 5.05})
    assert response.status_code == 200
    plan = response.json()["blueprint"]
    assert (
        sum(s["duration_seconds"] for s in plan["stages"]) == plan["total_duration_seconds"] == 303
    )
