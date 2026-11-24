# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Temporal Pattern Route Contract Tests
"""End-to-end contract tests for the ``/api/v1/temporal`` surface.

Drives the real in-memory ``TemporalAnalyzer`` through ``TestClient`` (no mocks;
the engine/stream singletons are reset and the write-behind segment store gets a
fresh StaticPool schema per test): signal ingestion (single + batch), the
per-channel analysis reads (cycles / trend / template-match), prediction and
cross-channel correlation, the date-validated ``events/near`` lookup (+ its 400),
the per-user derived surfaces (patterns / rhythms / optimal / forecast, incl. the
empty-buffer forecast), and the auth contract (non-exempt prefix -> 401 anonymous).

Channels are a global un-owned namespace (per the module docstring), so these
tests assert the analysis contract, not an ownership boundary.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import fluctara.api.v1.temporal as temporal
from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/temporal"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _reset_engine() -> Iterator[None]:
    # Fresh schema + fresh analyzer/stream globals per test, so neither the
    # in-memory working set nor persisted segments leak across tests.
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    temporal._inmem = None
    temporal._stream = None
    yield
    temporal._inmem = None
    temporal._stream = None


def _as(user_id: str = "temporal-user") -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def _ingest_series(client: TestClient, channel: str = "focus", n: int = 40) -> None:
    items = [
        {"channel": channel, "value": float(i), "timestamp": 1_000_000.0 + i} for i in range(n)
    ]
    r = client.post(f"{_BASE}/ingest/batch", json=items)
    assert r.status_code == 200, r.text


class TestIngest:
    def test_ingest_single(self) -> None:
        body = _as().post(f"{_BASE}/ingest", json={"channel": "focus", "value": 1.0}).json()
        assert body == {"status": "ok", "channel": "focus"}

    def test_ingest_batch_counts(self) -> None:
        items = [{"channel": "focus", "value": float(i)} for i in range(5)]
        body = _as().post(f"{_BASE}/ingest/batch", json=items).json()
        assert body == {"status": "ok", "count": 5}


class TestSignalAnalysis:
    def test_cycles_trend_predict_and_match(self) -> None:
        cm = _as()
        _ingest_series(cm, "focus")
        assert isinstance(cm.get(f"{_BASE}/cycles/focus").json()["cycles"], list)
        trend = cm.get(f"{_BASE}/trend/focus").json()
        assert "direction" in trend
        prediction = cm.post(f"{_BASE}/predict", json={"channel": "focus"}).json()
        assert {"values", "confidence"} <= set(prediction)
        assert isinstance(cm.get(f"{_BASE}/templates/match/focus").json()["matches"], list)

    def test_correlate_two_channels(self) -> None:
        cm = _as()
        _ingest_series(cm, "focus")
        _ingest_series(cm, "load")
        body = cm.post(f"{_BASE}/correlate", json={"channels": ["focus", "load"]}).json()
        assert isinstance(body["correlations"], list)


class TestInputBounds:
    """Every size-setting input is bounded; outside the bounds the route answers 422."""

    @pytest.mark.parametrize(
        "body",
        [
            {"n_points": 0},
            {"n_points": -1},
            {"n_points": 1001},
            {"horizon_s": 30 * 86_400.0 + 1},
            {"horizon_s": 1e308},
        ],
    )
    def test_predict_refuses_points_or_horizon_out_of_bounds(self, body: dict[str, float]) -> None:
        """``n_points`` off 1–1000 or a horizon beyond 30 days is 422 (``-1`` used to be 500)."""
        cm = _as()
        _ingest_series(cm, "focus")
        r = cm.post(f"{_BASE}/predict", json={"channel": "focus", **body})
        assert r.status_code == 422

    def test_predict_at_the_bounds_returns_finite_values(self) -> None:
        """1000 points over 30 days come back, every value a finite number."""
        cm = _as()
        _ingest_series(cm, "focus")
        body = {"channel": "focus", "n_points": 1000, "horizon_s": 30 * 86_400.0}
        prediction = cm.post(f"{_BASE}/predict", json=body).json()
        assert len(prediction["values"]) == 1000
        assert all(isinstance(v, float) and math.isfinite(v) for v in prediction["values"])

    @pytest.mark.parametrize("days", [0, -1, 31])
    def test_forecast_refuses_days_off_1_to_30(self, days: int) -> None:
        """``days`` off 1–30 is 422 (``-1`` used to be 500)."""
        cm = _as()
        _ingest_series(cm, "focus")
        assert cm.get(f"{_BASE}/forecast", params={"days": days}).status_code == 422

    def test_forecast_of_30_days_has_four_points_a_day(self) -> None:
        """The longest forecast returns 120 points."""
        cm = _as()
        _ingest_series(cm, "focus")
        forecast = cm.get(f"{_BASE}/forecast", params={"days": 30}).json()
        assert forecast["days"] == 30
        assert len(forecast["values"]) == 120

    @pytest.mark.parametrize("max_lag", [-1, 5001])
    def test_correlate_refuses_a_lag_off_0_to_5000(self, max_lag: int) -> None:
        """``max_lag`` off 0–5000 is 422 (``-1`` used to be 500)."""
        r = _as().post(
            f"{_BASE}/correlate", json={"channels": ["focus", "load"], "max_lag": max_lag}
        )
        assert r.status_code == 422

    def test_correlate_takes_at_most_16_channels(self) -> None:
        """16 channels at the largest lag are correlated; 17 are refused."""
        cm = _as()
        _ingest_series(cm, "focus", n=60)
        _ingest_series(cm, "load", n=60)
        channels = ["focus", "load"] + [f"none{i}" for i in range(14)]
        ok = cm.post(f"{_BASE}/correlate", json={"channels": channels, "max_lag": 5000})
        assert ok.status_code == 200
        assert [(c["source"], c["target"]) for c in ok.json()["correlations"]] == [
            ("focus", "load")
        ]
        r = cm.post(f"{_BASE}/correlate", json={"channels": [*channels, "one_more"]})
        assert r.status_code == 422

    @pytest.mark.parametrize(
        "params",
        [{"min_freq": "nan"}, {"min_freq": "-0.1"}, {"max_freq": "inf"}, {"max_freq": "0"}],
    )
    def test_cycles_refuse_non_finite_or_negative_bounds(self, params: dict[str, str]) -> None:
        """A non-finite, negative (or zero upper) frequency bound is 422, not silently ignored."""
        cm = _as()
        _ingest_series(cm, "focus", n=80)
        assert cm.get(f"{_BASE}/cycles/focus", params=params).status_code == 422


class TestStrictNumbers:
    """JSON booleans are not numbers here, and the match threshold is a finite 0–1."""

    @pytest.mark.parametrize(
        "body",
        [{"n_points": True}, {"horizon_s": True}, {"n_points": False}, {"n_points": "50"}],
    )
    def test_predict_refuses_a_boolean_or_text_number(self, body: dict[str, object]) -> None:
        """``true`` is not read as 1 point or a 1-second horizon, nor ``"50"`` as 50."""
        cm = _as()
        _ingest_series(cm, "focus")
        assert cm.post(f"{_BASE}/predict", json={"channel": "focus", **body}).status_code == 422

    def test_predict_still_takes_an_integer_horizon(self) -> None:
        """An integer horizon in seconds is a number and is answered."""
        cm = _as()
        _ingest_series(cm, "focus")
        body = {"channel": "focus", "horizon_s": 60, "n_points": 5}
        prediction = cm.post(f"{_BASE}/predict", json=body).json()
        assert len(prediction["values"]) == 5

    def test_correlate_refuses_a_boolean_lag(self) -> None:
        """``max_lag: true`` is refused rather than read as a lag of 1."""
        r = _as().post(f"{_BASE}/correlate", json={"channels": ["focus", "load"], "max_lag": True})
        assert r.status_code == 422

    @pytest.mark.parametrize("threshold", ["nan", "inf", "-0.1", "1.5"])
    def test_templates_refuse_a_threshold_off_0_to_1(self, threshold: str) -> None:
        """A non-finite threshold, or one outside 0–1, is 422 instead of matching nothing."""
        cm = _as()
        _ingest_series(cm, "focus", n=120)
        r = cm.get(f"{_BASE}/templates/match/focus", params={"threshold": threshold})
        assert r.status_code == 422

    def test_templates_take_both_threshold_bounds(self) -> None:
        """Thresholds 0 and 1 are answered; at 0 every template is reported."""
        cm = _as()
        _ingest_series(cm, "focus", n=120)
        everything = cm.get(f"{_BASE}/templates/match/focus", params={"threshold": 0}).json()
        assert everything["matches"]
        assert cm.get(f"{_BASE}/templates/match/focus", params={"threshold": 1}).status_code == 200


class TestEventsNear:
    def test_valid_date_returns_events(self) -> None:
        body = _as().get(f"{_BASE}/events/near", params={"date": "2025-06-01"}).json()
        assert isinstance(body["events"], list)

    def test_malformed_date_is_400_not_500(self) -> None:
        r = _as().get(f"{_BASE}/events/near", params={"date": "not-a-date"})
        assert r.status_code == 400
        assert "Invalid date" in r.json()["detail"]


class TestUserScopedDerivations:
    def test_patterns_and_rhythms(self) -> None:
        cm = _as("alice")
        _ingest_series(cm, "focus")
        patterns = cm.get(f"{_BASE}/patterns").json()
        assert patterns["user_id"] == "alice"
        assert isinstance(patterns["patterns"], list)
        rhythms = cm.get(f"{_BASE}/rhythms").json()
        assert rhythms["user_id"] == "alice"

    def test_patterns_surface_detected_cycles(self) -> None:
        # A clean oscillation (period 16 samples at 1 Hz -> 0.0625 Hz) is picked up
        # by the cycle detector, so the channel appears in the patterns list.
        cm = _as("alice")
        items = [
            {
                "channel": "osc",
                "value": math.sin(2 * math.pi * i / 16),
                "timestamp": 1_000_000.0 + i,
            }
            for i in range(128)
        ]
        assert cm.post(f"{_BASE}/ingest/batch", json=items).status_code == 200
        patterns = cm.get(f"{_BASE}/patterns").json()["patterns"]
        assert any(p["channel"] == "osc" and p["cycles"] for p in patterns)

    def test_optimal_rising_trend(self) -> None:
        cm = _as("alice")
        _ingest_series(cm, "focus")  # 0,1,2,... -> rising
        body = cm.get(f"{_BASE}/optimal").json()
        assert body["user_id"] == "alice"
        assert body["recommendation"] == "now — rising trend"

    def test_optimal_falling_trend(self) -> None:
        cm = _as("alice")
        items = [
            {"channel": "focus", "value": float(40 - i), "timestamp": 1_000_000.0 + i}
            for i in range(40)
        ]
        assert cm.post(f"{_BASE}/ingest/batch", json=items).status_code == 200
        body = cm.get(f"{_BASE}/optimal").json()
        assert body["recommendation"] == "wait 2h — falling trend"

    def test_optimal_stable_trend_keeps_anytime(self) -> None:
        # A flat signal is neither rising nor falling -> the default recommendation.
        cm = _as("alice")
        items = [
            {"channel": "focus", "value": 5.0, "timestamp": 1_000_000.0 + i} for i in range(40)
        ]
        assert cm.post(f"{_BASE}/ingest/batch", json=items).status_code == 200
        body = cm.get(f"{_BASE}/optimal").json()
        assert body["recommendation"] == "anytime"

    def test_forecast_empty_then_populated(self) -> None:
        cm = _as("alice")
        # No buffers yet -> empty forecast list.
        empty = cm.get(f"{_BASE}/forecast").json()
        assert empty == {"user_id": "alice", "days": 7, "forecasts": []}
        _ingest_series(cm, "focus")
        populated = cm.get(f"{_BASE}/forecast").json()
        assert populated["user_id"] == "alice"
        assert populated["channel"] == "focus"


class TestAuthContract:
    def test_surface_requires_authentication(self) -> None:
        anon = TestClient(create_app())
        assert (
            anon.post(f"{_BASE}/ingest", json={"channel": "focus", "value": 1.0}).status_code == 401
        )
        assert anon.get(f"{_BASE}/trend/focus").status_code == 401
        assert anon.get(f"{_BASE}/patterns").status_code == 401
