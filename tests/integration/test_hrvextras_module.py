# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test HRV Extras Module
"""Integration tests for the HRV extras parity module."""

from __future__ import annotations

import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('hrv_extras_test', _AUTH_SECRET)}"
    return c


def _samples() -> list[dict[str, float]]:
    return [
        {"kp_index": 1.0, "rmssd_ms": 42.0, "sdnn_ms": 55.0, "lf_hf_ratio": 1.1, "timestamp": 1.0},
        {"kp_index": 3.0, "rmssd_ms": 36.0, "sdnn_ms": 48.0, "lf_hf_ratio": 1.3, "timestamp": 2.0},
        {"kp_index": 5.0, "rmssd_ms": 18.0, "sdnn_ms": 32.0, "lf_hf_ratio": 2.1, "timestamp": 3.0},
    ]


def test_scan_requires_three_samples(client: TestClient) -> None:
    response = client.post("/api/v1/hrv/scan", json={"user_id": "u", "samples": []})
    assert response.status_code == 422


def test_scan_uses_token_identity_not_body(client: TestClient) -> None:
    # Identity comes from the bearer token, so no body user_id is needed and a
    # body user_id cannot redirect the scan to another account.
    response = client.post(
        "/api/v1/hrv/scan",
        json={"user_id": "attacker", "samples": _samples()},
    )
    assert response.status_code == 200
    assert response.json()["user_id"] == "hrv_extras_test"


def test_scan_rejects_invalid_sample_shape(client: TestClient) -> None:
    response = client.post(
        "/api/v1/hrv/scan",
        json={"user_id": "u", "samples": [{"kp_index": "bad"}]},
    )
    assert response.status_code == 422


def test_scan_roundtrip_returns_report(client: TestClient) -> None:
    response = client.post("/api/v1/hrv/scan", json={"user_id": "u", "samples": _samples()})
    assert response.status_code == 200
    payload = response.json()
    assert payload["sample_count"] == 3
    assert payload["report"]["sample_count"] == 3
    assert payload["report"]["correlations"]


def test_scan_report_contains_kp_and_rmssd(client: TestClient) -> None:
    response = client.post("/api/v1/hrv/scan", json={"user_id": "u", "samples": _samples()})
    report = response.json()["report"]
    assert "mean_kp" in report
    assert "mean_rmssd" in report


def test_adjust_recommends_protocol(client: TestClient) -> None:
    response = client.post(
        "/api/v1/hrv/adjust",
        json={"user_id": "u", "samples": _samples(), "solar_wind_speed": 720.0},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["recommended_protocol"] in {
        "calming_alpha",
        "parasympathetic_recovery",
        "grounding",
        "balanced",
    }
    assert payload["severity"] in {"info", "warning", "alert"}


def test_adjust_handles_quiet_conditions(client: TestClient) -> None:
    response = client.post(
        "/api/v1/hrv/adjust",
        json={"user_id": "u", "samples": _samples(), "solar_wind_speed": 300.0},
    )
    assert response.status_code == 200
    assert response.json()["solar_wind_speed"] == 300.0


def test_adjust_rejects_too_few_samples(client: TestClient) -> None:
    response = client.post(
        "/api/v1/hrv/adjust",
        json={
            "user_id": "u",
            "samples": _samples()[:2],
            "solar_wind_speed": 300.0,
        },
    )
    assert response.status_code == 422


def test_module_import_defers_spaceweather_stack() -> None:
    script = (
        "import sys, json; "
        "import fluctara.api.v1.hrvextras as mod; "
        "before = 'fluctara.spaceweather.hrv_correlation' in sys.modules; "
        "mod.scan_hrv(mod.HRVScanRequest(user_id='u', samples=["
        "{'kp_index': 1.0, 'rmssd_ms': 42.0, 'timestamp': 1.0},"
        "{'kp_index': 2.0, 'rmssd_ms': 36.0, 'timestamp': 2.0},"
        "{'kp_index': 3.0, 'rmssd_ms': 18.0, 'timestamp': 3.0},"
        "])); "
        "after = 'fluctara.spaceweather.hrv_correlation' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == '{"before": false, "after": true}'


def test_module_performance_budget(client: TestClient) -> None:
    budget_s = 0.5
    for path in ("/api/v1/hrv/scan", "/api/v1/hrv/adjust"):
        start = time.perf_counter()
        response = client.post(
            path,
            json={"user_id": "u", "samples": _samples(), "solar_wind_speed": 400.0},
        )
        elapsed = time.perf_counter() - start
        assert response.status_code == 200
        assert elapsed < budget_s, f"{path} took {elapsed:.2f}s"
