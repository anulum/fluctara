# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Realtime space weather
"""Collect measured space weather and retain observation age and explicit gaps.

The shared provider supplies Kp and solar wind. Monthly solar-cycle observations
use a separate cache. Neither source supplies synthetic fallback measurements.
"""

from __future__ import annotations

import asyncio
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Protocol

import httpx

from fluctara.spaceweather.observation import NOT_MEASURED, SpaceWeatherObservation
from fluctara.spaceweather.provider import FEED_DISABLED, live_feed_enabled, shared_provider


class SpaceWeatherLevel(StrEnum):
    """Geomagnetic activity band derived from the planetary Kp index."""

    QUIET = "quiet"
    UNSETTLED = "unsettled"
    ACTIVE = "active"
    STORM = "storm"
    SEVERE_STORM = "severe_storm"


SPACE_WEATHER_NOT_MEASURED: dict[str, str] = {
    **NOT_MEASURED,
    "ap_index": "The 1-minute Kp product the server reads carries no ap index.",
    "dst_index": "No Dst feed is connected.",
    "imf_bz": "The interplanetary magnetic field product is not read.",
    "proton_flux": "No energetic-particle feed is connected.",
    "electron_flux": "No energetic-particle feed is connected.",
    "xray_flux": "No X-ray flux feed is connected.",
}
"""Space-weather quantities no feed the server reads measures, with the reason."""

SOLAR_CYCLE_FAILED = "NOAA SWPC did not return a valid monthly F10.7 and sunspot number."
"""Reason given when the monthly solar-cycle product produced no usable row."""


