# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Engine Routes
"""Integration tests for the ``CosmicGeometry``/``AstrologyCalculator`` REST routes.

These ``/api/v1/cosmic`` routes are backed by the real Rust-accelerated
geometry engine and the astrology calculator: the lean body catalogue, conjunction
alignments, the body frequency table, the pulsar brainwave subharmonics, the
current planetary positions, fixed-star conjunctions, and the frontend chart
alias on the current UTC instant.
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


def test_engine_bodies(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/bodies").json()
    assert "sirius" in body["bodies"]
    assert body["bodies"]["sirius"]["name"] == "Sirius"


def test_engine_body_hit(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/bodies/sirius").json()
    assert body["name"] == "Sirius"
    assert body["freq_hz"] == 8.6


def test_engine_body_miss(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/bodies/zorgon").json()
    assert "error" in body


def test_engine_alignments(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/alignments", params={"ecliptic_lon": 104.0, "orb": 3.0})
    payload = body.json()
    assert "alignments" in payload
    assert any(a["body"] == "sirius" for a in payload["alignments"])
    bad_cases: tuple[dict[str, str | int | float | bool | None], ...] = (
        {"ecliptic_lon": "nan", "orb": 3.0},
        {"ecliptic_lon": "inf", "orb": 3.0},
        {"ecliptic_lon": 104.0, "orb": "nan"},
        {"ecliptic_lon": 104.0, "orb": "inf"},
        {"ecliptic_lon": 104.0, "orb": -1.0},
        {"ecliptic_lon": 104.0, "orb": 181.0},
    )
    for bad_params in bad_cases:
        resp = client.get("/api/v1/cosmic/alignments", params=bad_params)
        assert resp.status_code == 422, f"params={bad_params} returned {resp.status_code}"


def test_engine_frequencies(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/frequencies").json()
    assert body["mappings"]["sirius"] == 8.6


def test_engine_pulsar_brainwave(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/pulsars/brainwave").json()
    freqs = body["frequencies"]
    assert freqs
    assert all(0.5 <= f <= 100.0 for f in freqs)


def test_engine_positions(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/positions").json()
    assert "positions" in body


def test_engine_fixed_stars(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/fixed-stars", params={"orb": 1.5}).json()
    assert "conjunctions" in body
    for bad_orb in ("nan", "inf", -1.0, 181.0):
        resp = client.get("/api/v1/cosmic/fixed-stars", params={"orb": bad_orb})
        assert resp.status_code == 422, f"orb={bad_orb!r} returned {resp.status_code}"


def test_engine_chart_frontend_alias(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/chart").json()
    assert "disclaimer" in body
    assert "houses" in body
