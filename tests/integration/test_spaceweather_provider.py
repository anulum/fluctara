# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Space-weather Provider Tests
"""Source selection for the space-weather provider: live measurement or explicit absence.

Pins ``spaceweather.provider.SpaceWeatherProvider``: live NOAA readings become an
observation labelled ``noaa_swpc``; a disabled or failing feed yields an observation with
no values and a reason — never random numbers; the live path is opt-in by
``FLUCTARA_SPACEWEATHER_LIVE``; a measurement is cached for 300 s and a failure for 60 s.
"""

from __future__ import annotations

import time

import pytest

from fluctara.spaceweather.noaa_feed import LiveReadings, NoaaSwpcFeed
from fluctara.spaceweather.observation import KpIndex, SolarWind
from fluctara.spaceweather.provider import (
    FEED_DISABLED,
    FEED_FAILED,
    SpaceWeatherProvider,
    live_feed_enabled,
)


class _FakeFeed:
    """Stands in for the NOAA feed — returns a preset result and counts calls."""

    def __init__(self, readings: LiveReadings | None) -> None:
        """Serve ``readings`` on every fetch."""
        self.readings = readings
        self.calls = 0

    def fetch(self) -> LiveReadings | None:
        """Count the call and return the preset readings."""
        self.calls += 1
        return self.readings


def _live_readings(kp_value: float = 4.33, speed: float = 512.0) -> LiveReadings:
    """Return one fresh reading pair."""
    now = time.time()
    return LiveReadings(
        kp=KpIndex(value=kp_value, timestamp=now),
        solar_wind=SolarWind(
            speed_km_s=speed,
            density_cm3=3.1,
            temperature_k=95000.0,
            timestamp=now,
            spacecraft="SOLAR1",
        ),
    )


@pytest.fixture(autouse=True)
def _no_live_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the live feed off unless a test enables it."""
    monkeypatch.delenv("FLUCTARA_SPACEWEATHER_LIVE", raising=False)


def test_live_readings_become_a_labelled_observation() -> None:
    """Readings from the feed are reported as measured by NOAA SWPC, unchanged."""
    readings = _live_readings()
    observation = SpaceWeatherProvider(feed=_FakeFeed(readings)).get_observation()
    assert observation.data_source == "noaa_swpc"
    assert observation.kp == readings.kp
    assert observation.solar_wind == readings.solar_wind
    assert observation.geomagnetic_activity == "active"
    assert observation.unavailable_reason is None


def test_disabled_feed_reports_no_values_and_why() -> None:
    """Without the live feed nothing is measured, and the reason says the feed is off."""
    observation = SpaceWeatherProvider().get_observation()
    assert observation.data_source == "unavailable"
    assert observation.kp is None and observation.solar_wind is None
    assert observation.unavailable_reason == FEED_DISABLED


def test_failed_fetch_reports_no_values_and_why() -> None:
    """A feed that returns nothing yields no values, never simulated ones."""
    feed = _FakeFeed(None)
    observation = SpaceWeatherProvider(feed=feed).get_observation()
    assert feed.calls == 1
    assert observation.data_source == "unavailable"
    assert observation.kp is None
    assert observation.unavailable_reason == FEED_FAILED


def test_measurement_is_cached_for_its_ttl_then_refetched() -> None:
    """A measurement is served from cache within 300 s and fetched again after."""
    feed = _FakeFeed(_live_readings())
    provider = SpaceWeatherProvider(feed=feed)
    first = provider.get_observation()
    assert provider.get_observation() is first
    assert feed.calls == 1
    provider._cache_time -= SpaceWeatherProvider.CACHE_TTL - 1.0
    provider.get_observation()
    assert feed.calls == 1
    provider._cache_time -= 2.0
    provider.get_observation()
    assert feed.calls == 2


def test_failure_is_cached_for_the_shorter_ttl() -> None:
    """A failure is retried after 60 s, not held for the full measurement TTL."""
    feed = _FakeFeed(None)
    provider = SpaceWeatherProvider(feed=feed)
    provider.get_observation()
    provider._cache_time -= SpaceWeatherProvider.FAILURE_TTL - 1.0
    provider.get_observation()
    assert feed.calls == 1
    provider._cache_time -= 2.0
    feed.readings = _live_readings()
    assert provider.get_observation().data_source == "noaa_swpc"
    assert feed.calls == 2


def test_live_feed_is_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only truthy values of the environment flag construct the NOAA feed."""
    assert live_feed_enabled() is False
    assert SpaceWeatherProvider()._feed is None
    for value in ("0", "", "off", "no"):
        monkeypatch.setenv("FLUCTARA_SPACEWEATHER_LIVE", value)
        assert live_feed_enabled() is False
    for value in ("1", "true", "YES", " on "):
        monkeypatch.setenv("FLUCTARA_SPACEWEATHER_LIVE", value)
        assert live_feed_enabled() is True
    assert isinstance(SpaceWeatherProvider()._feed, NoaaSwpcFeed)
