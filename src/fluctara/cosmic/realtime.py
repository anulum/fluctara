# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGP realtime provider
"""Realtime CGP provider ported from the standalone Babylon integration.

The provider has three tiers:
- A JPL development ephemeris through Skyfield when a local SPK file is configured.
- The approximate ephemeris of :mod:`fluctara.cosmic.ephemeris` (pure Python or the Rust engine)
  as deterministic fallback.
- Measured NOAA SWPC space weather, or an explicit absence with its age; nothing is defaulted
  or modelled (see :class:`SpaceWeatherData`).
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

from fluctara.cosmic.astrology import Planet, all_positions, aspect_is_applying
from fluctara.cosmic.ephemeris import (
    SPK_BODIES,
    Observation,
    SpkEphemeris,
    julian_day_ut,
    precession_in_longitude_deg,
    range_error,
    spk_ephemeris,
)
from fluctara.spaceweather.observation import NOT_MEASURED, SpaceWeatherObservation
from fluctara.spaceweather.provider import FEED_DISABLED, live_feed_enabled, shared_provider


class CelestialBody(StrEnum):
    """Bodies the realtime provider can place; each value is also an astrology ``Planet``."""

    SUN = "sun"
    MOON = "moon"
    MERCURY = "mercury"
    VENUS = "venus"
    MARS = "mars"
    JUPITER = "jupiter"
    SATURN = "saturn"
    URANUS = "uranus"
    NEPTUNE = "neptune"
    PLUTO = "pluto"
    CHIRON = "chiron"
    NORTH_NODE = "north_node"


class FixedStar(StrEnum):
    """Fixed stars and reference points checked for conjunctions with the bodies."""

    SIRIUS = "sirius"
    REGULUS = "regulus"
    SPICA = "spica"
    ALDEBARAN = "aldebaran"
    ANTARES = "antares"
    BETELGEUSE = "betelgeuse"
    RIGEL = "rigel"
    VEGA = "vega"
    ARCTURUS = "arcturus"
    POLARIS = "polaris"
    ALGOL = "algol"
    PLEIADES = "pleiades"
    GALACTIC_CENTER = "galactic_center"


class SpaceWeatherLevel(StrEnum):
    """Geomagnetic activity band derived from the planetary Kp index."""

    QUIET = "quiet"
    UNSETTLED = "unsettled"
    ACTIVE = "active"
    STORM = "storm"
    SEVERE_STORM = "severe_storm"


@dataclass
class CelestialPosition:
    """Place of one body.

    Without a JPL file only longitude, speed and sign are computed; latitude, distance and the
    equatorial coordinates then keep their defaults.
    """

    body: str
    longitude: float
    latitude: float = 0.0
    distance_au: float = 1.0
    ra: float = 0.0
    dec: float = 0.0
    longitude_speed: float = 0.0
    is_retrograde: bool = False
    zodiac_sign: str = ""
    zodiac_degree: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready dictionary of every field."""
        return {
            "body": self.body,
            "longitude": self.longitude,
            "latitude": self.latitude,
            "distance_au": self.distance_au,
            "ra": self.ra,
            "dec": self.dec,
            "longitude_speed": self.longitude_speed,
            "is_retrograde": self.is_retrograde,
            "zodiac_sign": self.zodiac_sign,
            "zodiac_degree": self.zodiac_degree,
        }


