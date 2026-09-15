# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — NOAA SWPC live space-weather feed
"""Live NOAA SWPC space-weather acquisition.

Fetches the two public products behind the space-weather surface and parses
them into the domain dataclasses. Payload shapes verified at source on
2026-07-17:

- ``planetary_k_index_1m.json`` — a JSON list of objects ascending by
  ``time_tag`` (naive UTC ISO), each carrying the 1-minute ``estimated_kp``.
- ``rtsw/rtsw_wind_1m.json`` — a JSON list of objects descending by
  ``time_tag``; each row carries ``proton_speed`` (km/s), ``proton_density``
  (cm⁻³) and ``proton_temperature`` (K), with nulls where a field dropped out
  of the real-time stream. Rows from several spacecraft are interleaved; on
  2026-09-15 the product held ACE and IMAP rows with ``active: false`` and
  SOLAR1 rows with ``active: true``, and the newest row came from IMAP with a
  proton density 25 times the operational one. Only ``active`` rows are read,
  and the spacecraft is reported.

The feed never fabricates: a transport error, a malformed payload, a
non-finite or non-physical value, or an observation older than the staleness
gate yields ``None`` and the caller decides the fallback. (The older
``products/solar-wind/plasma-7-day.json`` endpoint used elsewhere is gone —
404 at source on 2026-07-17 — which is why this module pins the ``rtsw``
product.)
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from fluctara.spaceweather.observation import KpIndex, SolarWind

KP_URL = "https://services.swpc.noaa.gov/json/planetary_k_index_1m.json"
WIND_URL = "https://services.swpc.noaa.gov/json/rtsw/rtsw_wind_1m.json"

# Both products update on a 1-minute cadence; two hours without a usable row
# means the feed is effectively down and no current measurement exists.
MAX_AGE_S = 2 * 3600.0


@dataclass
class LiveReadings:
    """One validated pair of live observations."""

    kp: KpIndex
    solar_wind: SolarWind


class NoaaSwpcFeed:
    """Fetch, parse, and validate the NOAA SWPC products (never fabricates).

    ``transport`` and ``now`` exist for hermetic tests — a mock transport
    stands in for the network and a fixed clock drives the staleness gate.
    """

    def __init__(
        self,
        timeout_s: float = 4.0,
        transport: httpx.BaseTransport | None = None,
        now: Callable[[], float] = time.time,
    ) -> None:
        """Configure the request timeout, an optional test transport and the clock."""
        self._timeout_s = timeout_s
        self._transport = transport
        self._now = now

    def fetch(self) -> LiveReadings | None:
        """The freshest valid Kp + solar-wind pair, or ``None`` on any failure."""
        try:
            with httpx.Client(timeout=self._timeout_s, transport=self._transport) as client:
                kp_rows = self._get_json(client, KP_URL)
                wind_rows = self._get_json(client, WIND_URL)
        except (httpx.HTTPError, ValueError):
            return None
        kp = self._parse_kp(kp_rows)
        wind = self._parse_wind(wind_rows)
        if kp is None or wind is None:
            return None
        return LiveReadings(kp=kp, solar_wind=wind)

    @staticmethod
    def _get_json(client: httpx.Client, url: str) -> Any:
        response = client.get(url)
        response.raise_for_status()
        return response.json()

    def _parse_kp(self, rows: Any) -> KpIndex | None:
        """The newest usable estimated-Kp row (the product ascends by time)."""
        if not isinstance(rows, list):
            return None
        for row in reversed(rows):
            if not isinstance(row, dict):
                continue
            timestamp = self._parse_time(row.get("time_tag"))
            value = self._parse_float(row.get("estimated_kp"))
            if timestamp is None or value is None:
                continue
            if not 0.0 <= value <= 9.0:
                continue
            if self._now() - timestamp > MAX_AGE_S:
                return None
            return KpIndex(value=value, timestamp=timestamp)
        return None

    def _parse_wind(self, rows: Any) -> SolarWind | None:
        """The newest usable row from the operational spacecraft (the product descends by time)."""
        if not isinstance(rows, list):
            return None
        for row in rows:
            if not isinstance(row, dict) or row.get("active") is not True:
                continue
            spacecraft = row.get("source")
            if not isinstance(spacecraft, str) or not spacecraft:
                continue
            timestamp = self._parse_time(row.get("time_tag"))
            speed = self._parse_float(row.get("proton_speed"))
            density = self._parse_float(row.get("proton_density"))
            temperature = self._parse_float(row.get("proton_temperature"))
            if timestamp is None or speed is None or density is None or temperature is None:
                continue
            # Physical sanity only — wide bounds so genuine extreme events
            # (fast CME wind, dense streams) are not rejected as invalid.
            if not (0.0 < speed < 5000.0 and 0.0 < density < 1000.0 and 0.0 < temperature < 1e8):
                continue
            if self._now() - timestamp > MAX_AGE_S:
                return None
            return SolarWind(
                speed_km_s=speed,
                density_cm3=density,
                temperature_k=temperature,
                timestamp=timestamp,
                spacecraft=spacecraft,
            )
        return None

    @staticmethod
    def _parse_time(value: Any) -> float | None:
        if not isinstance(value, str):
            return None
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.timestamp()

    @staticmethod
    def _parse_float(value: Any) -> float | None:
        # json.loads accepts NaN/Infinity literals, so the finiteness guard is
        # live; bool is an int subclass and must not pass as a reading.
        if not isinstance(value, int | float) or isinstance(value, bool):
            return None
        result = float(value)
        if not math.isfinite(result):
            return None
        return result
