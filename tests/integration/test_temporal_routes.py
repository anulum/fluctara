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

Since 2026-12-01 every account has its own channels: ``TestAccountIsolation`` pins
that two accounts using the same channel name see nothing of each other, on every
read, and ``TestAccountBounds`` pins the channel, batch, name and window bounds.
"""

from __future__ import annotations

import math
import threading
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
    # Fresh schema + no account working sets per test, so neither the
    # in-memory working set nor persisted segments leak across tests.
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    temporal._streams.clear()
    temporal._erased.clear()
    yield
    temporal._streams.clear()
    temporal._erased.clear()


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


def _series(channel: str, values: list[float]) -> list[dict[str, float | str]]:
    return [
        {"channel": channel, "value": v, "timestamp": 1_000_000.0 + i} for i, v in enumerate(values)
    ]


class TestAccountIsolation:
    """Two accounts using the same channel name see nothing of each other."""

    def test_every_read_sees_only_the_callers_own_channel(self) -> None:
        """Alice's rising ``focus`` and Bob's falling ``focus`` stay apart on every read."""
        alice, bob = _as("alice"), _as("bob")
        rising = [float(i) for i in range(120)]
        falling = [float(120 - i) for i in range(120)]
        assert alice.post(f"{_BASE}/ingest/batch", json=_series("focus", rising)).status_code == 200
        assert bob.post(f"{_BASE}/ingest/batch", json=_series("focus", falling)).status_code == 200

        assert alice.get(f"{_BASE}/trend/focus").json()["direction"] == "rising"
        assert bob.get(f"{_BASE}/trend/focus").json()["direction"] == "falling"
        assert alice.get(f"{_BASE}/optimal").json()["recommendation"] == "now — rising trend"
        assert bob.get(f"{_BASE}/optimal").json()["recommendation"] == "wait 2h — falling trend"
        alice_next = alice.post(f"{_BASE}/predict", json={"channel": "focus", "n_points": 3})
        bob_next = bob.post(f"{_BASE}/predict", json={"channel": "focus", "n_points": 3})
        assert alice_next.json()["values"][0] > 100 > bob_next.json()["values"][0]

    def test_a_channel_of_another_account_reads_as_empty(self) -> None:
        """Bob reads Alice's channel name as a channel he never filled."""
        alice, bob = _as("alice"), _as("bob")
        osc = [math.sin(2 * math.pi * i / 16) for i in range(128)]
        assert alice.post(f"{_BASE}/ingest/batch", json=_series("osc", osc)).status_code == 200
        assert alice.get(f"{_BASE}/cycles/osc").json()["cycles"]

        assert bob.get(f"{_BASE}/cycles/osc").json() == {"cycles": []}
        assert bob.get(f"{_BASE}/trend/osc").json() == {"direction": "stable", "strength": 0.0}
        assert bob.get(f"{_BASE}/patterns").json() == {"user_id": "bob", "patterns": []}
        assert bob.get(f"{_BASE}/rhythms").json() == {"user_id": "bob"}
        assert bob.get(f"{_BASE}/forecast").json() == {
            "user_id": "bob",
            "days": 7,
            "forecasts": [],
        }
        assert bob.get(f"{_BASE}/templates/match/osc", params={"threshold": 0}).json() == {
            "matches": []
        }
        both = bob.post(f"{_BASE}/correlate", json={"channels": ["osc", "osc2"]}).json()
        assert both == {"correlations": []}

    def test_erasing_one_account_leaves_the_other(self) -> None:
        """Erasure drops the account's unflushed samples; the other account keeps its own."""
        alice, bob = _as("alice"), _as("bob")
        values = [float(i) for i in range(40)]  # below the flush boundary: memory only
        assert alice.post(f"{_BASE}/ingest/batch", json=_series("focus", values)).status_code == 200
        assert bob.post(f"{_BASE}/ingest/batch", json=_series("focus", values)).status_code == 200

        assert temporal.erase_user_data("alice") == 1
        assert temporal.erase_user_data("alice") == 0
        # From the erasure hook on, the erased account is refused; the other is untouched.
        assert alice.get(f"{_BASE}/trend/focus").status_code == 410
        assert alice.post(f"{_BASE}/ingest", json={"channel": "focus"}).status_code == 410
        assert bob.get(f"{_BASE}/trend/focus").json()["direction"] == "rising"