@dataclass
class LunarData:
    """Lunar phase: Moon–Sun elongation in longitude, percent illuminated and distance."""

    phase_angle: float = 0.0
    phase_name: str = "new"
    illumination: float = 0.0
    distance_km: float = 384400.0
    is_void_of_course: bool = False
    void_until: datetime | None = None
    next_lunation: datetime | None = None
    lunar_day: int = 1

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready dictionary of every field."""
        return {
            "phase_angle": self.phase_angle,
            "phase_name": self.phase_name,
            "illumination": self.illumination,
            "distance_km": self.distance_km,
            "is_void_of_course": self.is_void_of_course,
            "void_until": self.void_until.isoformat() if self.void_until else None,
            "next_lunation": self.next_lunation.isoformat() if self.next_lunation else None,
            "lunar_day": self.lunar_day,
        }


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


@dataclass
class CGPRealtimeData:
    """One realtime snapshot: positions, lunar phase, space weather, aspects and star contacts."""

    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    positions: dict[str, CelestialPosition] = field(default_factory=dict)
    lunar: LunarData = field(default_factory=LunarData)
    space_weather: SpaceWeatherData = field(default_factory=SpaceWeatherData)
    active_stars: list[dict[str, Any]] = field(default_factory=list)
    current_aspects: list[dict[str, Any]] = field(default_factory=list)
    data_freshness: dict[str, float | None] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready dictionary of every field."""
        return {
            "timestamp": self.timestamp.isoformat(),
            "positions": {name: pos.to_dict() for name, pos in self.positions.items()},
            "lunar": self.lunar.to_dict(),
            "space_weather": self.space_weather.to_dict(),
            "active_stars": self.active_stars,
            "current_aspects": self.current_aspects,
            "data_freshness": self.data_freshness,
        }


# Ecliptic longitudes referred to the J2000 equinox (degrees), computed with Skyfield from SIMBAD
# ICRS positions with proper motion (queried 2026-09-14); the Pleiades are placed at Alcyone and
# the galactic centre at Sgr A*. :meth:`RealtimeAspectCalculator.check_star_conjunctions`
# precesses them to the moment of the positions.
FIXED_STARS_ECLIPTIC: dict[FixedStar, float] = {
    FixedStar.SIRIUS: 104.082,
    FixedStar.REGULUS: 149.829,
    FixedStar.SPICA: 203.841,
    FixedStar.ALDEBARAN: 69.789,
    FixedStar.ANTARES: 249.762,
    FixedStar.BETELGEUSE: 88.755,
    FixedStar.RIGEL: 76.830,
    FixedStar.VEGA: 285.316,
    FixedStar.ARCTURUS: 204.234,
    FixedStar.POLARIS: 88.568,
    FixedStar.ALGOL: 56.168,
    FixedStar.PLEIADES: 59.992,
    FixedStar.GALACTIC_CENTER: 266.852,
}

_AU_KM = 149597870.7

_ZODIAC_SIGNS = [
    "aries",
    "taurus",
    "gemini",
    "cancer",
    "leo",
    "virgo",
    "libra",
    "scorpio",
    "sagittarius",
    "capricorn",
    "aquarius",
    "pisces",
]


def _normalise_datetime(dt: datetime) -> datetime:
    return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)


def _phase_name(phase_angle: float) -> str:
    if phase_angle < 22.5 or phase_angle >= 337.5:
        return "new"
    if phase_angle < 67.5:
        return "waxing_crescent"
    if phase_angle < 112.5:
        return "first_quarter"
    if phase_angle < 157.5:
        return "waxing_gibbous"
    if phase_angle < 202.5:
        return "full"
    if phase_angle < 247.5:
        return "waning_gibbous"
    if phase_angle < 292.5:
        return "last_quarter"
    return "waning_crescent"


def _angular_separation(lon_a: float, lon_b: float) -> float:
    diff = abs(lon_a - lon_b) % 360.0
    return diff if diff <= 180.0 else 360.0 - diff


