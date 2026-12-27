# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — HRV extras route tests
"""Contract of the standalone HRV scan and adjust routes at ``/api/v1/hrv``.

Runs against ``create_app()``. ``/scan`` correlates the supplied readings with their own Kp
and reports r and p; the identity comes from the token, not the body. ``/adjust`` answers
501 because no protocol adjustment follows from space weather.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from scipy import stats

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET
from tests.request_cost_support import request_cost
from tests.unit._perf_budget import perf_budget


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    """Return a client authenticated as ``hrv_extras_test``."""
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token('hrv_extras_test', _AUTH_SECRET)}"
    return c


def _samples() -> list[dict[str, float]]:
    """Return four readings whose RMSSD falls as Kp rises."""
    return [
        {"kp_index": 1.0, "rmssd_ms": 42.0, "sdnn_ms": 55.0, "lf_hf_ratio": 1.1, "timestamp": 1.0},
        {"kp_index": 3.0, "rmssd_ms": 36.0, "sdnn_ms": 48.0, "lf_hf_ratio": 1.3, "timestamp": 1.0},
        {"kp_index": 5.0, "rmssd_ms": 18.0, "sdnn_ms": 32.0, "lf_hf_ratio": 2.1, "timestamp": 1.0},
        {"kp_index": 2.0, "rmssd_ms": 40.0, "sdnn_ms": 51.0, "lf_hf_ratio": 1.0, "timestamp": 1.0},
    ]


def test_scan_requires_three_samples(client: TestClient) -> None:
    """Fewer than three readings are refused."""
    assert client.post("/api/v1/hrv/scan", json={"samples": []}).status_code == 422


def test_scan_binds_identity_to_the_token(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """A ``user_id`` in the body does not change whose scan it is."""
    grant_biometrics("someone")
    payload = {"user_id": "someone", "samples": _samples()}
    denied = client.post("/api/v1/hrv/scan", json=payload)
    assert denied.status_code == 403
    assert denied.json()["detail"]["reason"] == "missing_grant"
    grant_biometrics("hrv_extras_test")
    body = client.post("/api/v1/hrv/scan", json=payload)
    assert body.status_code == 200
    assert body.json()["user_id"] == "hrv_extras_test"
    assert body.json()["report"]["user_id"] == "hrv_extras_test"


def test_scan_reports_r_and_p_for_each_supplied_metric(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Every reading pairs with its own Kp, even with identical timestamps."""
    grant_biometrics("hrv_extras_test")
    body = client.post("/api/v1/hrv/scan", json={"samples": _samples()}).json()
    report = body["report"]
    assert body["sample_count"] == 4 and report["sample_count"] == 4
    by_pair = {c["metric_pair"]: c for c in report["correlations"]}
    assert set(by_pair) == {"rmssd_vs_kp", "sdnn_vs_kp", "lf_hf_vs_kp"}
    kps = [s["kp_index"] for s in _samples()]
    expected = stats.pearsonr([s["rmssd_ms"] for s in _samples()], kps)
    assert by_pair["rmssd_vs_kp"]["pearson_r"] == pytest.approx(expected.statistic, abs=1e-4)
    assert by_pair["rmssd_vs_kp"]["p_value"] == pytest.approx(expected.pvalue, abs=1e-6)
    for metric, field in (("sdnn_vs_kp", "sdnn_ms"), ("lf_hf_vs_kp", "lf_hf_ratio")):
        expected = stats.pearsonr([s[field] for s in _samples()], kps)
        assert by_pair[metric]["pearson_r"] == pytest.approx(expected.statistic, abs=1e-4)
        assert by_pair[metric]["p_value"] == pytest.approx(expected.pvalue, abs=1e-6)
    assert report["mean_kp"] == 2.75
    assert "recommendations" not in report


def test_scan_leaves_out_metrics_that_were_not_supplied(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Without SDNN and LF/HF only RMSSD is correlated; nothing is filled in."""
    grant_biometrics("hrv_extras_test")
    samples = [{"kp_index": s["kp_index"], "rmssd_ms": s["rmssd_ms"]} for s in _samples()]
    report = client.post("/api/v1/hrv/scan", json={"samples": samples}).json()["report"]
    assert [c["metric_pair"] for c in report["correlations"]] == ["rmssd_vs_kp"]


def test_adjust_answers_501(client: TestClient, grant_biometrics: Callable[[str], None]) -> None:
    """No protocol adjustment is derived from space weather; non-finite wind speed is 422."""
    for bad_wind in ("NaN", "Infinity"):
        bad = client.post(
            "/api/v1/hrv/adjust",
            json={"samples": _samples(), "solar_wind_speed": bad_wind},
        )
        assert bad.status_code == 422
        assert bad.json()["detail"][0]["type"] == "finite_number"
    payload = {"samples": _samples(), "solar_wind_speed": 700.0}
    denied = client.post("/api/v1/hrv/adjust", json=payload)
    assert denied.status_code == 403
    assert denied.json()["detail"]["reason"] == "missing_grant"
    grant_biometrics("hrv_extras_test")
    response = client.post("/api/v1/hrv/adjust", json=payload)
    assert response.status_code == 501
    assert "no protocol adjustment" in response.json()["detail"]


def test_module_import_defers_spaceweather_stack(grant_biometrics: Callable[[str], None]) -> None:
    """Importing the route module does not import the correlator until a scan runs."""
    # The child opens the same isolated rights database in a fresh interpreter.
    grant_biometrics("u")
    script = (
        "import sys, json; "
        "import fluctara.api.v1.hrvextras as mod; "
        "before = 'fluctara.spaceweather.hrv_correlation' in sys.modules; "
        "mod.scan_hrv(mod.HRVScanRequest(samples=["
        "{'kp_index': 1.0, 'rmssd_ms': 42.0},"
        "{'kp_index': 2.0, 'rmssd_ms': 36.0},"
        "{'kp_index': 3.0, 'rmssd_ms': 18.0},"
        "]), user_id='u'); "
        "after = 'fluctara.spaceweather.hrv_correlation' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().splitlines()[-1] == '{"before": false, "after": true}'


def test_scan_performance_budget(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """A warm scan stays within the processor time of a request and waits for nobody."""
    grant_biometrics("hrv_extras_test")
    budget_s = perf_budget(0.5)
    payload = {"samples": _samples()}
    client.post("/api/v1/hrv/scan", json=payload)
    with request_cost() as cost:
        response = client.post("/api/v1/hrv/scan", json=payload)
    assert response.status_code == 200
    assert cost.waited_for == []
    assert cost.processor_seconds < budget_s, f"scan used {cost.processor_seconds:.2f}s"
