# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Chart House System
"""The ``/api/v1/cosmic/chart`` endpoint honours the requested house system.

Placidus is the headline addition; the endpoint must echo the chosen system,
return twelve cusps, reject unknown systems, and produce a Placidus ring that
differs from whole-sign (whose cusps fall on sign boundaries).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


_BIRTH = {"year": 1990, "month": 5, "day": 15, "hour": 14.5, "latitude": 47.0, "longitude": 8.0}


def test_chart_accepts_placidus(client: TestClient) -> None:
    resp = client.post("/api/v1/cosmic/chart", json={**_BIRTH, "house_system": "placidus"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["house_system"] == "placidus"
    assert body["requested_house_system"] == "placidus"
    assert len(body["houses"]) == 12


def test_chart_within_the_polar_circle_reports_porphyry(client: TestClient) -> None:
    polar = {**_BIRTH, "latitude": 78.22, "longitude": 15.65, "house_system": "placidus"}
    body = client.post("/api/v1/cosmic/chart", json=polar).json()
    assert body["house_system"] == "porphyry"
    assert body["requested_house_system"] == "placidus"


@pytest.mark.parametrize("place", [{"latitude": 90.5}, {"latitude": -91}, {"longitude": 180.5}])
def test_chart_refuses_coordinates_off_the_globe(
    client: TestClient, place: dict[str, float]
) -> None:
    assert client.post("/api/v1/cosmic/chart", json={**_BIRTH, **place}).status_code == 422


def test_chart_rejects_unknown_house_system(client: TestClient) -> None:
    resp = client.post("/api/v1/cosmic/chart", json={**_BIRTH, "house_system": "koch"})
    assert resp.status_code == 422


def test_placidus_ring_differs_from_whole_sign(client: TestClient) -> None:
    plac = client.post("/api/v1/cosmic/chart", json={**_BIRTH, "house_system": "placidus"}).json()
    whole = client.post(
        "/api/v1/cosmic/chart", json={**_BIRTH, "house_system": "whole_sign"}
    ).json()
    plac_11 = next(h["cusp"] for h in plac["houses"] if h["number"] == 11)
    whole_11 = next(h["cusp"] for h in whole["houses"] if h["number"] == 11)
    assert abs((plac_11 - whole_11 + 180) % 360 - 180) > 0.5
