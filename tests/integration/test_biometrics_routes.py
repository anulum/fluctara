# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Biometrics Routes
"""Integration tests for biometrics API routes."""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def client() -> TestClient:
    from fluctara.platform.auth import create_token
    from fluctara.server import _AUTH_SECRET, create_app

    c = TestClient(create_app())
    _tok = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_tok}"
    return c


def _registered_paths(app: FastAPI) -> set[str]:
    """Collect every route path, descending into nested router groups.

    Newer Starlette/FastAPI wrap included routers in container objects that
    carry their child routes in ``.routes`` instead of a flat ``.path``; walk
    recursively so the assertions hold regardless of the installed version.
    """
    paths: set[str] = set()

    def walk(routes: Iterable[Any]) -> None:
        for route in routes:
            path = getattr(route, "path", None)
            if path is not None:
                paths.add(path)
            children = getattr(route, "routes", None) or getattr(
                getattr(route, "original_router", None), "routes", None
            )
            if children:
                walk(children)

    walk(app.routes)
    return paths


def test_routes_registered(client: TestClient) -> None:
    routes = _registered_paths(cast(FastAPI, client.app))
    assert "/api/v1/biometrics/hrv/add" in routes
    assert "/api/v1/biometrics/hrv/analyze" in routes
    assert "/api/v1/biometrics/eeg/band_powers" in routes
    assert "/api/v1/biometrics/loop/state" in routes


def test_hrv_add_returns_buffer_len(client: TestClient) -> None:
    resp = client.post("/api/v1/biometrics/hrv/add", json={"rr_ms": 900.0})
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200
    assert "buffer_len" in resp.json()


def test_hrv_analyze_insufficient(client: TestClient) -> None:
    resp = client.get("/api/v1/biometrics/hrv/analyze")
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200


def test_eeg_band_powers(client: TestClient) -> None:
    signal = [math.sin(2.0 * math.pi * 10.0 * i / 256.0) for i in range(256)]
    resp = client.post("/api/v1/biometrics/eeg/band_powers", json={"signal": signal})
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200
    data = resp.json()
    assert "alpha" in data


def test_coherence_endpoint(client: TestClient) -> None:
    s = [math.sin(2.0 * math.pi * 5.0 * i / 128.0) for i in range(128)]
    resp = client.post(
        "/api/v1/biometrics/coherence",
        json={"hrv_signal": s, "eeg_signal": s},
    )
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200
    assert resp.json()["coherence_index"] > 0.5


def test_loop_state_endpoint(client: TestClient) -> None:
    resp = client.get("/api/v1/biometrics/loop/state")
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200
    assert resp.json()["state"] == "idle"


def test_loop_start_endpoint(client: TestClient) -> None:
    resp = client.post("/api/v1/biometrics/loop/start")
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200


def test_rr_validation_rejects_too_low(client: TestClient) -> None:
    resp = client.post("/api/v1/biometrics/hrv/add", json={"rr_ms": 50.0})
    assert resp.status_code == 422


def test_eeg_validation_rejects_short(client: TestClient) -> None:
    resp = client.post("/api/v1/biometrics/eeg/band_powers", json={"signal": [1.0, 2.0]})
    assert resp.status_code == 422


# The Rust HRV analyser returns ``None`` below ~10 buffered intervals (probed: None
# at n<=8, populated from n>=10); feed a comfortable margin so ``analyze`` yields
# real metrics regardless of what earlier tests left in the shared buffer.
_HRV_MIN_INTERVALS = 12


def test_hrv_analyze_returns_metrics(client: TestClient) -> None:
    """Analyse HRV over a real, sufficiently long buffer → a populated metric dict.

    Feeds enough R-R intervals through the live ``/hrv/add`` route for the Rust
    analyser to produce a result, then reads the metrics back. Real engine, real
    DSP output — no mock stands in for the analysis.
    """
    for i in range(_HRV_MIN_INTERVALS):
        r = client.post("/api/v1/biometrics/hrv/add", json={"rr_ms": 800.0 + (i % 7) * 20.0})
        if r.status_code == 503:
            pytest.skip("Rust engine not available")
    resp = client.get("/api/v1/biometrics/hrv/analyze")
    assert resp.status_code == 200
    body = resp.json()
    assert "rmssd_ms" in body
    assert body["mean_rr_ms"] > 0


