# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Sky Routes
"""Sky, natal, transit and lunation routes: contracts, time zones and validation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.cosmic import ephemeris as eph
from fluctara.cosmic.astrology import Planet, all_positions
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return client


@pytest.fixture(autouse=True)
def _approximate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(eph, "spk_ephemeris", lambda: None)


def _assert_provenance(body: dict[str, Any]) -> None:
    assert body["ephemeris"] == {"source": "approximate", "kernel": "", "extrapolated_bodies": []}
    assert "cultural tradition" in body["disclaimer"]


def test_sky_now_without_place(client: TestClient) -> None:
    before = datetime.now(UTC)
    response = client.get("/api/v1/cosmic/sky")
    assert response.status_code == 200
    body = response.json()
    moment = datetime.fromisoformat(body["moment"])
    assert before - timedelta(seconds=1) <= moment <= datetime.now(UTC)
    assert body["place"] is None
    assert len(body["bodies"]) == 12
    assert all(entry["house"] is None for entry in body["bodies"])
    assert 0.0 <= body["moon"]["illumination"] <= 1.0
    _assert_provenance(body)


def test_sky_at_a_moment_and_place(client: TestClient) -> None:
    at = "2026-03-21T13:00:00+01:00"
    response = client.get(
        "/api/v1/cosmic/sky",
        params={
            "at": at,
            "latitude": 46.95,
            "longitude": 7.45,
            "house_system": "equal",
            "include_minor": "false",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert datetime.fromisoformat(body["moment"]) == datetime(2026, 3, 21, 12, tzinfo=UTC)
    sun = next(entry for entry in body["bodies"] if entry["body"] == "sun")
    expected = all_positions(datetime(2026, 3, 21, 12, tzinfo=UTC))
    assert sun["longitude"] == expected[Planet.SUN].longitude
    assert sun["sign"] == "aries"
    assert body["place"]["house_system"] == "equal"
    assert len(body["place"]["houses"]) == 12
    assert body["place"]["arabic_parts"]
    assert all(1 <= entry["house"] <= 12 for entry in body["bodies"])
    assert all(aspect["aspect"] not in {"quincunx", "semisextile"} for aspect in body["aspects"])


@pytest.mark.parametrize(
    "params",
    [
        {"latitude": 46.95},
        {"longitude": 7.45},
        {"at": "2026-03-21T12:00:00"},
        {"at": "0999-12-31T00:00:00+00:00"},
        {"at": "3000-01-01T00:00:00+00:00"},
        {"latitude": 91, "longitude": 0},
        {"house_system": "koch"},
    ],
)
def test_sky_rejects_invalid_queries(client: TestClient, params: dict[str, Any]) -> None:
    assert client.get("/api/v1/cosmic/sky", params=params).status_code == 422


def test_polar_natal_chart_reports_porphyry(client: TestClient) -> None:
    payload = {"moment": "1990-12-21T12:00:00+01:00", "latitude": -77.85, "longitude": 166.67}
    body = client.post("/api/v1/cosmic/natal", json=payload).json()
    assert body["place"]["house_system"] == "porphyry"
    assert body["place"]["requested_house_system"] == "placidus"
    cusps = [house["cusp"] for house in body["place"]["houses"]]
    assert sum((cusps[(i + 1) % 12] - cusps[i]) % 360 for i in range(12)) == pytest.approx(360)


def test_natal_chart_keeps_the_birth_offset(client: TestClient) -> None:
    payload = {"moment": "1990-05-15T16:30:00+02:00", "latitude": 48.15, "longitude": 17.11}
    response = client.post("/api/v1/cosmic/natal", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert datetime.fromisoformat(body["moment"]) == datetime(1990, 5, 15, 14, 30, tzinfo=UTC)
    assert body["place"]["house_system"] == "placidus"
    assert body["place"]["requested_house_system"] == "placidus"
    assert all(star["orb"] <= 1.5 for star in body["fixed_stars"])
    assert {entry["body"] for entry in body["bodies"]} == {planet.value for planet in Planet}
    _assert_provenance(body)


@pytest.mark.parametrize(
    "payload",
    [
        {"moment": "1990-05-15T16:30:00", "latitude": 48.15, "longitude": 17.11},
        {"moment": "0999-05-15T16:30:00+00:00", "latitude": 48.15, "longitude": 17.11},
        {"moment": "1990-05-15T16:30:00+00:00", "latitude": 48.15, "longitude": 181},
        {"moment": "1990-05-15T16:30:00+00:00", "latitude": 48.15, "longitude": 17.11, "x": 1},
    ],
)
def test_natal_rejects_invalid_requests(client: TestClient, payload: dict[str, Any]) -> None:
    assert client.post("/api/v1/cosmic/natal", json=payload).status_code == 422


def test_transits_report_contacts_and_both_ephemeris_records(client: TestClient) -> None:
    payload = {
        "natal_moment": "1990-05-15T14:30:00+00:00",
        "transit_moment": "2026-06-30T12:00:00+00:00",
        "orb_factor": 1.0,
    }
    response = client.post("/api/v1/cosmic/natal/transits", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["transits"]
    first = body["transits"][0]
    assert 0.0 <= first["orb"] <= 8.0
    assert set(first) >= {"transiting", "natal", "aspect", "applying", "days_to_exact"}
    assert body["natal_ephemeris"]["source"] == "approximate"
    assert body["transit_ephemeris"]["source"] == "approximate"


@pytest.mark.parametrize(
    "payload",
    [
        {"natal_moment": "1990-05-15T14:30:00", "transit_moment": "2026-06-30T12:00:00+00:00"},
        {
            "natal_moment": "1990-05-15T14:30:00+00:00",
            "transit_moment": "3001-01-01T00:00:00+00:00",
        },
        {
            "natal_moment": "1990-05-15T14:30:00+00:00",
            "transit_moment": "2026-06-30T12:00:00+00:00",
            "orb_factor": 0,
        },
    ],
)
def test_transits_reject_invalid_requests(client: TestClient, payload: dict[str, Any]) -> None:
    assert client.post("/api/v1/cosmic/natal/transits", json=payload).status_code == 422


def test_lunations_in_a_window(client: TestClient) -> None:
    response = client.get(
        "/api/v1/cosmic/lunations", params={"start": "2026-04-01T14:00:00+02:00", "days": 60}
    )
    assert response.status_code == 200
    body = response.json()
    assert datetime.fromisoformat(body["start"]) == datetime(2026, 4, 1, 12, tzinfo=UTC)
    kinds = [lunation["kind"] for lunation in body["lunations"]]
    assert kinds[:3] == ["full_moon", "last_quarter", "new_moon"]
    assert len(kinds) == 9
    _assert_provenance(body)


@pytest.mark.parametrize(
    "params",
    [
        {"start": "2026-04-01T00:00:00+00:00", "days": 0},
        {"start": "2026-04-01T00:00:00+00:00", "days": 367},
        {"start": "2026-04-01T00:00:00"},
        {"start": "0999-01-01T00:00:00+00:00"},
        {"start": "2999-12-20T00:00:00+00:00", "days": 30},
    ],
)
def test_lunations_reject_invalid_windows(client: TestClient, params: dict[str, Any]) -> None:
    assert client.get("/api/v1/cosmic/lunations", params=params).status_code == 422