class TestAccountBounds:
    """The account's channel count, the batch, a channel name and the event window are bounded."""

    def test_a_new_channel_beyond_sixteen_is_409(self) -> None:
        """Sixteen channels are taken; a seventeenth is refused, an existing one still accepted."""
        cm = _as("alice")
        for i in range(16):
            r = cm.post(f"{_BASE}/ingest", json={"channel": f"c{i}", "value": 1.0})
            assert r.status_code == 200, r.text
        refused = cm.post(f"{_BASE}/ingest", json={"channel": "c16", "value": 1.0})
        assert refused.status_code == 409
        assert "at most 16" in refused.json()["detail"]
        assert cm.post(f"{_BASE}/ingest", json={"channel": "c0", "value": 2.0}).status_code == 200
        # Another account's bound is its own.
        assert _as("bob").post(f"{_BASE}/ingest", json={"channel": "c16"}).status_code == 200

    def test_reading_unknown_channels_creates_none(self) -> None:
        """Reads of 40 names never ingested leave room for all sixteen channels."""
        cm = _as("alice")
        for i in range(40):
            assert cm.get(f"{_BASE}/trend/ghost{i}").status_code == 200
        for i in range(16):
            assert cm.post(f"{_BASE}/ingest", json={"channel": f"c{i}"}).status_code == 200

    def test_a_batch_that_would_exceed_the_channels_is_refused_whole(self) -> None:
        """A batch bringing a seventeenth channel is 409 and takes none of its values."""
        cm = _as("alice")
        for i in range(15):
            assert cm.post(f"{_BASE}/ingest", json={"channel": f"c{i}"}).status_code == 200
        batch = [{"channel": "c0", "value": 9.0}, {"channel": "n1"}, {"channel": "n2"}]
        assert cm.post(f"{_BASE}/ingest/batch", json=batch).status_code == 409
        assert temporal._get_stream("alice").analyzer.buffer_size("c0") == 1
        assert temporal._get_stream("alice").analyzer.buffer_size("n1") == 0

    def test_a_batch_takes_at_most_1000_values(self) -> None:
        """1000 values are taken; 1001 are 422."""
        cm = _as("alice")
        assert cm.post(f"{_BASE}/ingest/batch", json=[{"channel": "c"}] * 1000).json() == {
            "status": "ok",
            "count": 1000,
        }
        assert cm.post(f"{_BASE}/ingest/batch", json=[{"channel": "c"}] * 1001).status_code == 422

    def test_a_channel_name_holds_at_most_128_characters(self) -> None:
        """A 128-character name is taken; 129 are 422 in a body and in a path."""
        cm = _as("alice")
        assert cm.post(f"{_BASE}/ingest", json={"channel": "x" * 128}).status_code == 200
        assert cm.post(f"{_BASE}/ingest", json={"channel": "x" * 129}).status_code == 422
        assert cm.get(f"{_BASE}/trend/{'x' * 129}").status_code == 422
        r = cm.post(f"{_BASE}/correlate", json={"channels": ["a", "x" * 129]})
        assert r.status_code == 422

    @pytest.mark.parametrize(
        ("window_days", "status"), [(0, 200), (366, 200), (-1, 422), (367, 422)]
    )
    def test_the_event_window_is_0_to_366_days(self, window_days: int, status: int) -> None:
        """``window_days`` off 0–366 is 422; it used to be unbounded."""
        r = _as().get(
            f"{_BASE}/events/near", params={"date": "2025-06-01", "window_days": window_days}
        )
        assert r.status_code == status


class TestAuthContract:
    def test_surface_requires_authentication(self) -> None:
        anon = TestClient(create_app())
        assert (
            anon.post(f"{_BASE}/ingest", json={"channel": "focus", "value": 1.0}).status_code == 401
        )
        assert anon.get(f"{_BASE}/trend/focus").status_code == 401
        assert anon.get(f"{_BASE}/patterns").status_code == 401


class TestConcurrentAdmission:
    """A batch's channels are admitted as one step, and a retired stream answers 410."""

    def test_a_concurrent_batch_cannot_take_the_room_an_admitted_batch_holds(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Batch A is admitted and paused; batch B is refused whole; A then lands whole."""
        cm = _as("alice")
        for i in range(14):
            assert cm.post(f"{_BASE}/ingest", json={"channel": f"c{i}"}).status_code == 200
        stream = temporal._get_stream("alice")
        real_ingest = stream.ingest
        admitted, release = threading.Event(), threading.Event()

        def paused_ingest(channel: str, *args: Any, **kwargs: Any) -> None:
            # The route runs in the app's worker thread: pause batch A at its first item.
            if channel == "n1" and not admitted.is_set():
                admitted.set()
                release.wait(timeout=120)
            real_ingest(channel, *args, **kwargs)

        monkeypatch.setattr(stream, "ingest", paused_ingest)
        results: dict[str, int] = {}

        def batch_a() -> None:
            body = _series("n1", [1.0] * 5) + _series("n2", [2.0] * 5)
            results["a"] = _as("alice").post(f"{_BASE}/ingest/batch", json=body).status_code

        a = threading.Thread(target=batch_a)
        a.start()
        assert admitted.wait(timeout=120)
        b_body = _series("m1", [3.0] * 5) + _series("m2", [4.0] * 5)
        results["b"] = cm.post(f"{_BASE}/ingest/batch", json=b_body).status_code
        release.set()
        a.join(timeout=120)

        assert results == {"a": 200, "b": 409}
        analyzer = stream.analyzer
        assert (analyzer.buffer_size("n1"), analyzer.buffer_size("n2")) == (5, 5)
        assert (analyzer.buffer_size("m1"), analyzer.buffer_size("m2")) == (0, 0)

    def test_a_request_holding_a_retired_stream_is_410_on_both_ingest_routes(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Erasure can retire the stream after a request has fetched it; the request is 410."""
        from fluctara.temporal.analyzer import TemporalAnalyzer
        from fluctara.temporal.segments import PersistedTemporalStream

        retired = PersistedTemporalStream(TemporalAnalyzer())
        retired.retire()
        monkeypatch.setattr(temporal, "_get_stream", lambda _user_id: retired)
        cm = _as("alice")
        assert cm.post(f"{_BASE}/ingest", json={"channel": "focus"}).status_code == 410
        r = cm.post(f"{_BASE}/ingest/batch", json=_series("focus", [1.0]))
        assert r.status_code == 410
        assert "being erased" in r.json()["detail"]
