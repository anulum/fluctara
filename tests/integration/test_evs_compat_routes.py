# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EVS Compat Routes Tests
"""Comprehensive integration tests for /api/v1/evs/* — full route coverage
including the 2 Batch B compat additions (baseline/stop, session/summary)."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.evs as evs_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_engine() -> None:
    """Reset module-level engine cache so each test starts fresh."""
    evs_module._engine = None
    evs_module._session_start = None


class TestEvsTargetAndBaseline:
    def test_target_set(self, client: TestClient) -> None:
        r = client.post("/api/v1/evs/target", json={"hz": 10.0})
        assert r.status_code in (200, 503)
        if r.status_code == 200:
            assert r.json()["target_hz"] == 10.0

    def test_target_validation_too_high(self, client: TestClient) -> None:
        r = client.post("/api/v1/evs/target", json={"hz": 1000.0})
        assert r.status_code == 422

    def test_baseline_start(self, client: TestClient) -> None:
        r = client.post("/api/v1/evs/baseline/start")
        assert r.status_code in (200, 503)

    def test_baseline_sample(self, client: TestClient) -> None:
        client.post("/api/v1/evs/baseline/start")
        r = client.post("/api/v1/evs/baseline/sample", json={"voltages": [0.1, 0.2, 0.3]})
        assert r.status_code in (200, 503)

    def test_baseline_finalize(self, client: TestClient) -> None:
        client.post("/api/v1/evs/baseline/start")
        client.post("/api/v1/evs/baseline/sample", json={"voltages": [0.1] * 100})
        r = client.post("/api/v1/evs/baseline/finalize")
        assert r.status_code in (200, 503)

    def test_baseline_stop_compat(self, client: TestClient) -> None:
        client.post("/api/v1/evs/baseline/start")
        r = client.post("/api/v1/evs/baseline/stop")
        assert r.status_code in (200, 503)
        if r.status_code == 200:
            body = r.json()
            assert "status" in body

    def test_baseline_stop_no_samples(self, client: TestClient) -> None:
        client.post("/api/v1/evs/baseline/start")
        r = client.post("/api/v1/evs/baseline/stop")
        assert r.status_code in (200, 503)
        if r.status_code == 200:
            assert r.json()["status"] in ("ok", "error")


class TestEvsSession:
    def test_session_start(self, client: TestClient) -> None:
        r = client.post("/api/v1/evs/session/start", json={"hz": 10.0})
        assert r.status_code in (200, 503)
        if r.status_code == 200:
            body = r.json()
            assert body["target_hz"] == 10.0
            assert body["status"] == "running"

    def test_session_stop(self, client: TestClient) -> None:
        client.post("/api/v1/evs/session/start", json={"hz": 10.0})
        r = client.post("/api/v1/evs/session/stop")
        assert r.status_code in (200, 503)
        if r.status_code == 200:
            assert "summary" in r.json()

    def test_session_stop_without_start(self, client: TestClient) -> None:
        r = client.post("/api/v1/evs/session/stop")
        assert r.status_code in (200, 503)

    def test_session_summary_compat(self, client: TestClient) -> None:
        client.post("/api/v1/evs/session/start", json={"hz": 10.0})
        r = client.get("/api/v1/evs/session/summary")
        assert r.status_code in (200, 503)
        if r.status_code == 200:
            body = r.json()
            assert isinstance(body, dict)
        client.post("/api/v1/evs/session/stop")

    def test_session_summary_without_start(self, client: TestClient) -> None:
        r = client.get("/api/v1/evs/session/summary")
        assert r.status_code in (200, 503)


class TestEvsSampleAndQuery:
    def test_add_sample(self, client: TestClient) -> None:
        r = client.post("/api/v1/evs/sample", json={"voltage": 0.15})
        assert r.status_code in (200, 503)

    def test_add_samples_batch(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/evs/samples",
            json={"voltages": [0.1, 0.2, 0.3, 0.4, 0.5]},
        )
        assert r.status_code in (200, 503)
        if r.status_code == 200:
            assert r.json()["samples_processed"] == 5

    def test_get_samples(self, client: TestClient) -> None:
        r = client.get("/api/v1/evs/samples")
        assert r.status_code == 200
        assert "samples" in r.json()

    def test_get_snapshot(self, client: TestClient) -> None:
        r = client.get("/api/v1/evs/snapshot")
        assert r.status_code in (200, 503)

    def test_get_history(self, client: TestClient) -> None:
        r = client.get("/api/v1/evs/history?n=10")
        assert r.status_code in (200, 503)

    def test_reset_engine(self, client: TestClient) -> None:
        r = client.post("/api/v1/evs/reset")
        assert r.status_code in (200, 503)
        if r.status_code == 200:
            assert r.json()["status"] == "reset"


class TestEvsEngineUnavailable:
    def test_endpoints_handle_no_engine(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """When the Rust engine fails to load, all endpoints respond with 503."""
        evs_module._engine = None

        def _fake_lazy() -> None:
            return None

        monkeypatch.setattr(evs_module, "_lazy_engine", _fake_lazy)

        for path, method, payload in [
            ("/api/v1/evs/target", "post", {"hz": 10.0}),
            ("/api/v1/evs/baseline/start", "post", None),
            ("/api/v1/evs/baseline/sample", "post", {"voltages": [0.1]}),
            ("/api/v1/evs/baseline/finalize", "post", None),
            ("/api/v1/evs/baseline/stop", "post", None),
            ("/api/v1/evs/session/start", "post", {"hz": 10.0}),
            ("/api/v1/evs/session/stop", "post", None),
            ("/api/v1/evs/session/summary", "get", None),
            ("/api/v1/evs/sample", "post", {"voltage": 0.1}),
            ("/api/v1/evs/samples", "post", {"voltages": [0.1]}),
            ("/api/v1/evs/snapshot", "get", None),
            ("/api/v1/evs/history", "get", None),
            ("/api/v1/evs/reset", "post", None),
        ]:
            if method == "post":
                r = client.post(path, json=payload) if payload else client.post(path)
            else:
                r = client.get(path)
            assert r.status_code == 503, f"{path} should be 503 when engine unavailable"


class _FakeEngine:
    """In-process fake matching the EVSScorer surface used by routes."""

    def __init__(self) -> None:
        self.target_hz: float | None = None
        self.baseline_samples: list[float] = []
        self.samples: list[float] = []
        self.snapshot_count = 0
        self._baseline_finalized = False

    def set_target(self, hz: float) -> None:
        self.target_hz = hz

    def start_baseline(self) -> None:
        self.baseline_samples = []
        self._baseline_finalized = False

    def add_baseline_sample(self, v: float) -> None:
        self.baseline_samples.append(v)

    def finalize_baseline(self) -> dict[str, float] | None:
        if not self.baseline_samples:
            return None
        self._baseline_finalized = True
        return {"alpha": 1.0, "beta": 0.5}

    def add_sample(self, v: float) -> dict[str, float] | None:
        self.samples.append(v)
        self.snapshot_count += 1
        return {"voltage": v, "evs": 0.42}

    def latest_snapshot(self) -> dict[str, float]:
        return {"evs": 0.42}

    def history(self, n: int) -> list[dict[str, float]]:
        return [{"evs": 0.42} for _ in range(min(n, self.snapshot_count))]

    def session_summary(self, duration: float) -> dict[str, float]:
        return {"duration": duration, "mean_evs": 0.5}

    def reset(self) -> None:
        self.baseline_samples = []
        self.samples = []
        self.snapshot_count = 0


class TestEvsHappyPathsWithFakeEngine:
    """Cover all engine-success branches by injecting a fake engine."""

    @pytest.fixture(autouse=True)
    def install_fake(self, monkeypatch: pytest.MonkeyPatch) -> _FakeEngine:
        fake = _FakeEngine()
        monkeypatch.setattr(evs_module, "_lazy_engine", lambda: fake)
        return fake

    def test_target(self, client: TestClient) -> None:
        r = client.post("/api/v1/evs/target", json={"hz": 12.5})
        assert r.status_code == 200
        assert r.json()["target_hz"] == 12.5

    def test_baseline_start(self, client: TestClient) -> None:
        r = client.post("/api/v1/evs/baseline/start")
        assert r.status_code == 200
        assert r.json()["status"] == "collecting"

    def test_baseline_sample(self, client: TestClient) -> None:
        r = client.post("/api/v1/evs/baseline/sample", json={"voltages": [0.1, 0.2, 0.3]})
        assert r.status_code == 200
        assert r.json()["samples_added"] == 3

    def test_baseline_finalize(self, client: TestClient) -> None:
        client.post("/api/v1/evs/baseline/sample", json={"voltages": [0.1, 0.2]})
        r = client.post("/api/v1/evs/baseline/finalize")
        assert r.status_code == 200
        assert "baseline" in r.json()

    def test_baseline_stop_with_samples(self, client: TestClient) -> None:
        client.post("/api/v1/evs/baseline/sample", json={"voltages": [0.1, 0.2]})
        r = client.post("/api/v1/evs/baseline/stop")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "ok"
        assert "baseline_powers" in body

    def test_baseline_stop_no_samples(self, client: TestClient) -> None:
        # Fresh engine with no baseline samples
        r = client.post("/api/v1/evs/baseline/stop")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "error"
        assert "error" in body

    def test_session_start(self, client: TestClient) -> None:
        r = client.post("/api/v1/evs/session/start", json={"hz": 10.0})
        assert r.status_code == 200
        assert r.json()["status"] == "running"
        assert evs_module._session_start is not None

    def test_session_stop_after_start(self, client: TestClient) -> None:
        client.post("/api/v1/evs/session/start", json={"hz": 10.0})
        r = client.post("/api/v1/evs/session/stop")
        assert r.status_code == 200
        assert "summary" in r.json()
        assert evs_module._session_start is None

    def test_session_stop_without_start(self, client: TestClient) -> None:
        # Covers the duration=0.0 branch
        r = client.post("/api/v1/evs/session/stop")
        assert r.status_code == 200

    def test_session_summary_with_active(self, client: TestClient) -> None:
        client.post("/api/v1/evs/session/start", json={"hz": 10.0})
        r = client.get("/api/v1/evs/session/summary")
        assert r.status_code == 200
        body = r.json()
        assert isinstance(body, dict)
        assert "duration" in body or "summary" in body

    def test_session_summary_without_start(self, client: TestClient) -> None:
        r = client.get("/api/v1/evs/session/summary")
        assert r.status_code == 200

    def test_session_summary_non_dict_wrap(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """If session_summary returns a non-dict, route wraps it."""

        class _StringSummaryEngine(_FakeEngine):
            def session_summary(self, duration: float) -> Any:
                return "string-summary"

        monkeypatch.setattr(evs_module, "_lazy_engine", lambda: _StringSummaryEngine())
        r = client.get("/api/v1/evs/session/summary")
        assert r.status_code == 200
        assert r.json() == {"summary": "string-summary"}

    def test_add_sample(self, client: TestClient) -> None:
        r = client.post("/api/v1/evs/sample", json={"voltage": 0.15})
        assert r.status_code == 200
        assert "snapshot" in r.json()

    def test_add_samples_batch(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/evs/samples",
            json={"voltages": [0.1, 0.2, 0.3, 0.4, 0.5]},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["samples_processed"] == 5
        assert body["snapshot"] is not None

    def test_add_samples_all_none(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """When add_sample returns None for every voltage, last stays None."""
        fake = _FakeEngine()
        fake.add_sample = lambda v: None  # type: ignore[method-assign]
        monkeypatch.setattr(evs_module, "_lazy_engine", lambda: fake)
        r = client.post("/api/v1/evs/samples", json={"voltages": [0.1, 0.2]})
        assert r.status_code == 200
        body = r.json()
        assert body["samples_processed"] == 2
        assert body["snapshot"] is None

    def test_get_samples_with_engine(self, client: TestClient) -> None:
        # Returns empty list even when engine is available — covered branch
        r = client.get("/api/v1/evs/samples")
        assert r.status_code == 200
        assert r.json() == {"samples": []}

    def test_get_samples_no_engine(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Covers the early-return branch when engine is unavailable
        monkeypatch.setattr(evs_module, "_lazy_engine", lambda: None)
        r = client.get("/api/v1/evs/samples")
        assert r.status_code == 200
        assert r.json() == {"samples": []}

    def test_snapshot(self, client: TestClient) -> None:
        r = client.get("/api/v1/evs/snapshot")
        assert r.status_code == 200
        assert "snapshot" in r.json()

    def test_history(self, client: TestClient) -> None:
        # Add a few samples first to get non-empty history
        client.post("/api/v1/evs/samples", json={"voltages": [0.1, 0.2, 0.3]})
        r = client.get("/api/v1/evs/history?n=10")
        assert r.status_code == 200
        body = r.json()
        assert "history" in body
        assert "count" in body

    def test_reset(self, client: TestClient) -> None:
        r = client.post("/api/v1/evs/reset")
        assert r.status_code == 200
        assert r.json()["status"] == "reset"


class TestEvsLazyEngineCache:
    """Cover the _lazy_engine cache and exception branches."""

    def test_lazy_engine_returns_cached(self) -> None:
        sentinel = object()
        evs_module._engine = sentinel
        try:
            assert evs_module._lazy_engine() is sentinel
        finally:
            evs_module._engine = None

    def test_lazy_engine_handles_runtime_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """If EVSScorer() raises RuntimeError, _lazy_engine returns None."""
        evs_module._engine = None

        class _RaisingEngine:
            def __init__(self) -> None:
                raise RuntimeError("rust unavailable")

        import sys
        import types

        fake_module = types.ModuleType("fluctara.evs.scorer")
        fake_module.EVSScorer = _RaisingEngine  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "fluctara.evs.scorer", fake_module)
        assert evs_module._lazy_engine() is None
        evs_module._engine = None

    def test_lazy_engine_creates_and_caches(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """If EVSScorer() succeeds, _lazy_engine returns and caches it."""
        evs_module._engine = None
        created = _FakeEngine()

        class _OkEngine:
            def __new__(cls) -> _FakeEngine:  # type: ignore[misc]
                return created

        import sys
        import types

        fake_module = types.ModuleType("fluctara.evs.scorer")
        fake_module.EVSScorer = _OkEngine  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "fluctara.evs.scorer", fake_module)
        result = evs_module._lazy_engine()
        assert result is created
        evs_module._engine = None
