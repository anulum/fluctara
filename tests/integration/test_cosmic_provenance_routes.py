# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Provenance Routes
"""Integration tests for the versioned cosmic provenance API."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return client


def test_schema_endpoint_is_discoverable_and_versioned(client: TestClient) -> None:
    response = client.get("/api/v1/cosmic/catalogue/provenance/schema")
    assert response.status_code == 200
    body = response.json()
    assert body["record_schema_id"] == "fluctara.cosmic-record.v1"
    assert body["source_schema_id"] == "fluctara.cosmic-source.v1"


def test_sources_expose_licence_offline_and_lineage_status(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/catalogue/provenance/sources").json()
    assert body["count"] == 6
    assert all(source["licence"] for source in body["sources"])
    assert all("offline_snapshot" in source for source in body["sources"])
    catalogue = next(source for source in body["sources"] if source["kind"] == "catalogue")
    assert catalogue["provenance_status"] == "unverified"
    assert catalogue["licence"] == "unknown"


def test_ephemeris_sources_are_registered_without_static_records(client: TestClient) -> None:
    sources = client.get(
        "/api/v1/cosmic/catalogue/provenance/sources", params={"layer": "computed_ephemeris"}
    ).json()["sources"]
    assert {source["source_id"] for source in sources} == {
        "fluctara.ephemeris.jpl-spk.v1",
        "fluctara.ephemeris.approximate.v1",
    }
    assert all(source["provenance_status"] == "verified" for source in sources)
    records = client.get(
        "/api/v1/cosmic/catalogue/provenance/records", params={"layer": "computed_ephemeris"}
    ).json()
    assert records["count"] == 0


def test_unconfigured_live_sources_are_explicitly_unavailable(client: TestClient) -> None:
    body = client.get(
        "/api/v1/cosmic/catalogue/provenance/records",
        params={"layer": "space_weather_measurement"},
    ).json()
    assert body["count"] == 1
    record = body["records"][0]
    assert record["freshness"]["availability"] == "unavailable"
    assert record["coordinates"] == []
    assert "No licensed" in record["freshness"]["availability_reason"]


def test_records_filter_by_layer_without_claim_mixing(client: TestClient) -> None:
    response = client.get(
        "/api/v1/cosmic/catalogue/provenance/records",
        params={"layer": "astronomical_catalogue", "subject_id": "sirius"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 1
    record = body["records"][0]
    assert record["record_id"] == "catalogue:sirius:j2000"
    assert record["interpretive_data"] is None
    assert len(record["coordinates"]) == 2
    assert record["freshness"]["cache_status"] == "immutable_snapshot"


def test_speculative_record_has_no_coordinates_or_effect_claim(client: TestClient) -> None:
    record = client.get(
        "/api/v1/cosmic/catalogue/provenance/records/mapping:sirius:frequency:v1"
    ).json()
    assert record["layer"] == "speculative_mapping"
    assert record["coordinates"] == []
    assert record["interpretive_data"]["measured_celestial_emission"] is False
    assert record["interpretive_data"]["validated_entrainment_effect"] is False


def test_unknown_record_is_404(client: TestClient) -> None:
    response = client.get("/api/v1/cosmic/catalogue/provenance/records/not-a-record")
    assert response.status_code == 404


def test_legacy_catalogue_body_links_typed_records(client: TestClient) -> None:
    body = client.get("/api/v1/cosmic/catalogue/body/sirius").json()
    assert body["provenance_record_refs"] == {
        "astronomical_catalogue": "catalogue:sirius:j2000",
        "speculative_mapping": "mapping:sirius:frequency:v1",
        "cultural_interpretation": "culture:sirius:v1",
    }
    assert "deprecated compatibility field" in body["legacy_mixed_fields"]["frequency_hz"]


def test_invalid_layer_is_rejected_by_api(client: TestClient) -> None:
    response = client.get(
        "/api/v1/cosmic/catalogue/provenance/records", params={"layer": "astrology_as_fact"}
    )
    assert response.status_code == 422
