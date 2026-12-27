# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test ANS Module
"""Integration tests for the ANS parity module."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import fluctara.api.v1.ans as ans_module
from fluctara.platform.auth import create_token
from fluctara.protocols.breath_patterns import PATTERNS as CITED_PATTERNS
from fluctara.server import _AUTH_SECRET
from tests.request_cost_support import request_cost
from tests.unit._perf_budget import perf_budget


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token('ans_test', _AUTH_SECRET)}"
    try:
        yield c
    finally:
        ans_module._SESSIONS.clear()


def test_protocol_catalogue_lists_five_modes(client: TestClient) -> None:
    response = client.get("/api/v1/ans/protocols")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_count"] == 5
    assert len(payload["protocols"]) == 5


def test_protocol_catalogue_includes_vagal_tone(client: TestClient) -> None:
    response = client.get("/api/v1/ans/protocols")
    modes = {protocol["mode"] for protocol in response.json()["protocols"]}
    assert {"balanced", "vagal_tone"}.issubset(modes)


def test_protocol_lookup_accepts_parasympathetic(client: TestClient) -> None:
    response = client.get("/api/v1/ans/protocols/parasympathetic")
    assert response.status_code == 200
    payload = response.json()
    assert payload["mode"] == "parasympathetic"
    assert payload["duration_min"] == 20


def test_protocol_lookup_rejects_unknown_mode(client: TestClient) -> None:
    response = client.get("/api/v1/ans/protocols/unknown")
    assert response.status_code == 400


def test_recommend_defaults_to_goal(client: TestClient) -> None:
    response = client.post("/api/v1/ans/recommend", json={"goal": "balance"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["selection_mode"] == "goal-guided"
    assert payload["protocol"]["mode"] == "balanced"


def test_recommend_uses_metrics_roundtrip(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    grant_biometrics("ans_test")
    response = client.post(
        "/api/v1/ans/recommend",
        json={
            "goal": "focus",
            "current_metrics": {
                "lf_power": 0.7,
                "hf_power": 0.2,
                "lf_hf_ratio": 3.5,
                "rmssd": 15.0,
                "coherence": 0.4,
                "heart_rate": 92.0,
                "respiratory_rate": 14.0,
            },
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["selection_mode"] == "hrv-guided"
    assert payload["current_metrics"]["lf_hf_ratio"] == 3.5


def test_session_start_and_status_roundtrip(client: TestClient) -> None:
    started = client.post(
        "/api/v1/ans/session/start",
        json={"protocol_type": "balanced"},
    )
    assert started.status_code == 200
    session_id = started.json()["session_id"]

    status = client.get(f"/api/v1/ans/session/{session_id}/status")
    assert status.status_code == 200
    payload = status.json()
    assert payload["protocol_type"] == "balanced"
    assert payload["current_phase_index"] == 0


def test_session_update_classifies_state(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    grant_biometrics("ans_test")
    started = client.post(
        "/api/v1/ans/session/start",
        json={"protocol_type": "parasympathetic"},
    )
    session_id = started.json()["session_id"]

    updated = client.post(
        "/api/v1/ans/session/update",
        json={
            "session_id": session_id,
            "metrics": {
                "lf_power": 0.4,
                "hf_power": 0.6,
                "lf_hf_ratio": 0.7,
                "rmssd": 46.0,
                "coherence": 0.8,
                "heart_rate": 62.0,
                "respiratory_rate": 6.0,
            },
            "elapsed_seconds": 90.0,
        },
    )
    assert updated.status_code == 200
    payload = updated.json()
    assert payload["state"] in {
        "balanced",
        "sympathetic",
        "parasympathetic",
        "vagal_tone",
        "stress_recovery",
    }
    assert payload["elapsed_seconds"] == 90.0


def test_session_advance_and_end_roundtrip(client: TestClient) -> None:
    started = client.post(
        "/api/v1/ans/session/start",
        json={"protocol_type": "stress_recovery"},
    )
    session_id = started.json()["session_id"]

    advanced = client.post(f"/api/v1/ans/session/{session_id}/advance")
    assert advanced.status_code == 200
    assert advanced.json()["current_phase_index"] == 1

    ended = client.post(f"/api/v1/ans/session/{session_id}/end")
    assert ended.status_code == 200
    payload = ended.json()
    assert payload["session_id"] == session_id
    assert payload["status"] == "completed"


def test_session_end_unknown_session_returns_404(client: TestClient) -> None:
    response = client.post("/api/v1/ans/session/missing/end")
    assert response.status_code == 404


def test_breath_patterns_list_the_cited_catalogue(client: TestClient) -> None:
    """Each listed pattern is a cited one, with its phases in order and its source."""
    response = client.get("/api/v1/ans/breath-patterns")
    assert response.status_code == 200
    patterns = {item["pattern"]: item for item in response.json()["patterns"]}
    assert set(patterns) == set(CITED_PATTERNS)
    for pattern_id, cited in CITED_PATTERNS.items():
        listed = patterns[pattern_id]
        assert listed["phases"] == [[p.kind.value, p.seconds] for p in cited.phases]
        assert listed["citation"] == cited.citation
        assert listed["timing_source"] == cited.timing_source.value
        assert listed["breathing_rate_bpm"] == round(cited.breaths_per_minute, 2)
    sigh = patterns["physiological_sigh"]
    assert (sigh["inhalation_seconds"], sigh["exhalation_seconds"]) == (3.0, 6.0)
    assert patterns["coherence"]["breathing_rate_bpm"] == 6.0


def test_breath_patterns_without_a_source_are_not_listed(client: TestClient) -> None:
    """The former uncited ``relaxing`` (4.5/6.5 s) and ``vagal`` (6/7 s) are gone."""
    listed = {
        item["pattern"] for item in client.get("/api/v1/ans/breath-patterns").json()["patterns"]
    }
    assert listed.isdisjoint({"standard", "relaxing", "vagal"})


def test_classify_returns_state(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    grant_biometrics("ans_test")
    response = client.post(
        "/api/v1/ans/classify", json={"lf_hf_ratio": 1.8, "rmssd": 18, "heart_rate": 88}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["ans_state"] in {
        "parasympathetic",
        "vagal_tone",
        "balanced",
        "sympathetic",
        "stress_recovery",
    }


def test_classify_low_rmssd_reads_vagal_tone(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    grant_biometrics("ans_test")
    # Below the stress/parasympathetic ratio thresholds but RMSSD < 20 →
    # the low-vagal-tone branch.
    response = client.post(
        "/api/v1/ans/classify", json={"lf_hf_ratio": 1.0, "rmssd": 15, "heart_rate": 70}
    )
    assert response.status_code == 200
    assert response.json()["ans_state"] == "vagal_tone"


def test_classify_no_longer_takes_readings_in_the_url(client: TestClient) -> None:
    # The readings would be written to proxy and access logs; only the body is accepted.
    response = client.get("/api/v1/ans/classify?lf_hf_ratio=1.0&rmssd=15&heart_rate=70")
    assert response.status_code == 405
    bounded = client.post(
        "/api/v1/ans/classify", json={"lf_hf_ratio": 1.0, "rmssd": 15, "heart_rate": 20}
    )
    assert bounded.status_code == 422


def test_module_import_defers_protocol_stack() -> None:
    script = (
        "import sys, json; "
        "import fluctara.api.v1.ans as mod; "
        "before = 'fluctara.protocols.ans' in sys.modules; "
        "mod.list_protocols(); "
        "after = 'fluctara.protocols.ans' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == '{"before": false, "after": true}'


def test_module_performance_budget(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    grant_biometrics("ans_test")
    budget_s = perf_budget(0.5)
    paths = (
        "/api/v1/ans/protocols",
        "/api/v1/ans/breath-patterns",
    )
    classify = {"lf_hf_ratio": 1.2, "rmssd": 40, "heart_rate": 70}
    # Warm the module's lazily-imported route stack once so the budget measures
    # a steady request — not one-time import cost on a cold coverage shard.
    for path in paths:
        client.get(path)
    for path in paths:
        with request_cost() as cost:
            response = client.get(path)
        assert response.status_code == 200
        assert cost.waited_for == [], path
        assert cost.processor_seconds < budget_s, f"{path} used {cost.processor_seconds:.2f}s"
    client.post("/api/v1/ans/classify", json=classify)
    with request_cost() as cost:
        response = client.post("/api/v1/ans/classify", json=classify)
    assert response.status_code == 200
    assert cost.waited_for == []
    assert cost.processor_seconds < budget_s, f"classify used {cost.processor_seconds:.2f}s"