class SkyfieldCalculator:
    """Body positions for the realtime provider.

    With a JPL ephemeris configured (see :mod:`fluctara.cosmic.ephemeris`), the Sun, Moon and
    planets are apparent geocentric places of the true equinox of date, with ecliptic latitude,
    distance and apparent right ascension and declination. Bodies the file does not serve
    (Chiron, the lunar node), moments outside its coverage, and deployments without the file fall
    back to :func:`fluctara.cosmic.astrology.all_positions`, which carries longitude and speed
    only.
    """

    def __init__(self, ephemeris: SpkEphemeris | None = None) -> None:
        """Use ``ephemeris`` when given; otherwise open the configured file on first use."""
        self._ephemeris = ephemeris
        self._initialized = ephemeris is not None

    @property
    def skyfield_active(self) -> bool:
        """Whether a JPL ephemeris is open and serving positions."""
        return self._ephemeris is not None

    def initialize(self) -> None:
        """Open the configured JPL ephemeris once; a missing file leaves the fallback active."""
        if not self._initialized:
            self._ephemeris = spk_ephemeris()
            self._initialized = True

    def _observe(self, body: str, dt: datetime) -> Observation | None:
        """JPL place of ``body`` at ``dt``, or ``None`` when the file cannot answer."""
        self.initialize()
        if self._ephemeris is None or body not in SPK_BODIES:
            return None
        try:
            return self._ephemeris.observation(body, julian_day_ut(dt))
        except range_error():
            return None

    def get_position(self, body: CelestialBody, dt: datetime) -> CelestialPosition:
        """Place of ``body`` at ``dt`` from the best available source."""
        observed = self._observe(body.value, dt)
        if observed is None:
            return self._fallback_position(body, dt)
        return CelestialPosition(
            body=body.value,
            longitude=observed.longitude,
            latitude=observed.latitude,
            distance_au=observed.distance_au,
            ra=observed.ra_hours,
            dec=observed.dec_deg,
            longitude_speed=observed.speed,
            is_retrograde=observed.speed < 0.0,
            zodiac_sign=_ZODIAC_SIGNS[int(observed.longitude / 30.0) % 12],
            zodiac_degree=observed.longitude % 30.0,
        )

    def get_lunar_data(self, dt: datetime) -> LunarData:
        """Lunar phase at ``dt``; the phase angle is the Moon–Sun elongation in longitude."""
        moon = self._observe("moon", dt)
        sun = self._observe("sun", dt)
        if moon is None or sun is None:
            return self._fallback_lunar_data(dt)
        phase_angle = (moon.longitude - sun.longitude) % 360.0
        illumination = (1.0 - math.cos(math.radians(phase_angle))) * 50.0
        return LunarData(
            phase_angle=phase_angle,
            phase_name=_phase_name(phase_angle),
            illumination=illumination,
            distance_km=moon.distance_au * _AU_KM,
            lunar_day=int(phase_angle / 12.2) + 1,
        )

    def _fallback_position(self, body: CelestialBody, dt: datetime) -> CelestialPosition:
        """Longitude and speed of ``body`` from the chart ephemeris.

        Every :class:`CelestialBody` names a :class:`Planet` (a unit test holds the two enums
        together), so the lookup cannot miss.
        """
        position = all_positions(dt)[Planet(body.value)]
        return CelestialPosition(
            body=body.value,
            longitude=position.longitude,
            longitude_speed=position.speed,
            is_retrograde=position.retrograde,
            zodiac_sign=position.sign.value,
            zodiac_degree=position.degree_in_sign,
        )

    def _fallback_lunar_data(self, dt: datetime) -> LunarData:
        """Lunar phase from the chart ephemeris; the distance keeps its mean default."""
        positions = all_positions(dt)
        sun_lon = positions[Planet.SUN].longitude
        moon_lon = positions[Planet.MOON].longitude
        phase_angle = (moon_lon - sun_lon) % 360.0
        illumination = (1.0 - math.cos(math.radians(phase_angle))) * 50.0
        return LunarData(
            phase_angle=phase_angle,
            phase_name=_phase_name(phase_angle),
            illumination=illumination,
            lunar_day=int(phase_angle / 12.2) + 1,
        )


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


