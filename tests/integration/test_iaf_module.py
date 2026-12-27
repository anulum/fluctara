# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test IAF Module
"""Integration tests for the IAF parity module."""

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
    c.headers["Authorization"] = f"Bearer {create_token('iaf_test', _AUTH_SECRET)}"
    return c


def test_cognitive_states_lists_six_states(client: TestClient) -> None:
    response = client.get("/api/v1/iaf/cognitive-states")
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 6
    assert len(payload["cognitive_states"]) == 6


def test_cognitive_states_include_focus_and_sleep(client: TestClient) -> None:
    response = client.get("/api/v1/iaf/cognitive-states")
    names = {item["id"] for item in response.json()["cognitive_states"]}
    assert {"focus", "sleep"}.issubset(names)
    assert response.json()["states"] == response.json()["cognitive_states"]


def test_quick_estimate_defaults_to_relaxation(client: TestClient) -> None:
    response = client.get("/api/v1/iaf/quick-estimate?age=35")
    assert response.status_code == 200
    payload = response.json()
    assert payload["cognitive_state"] == "relaxation"
    assert payload["recommendation"]["state"] == "relaxation"


def test_quick_estimate_roundtrip_focus_with_traits(client: TestClient) -> None:
    response = client.get(
        "/api/v1/iaf/quick-estimate?age=30"
        "&meditation_experience=true"
        "&cognitive_state=focus"
        "&traits=athlete"
        "&traits="
        "&traits=high_cognitive"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["cognitive_state"] == "focus"
    assert payload["traits"] == ["athlete", "high_cognitive", "meditation_experienced"]
    assert payload["recommendation"]["state"] == "focus"
    assert payload["estimated_iaf_hz"] == payload["iaf_hz"]


def test_quick_estimate_accepts_trait_aliases(client: TestClient) -> None:
    response = client.get("/api/v1/iaf/quick-estimate?age=30&meditation_experienced=true&adhd=true")
    assert response.status_code == 200
    payload = response.json()
    assert payload["traits"] == ["meditation_experienced", "adhd"]
    assert payload["estimated_iaf_hz"] == payload["iaf_hz"]


def test_quick_estimate_clamps_low_age(client: TestClient) -> None:
    response = client.get("/api/v1/iaf/quick-estimate?age=0")
    assert response.status_code == 200
    payload = response.json()
    assert payload["iaf_hz"] == 7.5


def test_quick_estimate_uses_high_age_extreme(client: TestClient) -> None:
    response = client.get("/api/v1/iaf/quick-estimate?age=200")
    assert response.status_code == 200
    payload = response.json()
    assert payload["iaf_hz"] == 7.5


def test_quick_estimate_rejects_unknown_state(client: TestClient) -> None:
    response = client.get("/api/v1/iaf/quick-estimate?age=35&cognitive_state=unknown")
    assert response.status_code == 400


def test_quick_estimate_rejects_missing_age(client: TestClient) -> None:
    response = client.get("/api/v1/iaf/quick-estimate")
    assert response.status_code == 422


def test_quick_estimate_rejects_negative_age(client: TestClient) -> None:
    response = client.get("/api/v1/iaf/quick-estimate?age=-1")
    assert response.status_code == 422


def test_module_import_defers_protocol_stack() -> None:
    script = (
        "import sys, json; "
        "import fluctara.api.v1.iaf as mod; "
        "before = 'fluctara.protocols.iaf' in sys.modules; "
        "mod.cognitive_states(); "
        "after = 'fluctara.protocols.iaf' in sys.modules; "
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


def test_module_performance_budget(client: TestClient) -> None:
    budget_s = perf_budget(0.5)
    paths = (
        "/api/v1/iaf/cognitive-states",
        "/api/v1/iaf/quick-estimate?age=35",
        "/api/v1/iaf/quick-estimate?age=35&cognitive_state=memory",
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
