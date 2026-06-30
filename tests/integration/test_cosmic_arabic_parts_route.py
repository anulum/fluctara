# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Arabic Parts Route
"""The ``/api/v1/cosmic/arabic-parts`` endpoint returns sect-correct Lots.

Beyond a 200 + shape check, this drives the same birth data through both the
dedicated endpoint and the natal ``/chart`` response and asserts the Lots agree,
so the route and the chart embedding cannot silently diverge.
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


def test_arabic_parts_route_returns_ten_lots(client: TestClient) -> None:
    resp = client.post("/api/v1/cosmic/arabic-parts", json=_BIRTH)
    assert resp.status_code == 200
    body = resp.json()
    assert "ascendant" in body
    assert len(body["parts"]) == 10
    keys = {p["key"] for p in body["parts"]}
    assert "fortune" in keys and "spirit" in keys
    assert "disclaimer" in body


def test_arabic_parts_route_matches_chart_embedding(client: TestClient) -> None:
    parts_resp = client.post("/api/v1/cosmic/arabic-parts", json=_BIRTH).json()
    chart_resp = client.post("/api/v1/cosmic/chart", json=_BIRTH).json()
    by_key = {p["key"]: p["longitude"] for p in parts_resp["parts"]}
    chart_by_key = {p["key"]: p["longitude"] for p in chart_resp["arabic_parts"]}
    assert by_key == chart_by_key