class RealtimeAspectCalculator:
    """Aspects between realtime positions and their conjunctions with fixed stars."""

    ASPECTS: dict[str, tuple[float, float, str]] = {
        "conjunction": (0.0, 8.0, "major"),
        "sextile": (60.0, 6.0, "major"),
        "square": (90.0, 8.0, "major"),
        "trine": (120.0, 8.0, "major"),
        "opposition": (180.0, 8.0, "major"),
        "quincunx": (150.0, 3.0, "minor"),
        "semi-sextile": (30.0, 2.0, "minor"),
        "semi-square": (45.0, 2.0, "minor"),
        "sesquiquadrate": (135.0, 2.0, "minor"),
        "quintile": (72.0, 2.0, "minor"),
        "bi-quintile": (144.0, 2.0, "minor"),
    }

    def calculate_aspects(
        self,
        positions: dict[str, CelestialPosition],
        include_minor: bool = False,
    ) -> list[dict[str, Any]]:
        """Every aspect within orb between pairs of ``positions``; minor ones on request."""
        aspects: list[dict[str, Any]] = []
        bodies = list(positions)
        for index, body1 in enumerate(bodies):
            for body2 in bodies[index + 1 :]:
                pos1 = positions[body1]
                pos2 = positions[body2]
                separation = _angular_separation(pos1.longitude, pos2.longitude)
                for aspect_name, (angle, orb, nature) in self.ASPECTS.items():
                    if nature == "minor" and not include_minor:
                        continue
                    deviation = abs(separation - angle)
                    if deviation <= orb:
                        applying = aspect_is_applying(
                            pos1.longitude,
                            pos1.longitude_speed,
                            pos2.longitude,
                            pos2.longitude_speed,
                            angle,
                        )
                        aspects.append(
                            {
                                "planet1": body1,
                                "planet2": body2,
                                "aspect": aspect_name,
                                "aspect_type": aspect_name,
                                "angle": angle,
                                "orb": round(deviation, 2),
                                "applying": applying,
                                "nature": nature,
                                "strength": round(1.0 - deviation / orb, 2),
                            }
                        )
        return aspects

    def check_star_conjunctions(
        self,
        positions: dict[str, CelestialPosition],
        moment: datetime,
        orb: float = 2.0,
    ) -> list[dict[str, Any]]:
        """Bodies within ``orb`` degrees of a fixed star, stars precessed to ``moment``."""
        precession = precession_in_longitude_deg(julian_day_ut(moment))
        conjunctions: list[dict[str, Any]] = []
        for body_name, position in positions.items():
            for star, j2000_longitude in FIXED_STARS_ECLIPTIC.items():
                star_lon = (j2000_longitude + precession) % 360.0
                separation = _angular_separation(position.longitude, star_lon)
                if separation <= orb:
                    conjunctions.append(
                        {
                            "planet": body_name,
                            "star": star.value,
                            "orb": round(separation, 2),
                            "planet_longitude": position.longitude,
                            "star_longitude": star_lon,
                        }
                    )
        return conjunctions


