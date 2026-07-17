# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGP realtime provider
"""Realtime CGP provider ported from the standalone Babylon integration.

The provider has three tiers:
- Skyfield/JPL ephemeris when the optional package and a local BSP file are available.
- The existing Fluctara Meeus/Rust ephemeris as deterministic fallback.
- NOAA SWPC space-weather data with bounded deterministic Schumann estimates.
"""

from __future__ import annotations

import importlib
import math
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any

import httpx

from fluctara.cosmic.astrology import Planet, all_positions


class CelestialBody(StrEnum):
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
    QUIET = "quiet"
    UNSETTLED = "unsettled"
    ACTIVE = "active"
    STORM = "storm"
    SEVERE_STORM = "severe_storm"


@dataclass
class CelestialPosition:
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
    phase_angle: float = 0.0
    phase_name: str = "new"
    illumination: float = 0.0
    distance_km: float = 384400.0
    is_void_of_course: bool = False
    void_until: datetime | None = None
    next_lunation: datetime | None = None
    lunar_day: int = 1

    def to_dict(self) -> dict[str, Any]:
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


@dataclass
class SpaceWeatherData:
    kp_index: float = 2.0
    ap_index: float = 10.0
    dst_index: float = 0.0
    geomagnetic_level: SpaceWeatherLevel = SpaceWeatherLevel.QUIET
    solar_flux_f10_7: float = 100.0
    sunspot_number: int = 50
    solar_wind_speed: float = 400.0
    solar_wind_density: float = 5.0
    imf_bz: float = 0.0
    proton_flux: float = 0.1
    electron_flux: float = 1.0
    xray_flux: str = "A"
    schumann_frequency: float = 7.83
    schumann_amplitude: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "kp_index": self.kp_index,
            "ap_index": self.ap_index,
            "dst_index": self.dst_index,
            "geomagnetic_level": self.geomagnetic_level.value,
            "solar_flux_f10_7": self.solar_flux_f10_7,
            "sunspot_number": self.sunspot_number,
            "solar_wind_speed": self.solar_wind_speed,
            "solar_wind_density": self.solar_wind_density,
            "imf_bz": self.imf_bz,
            "proton_flux": self.proton_flux,
            "electron_flux": self.electron_flux,
            "xray_flux": self.xray_flux,
            "schumann_frequency": self.schumann_frequency,
            "schumann_amplitude": self.schumann_amplitude,
        }


@dataclass
class CGPRealtimeData:
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    positions: dict[str, CelestialPosition] = field(default_factory=dict)
    lunar: LunarData = field(default_factory=LunarData)
    space_weather: SpaceWeatherData = field(default_factory=SpaceWeatherData)
    active_stars: list[dict[str, Any]] = field(default_factory=list)
    current_aspects: list[dict[str, Any]] = field(default_factory=list)
    data_freshness: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp.isoformat(),
            "positions": {name: pos.to_dict() for name, pos in self.positions.items()},
            "lunar": self.lunar.to_dict(),
            "space_weather": self.space_weather.to_dict(),
            "active_stars": self.active_stars,
            "current_aspects": self.current_aspects,
            "data_freshness": self.data_freshness,
        }


