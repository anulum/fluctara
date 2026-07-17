# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Space Weather Route Contract Tests
"""End-to-end contract tests for the ``/api/v1/spaceweather`` route module.

Drives the real space-weather HTTP surface through ``TestClient`` against the
live ``SpaceWeatherSimulator`` (no mocks). The engine's snapshot is simulated but
cached (300 s TTL), so within a test ``/current`` and every derived route see
the SAME snapshot — the tests read ``/current`` and assert each derived payload
is consistent with it (real e2e, deterministic without seeding). Covers the
native ``/api/v1`` routes (current, history, correlations + user alias,
recommendations + user alias, POST alerts/evaluate, alerts/hrv-correlation) and
the ``/api/v2/space-weather`` compat router (current, kp, schumann,
recommendations), plus the auth contract (no exempt prefix -> 401 anonymous).
Engine simulation/estimation maths lives in ``tests/unit/test_spaceweather.py``;
this file pins the HTTP route contract.
"""

from __future__ import annotations

import time
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import fluctara.api.v1.spaceweather as sw_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.spaceweather.simulator import (
    KpIndex,
    SchumannResonance,
    SolarWind,
    SpaceWeatherSimulator,
    SpaceWeatherSnapshot,
)


@pytest.fixture(scope="module")
def app() -> FastAPI:
    return create_app()


@pytest.fixture(autouse=True)
def reset_engine() -> Iterator[None]:
    """Each test starts from a fresh (re-simulated) snapshot and empty history."""
    sw_module._engine = None
    sw_module._history.clear()
    yield


def _as(app: FastAPI, uid: str = "sw-user") -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return c


def _pin_storm_snapshot() -> None:
    """Fix the engine's cached snapshot to a severe-storm reading.

    Drives the REAL alert-evaluation code through the REAL engine with a known
    input (the simulation is otherwise random), so every alert-append branch is
    reachable deterministically — not a mock of the route boundary.
    """
    now = time.time()
    kp = KpIndex(value=8.0, timestamp=now)
    wind = SolarWind(speed_km_s=650.0, density_cm3=8.0, temperature_k=1e5, timestamp=now)
    schumann = SchumannResonance(primary_hz=7.9, amplitude=0.2, quality=0.4, timestamp=now)
    eng = SpaceWeatherSimulator()
    eng._cache = SpaceWeatherSnapshot(
        kp=kp,
        solar_wind=wind,
        schumann=schumann,
        cosmic_ray_flux=0.3,
        geomagnetic_activity=eng._classify_activity(kp.value),
        recommendations=eng._build_recommendations(kp, schumann, wind),
    )
    eng._cache_time = time.monotonic()
    sw_module._engine = eng