@dataclass
class SpaceWeatherData:
    """Measured space weather for the CGP path, or an explicit absence with its age.

    Kp and the solar wind come from the shared NOAA SWPC observation
    (:func:`fluctara.spaceweather.provider.shared_provider`), which reads only the rows of the
    spacecraft NOAA marks as operational and refuses stale ones. F10.7 and the sunspot number
    come from the monthly solar-cycle product. A quantity without a fresh measurement is
    ``None``; ``unavailable`` names why, and ``last_observed`` gives the time and age of the
    last measurement this process saw. Nothing is defaulted or modelled, and the quantities in
    :data:`SPACE_WEATHER_NOT_MEASURED` are reported as not measured.
    """

    kp_index: float | None = None
    kp_observed_at: str | None = None
    kp_age_s: float | None = None
    geomagnetic_level: SpaceWeatherLevel | None = None
    solar_wind_speed: float | None = None
    solar_wind_density: float | None = None
    solar_wind_spacecraft: str | None = None
    solar_wind_observed_at: str | None = None
    solar_wind_age_s: float | None = None
    solar_flux_f10_7: float | None = None
    sunspot_number: float | None = None
    solar_cycle_month: str | None = None
    unavailable: dict[str, str] = field(default_factory=dict)
    last_observed: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def status(self) -> str:
        """``available``, ``partial`` (some products missing) or ``unavailable`` (Kp missing)."""
        if self.kp_index is None:
            return "unavailable"
        return "partial" if self.unavailable else "available"

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready dictionary; quantities without a measurement are ``null``."""
        return {
            "status": self.status,
            "kp_index": self.kp_index,
            "kp_observed_at": self.kp_observed_at,
            "kp_age_s": self.kp_age_s,
            "geomagnetic_level": (
                None if self.geomagnetic_level is None else self.geomagnetic_level.value
            ),
            "solar_flux_f10_7": self.solar_flux_f10_7,
            "sunspot_number": self.sunspot_number,
            "solar_cycle_month": self.solar_cycle_month,
            "solar_wind_speed": self.solar_wind_speed,
            "solar_wind_density": self.solar_wind_density,
            "solar_wind_spacecraft": self.solar_wind_spacecraft,
            "solar_wind_observed_at": self.solar_wind_observed_at,
            "solar_wind_age_s": self.solar_wind_age_s,
            **{name: None for name in SPACE_WEATHER_NOT_MEASURED},
            "schumann_frequency": None,
            "schumann_amplitude": None,
            "unavailable": dict(self.unavailable),
            "last_observed": {name: dict(seen) for name, seen in self.last_observed.items()},
            "not_measured": dict(SPACE_WEATHER_NOT_MEASURED),
        }


class ObservationSource(Protocol):
    """What the collector needs from a space-weather provider; tests substitute their own."""

    def get_observation(self) -> SpaceWeatherObservation:
        """Return the current measured observation, or one that states why there is none."""
        ...


def _iso(epoch: float) -> str:
    """UTC ISO-8601 text of a POSIX timestamp."""
    return datetime.fromtimestamp(epoch, UTC).isoformat()


class SpaceWeatherCollector:
    """Space weather for the CGP/Babylon path: measured values or an explicit absence.

    Kp and the solar wind are read from the shared provider, so this path and the
    ``/api/v1/spaceweather`` routes report the same observation. The monthly F10.7 and
    sunspot number are read from the solar-cycle product only when the deployment enabled the
    live feed (``FLUCTARA_SPACEWEATHER_LIVE``) or a transport is injected. Payload shape
    verified at source 2026-07-17: a JSON list of object rows ascending by ``time-tag``, with
    ``-1.0`` marking a value not yet observed.
    """

    SWPC_JSON_BASE = "https://services.swpc.noaa.gov/json"

    def __init__(
        self,
        timeout_s: float = 4.0,
        provider: ObservationSource | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        now: Callable[[], float] = time.time,
    ) -> None:
        """Configure the timeout, an optional provider and transport (tests) and the clock."""
        self.timeout_s = timeout_s
        self._provider = provider
        self._transport = transport
        self._now = now
        self._cache_ttl = 900.0
        self._solar_cache: tuple[float, dict[str, Any]] | None = None
        self._last_seen: dict[str, float] = {}

    async def get_space_weather(self) -> SpaceWeatherData:
        """The current measured space weather; missing quantities are ``None`` with a reason."""
        provider = self._provider if self._provider is not None else shared_provider()
        observation = await asyncio.to_thread(provider.get_observation)
        solar, solar_reason = await self._solar_cycle()
        now = self._now()
        data = SpaceWeatherData()
        reason = observation.unavailable_reason or "No fresh measurement."
        if observation.kp is not None:
            data.kp_index = observation.kp.value
            data.kp_observed_at = _iso(observation.kp.timestamp)
            data.kp_age_s = round(max(0.0, now - observation.kp.timestamp), 1)
            data.geomagnetic_level = self._geomagnetic_level(observation.kp.value)
            self._last_seen["kp"] = observation.kp.timestamp
        else:
            data.unavailable["kp"] = reason
        wind = observation.solar_wind
        if wind is not None:
            data.solar_wind_speed = wind.speed_km_s
            data.solar_wind_density = wind.density_cm3
            data.solar_wind_spacecraft = wind.spacecraft
            data.solar_wind_observed_at = _iso(wind.timestamp)
            data.solar_wind_age_s = round(max(0.0, now - wind.timestamp), 1)
            self._last_seen["solar_wind"] = wind.timestamp
        else:
            data.unavailable["solar_wind"] = reason
        if solar is not None:
            data.solar_flux_f10_7 = solar["f10_7"]
            data.sunspot_number = solar["sunspot"]
            data.solar_cycle_month = solar["month"]
        else:
            data.unavailable["solar_cycle"] = solar_reason
        for product in data.unavailable:
            seen = self._last_seen.get(product)
            if seen is not None:
                data.last_observed[product] = {
                    "observed_at": _iso(seen),
                    "age_s": round(max(0.0, now - seen), 1),
                }
        return data

    async def _solar_cycle(self) -> tuple[dict[str, Any] | None, str]:
        """The newest observed monthly F10.7 and sunspot number, or ``None`` and why."""
        if self._transport is None and not live_feed_enabled():
            return None, FEED_DISABLED
        if self._solar_cache is not None:
            fetched, payload = self._solar_cache
            if self._now() - fetched <= self._cache_ttl:
                return payload, ""
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_s, transport=self._transport
            ) as client:
                response = await client.get(
                    f"{self.SWPC_JSON_BASE}/solar-cycle/observed-solar-cycle-indices.json"
                )
                response.raise_for_status()
                rows = response.json()
        except httpx.HTTPError, ValueError:
            return None, SOLAR_CYCLE_FAILED
        if isinstance(rows, list):
            # Monthly rows ascend by "time-tag"; scan back to the newest observed pair.
            for row in reversed(rows):
                f10_7 = self._field_float(row, "f10.7")
                sunspot = self._field_float(row, "ssn")
                month = row.get("time-tag") if isinstance(row, dict) else None
                if f10_7 is None or sunspot is None or f10_7 <= 0.0 or sunspot < 0.0:
                    continue
                if not isinstance(month, str):
                    continue
                payload = {"f10_7": f10_7, "sunspot": sunspot, "month": month}
                self._solar_cache = (self._now(), payload)
                return payload, ""
        return None, SOLAR_CYCLE_FAILED

    @staticmethod
    def _field_float(row: Any, key: str) -> float | None:
        """A finite float field from an object row, else ``None`` (bools are not readings)."""
        if not isinstance(row, dict):
            return None
        value = row.get(key)
        if not isinstance(value, int | float) or isinstance(value, bool):
            return None
        result = float(value)
        if not math.isfinite(result):
            return None
        return result

    @staticmethod
    def _geomagnetic_level(kp_index: float) -> SpaceWeatherLevel:
        if kp_index >= 7.0:
            return SpaceWeatherLevel.SEVERE_STORM
        if kp_index >= 5.0:
            return SpaceWeatherLevel.STORM
        if kp_index >= 4.0:
            return SpaceWeatherLevel.ACTIVE
        if kp_index >= 3.0:
            return SpaceWeatherLevel.UNSETTLED
        return SpaceWeatherLevel.QUIET
