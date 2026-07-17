# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Space-weather source selection
"""Space-weather source selection: live NOAA feed, honest simulated fallback.

The provider serves the same :class:`SpaceWeatherSnapshot` the simulator
always did, but sources Kp and solar wind from the live NOAA SWPC feed when
``FLUCTARA_SPACEWEATHER_LIVE`` is enabled, applying the simulator's estimation
models (Schumann per Sátori et al. 2005, Forbush cosmic-ray suppression,
activity classification, recommendations) to the real inputs. Every snapshot
carries ``data_source`` — ``"noaa_swpc"`` for live readings, ``"simulated"``
when the feed is disabled or degrades (network error, malformed payload,
stale observations) — so a fallback is always visible, never silent.

The live path is opt-in by environment so the default posture (tests, CI,
local dev) never touches the network; production enables it explicitly.
"""

from __future__ import annotations

import os
import time
from typing import Any, Protocol

from fluctara.spaceweather.noaa_feed import LiveReadings, NoaaSwpcFeed
from fluctara.spaceweather.simulator import (
    KpIndex,
    SchumannResonance,
    SolarWind,
    SpaceWeatherSimulator,
    SpaceWeatherSnapshot,
)

_TRUTHY = {"1", "true", "yes", "on"}


def live_feed_enabled() -> bool:
    """Whether the deployment opted into the live NOAA feed."""
    return os.environ.get("FLUCTARA_SPACEWEATHER_LIVE", "").strip().lower() in _TRUTHY


class SwpcFeedLike(Protocol):
    """What the provider needs from a feed — tests substitute fakes freely."""

    def fetch(self) -> LiveReadings | None: ...


class SpaceWeatherProvider:
    """Snapshot source with a 300 s cache and a labelled degrade path."""

    CACHE_TTL = 300.0

    def __init__(
        self,
        feed: SwpcFeedLike | None = None,
        simulator: SpaceWeatherSimulator | None = None,
    ) -> None:
        if feed is None and live_feed_enabled():
            feed = NoaaSwpcFeed()
        self._feed = feed
        self._simulator = simulator if simulator is not None else SpaceWeatherSimulator()
        self._cache: SpaceWeatherSnapshot | None = None
        self._cache_time: float = 0.0

    def get_current(self) -> SpaceWeatherSnapshot:
        now = time.monotonic()
        if self._cache is not None and (now - self._cache_time) < self.CACHE_TTL:
            return self._cache
        snapshot = self._build_snapshot()
        self._cache = snapshot
        self._cache_time = now
        return snapshot

    def _build_snapshot(self) -> SpaceWeatherSnapshot:
        if self._feed is not None:
            readings = self._feed.fetch()
            if readings is not None:
                return self._simulator.derive_snapshot(
                    readings.kp, readings.solar_wind, data_source="noaa_swpc"
                )
        return self._simulator.get_current()

    def _build_recommendations(
        self, kp: KpIndex, sch: SchumannResonance, wind: SolarWind
    ) -> dict[str, Any]:
        """Route-facing delegate — recommendations are recomputed per user."""
        return self._simulator._build_recommendations(kp, sch, wind)