class TestNativeRoutes:
    def test_current_snapshot_shape(self, app: FastAPI) -> None:
        snap = _as(app).get("/api/v1/spaceweather/current").json()
        assert set(snap) == {
            "kp",
            "solar_wind",
            "schumann",
            "cosmic_ray_flux",
            "geomagnetic_activity",
            "recommendations",
            "data_source",
        }
        # The live feed is opt-in by env; the default posture stays simulated.
        assert snap["data_source"] == "simulated"
        # storm_level is a KpIndex @property, not a dataclass field, so asdict omits it.
        assert set(snap["kp"]) == {"value", "timestamp"}
        assert "optimal_score" in snap["recommendations"]

    def test_history_synthesises_when_empty(self, app: FastAPI) -> None:
        r = _as(app).get("/api/v1/spaceweather/history", params={"days": 7})
        assert r.status_code == 200
        body = r.json()
        assert body["days"] == 7
        # No route records history, so the response always synthesises one entry.
        assert body["count"] == 1
        assert len(body["history"]) == 1

    def test_history_returns_recorded_entries_within_range(self, app: FastAPI) -> None:
        # A recent entry is returned; one older than the day-window is filtered out.
        sw_module._history.extend(
            [
                {"kp": 3.0, "recorded_at": time.time()},
                {"kp": 4.0, "recorded_at": time.time() - 40 * 86400},
            ]
        )
        body = _as(app).get("/api/v1/spaceweather/history", params={"days": 7}).json()
        assert body["count"] == 1
        assert body["history"][0]["kp"] == 3.0
        assert "recorded_at" in body["history"][0]

    def test_correlations_from_token_and_alias(self, app: FastAPI) -> None:
        cm = _as(app, "alice")
        own = cm.get("/api/v1/spaceweather/correlations").json()
        assert own["user_id"] == "alice"
        assert set(own) >= {
            "user_id",
            "kp_hrv_correlation",
            "schumann_hrv_correlation",
            "cosmic_ray_correlation",
            "geomagnetic_activity",
            "sample_size",
            "confidence",
            "note",
        }
        aliased = cm.get("/api/v1/spaceweather/correlations/bob").json()
        assert aliased["user_id"] == "bob"

    def test_recommendations_from_middleware_and_alias(self, app: FastAPI) -> None:
        cm = _as(app, "carol")
        generic = cm.get("/api/v1/spaceweather/recommendations").json()
        assert generic["user_id"] == "carol"
        assert "optimal_score" in generic
        aliased = cm.get("/api/v1/spaceweather/recommendations/dave").json()
        assert aliased["user_id"] == "dave"

    def test_alerts_evaluate_consistent_with_current(self, app: FastAPI) -> None:
        cm = _as(app)
        current = cm.get("/api/v1/spaceweather/current").json()
        r = cm.post("/api/v1/spaceweather/alerts/evaluate")
        assert r.status_code == 200
        body = r.json()
        assert body["alert_count"] == len(body["alerts"])
        assert body["kp"] == current["kp"]["value"]
        assert body["geomagnetic_activity"] == current["geomagnetic_activity"]
        for alert in body["alerts"]:
            assert set(alert) == {"level", "type", "message", "action"}

    def test_alerts_evaluate_fires_every_condition_under_a_storm(self, app: FastAPI) -> None:
        _pin_storm_snapshot()
        body = _as(app).post("/api/v1/spaceweather/alerts/evaluate").json()
        types = {a["type"] for a in body["alerts"]}
        assert types == {"geomagnetic_storm", "low_schumann", "solar_wind", "forbush_decrease"}
        assert body["alert_count"] == 4
        assert body["kp"] == 8.0

    def test_hrv_correlation_interpretation_matches_impact(self, app: FastAPI) -> None:
        body = _as(app).get("/api/v1/spaceweather/alerts/hrv-correlation").json()
        assert set(body) == {
            "hrv_impact_estimate",
            "kp",
            "schumann_quality",
            "schumann_hz",
            "interpretation",
            "confidence",
            "note",
        }
        impact = body["hrv_impact_estimate"]
        expected = "positive" if impact > 0.05 else "negative" if impact < -0.05 else "neutral"
        assert body["interpretation"] == expected


class TestCompatRoutes:
    def test_compat_current_payload(self, app: FastAPI) -> None:
        body = _as(app).get("/api/v2/space-weather/current").json()
        assert body["source"] == "simulated"
        assert set(body) == {
            "timestamp",
            "source",
            "kp_index",
            "solar_wind",
            "schumann_resonance",
            "cosmic_ray_flux",
            "geomagnetic_activity",
            "recent_flares",
            "consciousness_correlation",
        }
        assert body["recent_flares"] == []
        assert "optimal_score" in body["consciousness_correlation"]

    def test_compat_kp_and_schumann(self, app: FastAPI) -> None:
        cm = _as(app)
        kp = cm.get("/api/v2/space-weather/kp").json()
        assert kp["source"] == "simulated"
        assert kp["kp_string"] == f"Kp {kp['kp_value']:.1f}"
        sch = cm.get("/api/v2/space-weather/schumann").json()
        assert set(sch) == {
            "frequency_hz",
            "amplitude",
            "quality",
            "deviation_percent",
            "timestamp",
            "note",
        }

    def test_compat_recommendations(self, app: FastAPI) -> None:
        body = _as(app).get("/api/v2/space-weather/recommendations").json()
        assert "optimal_score" in body
        assert "recommended_frequencies" in body
        # ``recommendations`` and ``notes`` mirror the same list.
        assert body["recommendations"] == body["notes"]


class TestAuthContract:
    def test_no_token_is_rejected(self, app: FastAPI) -> None:
        anon = TestClient(app)
        assert anon.get("/api/v1/spaceweather/current").status_code == 401
        assert anon.get("/api/v1/spaceweather/recommendations").status_code == 401
        assert anon.get("/api/v2/space-weather/current").status_code == 401
