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
from statistics import median

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.unit._perf_budget import perf_budget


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
    for bad_score in (True, False, "bad", "nan", "inf", "-inf"):
        response = client.post("/api/v1/chakra/assessment", json={"responses": {"root": bad_score}})
        assert response.status_code == 400, f"score={bad_score!r} returned {response.status_code}"
        assert response.json()["detail"] == "Invalid score for root"
    bool_key_resp = client.post(
        "/api/v1/chakra/assessment",
        json={"answers": [{"chakra_id": True, "score": 4}]},
    )
    assert bool_key_resp.status_code == 400
    assert "Unknown chakra key" in bool_key_resp.json()["detail"]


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
    budget_s = perf_budget(0.5)
    probes = [
        "/api/v1/chakra/frequencies/reference",
        "/api/v1/chakra/scpn/mapping",
        "/api/v1/chakra/4/frequency",
    ]
    # Warm the module's lazily-imported route stack once so the budget measures
    # steady-state latency — not one-time import cost on a cold coverage shard.
    for path in probes:
        client.get(path)
    for path in probes:
        elapsed_samples = []
        for _ in range(3):
            start = time.perf_counter()
            response = client.get(path)
            elapsed_samples.append(time.perf_counter() - start)
            assert response.status_code == 200
        elapsed = median(elapsed_samples)
        assert elapsed < budget_s, f"{path} median took {elapsed:.2f}s"


# ---------------------------------------------------------------------------
# R94 branch close-out — score guards, answer normalisation, defensive paths
# ---------------------------------------------------------------------------


def test_assessment_negative_score_is_400(client: TestClient) -> None:
    response = client.post("/api/v1/chakra/assessment", json={"responses": {"root": -1}})
    assert response.status_code == 400
    assert "Negative score for root" in response.json()["detail"]


def test_assessment_score_over_ten_is_400(client: TestClient) -> None:
    response = client.post("/api/v1/chakra/assessment", json={"responses": {"root": 11}})
    assert response.status_code == 400
    assert "Score out of range for root" in response.json()["detail"]


def test_assessment_all_high_scores_is_good_with_maintain_advice(client: TestClient) -> None:
    response = client.post("/api/v1/chakra/assessment", json={"responses": {"root": 8, "heart": 9}})
    assert response.status_code == 200
    payload = response.json()
    assert payload["overall_balance"] == "good"
    assert payload["low_chakras"] == []
    assert payload["recommendations"] == ["Maintain the current balance profile."]


def test_answers_integer_chakra_id_resolves(client: TestClient) -> None:
    response = client.post(
        "/api/v1/chakra/assessment", json={"answers": [{"chakra_id": 3, "score": 4}]}
    )
    assert response.status_code == 200
    balanced = response.json()["balanced_chakras"]
    assert [item["chakra_id"] for item in balanced] == [3]


def test_answers_item_without_any_key_is_400(client: TestClient) -> None:
    response = client.post("/api/v1/chakra/assessment", json={"answers": [{"score": 3}]})
    assert response.status_code == 400
    assert "Unknown chakra key" in response.json()["detail"]


def test_answers_non_object_item_is_400(client: TestClient) -> None:
    response = client.post("/api/v1/chakra/assessment", json={"answers": ["root"]})
    assert response.status_code == 400
    assert "Assessment answers must be objects" in response.json()["detail"]


def test_answers_score_below_answer_scale_keeps_coerced_score(client: TestClient) -> None:
    # 0.4 passes _coerce_score unchanged and sits outside the 1..5 answer
    # scale, so _coerce_answer_score returns the coerced score directly.
    response = client.post(
        "/api/v1/chakra/assessment", json={"answers": [{"chakra": "root", "score": 0.4}]}
    )
    assert response.status_code == 200
    low = response.json()["low_chakras"]
    assert [item["score"] for item in low] == [0.4]


def test_assessment_non_list_answers_key_falls_through_to_source_scan(
    client: TestClient,
) -> None:
    # "answers" that is not a list is treated as a plain score mapping key and
    # rejected as an unknown chakra.
    response = client.post("/api/v1/chakra/assessment", json={"answers": 5})
    assert response.status_code == 400
    assert "Unknown chakra key: answers" in response.json()["detail"]


def test_assessment_source_scan_skips_non_mapping_candidate(client: TestClient) -> None:
    # "responses" is present but not a mapping, so the scan moves on to
    # "ratings" and scores from there.
    response = client.post(
        "/api/v1/chakra/assessment", json={"responses": 3, "ratings": {"heart": 9}}
    )
    assert response.status_code == 200
    balanced = response.json()["balanced_chakras"]
    assert [item["name"] for item in balanced] == ["Heart"]


def test_reference_entry_unknown_id_is_404_direct() -> None:
    from fastapi import HTTPException

    from fluctara.api.v1.chakrafreq import _reference_entry

    with pytest.raises(HTTPException) as excinfo:
        _reference_entry(99)
    assert excinfo.value.status_code == 404


def test_normalise_assessment_non_mapping_payload_is_400_direct() -> None:
    from typing import Any

    from fastapi import HTTPException

    from fluctara.api.v1.chakrafreq import _normalise_assessment

    bad: Any = ["root"]
    with pytest.raises(HTTPException) as excinfo:
        _normalise_assessment(bad)
    assert excinfo.value.status_code == 400


def test_coerce_answer_score_falls_back_when_refloat_fails() -> None:
    # _coerce_score consumes the only successful __float__ call, so the
    # answer-scale re-read raises and the coerced score is returned as-is.
    from fluctara.api.v1.chakrafreq import _coerce_answer_score

    class _OneShotFloat:
        def __init__(self) -> None:
            self.calls = 0

        def __float__(self) -> float:
            self.calls += 1
            if self.calls > 1:
                raise ValueError("second read")
            return 2.0

    assert _coerce_answer_score(_OneShotFloat(), chakra_key="root") == 0.2


def test_scpn_mapping_skips_unmapped_and_unknown_layers(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import fluctara.api.v1.chakrafreq as chakrafreq_module

    class _StubAtlas:
        def scpn_layer_to_chakra(self, layer: int) -> dict[str, str] | None:
            if layer == 1:
                return None
            if layer == 2:
                return {"id": "not_a_chakra"}
            return {"id": "heart"}

    monkeypatch.setattr(chakrafreq_module, "_get_engine", lambda: _StubAtlas())
    response = client.get("/api/v1/chakra/scpn/mapping")
    assert response.status_code == 200
    payload = response.json()
    layers = [item["layer"] for item in payload["mapping"]]
    assert 1 not in layers
    assert 2 not in layers
    assert layers == list(range(3, 17))
    assert payload["chakra_to_layers"] == {"heart": list(range(3, 17))}