class CGPRealtimeProvider:
    """Realtime CGP data provider used by CosmicInfluence modulation."""

    MAIN_BODIES = (
        CelestialBody.SUN,
        CelestialBody.MOON,
        CelestialBody.MERCURY,
        CelestialBody.VENUS,
        CelestialBody.MARS,
        CelestialBody.JUPITER,
        CelestialBody.SATURN,
        CelestialBody.URANUS,
        CelestialBody.NEPTUNE,
        CelestialBody.PLUTO,
    )

    def __init__(self) -> None:
        self.calculator = SkyfieldCalculator()
        self.space_weather = SpaceWeatherCollector()
        self.aspect_calc = RealtimeAspectCalculator()
        self._last_update: datetime | None = None
        self._cached_data: CGPRealtimeData | None = None
        self._update_interval = 60.0

    async def get_realtime_data(
        self,
        dt: datetime | None = None,
        force_refresh: bool = False,
    ) -> CGPRealtimeData:
        """Snapshot at ``dt``, or the current one cached for a minute when ``dt`` is omitted."""
        now = datetime.now(UTC)
        target_dt = _normalise_datetime(dt or now)
        if (
            dt is None
            and not force_refresh
            and self._cached_data is not None
            and self._last_update is not None
            and (now - self._last_update).total_seconds() < self._update_interval
        ):
            return self._cached_data

        data = CGPRealtimeData(timestamp=target_dt)
        for body in self.MAIN_BODIES:
            data.positions[body.value] = self.calculator.get_position(body, target_dt)
        data.lunar = self.calculator.get_lunar_data(target_dt)
        data.space_weather = await self.space_weather.get_space_weather()
        data.current_aspects = self.aspect_calc.calculate_aspects(data.positions)
        data.active_stars = self.aspect_calc.check_star_conjunctions(data.positions, target_dt)
        # Positions and the lunar state are computed for target_dt; space weather is as old as
        # its newest measurement, or unknown without one.
        freshness: dict[str, float | None] = {
            "positions": 0.0,
            "lunar": 0.0,
            "space_weather": data.space_weather.kp_age_s,
        }
        data.data_freshness = freshness

        if dt is None:
            self._cached_data = data
            self._last_update = now
        return data

    async def get_cgp_modulation_params(self, dt: datetime | None = None) -> dict[str, Any]:
        """Speculative audio modulation parameters derived from the snapshot at ``dt``.

        The multipliers are an exploratory mapping from sky and space-weather state to carrier
        and beat scaling; no physiological effect of that mapping has been shown. Without a
        measured Kp the space-weather multiplier is neutral (1.0) and ``space_weather_status``
        says so; the Schumann resonance is not measured, so it modulates nothing.
        """
        data = await self.get_realtime_data(dt)
        lunar_modulation = 0.5 + data.lunar.illumination / 200.0
        space_weather_modulation = self._calculate_sw_modulation(data.space_weather)
        cgp_intensity = self._calculate_cgp_intensity(
            data, lunar_modulation, space_weather_modulation
        )
        harmony_score = self._harmony_score(data.current_aspects)
        return {
            "timestamp": data.timestamp.isoformat(),
            "lunar_phase": data.lunar.phase_name,
            "lunar_illumination": data.lunar.illumination,
            "lunar_modulation": lunar_modulation,
            "lunar_envelope": max(0.0, min(1.0, data.lunar.illumination / 100.0)),
            "space_weather_status": data.space_weather.status,
            "geomagnetic_level": (
                None
                if data.space_weather.geomagnetic_level is None
                else data.space_weather.geomagnetic_level.value
            ),
            "kp_index": data.space_weather.kp_index,
            "space_weather_modulation": space_weather_modulation,
            "schumann_frequency": None,
            "schumann_modulation": None,
            "major_aspects_count": len(
                [aspect for aspect in data.current_aspects if aspect["nature"] == "major"]
            ),
            "active_star_conjunctions": len(data.active_stars),
            "retrograde_planets": [
                body for body, position in data.positions.items() if position.is_retrograde
            ],
            "cgp_intensity": cgp_intensity,
            "carrier_multiplier": cgp_intensity,
            "binaural_multiplier": space_weather_modulation,
            "harmony_score": harmony_score,
        }

    @staticmethod
    def _calculate_sw_modulation(space_weather: SpaceWeatherData) -> float:
        """Beat multiplier from the measured Kp; neutral (1.0) when there is no measurement."""
        kp = space_weather.kp_index
        if kp is None:
            return 1.0
        if kp > 5.0:
            return float(min(1.5, 1.2 + (kp - 5.0) * 0.1))
        if kp < 2.0:
            return 0.9
        return 1.0

    @staticmethod
    def _calculate_cgp_intensity(
        data: CGPRealtimeData,
        lunar_modulation: float,
        space_weather_modulation: float,
    ) -> float:
        factors = [
            lunar_modulation,
            space_weather_modulation,
            1.0 + len(data.current_aspects) * 0.02,
        ]
        if data.active_stars:
            factors.append(1.1)
        product = 1.0
        for factor in factors:
            product *= factor
        return float(product ** (1.0 / len(factors)))

    @staticmethod
    def _harmony_score(aspects: list[dict[str, Any]]) -> float:
        harmonic = {"trine", "sextile", "conjunction"}
        tense = {"square", "opposition"}
        harmony = 0.0
        tension = 0.0
        for aspect in aspects:
            aspect_type = str(aspect.get("aspect_type") or aspect.get("aspect") or "")
            strength = float(aspect.get("strength", 0.0))
            if aspect_type in harmonic:
                harmony += strength
            elif aspect_type in tense:
                tension += strength
        total = harmony + tension
        return 0.5 if total <= 0.0 else max(0.0, min(1.0, harmony / total))


_provider_instance: CGPRealtimeProvider | None = None


def get_cgp_provider() -> CGPRealtimeProvider:
    """The process-wide realtime provider, created on first use."""
    global _provider_instance
    if _provider_instance is None:
        _provider_instance = CGPRealtimeProvider()
    return _provider_instance


async def get_current_cgp_data() -> dict[str, Any]:
    """The current realtime snapshot as a JSON-ready dictionary."""
    return (await get_cgp_provider().get_realtime_data()).to_dict()


async def get_cgp_modulation() -> dict[str, Any]:
    """The current speculative modulation parameters."""
    return await get_cgp_provider().get_cgp_modulation_params()