def test_eeg_peak_frequency(client: TestClient) -> None:
    """``/eeg/peak_frequency`` returns the dominant frequency of a real 10 Hz sinusoid."""
    signal = [math.sin(2.0 * math.pi * 10.0 * i / 256.0) for i in range(256)]
    resp = client.post("/api/v1/biometrics/eeg/peak_frequency", json={"signal": signal})
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200
    assert resp.json()["peak_hz"] == pytest.approx(10.0, abs=1.0)


def test_eeg_artifact_check(client: TestClient) -> None:
    """``/eeg/artifact_check`` flags a clean sinusoid as artifact-free (real classifier)."""
    signal = [math.sin(2.0 * math.pi * 10.0 * i / 256.0) for i in range(256)]
    resp = client.post("/api/v1/biometrics/eeg/artifact_check", json={"signal": signal})
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200
    assert resp.json()["has_artifact"] is False


def test_loop_stop_endpoint(client: TestClient) -> None:
    """``/loop/stop`` halts the real closed-loop engine and returns its state."""
    resp = client.post("/api/v1/biometrics/loop/stop")
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200
    assert "state" in resp.json()


def test_loop_adapt_endpoint(client: TestClient) -> None:
    """``/loop/adapt`` feeds real metrics to the loop and returns the rule outcomes."""
    resp = client.post(
        "/api/v1/biometrics/loop/adapt",
        json={"metrics": [0.5, 0.6], "time_s": 10.0},
    )
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200
    assert isinstance(resp.json()["outcomes"], list)


def test_all_routes_503_without_rust(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every biometrics route answers 503 when the native engine is unavailable.

    Real fault injection, not a mock: flip the real feature flag
    ``fluctara.biometrics.processing._HAS_RUST`` to False and clear the cached engine
    singletons so the lazy accessors re-attempt construction, hit the engine's own
    ``RuntimeError`` and return ``None`` — exactly a no-Rust deployment. This drives
    the 503 handler on every route plus the except-return-None arm of both lazies,
    with no fake objects in play.
    """
    monkeypatch.setattr("fluctara.biometrics.processing._HAS_RUST", False)
    monkeypatch.setattr("fluctara.api.v1.biometrics._bio_engine", None)
    monkeypatch.setattr("fluctara.api.v1.biometrics._loop_engine", None)

    sig = [0.0] * 64
    pair = [0.0] * 4
    calls = [
        ("post", "/api/v1/biometrics/hrv/add", {"rr_ms": 800.0}),
        ("get", "/api/v1/biometrics/hrv/analyze", None),
        ("post", "/api/v1/biometrics/eeg/band_powers", {"signal": sig}),
        ("post", "/api/v1/biometrics/eeg/peak_frequency", {"signal": sig}),
        ("post", "/api/v1/biometrics/eeg/artifact_check", {"signal": sig}),
        ("post", "/api/v1/biometrics/coherence", {"hrv_signal": pair, "eeg_signal": pair}),
        ("get", "/api/v1/biometrics/loop/state", None),
        ("post", "/api/v1/biometrics/loop/start", None),
        ("post", "/api/v1/biometrics/loop/stop", None),
        ("post", "/api/v1/biometrics/loop/adapt", {"metrics": [0.5], "time_s": 0.0}),
    ]
    for method, path, payload in calls:
        resp = client.get(path) if method == "get" else client.post(path, json=payload)
        assert resp.status_code == 503, f"{path} should 503 without Rust, got {resp.status_code}"
        assert resp.json()["detail"] == "Rust engine not available"
