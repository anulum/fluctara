# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Transits Route
"""The ``/api/v1/cosmic/transits`` endpoint returns natal-to-transit aspects.

Checks the 200 + envelope shape, that every reported transit names a transiting
and a natal body with an orb inside the standard maximum, and that a wider
``orb_factor`` never returns fewer contacts than a tighter one.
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


_REQUEST = {
    "year": 1990,
    "month": 5,
    "day": 15,
    "hour": 14.5,
    "latitude": 47.0,
    "longitude": 8.0,
    "transit_year": 2026,
    "transit_month": 6,
    "transit_day": 30,
    "transit_hour": 12.0,
}


def test_transits_route_returns_envelope(client: TestClient) -> None:
    resp = client.post("/api/v1/cosmic/transits", json=_REQUEST)
    assert resp.status_code == 200
    body = resp.json()
    assert body["natal_datetime"].startswith("1990-05-15")
    assert body["transit_datetime"].startswith("2026-06-30")
    assert "disclaimer" in body
    for t in body["transits"]:
        assert t["transiting"] and t["natal"]
        assert 0.0 <= t["orb"] <= 8.0
        assert 0.0 <= t["strength"] <= 1.0


def test_wider_orb_factor_is_monotonic(client: TestClient) -> None:
    tight = client.post("/api/v1/cosmic/transits", json={**_REQUEST, "orb_factor": 0.5}).json()
    wide = client.post("/api/v1/cosmic/transits", json={**_REQUEST, "orb_factor": 2.0}).json()
    assert len(wide["transits"]) >= len(tight["transits"])


def test_orb_factor_out_of_range_is_rejected(client: TestClient) -> None:
    resp = client.post("/api/v1/cosmic/transits", json={**_REQUEST, "orb_factor": 5.0})
    assert resp.status_code == 422


@pytest.mark.parametrize("place", [{"latitude": 95.0}, {"longitude": -200.0}])
def test_birthplace_off_the_globe_is_rejected(client: TestClient, place: dict[str, float]) -> None:
    resp = client.post("/api/v1/cosmic/transits", json={**_REQUEST, **place})
    assert resp.status_code == 422