FIXED_STARS_ECLIPTIC: dict[FixedStar, float] = {
    FixedStar.SIRIUS: 104.0,
    FixedStar.REGULUS: 149.8,
    FixedStar.SPICA: 203.8,
    FixedStar.ALDEBARAN: 69.8,
    FixedStar.ANTARES: 249.8,
    FixedStar.BETELGEUSE: 88.8,
    FixedStar.RIGEL: 78.4,
    FixedStar.VEGA: 285.3,
    FixedStar.ARCTURUS: 204.1,
    FixedStar.POLARIS: 88.0,
    FixedStar.ALGOL: 56.2,
    FixedStar.PLEIADES: 60.0,
    FixedStar.GALACTIC_CENTER: 266.5,
}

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
    """Skyfield-backed ephemeris with deterministic Fluctara fallback."""

    def __init__(self, cache_dir: str | None = None) -> None:
        cache_root = cache_dir or os.getenv("FLUCTARA_SKYFIELD_CACHE") or "~/.cgp_ephemeris"
        self.cache_dir = Path(cache_root).expanduser()
        self._load: Any | None = None
        self._timescale: Any | None = None
        self._ephemeris: Any | None = None
        self._earth: Any | None = None
        self._initialized = False
        self._skyfield_available = False

    @property
    def skyfield_active(self) -> bool:
        return self._initialized and self._skyfield_available

    def initialize(self) -> None:
        if self._initialized:
            return
        try:
            api = importlib.import_module("skyfield.api")
            self._load = api.load
            self._timescale = self._load.timescale()
            ephemeris_path = Path(
                os.getenv("FLUCTARA_SKYFIELD_EPHEMERIS", str(self.cache_dir / "de421.bsp"))
            ).expanduser()
            if (
                not ephemeris_path.exists()
                and os.getenv("FLUCTARA_ENABLE_SKYFIELD_DOWNLOAD") != "1"
            ):
                self._initialized = True
                return
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            self._ephemeris = self._load(
                str(ephemeris_path) if ephemeris_path.exists() else "de421.bsp"
            )
            self._earth = self._ephemeris["earth"]
            self._skyfield_available = True
        except Exception:
            self._skyfield_available = False
        finally:
            self._initialized = True

    def get_position(self, body: CelestialBody, dt: datetime) -> CelestialPosition:
        self.initialize()
        if not self.skyfield_active:
            return self._fallback_position(body, dt)

        body_map = {
            CelestialBody.SUN: "sun",
            CelestialBody.MOON: "moon",
            CelestialBody.MERCURY: "mercury",
            CelestialBody.VENUS: "venus",
            CelestialBody.MARS: "mars",
            CelestialBody.JUPITER: "jupiter barycenter",
            CelestialBody.SATURN: "saturn barycenter",
            CelestialBody.URANUS: "uranus barycenter",
            CelestialBody.NEPTUNE: "neptune barycenter",
            CelestialBody.PLUTO: "pluto barycenter",
        }
        target = body_map.get(body)
        if target is None:
            return self._fallback_position(body, dt)

        try:
            assert self._timescale is not None
            assert self._ephemeris is not None
            assert self._earth is not None
            t = self._timescale.from_datetime(_normalise_datetime(dt))
            planet = self._ephemeris[target]
            astrometric = self._earth.at(t).observe(planet)
            lat_ecl, lon_ecl, distance = astrometric.ecliptic_latlon()
            ra, dec, _ = astrometric.radec()
            t_next = self._timescale.from_datetime(_normalise_datetime(dt + timedelta(days=1)))
            astrometric_next = self._earth.at(t_next).observe(planet)
            _, lon_next, _ = astrometric_next.ecliptic_latlon()
            speed = (float(lon_next.degrees) - float(lon_ecl.degrees)) % 360.0
            if speed > 180.0:
                speed -= 360.0
            longitude = float(lon_ecl.degrees) % 360.0
            return CelestialPosition(
                body=body.value,
                longitude=longitude,
                latitude=float(lat_ecl.degrees),
                distance_au=float(distance.au),
                ra=float(ra.hours),
                dec=float(dec.degrees),
                longitude_speed=speed,
                is_retrograde=speed < 0.0,
                zodiac_sign=_ZODIAC_SIGNS[int(longitude / 30.0) % 12],
                zodiac_degree=longitude % 30.0,
            )
        except Exception:
            return self._fallback_position(body, dt)

    def get_lunar_data(self, dt: datetime) -> LunarData:
        self.initialize()
        if self.skyfield_active:
            try:
                assert self._timescale is not None
                assert self._ephemeris is not None
                assert self._earth is not None
                t = self._timescale.from_datetime(_normalise_datetime(dt))
                moon = self._ephemeris["moon"]
                sun = self._ephemeris["sun"]
                moon_obs = self._earth.at(t).observe(moon)
                _, _, distance = moon_obs.ecliptic_latlon()
                sun_lon = self._earth.at(t).observe(sun).ecliptic_latlon()[1].degrees
                moon_lon = moon_obs.ecliptic_latlon()[1].degrees
                phase_angle = (float(moon_lon) - float(sun_lon)) % 360.0
                illumination = (1.0 - math.cos(math.radians(phase_angle))) * 50.0
                return LunarData(
                    phase_angle=phase_angle,
                    phase_name=_phase_name(phase_angle),
                    illumination=illumination,
                    distance_km=float(distance.km),
                    lunar_day=int(phase_angle / 12.2) + 1,
                )
            except Exception:
                pass
        return self._fallback_lunar_data(dt)

    def _fallback_position(self, body: CelestialBody, dt: datetime) -> CelestialPosition:
        try:
            planet = Planet(body.value)
        except ValueError:
            return CelestialPosition(body=body.value, longitude=0.0, zodiac_sign="aries")
        position = all_positions(dt)[planet]
        return CelestialPosition(
            body=body.value,
            longitude=position.longitude,
            longitude_speed=position.speed,
            is_retrograde=position.retrograde,
            zodiac_sign=position.sign.value,
            zodiac_degree=position.degree_in_sign,
        )

    def _fallback_lunar_data(self, dt: datetime) -> LunarData:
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


