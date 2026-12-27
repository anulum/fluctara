# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Circadian Module
"""Integration tests for the circadian parity module."""

from __future__ import annotations

import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.request_cost_support import request_cost
from tests.unit._perf_budget import perf_budget


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('circadian_test', _AUTH_SECRET)}"
    return c


def test_chronotypes_endpoint_lists_five_profiles(client: TestClient) -> None:
    response = client.get("/api/v1/circadian/chronotypes")
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 5
    assert len(payload["chronotypes"]) == 5


def test_chronotypes_endpoint_includes_evening_profiles(client: TestClient) -> None:
    response = client.get("/api/v1/circadian/chronotypes")
    names = {item["chronotype"] for item in response.json()["chronotypes"]}
    assert "definite_evening" in names
    assert "definite_morning" in names


def test_meq_questions_endpoint_lists_nineteen_items(client: TestClient) -> None:
    response = client.get("/api/v1/circadian/meq-questions")
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 19
    assert len(payload["questions"]) == 19


def test_meq_questions_endpoint_has_topic_and_scale(client: TestClient) -> None:
    response = client.get("/api/v1/circadian/meq-questions")
    first = response.json()["questions"][0]
    assert "prompt" in first
    assert "topic" in first
    assert first["scale"] == [1, 2, 3, 4, 5]


def test_phases_endpoint_lists_eight_phases(client: TestClient) -> None:
    response = client.get("/api/v1/circadian/phases")
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 8
    assert len(payload["phases"]) == 8


def test_phases_endpoint_includes_sleep_phases(client: TestClient) -> None:
    response = client.get("/api/v1/circadian/phases")
    names = {item["phase"] for item in response.json()["phases"]}
    assert {"sleep_onset", "deep_sleep"}.issubset(names)


def test_classify_meq_score_roundtrip_helper() -> None:
    from fluctara.api.v1 import circadian as mod

    profile = mod.classify_meq_score(74)
    assert profile["chronotype"] == "definite_morning"
    assert profile["wake_hour"] < 7.0


def test_classify_meq_score_rejects_empty_value() -> None:
    from fluctara.api.v1 import circadian as mod

    with pytest.raises(ValueError):
        mod.classify_meq_score(None)


def test_classify_meq_score_rejects_negative_value() -> None:
    from fluctara.api.v1 import circadian as mod

    with pytest.raises(ValueError):
        mod.classify_meq_score(-1)


def test_phase_helper_rejects_out_of_range_hour() -> None:
    from fluctara.api.v1 import circadian as mod

    with pytest.raises(ValueError):
        mod.phase_for_hour(24)


def test_module_import_defers_chronotype_stack() -> None:
    script = (
        "import sys, json; "
        "import fluctara.api.v1.circadian as mod; "
        "before = 'fluctara.protocols.chronotype' in sys.modules; "
        "mod.chronotypes(); "
        "after = 'fluctara.protocols.chronotype' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    loaded = result.stdout.strip()
    assert loaded == '{"before": false, "after": true}'


def test_module_performance_budget(client: TestClient) -> None:
    budget_s = perf_budget(0.5)
    paths = (
        "/api/v1/circadian/chronotypes",
        "/api/v1/circadian/meq-questions",
        "/api/v1/circadian/phases",
    )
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


def test_meq_and_phase_helpers_enforce_finiteness_and_return_valid_phase() -> None:
    """Booleans, non-finite or out-of-range MEQ/hour raise ValueError; valid hour returns data."""
    from fluctara.api.v1 import circadian as mod

    for bad_bool in (True, False):
        with pytest.raises(ValueError, match="numeric"):
            mod.classify_meq_score(bad_bool)
        with pytest.raises(ValueError, match="numeric"):
            mod.phase_for_hour(bad_bool)
    with pytest.raises(ValueError, match="out of range"):
        mod.classify_meq_score(90)
    with pytest.raises(ValueError, match="finite"):
        mod.classify_meq_score(float("nan"))
    with pytest.raises(ValueError, match="required"):
        mod.phase_for_hour(None)
    with pytest.raises(ValueError, match="finite"):
        mod.phase_for_hour(float("inf"))
    with pytest.raises(ValueError, match="24-hour"):
        mod.phase_for_hour(-0.5)

    result = mod.phase_for_hour(10.0)
    assert result["hour"] == 10.0
    assert result["phase"] in {
        "wake_transition",
        "wake_maintenance",
        "post_lunch_dip",
        "evening_peak",
        "sleep_pressure",
        "sleep_onset",
        "deep_sleep",
        "rem_dominant",
    }
    assert 0.0 <= result["alertness"] <= 1.0
    assert 0.0 <= result["sleep_pressure"] <= 1.0
    assert len(result["frequencies"]) == 3
