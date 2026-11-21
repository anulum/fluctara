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

import fluctara.api.v1.biometrics as biometrics_module
from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController
from fluctara.platform.account_state import AccountState
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise the calculations; the biometric choice has its own tests."""
    monkeypatch.setattr("fluctara.api.v1.biometrics.require_biometric_choice", lambda user_id: None)


@pytest.fixture
def client() -> TestClient:
    """Return a client signed in as the ``test`` account."""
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
    """The HRV, EEG and closed-loop routes are mounted."""
    routes = _registered_paths(cast(FastAPI, client.app))
    assert "/api/v1/biometrics/hrv/add" in routes
    assert "/api/v1/biometrics/hrv/analyze" in routes
    assert "/api/v1/biometrics/eeg/band_powers" in routes
    assert "/api/v1/biometrics/loop/state" in routes


def test_hrv_add_returns_buffer_len(client: TestClient) -> None:
    """Adding an R-R interval reports the caller's buffer length."""
    resp = client.post("/api/v1/biometrics/hrv/add", json={"rr_ms": 900.0})
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200
    assert "buffer_len" in resp.json()


def test_hrv_analyze_insufficient(client: TestClient) -> None:
    """Analysing a short buffer answers 200."""
    resp = client.get("/api/v1/biometrics/hrv/analyze")
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200


def test_eeg_band_powers(client: TestClient) -> None:
    """Band powers of a 10 Hz sinusoid include alpha."""
    signal = [math.sin(2.0 * math.pi * 10.0 * i / 256.0) for i in range(256)]
    resp = client.post("/api/v1/biometrics/eeg/band_powers", json={"signal": signal})
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200
    data = resp.json()
    assert "alpha" in data


def test_coherence_endpoint(client: TestClient) -> None:
    """Identical signals have a coherence index above 0.5."""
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
    """A new account's closed loop is idle."""
    resp = client.get("/api/v1/biometrics/loop/state")
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200
    assert resp.json()["state"] == "idle"


def test_loop_start_endpoint(client: TestClient) -> None:
    """Starting the closed loop answers 200."""
    resp = client.post("/api/v1/biometrics/loop/start")
    if resp.status_code == 503:
        pytest.skip("Rust engine not available")
    assert resp.status_code == 200


def test_rr_validation_rejects_too_low(client: TestClient) -> None:
    """An R-R interval below 200 ms is refused."""
    resp = client.post("/api/v1/biometrics/hrv/add", json={"rr_ms": 50.0})
    assert resp.status_code == 422


def test_eeg_validation_rejects_short(client: TestClient) -> None:
    """An EEG segment shorter than 64 samples is refused."""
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
    ``fluctara.biometrics.processing._HAS_RUST`` to False and install empty per-account
    registries with the production factories, so building the caller's analyzer and loop
    hits the engine's own ``RuntimeError`` — exactly a no-Rust deployment.
    """
    monkeypatch.setattr("fluctara.biometrics.processing._HAS_RUST", False)
    monkeypatch.setattr(biometrics_module, "analyzers", AccountState(BiometricsAnalyzer))
    monkeypatch.setattr(biometrics_module, "loops", AccountState(ClosedLoopController))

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


class _RecordingAnalyzer:
    """Stand-in analyzer that keeps its own R-R buffer."""

    def __init__(self) -> None:
        """Start with an empty buffer."""
        self.intervals: list[float] = []

    def add_rr_interval(self, rr_ms: float) -> None:
        """Buffer one interval."""
        self.intervals.append(rr_ms)

    def hrv_buffer_len(self) -> int:
        """Return the number of buffered intervals."""
        return len(self.intervals)

    def analyze_hrv(self) -> dict[str, float] | None:
        """Return the mean interval once three are buffered."""
        if len(self.intervals) < 3:
            return None
        return {"mean_rr_ms": sum(self.intervals) / len(self.intervals)}


class _RecordingLoop:
    """Stand-in closed-loop controller with a started flag."""

    def __init__(self) -> None:
        """Start idle."""
        self.session_state = "idle"

    def start(self) -> None:
        """Mark the loop running."""
        self.session_state = "running"


def test_accounts_do_not_share_hrv_buffer_or_loop(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One account's R-R intervals and loop start leave another account's state untouched."""
    monkeypatch.setattr(
        biometrics_module,
        "analyzers",
        AccountState(lambda: cast(BiometricsAnalyzer, _RecordingAnalyzer())),
    )
    monkeypatch.setattr(
        biometrics_module,
        "loops",
        AccountState(lambda: cast(ClosedLoopController, _RecordingLoop())),
    )
    alice = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
    bob = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}
    for rr in (800.0, 820.0, 840.0):
        client.post("/api/v1/biometrics/hrv/add", headers=alice, json={"rr_ms": rr})
    client.post("/api/v1/biometrics/loop/start", headers=alice)

    assert client.get("/api/v1/biometrics/hrv/analyze", headers=bob).json() == {
        "status": "insufficient_data",
        "buffer_len": 0,
    }
    assert client.get("/api/v1/biometrics/loop/state", headers=bob).json() == {"state": "idle"}
    assert client.get("/api/v1/biometrics/hrv/analyze", headers=alice).json() == {
        "mean_rr_ms": 820.0
    }
    assert client.get("/api/v1/biometrics/loop/state", headers=alice).json() == {"state": "running"}


@pytest.mark.parametrize(
    "body",
    [
        {"hrv_signal": [0.0] * 65537, "eeg_signal": [0.0] * 4},
        {"hrv_signal": [0.0] * 4, "eeg_signal": [0.0] * 65537},
    ],
)
def test_coherence_series_are_bounded(client: TestClient, body: dict[str, list[float]]) -> None:
    """A coherence series longer than 65 536 values is refused."""
    assert client.post("/api/v1/biometrics/coherence", json=body).status_code == 422
