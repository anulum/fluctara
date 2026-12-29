# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Space-weather source selection
"""Read live NOAA SWPC conditions, a specified recording or an explicit absence.

The live feed is opt-in by ``FLUCTARA_SPACEWEATHER_LIVE`` and stays off for a
recording even when the deployment enables live observations. Without the feed, or when it
fails (network error, malformed payload, stale observations), the observation carries no
values and names the reason. Earlier versions answered with randomly generated Kp and
solar-wind values labelled ``simulated``, which the app displayed as current conditions.
"""

from __future__ import annotations

import os
import time
from typing import Protocol

from fluctara.first_use import made_once
from fluctara.spaceweather.noaa_feed import LiveReadings, NoaaSwpcFeed
from fluctara.spaceweather.observation import NOAA_SWPC, SpaceWeatherObservation

_TRUTHY = {"1", "true", "yes", "on"}

FEED_DISABLED = "The live NOAA SWPC feed is not enabled on this server."
"""Reason given when the deployment has not opted into the live feed."""

FEED_FAILED = "NOAA SWPC did not return a fresh, valid Kp and solar-wind measurement."
"""Reason given when the feed is enabled but produced no usable reading."""


def live_feed_enabled() -> bool:
    """Whether the deployment opted into the live NOAA feed."""
    return os.environ.get("FLUCTARA_SPACEWEATHER_LIVE", "").strip().lower() in _TRUTHY


class SwpcFeedLike(Protocol):
    """Supply a pair of fresh NOAA readings or report their absence."""

    def fetch(self) -> LiveReadings | None:
        """Return the freshest valid readings, or ``None``."""


class SpaceWeatherProvider:
    """Observation source that caches a measurement for 300 s and a failure for 60 s."""

    CACHE_TTL = 300.0
    FAILURE_TTL = 60.0

    def __init__(
        self,
        feed: SwpcFeedLike | None = None,
        *,
        recording: SpaceWeatherObservation | None = None,
    ) -> None:
        """Use a live feed, a recorded observation, or the deployment default.

        A recording stays fixed across cache refreshes. Supplying both a recording
        and a feed raises ``ValueError``.
        """
        if recording is not None and feed is not None:
            raise ValueError("Choose either a recorded observation or a live feed")
        self._recording = recording
        if recording is None and feed is None and live_feed_enabled():
            feed = NoaaSwpcFeed()
        self._feed = feed
        self._cache: SpaceWeatherObservation | None = None
        self._cache_time: float = 0.0

    def get_observation(self) -> SpaceWeatherObservation:
        """Return the cached observation while fresh, otherwise read the feed again."""
        now = time.monotonic()
        if self._cache is not None:
            ttl = self.CACHE_TTL if self._cache.kp is not None else self.FAILURE_TTL
            if now - self._cache_time < ttl:
                return self._cache
        observation = self._observe()
        self._cache = observation
        self._cache_time = now
        return observation

    def _observe(self) -> SpaceWeatherObservation:
        """Preserve the distinction between a fresh observation and a recording."""
        readings: SpaceWeatherObservation | LiveReadings | None
        if self._recording is not None:
            if self._recording.kp is None and self._recording.solar_wind is None:
                return SpaceWeatherObservation.unavailable(
                    self._recording.unavailable_reason or "No recorded measurement"
                )
            source, readings = "recording", self._recording
        elif self._feed is not None:
            source, readings = NOAA_SWPC, self._feed.fetch()
        else:
            return SpaceWeatherObservation.unavailable(FEED_DISABLED)
        if readings is None:
            return SpaceWeatherObservation.unavailable(FEED_FAILED)
        return SpaceWeatherObservation(source, readings.kp, readings.solar_wind)


_shared: SpaceWeatherProvider | None = None


@made_once
def shared_provider() -> SpaceWeatherProvider:
    """Return the shared space weather provider, creating it on first use.

    The ``/api/v1/spaceweather`` routes and the CGP realtime collector share it, so they report
    the same observation and NOAA is read once per cache period.
    """
    global _shared
    if _shared is None:
        _shared = SpaceWeatherProvider()
    return _shared


def install_shared_provider(provider: SpaceWeatherProvider | None) -> None:
    """Replace the shared provider; ``None`` makes the next read build a fresh one.

    Used to pin a feed (tests) or to drop a cached observation after reconfiguring the feed.
    """
    global _shared
    _shared = provider
