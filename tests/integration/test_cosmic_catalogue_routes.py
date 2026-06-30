# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Catalogue Routes
"""Integration tests for the computed cosmic-catalogue routes.

These ``/api/v1/cosmic/catalogue/*`` routes expose the real
:class:`fluctara.cosmic.catalogue.CosmicCatalogue`, whose ecliptic longitudes
are derived from J2000 equatorial coordinates — distinct from the static
``/api/v3/cosmic`` compatibility surface. The tests confirm the filters,
single-body lookup with its 404, the metronome band, the zodiac binning, the
statistics totals, and the galactic-position summary.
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


def test_catalogue_bodies_all(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/catalogue/bodies").json()
    assert body["count"] >= 40
    assert all("ecliptic_longitude" in b for b in body["bodies"])


def test_catalogue_bodies_filter_by_type(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/catalogue/bodies", params={"body_type": "galaxy"}).json()
    assert body["count"] == 5
    assert all(b["type"] == "galaxy" for b in body["bodies"])


def test_catalogue_bodies_filter_by_scale(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/catalogue/bodies", params={"scale": "local_group"}).json()
    assert body["count"] == 5
    assert all(b["scale"] == "local_group" for b in body["bodies"])


def test_catalogue_bodies_invalid_type(client: TestClient) -> None:
    resp = client.get("/api/v1/cosmic/catalogue/bodies", params={"body_type": "wormhole"})
    assert resp.status_code == 400


def test_catalogue_bodies_invalid_scale(client: TestClient) -> None:
    resp = client.get("/api/v1/cosmic/catalogue/bodies", params={"scale": "multiversal"})
    assert resp.status_code == 400


def test_catalogue_body_hit(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/catalogue/body/sirius").json()
    assert "Sirius" in body["name"]
    assert body["zodiac_sign"] == "Cancer"


def test_catalogue_body_case_insensitive(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/catalogue/body/ALDEBARAN").json()
    assert "Aldebaran" in body["name"]


def test_catalogue_body_not_found(client: TestClient) -> None:
    resp = client.get("/api/v1/cosmic/catalogue/body/zorgon")
    assert resp.status_code == 404


def test_catalogue_metronome(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/catalogue/metronome").json()
    freqs = body["frequencies"]
    assert freqs
    assert all(0.5 <= f <= 100.0 for f in freqs)


def test_catalogue_zodiac(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/catalogue/zodiac").json()
    assert len(body["positions"]) == 12
    assert "disclaimer" in body


def test_catalogue_statistics(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/catalogue/statistics").json()
    assert body["total_bodies"] >= 40
    assert sum(body["by_type"].values()) == body["total_bodies"]
    assert body["royal_stars"] == 4


def test_catalogue_galactic_position(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/catalogue/galactic-position").json()
    assert body["distance_from_center_ly"] == 26_000
    assert "Orion-Cygnus" in body["spiral_arm"]
