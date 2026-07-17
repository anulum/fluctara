# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Space-weather Provider Tests
"""Source-selection contract for the space-weather provider.

Pins ``spaceweather.provider.SpaceWeatherProvider``: live NOAA readings flow
through the simulator's estimation models and are labelled ``"noaa_swpc"``; a
failed fetch degrades to the simulator with the ``"simulated"`` label (never
silently); the live path is opt-in by ``FLUCTARA_SPACEWEATHER_LIVE`` so the
default posture never touches the network; the 300 s cache holds one snapshot;
and the HTTP routes surface the label end to end.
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
from fluctara.spaceweather.noaa_feed import LiveReadings, NoaaSwpcFeed
from fluctara.spaceweather.provider import SpaceWeatherProvider, live_feed_enabled
from fluctara.spaceweather.simulator import KpIndex, SolarWind


class _FakeFeed:
    """Stands in for the NOAA feed — returns a preset result and counts calls."""

    def __init__(self, readings: LiveReadings | None) -> None:
        self.readings = readings
        self.calls = 0

    def fetch(self) -> LiveReadings | None:
        self.calls += 1
        return self.readings


def _live_readings(kp_value: float = 4.2, speed: float = 512.0) -> LiveReadings:
    now = time.time()
    return LiveReadings(
        kp=KpIndex(value=kp_value, timestamp=now),
        solar_wind=SolarWind(
            speed_km_s=speed, density_cm3=3.1, temperature_k=95000.0, timestamp=now
        ),
    )


@pytest.fixture(autouse=True)
def _no_live_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_SPACEWEATHER_LIVE", raising=False)


class TestProviderComposition:
    def test_live_readings_flow_through_the_models(self) -> None:
        feed = _FakeFeed(_live_readings())
        snap = SpaceWeatherProvider(feed=feed).get_current()
        assert snap.data_source == "noaa_swpc"
        assert snap.kp.value == 4.2
        assert snap.solar_wind.speed_km_s == 512.0
        # The estimation models ran on the live inputs.
        assert snap.geomagnetic_activity == "active"
        assert 7.7 < snap.schumann.primary_hz < 8.0
        assert "optimal_score" in snap.recommendations

    def test_failed_fetch_degrades_to_labelled_simulation(self) -> None:
        feed = _FakeFeed(None)
        snap = SpaceWeatherProvider(feed=feed).get_current()
        assert feed.calls == 1
        assert snap.data_source == "simulated"
        assert 0.0 <= snap.kp.value <= 9.0

    def test_cache_holds_one_snapshot_within_ttl(self) -> None:
        feed = _FakeFeed(_live_readings())
        provider = SpaceWeatherProvider(feed=feed)
        first = provider.get_current()
        second = provider.get_current()
        assert first is second
        assert feed.calls == 1

    def test_cache_expiry_refetches(self) -> None:
        feed = _FakeFeed(_live_readings())
        provider = SpaceWeatherProvider(feed=feed)
        provider.get_current()
        provider._cache_time = -1e9
        provider.get_current()
        assert feed.calls == 2


class TestOptInFlag:
    def test_default_posture_has_no_feed(self) -> None:
        assert live_feed_enabled() is False
        assert SpaceWeatherProvider()._feed is None

    def test_enabled_env_constructs_the_feed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for value in ("1", "true", "YES", " on "):
            monkeypatch.setenv("FLUCTARA_SPACEWEATHER_LIVE", value)
            assert live_feed_enabled() is True
        assert isinstance(SpaceWeatherProvider()._feed, NoaaSwpcFeed)

    def test_falsy_env_values_stay_off(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for value in ("0", "", "off", "no"):
            monkeypatch.setenv("FLUCTARA_SPACEWEATHER_LIVE", value)
            assert live_feed_enabled() is False


@pytest.fixture(scope="module")
def app() -> FastAPI:
    return create_app()


@pytest.fixture(autouse=True)
def _reset_engine() -> Iterator[None]:
    sw_module._engine = None
    yield
    sw_module._engine = None


def _as(app: FastAPI) -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token('sw-live-user', _AUTH_SECRET)}"
    return c


class TestRoutesSurfaceTheLabel:
    def test_current_and_compat_report_live_source(self, app: FastAPI) -> None:
        sw_module._engine = SpaceWeatherProvider(feed=_FakeFeed(_live_readings()))
        client = _as(app)
        native = client.get("/api/v1/spaceweather/current").json()
        assert native["data_source"] == "noaa_swpc"
        assert native["kp"]["value"] == 4.2
        compat = client.get("/api/v2/space-weather/current").json()
        assert compat["source"] == "noaa_swpc"
        kp = client.get("/api/v2/space-weather/kp").json()
        assert kp["source"] == "noaa_swpc"
        assert kp["kp_value"] == 4.2

    def test_recommendations_work_on_the_live_engine(self, app: FastAPI) -> None:
        sw_module._engine = SpaceWeatherProvider(feed=_FakeFeed(_live_readings()))
        body = _as(app).get("/api/v1/spaceweather/recommendations").json()
        assert "optimal_score" in body
        assert body["user_id"] == "sw-live-user"

    def test_default_engine_stays_simulated(self, app: FastAPI) -> None:
        native = _as(app).get("/api/v1/spaceweather/current").json()
        assert native["data_source"] == "simulated"