class SpaceWeatherCollector:
    """NOAA SWPC collector used by the CGP/Babylon modulation path.

    Payload shapes verified at source 2026-07-17: every product is a JSON list
    of OBJECT rows now (the historical list-of-lists shape is gone), the
    solar-cycle indices moved from ``/products/`` to ``/json/``, and the
    ``plasma-7-day`` product was retired in favour of the real-time
    ``rtsw/rtsw_wind_1m`` feed. On any failure the collector keeps its
    documented contract — bounded defaults, so CGP modulation never fails —
    but the parse and the endpoints must be real for a success to be real.
    """

    SWPC_BASE = "https://services.swpc.noaa.gov/products"
    SWPC_JSON_BASE = "https://services.swpc.noaa.gov/json"

    def __init__(self, timeout_s: float = 4.0) -> None:
        self.timeout_s = timeout_s
        self._cache: dict[str, tuple[datetime, dict[str, Any]]] = {}
        self._cache_ttl = 900.0

    async def get_space_weather(self) -> SpaceWeatherData:
        kp_payload, solar_payload, wind_payload = await self._fetch_all()
        data = SpaceWeatherData(
            kp_index=float(kp_payload.get("kp", 2.0)),
            ap_index=float(kp_payload.get("ap", 10.0)),
            solar_flux_f10_7=float(solar_payload.get("f10_7", 100.0)),
            sunspot_number=int(float(solar_payload.get("sunspot", 50))),
            solar_wind_speed=float(wind_payload.get("speed", 400.0)),
            solar_wind_density=float(wind_payload.get("density", 5.0)),
            imf_bz=float(wind_payload.get("bz", 0.0)),
        )
        data.geomagnetic_level = self._geomagnetic_level(data.kp_index)
        hour = datetime.now(UTC).hour + datetime.now(UTC).minute / 60.0
        diurnal = 0.02 * math.sin(2.0 * math.pi * hour / 24.0)
        data.schumann_frequency = round(7.83 + 0.01 * data.kp_index + diurnal, 3)
        data.schumann_amplitude = round(max(0.1, 1.0 - 0.05 * data.kp_index), 3)
        return data

    async def _fetch_all(self) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        try:
            async with httpx.AsyncClient(timeout=self.timeout_s) as client:
                return (
                    await self._fetch_kp_index(client),
                    await self._fetch_solar_data(client),
                    await self._fetch_solar_wind(client),
                )
        except Exception:
            return (
                {"kp": 2.0, "ap": 10.0},
                {"f10_7": 100.0, "sunspot": 50},
                {
                    "density": 5.0,
                    "speed": 400.0,
                    "bz": 0.0,
                },
            )

    async def _fetch_kp_index(self, client: httpx.AsyncClient) -> dict[str, Any]:
        cache_key = "kp_index"
        cached = self._cached(cache_key)
        if cached is not None:
            return cached
        try:
            response = await client.get(f"{self.SWPC_BASE}/noaa-planetary-k-index.json")
            response.raise_for_status()
            rows = response.json()
            if isinstance(rows, list):
                # Object rows ascending by time_tag — the newest usable is last.
                for row in reversed(rows):
                    kp = self._field_float(row, "Kp")
                    ap = self._field_float(row, "a_running")
                    if kp is None or ap is None or not 0.0 <= kp <= 9.0 or ap < 0.0:
                        continue
                    result = {"kp": kp, "ap": ap}
                    self._cache[cache_key] = (datetime.now(UTC), result)
                    return result
        except Exception:
            pass
        return {"kp": 2.0, "ap": 10.0}

    async def _fetch_solar_data(self, client: httpx.AsyncClient) -> dict[str, Any]:
        cache_key = "solar_data"
        cached = self._cached(cache_key)
        if cached is not None:
            return cached
        try:
            response = await client.get(
                f"{self.SWPC_JSON_BASE}/solar-cycle/observed-solar-cycle-indices.json"
            )
            response.raise_for_status()
            rows = response.json()
            if isinstance(rows, list):
                # Monthly object rows ascending by "time-tag"; -1.0 marks a
                # not-yet-observed value, so scan back to the newest real pair.
                for row in reversed(rows):
                    f10_7 = self._field_float(row, "f10.7")
                    sunspot = self._field_float(row, "ssn")
                    if f10_7 is None or sunspot is None or f10_7 <= 0.0 or sunspot < 0.0:
                        continue
                    result = {"f10_7": f10_7, "sunspot": sunspot}
                    self._cache[cache_key] = (datetime.now(UTC), result)
                    return result
        except Exception:
            pass
        return {"f10_7": 100.0, "sunspot": 50}

    async def _fetch_solar_wind(self, client: httpx.AsyncClient) -> dict[str, Any]:
        cache_key = "solar_wind"
        cached = self._cached(cache_key)
        if cached is not None:
            return cached
        try:
            response = await client.get(f"{self.SWPC_JSON_BASE}/rtsw/rtsw_wind_1m.json")
            response.raise_for_status()
            rows = response.json()
            if isinstance(rows, list):
                # Object rows descending by time_tag — the newest usable is
                # first. Bz lives in the separate rtsw_mag product; it stays at
                # the neutral default here, exactly as before.
                for row in rows:
                    density = self._field_float(row, "proton_density")
                    speed = self._field_float(row, "proton_speed")
                    if density is None or speed is None or density <= 0.0 or speed <= 0.0:
                        continue
                    result = {"density": density, "speed": speed, "bz": 0.0}
                    self._cache[cache_key] = (datetime.now(UTC), result)
                    return result
        except Exception:
            pass
        return {"density": 5.0, "speed": 400.0, "bz": 0.0}

    def _cached(self, key: str) -> dict[str, Any] | None:
        entry = self._cache.get(key)
        if entry is None:
            return None
        timestamp, payload = entry
        if (datetime.now(UTC) - timestamp).total_seconds() <= self._cache_ttl:
            return payload
        return None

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
                        relative_speed = pos1.longitude_speed - pos2.longitude_speed
                        applying = relative_speed * (pos2.longitude - pos1.longitude) > 0.0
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
        orb: float = 2.0,
    ) -> list[dict[str, Any]]:
        conjunctions: list[dict[str, Any]] = []
        for body_name, position in positions.items():
            for star, star_lon in FIXED_STARS_ECLIPTIC.items():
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
        data.active_stars = self.aspect_calc.check_star_conjunctions(data.positions)
        data.data_freshness = {"positions": 0.0, "space_weather": 0.0, "lunar": 0.0}

        if dt is None:
            self._cached_data = data
            self._last_update = now
        return data

    async def get_cgp_modulation_params(self, dt: datetime | None = None) -> dict[str, Any]:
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
            "geomagnetic_level": data.space_weather.geomagnetic_level.value,
            "kp_index": data.space_weather.kp_index,
            "space_weather_modulation": space_weather_modulation,
            "schumann_frequency": data.space_weather.schumann_frequency,
            "schumann_modulation": data.space_weather.schumann_frequency / 7.83,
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
        if space_weather.kp_index > 5.0:
            return float(min(1.5, 1.2 + (space_weather.kp_index - 5.0) * 0.1))
        if space_weather.kp_index < 2.0:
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
    global _provider_instance
    if _provider_instance is None:
        _provider_instance = CGPRealtimeProvider()
    return _provider_instance


async def get_current_cgp_data() -> dict[str, Any]:
    return (await get_cgp_provider().get_realtime_data()).to_dict()


async def get_cgp_modulation() -> dict[str, Any]:
    return await get_cgp_provider().get_cgp_modulation_params()
