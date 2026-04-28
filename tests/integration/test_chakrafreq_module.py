# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Chakra Frequency Module
"""Integration tests for the chakra frequency parity module."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('chakra_freq_test', _AUTH_SECRET)}"
    return c


def test_reference_lists_seven_chakras(client: TestClient) -> None:
    response = client.get("/api/v1/chakra/frequencies/reference")
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 7
    assert len(payload["reference"]) == 7


def test_reference_contains_root_and_crown(client: TestClient) -> None:
    response = client.get("/api/v1/chakra/frequencies/reference")
    names = {item["key"] for item in response.json()["reference"]}
    assert {"root", "crown"}.issubset(names)


def test_frequency_lookup_root(client: TestClient) -> None:
    response = client.get("/api/v1/chakra/1/frequency")
    assert response.status_code == 200
    payload = response.json()
    assert payload["name"] == "Root"
    assert payload["frequency"] == 396.0
    assert payload["recommended_beat"] == 7.83


def test_frequency_lookup_crown(client: TestClient) -> None:
    response = client.get("/api/v1/chakra/7/frequency")
    assert response.status_code == 200
    payload = response.json()
    assert payload["name"] == "Crown"
    assert payload["frequency"] == 963.0


def test_frequency_lookup_named_chakra(client: TestClient) -> None:
    response = client.get("/api/v1/chakra/heart/frequency")
    assert response.status_code == 200
    payload = response.json()
    assert payload["chakra_id"] == 4
    assert payload["key"] == "heart"
    assert payload["frequency_hz"] == 639.0


def test_frequency_lookup_sanskrit_alias(client: TestClient) -> None:
    response = client.get("/api/v1/chakra/anahata/frequency")
    assert response.status_code == 200
    assert response.json()["key"] == "heart"


def test_frequency_lookup_invalid_returns_404(client: TestClient) -> None:
    response = client.get("/api/v1/chakra/9/frequency")
    assert response.status_code == 404


def test_frequency_lookup_negative_returns_404(client: TestClient) -> None:
    response = client.get("/api/v1/chakra/-1/frequency")
    assert response.status_code == 404


def test_scpn_mapping_lists_layers(client: TestClient) -> None:
    response = client.get("/api/v1/chakra/scpn/mapping")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["mapping"]) == 16
    assert len(payload["layers_with_chakra"]) == 16


def test_scpn_mapping_includes_root_layers(client: TestClient) -> None:
    response = client.get("/api/v1/chakra/scpn/mapping")
    payload = response.json()
    assert payload["layers_with_chakra"]["1"] == "Root"
    assert payload["layers_with_chakra"]["2"] == "Root"
    assert payload["layer_to_chakra"]["1"] == "root"
    assert 1 in payload["chakra_to_layers"]["root"]


def test_assessment_empty_payload_defaults(client: TestClient) -> None:
    response = client.post("/api/v1/chakra/assessment", json={})
    assert response.status_code == 200
    payload = response.json()
    assert payload["overall_balance"] == "comprehensive_needed"
    assert payload["low_chakras"] == []


def test_assessment_null_payload_defaults(client: TestClient) -> None:
    response = client.post("/api/v1/chakra/assessment", json=None)
    assert response.status_code == 200
    payload = response.json()
    assert payload["recommendations"]


def test_assessment_rejects_unknown_chakra_key(client: TestClient) -> None:
    response = client.post("/api/v1/chakra/assessment", json={"responses": {"auric": 0.4}})
    assert response.status_code == 400


def test_assessment_rejects_bad_score_type(client: TestClient) -> None:
    response = client.post("/api/v1/chakra/assessment", json={"responses": {"root": "bad"}})
    assert response.status_code == 400


def test_assessment_roundtrip_low_values(client: TestClient) -> None:
    response = client.post(
        "/api/v1/chakra/assessment",
        json={
            "responses": {
                "root": 2,
                "sacral": 3,
                "solar_plexus": 1,
                "heart": 4,
                "throat": 2,
                "third_eye": 1,
                "crown": 5,
            }
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["overall_balance"] in {"needs_attention", "comprehensive_needed"}
    assert len(payload["low_chakras"]) >= 1
    assert len(payload["recommendations"]) >= 1


def test_assessment_accepts_question_answer_list(client: TestClient) -> None:
    response = client.post(
        "/api/v1/chakra/assessment",
        json={
            "answers": [
                {"question_id": "q1", "score": 5},
                {"question_id": "q2", "score": 5},
                {"question_id": "q3", "score": 5},
                {"question_id": "q4", "score": 1},
            ]
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["low_chakras"][0]["name"] == "Heart"
    assert payload["overall_balance"] in {"needs_attention", "comprehensive_needed"}


def test_reference_matches_frequency_lookup_roundtrip(client: TestClient) -> None:
    reference = client.get("/api/v1/chakra/frequencies/reference").json()["reference"]
    for entry in reference:
        response = client.get(f"/api/v1/chakra/{entry['chakra_id']}/frequency")
        assert response.status_code == 200
        payload = response.json()
        assert payload["frequency"] == entry["frequency"]
        assert payload["recommended_beat"] == entry["recommended_beat"]


def test_module_performance_budget(client: TestClient) -> None:
    budget_s = 0.5
    probes = [
        "/api/v1/chakra/frequencies/reference",
        "/api/v1/chakra/scpn/mapping",
        "/api/v1/chakra/4/frequency",
    ]
    for path in probes:
        start = time.perf_counter()
        response = client.get(path)
        elapsed = time.perf_counter() - start
        assert response.status_code == 200
        assert elapsed < budget_s, f"{path} took {elapsed:.2f}s"
