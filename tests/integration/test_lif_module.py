# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test LIF Module
"""Integration tests for the LIF parity module."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('lif_test', _AUTH_SECRET)}"
    return c


def test_simulate_entrainment_returns_expected_shape(client: TestClient) -> None:
    response = client.post(
        "/api/v1/lif/simulate-entrainment",
        json={
            "entrainment_freq_hz": 10.0,
            "duration_s": 0.5,
            "amplitude": 0.6,
            "tau_mem": 20.0,
            "noise_std": 0.0,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["simulation"]["entrainment_freq_hz"] == 10.0
    assert payload["simulation"]["entrainment_quality"] in {"weak", "moderate", "strong"}
    assert payload["model_config"]["tau_mem_ms"] == 20.0
    assert payload["recommendations"]


def test_frequency_response_returns_curve_and_optimal_frequency(client: TestClient) -> None:
    response = client.get("/api/v1/lif/frequency-response?min_freq=2&max_freq=20&steps=5")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["frequency_response"]) == 5
    assert 2.0 <= payload["optimal_frequency_hz"] <= 20.0
    peak = max(item["phase_locking_value"] for item in payload["frequency_response"])
    assert payload["peak_plv"] == peak


def test_brainwave_entrainment_ranking_covers_standard_bands(client: TestClient) -> None:
    response = client.get("/api/v1/lif/brainwave-entrainment")
    assert response.status_code == 200
    payload = response.json()
    bands = [entry["band"] for entry in payload["effectiveness_ranking"]]
    assert set(bands) == {"delta", "theta", "alpha", "beta", "gamma"}
    assert len(payload["brainwave_entrainment_analysis"]) == 5


def test_module_import_defers_numpy_stack() -> None:
    script = (
        "import sys, json; "
        "import fluctara.api.v1.lif as mod; "
        "before = 'numpy' in sys.modules; "
        "mod.LIFNeuronEntrainment().simulate_entrainment(10.0, duration_s=0.2, amplitude=0.5); "
        "after = 'numpy' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"before": False, "after": False}
