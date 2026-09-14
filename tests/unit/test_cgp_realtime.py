# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test CGP Realtime
"""Tests for the realtime CGP provider.

Covers the lunar phase-name bands, angular separation, datetime normalisation,
every dataclass to_dict, the ephemeris in both its approximate fallback and a
real JPL DE421 excerpt checked against Swiss Ephemeris (with the unmapped-body and
out-of-coverage fallbacks), the NOAA space-weather collector (geomagnetic levels,
float parsing, caching, fetch success and the transport-error fallback),
aspect and fixed-star conjunction calculation, and the provider's realtime
assembly with caching, modulation parameters, space-weather and intensity maths
and the harmony score, plus the module-level singleton and async wrappers.
Network is fully mocked; no real HTTP is performed.
"""

from __future__ import annotations

import asyncio
import importlib
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

import fluctara.cosmic.realtime as rt
from fluctara.cosmic.astrology import Planet, all_positions
from fluctara.cosmic.ephemeris import SpkEphemeris
from fluctara.cosmic.realtime import (
    CelestialBody,
    CelestialPosition,
    CGPRealtimeData,
    CGPRealtimeProvider,
    LunarData,
    RealtimeAspectCalculator,
    SkyfieldCalculator,
    SpaceWeatherCollector,
    SpaceWeatherData,
    SpaceWeatherLevel,
    _angular_separation,
    _normalise_datetime,
    _phase_name,
    get_cgp_modulation,
    get_cgp_provider,
    get_current_cgp_data,
)

# Swiss Ephemeris ships no type information; the oracle is used through ``Any``.
swe: Any = importlib.import_module("swisseph")
_DT = datetime(2026, 3, 21, 12, 0, 0, tzinfo=UTC)


# --- Helpers ---


class TestHelpers:
    def test_phase_name_bands(self) -> None:
        assert _phase_name(0.0) == "new"
        assert _phase_name(350.0) == "new"
        assert _phase_name(45.0) == "waxing_crescent"
        assert _phase_name(90.0) == "first_quarter"
        assert _phase_name(135.0) == "waxing_gibbous"
        assert _phase_name(180.0) == "full"
        assert _phase_name(225.0) == "waning_gibbous"
        assert _phase_name(270.0) == "last_quarter"
        assert _phase_name(315.0) == "waning_crescent"

    def test_angular_separation_wraps(self) -> None:
        assert _angular_separation(10.0, 20.0) == 10.0
        assert _angular_separation(350.0, 10.0) == 20.0  # wrap-around
        assert _angular_separation(0.0, 270.0) == 90.0  # > 180 reflected

    def test_normalise_datetime_naive_gets_utc(self) -> None:
        naive = datetime(2026, 1, 1, 12, 0, 0)
        assert _normalise_datetime(naive).tzinfo == UTC

    def test_normalise_datetime_aware_converts(self) -> None:
        assert _normalise_datetime(_DT).tzinfo == UTC


# --- Dataclasses ---


class TestDataclasses:
    def test_celestial_position_to_dict(self) -> None:
        d = CelestialPosition(body="sun", longitude=120.0, zodiac_sign="leo").to_dict()
        assert d["body"] == "sun"
        assert d["zodiac_sign"] == "leo"

    def test_lunar_data_to_dict_none_dates(self) -> None:
        d = LunarData().to_dict()
        assert d["void_until"] is None
        assert d["next_lunation"] is None

    def test_lunar_data_to_dict_with_dates(self) -> None:
        d = LunarData(void_until=_DT, next_lunation=_DT).to_dict()
        assert d["void_until"] == _DT.isoformat()
        assert d["next_lunation"] == _DT.isoformat()

    def test_space_weather_to_dict(self) -> None:
        d = SpaceWeatherData(kp_index=5.0).to_dict()
        assert d["kp_index"] == 5.0
        assert d["geomagnetic_level"] == "quiet"

    def test_realtime_data_to_dict(self) -> None:
        data = CGPRealtimeData(timestamp=_DT)
        data.positions["sun"] = CelestialPosition(body="sun", longitude=0.0)
        d = data.to_dict()
        assert d["timestamp"] == _DT.isoformat()
        assert "sun" in d["positions"]


# --- Ephemeris: approximate fallback (no JPL file) ---


def _fallback_calc(monkeypatch: pytest.MonkeyPatch) -> SkyfieldCalculator:
    monkeypatch.setattr(rt, "spk_ephemeris", lambda: None)
    return SkyfieldCalculator()


class TestSkyfieldFallback:
    def test_skyfield_active_false_without_bsp(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calc = _fallback_calc(monkeypatch)
        calc.initialize()
        calc.initialize()  # second call keeps the first answer
        assert calc.skyfield_active is False

    def test_get_position_uses_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        pos = _fallback_calc(monkeypatch).get_position(CelestialBody.SUN, _DT)
        assert pos.body == "sun"
        assert pos.longitude == all_positions(_DT)[Planet.SUN].longitude
        assert pos.zodiac_sign != ""

    def test_get_lunar_data_uses_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        lunar = _fallback_calc(monkeypatch).get_lunar_data(_DT)
        assert 0.0 <= lunar.illumination <= 100.0
        assert lunar.phase_name

    def test_fallback_position_all_main_bodies(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calc = _fallback_calc(monkeypatch)
        for body in CGPRealtimeProvider.MAIN_BODIES:
            pos = calc.get_position(body, _DT)
            assert pos.body == body.value


# --- Ephemeris: JPL file (a DE421 excerpt, 2025-12-15 to 2026-04-15) ---

_KERNEL = Path(__file__).resolve().parents[1] / "fixtures" / "ephemeris"
_KERNEL_FILE = _KERNEL / "de421_2025-12-15_2026-04-15.bsp"


def _spk_calc() -> SkyfieldCalculator:
    return SkyfieldCalculator(SpkEphemeris(_KERNEL_FILE))


def _swiss(body: int, moment: datetime) -> tuple[float, ...]:
    hours = moment.hour + moment.minute / 60.0
    jd = swe.julday(moment.year, moment.month, moment.day, hours)
    values, _ = swe.calc_ut(jd, body, swe.FLG_MOSEPH | swe.FLG_SPEED)
    equatorial, _ = swe.calc_ut(jd, body, swe.FLG_MOSEPH | swe.FLG_EQUATORIAL)
    return (*values, equatorial[0], equatorial[1])


class TestSkyfieldActive:
    def test_configured_file_opens_on_first_use(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(rt, "spk_ephemeris", lambda: SpkEphemeris(_KERNEL_FILE))
        calc = SkyfieldCalculator()
        assert calc.skyfield_active is False
        calc.initialize()
        assert calc.skyfield_active is True

    def test_get_position_is_apparent_of_date(self) -> None:
        # Swiss Ephemeris (Moshier) gives apparent places of the true equinox of date.
        pos = _spk_calc().get_position(CelestialBody.MARS, _DT)
        lon, lat, dist, speed, _, _, ra_deg, dec = _swiss(swe.MARS, _DT)
        assert pos.body == "mars"
        assert abs(math.remainder(pos.longitude - lon, 360.0)) < 5.0 / 3600.0
        assert pos.latitude == pytest.approx(lat, abs=5.0 / 3600.0)
        assert pos.distance_au == pytest.approx(dist, rel=1e-5)
        assert pos.longitude_speed == pytest.approx(speed, abs=1e-4)
        assert pos.is_retrograde is (speed < 0.0)
        assert pos.ra * 15.0 == pytest.approx(ra_deg, abs=10.0 / 3600.0)
        assert pos.dec == pytest.approx(dec, abs=10.0 / 3600.0)
        assert pos.zodiac_sign == rt._ZODIAC_SIGNS[int(lon / 30.0)]

    def test_unmapped_body_falls_back(self) -> None:
        # Chiron is not in a JPL planetary file → approximate model even when active.
        pos = _spk_calc().get_position(CelestialBody.CHIRON, _DT)
        assert pos.body == "chiron"
        assert pos.longitude == all_positions(_DT)[Planet.CHIRON].longitude
        assert pos.distance_au == 1.0  # the fallback carries longitude and speed only

    def test_moment_outside_file_falls_back(self) -> None:
        outside = datetime(2027, 1, 1, tzinfo=UTC)
        pos = _spk_calc().get_position(CelestialBody.SUN, outside)
        assert pos.longitude == all_positions(outside)[Planet.SUN].longitude

    def test_get_lunar_data_skyfield_path(self) -> None:
        lunar = _spk_calc().get_lunar_data(_DT)
        moon = _swiss(swe.MOON, _DT)
        sun = _swiss(swe.SUN, _DT)
        expected_phase = (moon[0] - sun[0]) % 360.0
        assert lunar.phase_angle == pytest.approx(expected_phase, abs=10.0 / 3600.0)
        assert lunar.distance_km == pytest.approx(moon[2] * 149597870.7, abs=20.0)
        assert lunar.phase_name == _phase_name(lunar.phase_angle)

    def test_get_lunar_data_outside_file_falls_back(self) -> None:
        outside = datetime(2027, 1, 1, tzinfo=UTC)
        lunar = _spk_calc().get_lunar_data(outside)
        assert lunar.distance_km == 384400.0  # fallback default


# --- Space weather collector ---


class TestGeomagneticLevel:
    def test_levels(self) -> None:
        level = SpaceWeatherCollector._geomagnetic_level
        assert level(8.0) == SpaceWeatherLevel.SEVERE_STORM
        assert level(6.0) == SpaceWeatherLevel.STORM
        assert level(4.5) == SpaceWeatherLevel.ACTIVE
        assert level(3.5) == SpaceWeatherLevel.UNSETTLED
        assert level(1.0) == SpaceWeatherLevel.QUIET


class TestFieldFloat:
    def test_valid(self) -> None:
        assert SpaceWeatherCollector._field_float({"Kp": 5.5}, "Kp") == 5.5

    def test_missing_key(self) -> None:
        assert SpaceWeatherCollector._field_float({"Kp": 5.5}, "ap") is None

    def test_none_value(self) -> None:
        assert SpaceWeatherCollector._field_float({"Kp": None}, "Kp") is None

    def test_non_dict_row(self) -> None:
        assert SpaceWeatherCollector._field_float(["t", "5.0"], "Kp") is None

    def test_string_value(self) -> None:
        assert SpaceWeatherCollector._field_float({"Kp": "5.0"}, "Kp") is None

    def test_bool_value(self) -> None:
        assert SpaceWeatherCollector._field_float({"active": True}, "active") is None

    def test_non_finite(self) -> None:
        assert SpaceWeatherCollector._field_float({"Kp": float("nan")}, "Kp") is None


class TestCache:
    def test_miss_then_hit(self) -> None:
        collector = SpaceWeatherCollector()
        assert collector._cached("k") is None
        collector._cache["k"] = (datetime.now(UTC), {"kp": 3.0})
        assert collector._cached("k") == {"kp": 3.0}

    def test_expired(self) -> None:
        collector = SpaceWeatherCollector()
        collector._cache["k"] = (datetime.now(UTC) - timedelta(hours=1), {"kp": 3.0})
        assert collector._cached("k") is None


def _patch_http(monkeypatch: Any, handler: Any) -> Any:
    async def _get(self: object, url: Any, **_kw: object) -> Any:
        return handler(url)

    monkeypatch.setattr(httpx.AsyncClient, "get", _get)


class _Resp:
    def __init__(self, data: Any) -> None:
        self._data = data

    def raise_for_status(self) -> None:
        return None

    def json(self) -> Any:
        return self._data


class TestSpaceWeatherFetch:
    def test_get_space_weather_from_mocked_fetch(self, monkeypatch: pytest.MonkeyPatch) -> None:
        collector = SpaceWeatherCollector()

        async def _fetch_all() -> Any:
            return (
                {"kp": 6.0, "ap": 30.0},
                {"f10_7": 150.0, "sunspot": 80},
                {"density": 8.0, "speed": 500.0, "bz": -2.0},
            )

        monkeypatch.setattr(collector, "_fetch_all", _fetch_all)
        data = asyncio.run(collector.get_space_weather())
        assert data.kp_index == 6.0
        assert data.geomagnetic_level == SpaceWeatherLevel.STORM
        assert data.schumann_amplitude <= 1.0

    def test_fetch_all_success(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Object-row shapes as verified at source 2026-07-17: K-index ascends,
        # solar-cycle ascends with -1.0 not-yet-observed sentinels, rtsw wind
        # descends with possible null dropouts in the newest rows.
        collector = SpaceWeatherCollector()

        def _handler(url: Any) -> Any:
            if "k-index" in url:
                return _Resp(
                    [
                        {"time_tag": "2026-07-17T09:00:00", "Kp": 3.0, "a_running": 15},
                        {"time_tag": "2026-07-17T12:00:00", "Kp": 5.0, "a_running": 20},
                    ]
                )
            if "solar-cycle" in url:
                return _Resp(
                    [
                        {"time-tag": "2026-05", "ssn": 60.0, "f10.7": 140.0},
                        {"time-tag": "2026-06", "ssn": -1.0, "f10.7": -1.0},
                    ]
                )
            return _Resp(
                [
                    {
                        "time_tag": "2026-07-17T11:50:00",
                        "proton_speed": None,
                        "proton_density": None,
                    },
                    {
                        "time_tag": "2026-07-17T11:49:00",
                        "proton_speed": 450.0,
                        "proton_density": 7.0,
                    },
                ]
            )

        _patch_http(monkeypatch, _handler)
        kp, solar, wind = asyncio.run(collector._fetch_all())
        assert kp["kp"] == 5.0
        assert kp["ap"] == 20.0
        assert solar["f10_7"] == 140.0
        assert solar["sunspot"] == 60.0
        assert wind["speed"] == 450.0
        assert wind["density"] == 7.0

    def test_legacy_list_of_lists_shape_falls_to_defaults(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Regression for the 2026 shape drift: the products used to be
        # list-of-lists and the positional parse silently served kp=2.0 as if
        # live. Under the object-row parse a legacy payload must fall through
        # to the documented defaults, not be misread.
        collector = SpaceWeatherCollector()

        def _handler(url: Any) -> Any:
            return _Resp([["h", "kp", "ap"], ["t", "5.0", "20.0"]])

        _patch_http(monkeypatch, _handler)
        kp, solar, wind = asyncio.run(collector._fetch_all())
        assert kp == {"kp": 2.0, "ap": 10.0}
        assert solar == {"f10_7": 100.0, "sunspot": 50}
        assert wind == {"density": 5.0, "speed": 400.0, "bz": 0.0}

    def test_fetch_uses_cache_second_call(self, monkeypatch: pytest.MonkeyPatch) -> None:
        collector = SpaceWeatherCollector()
        calls = {"n": 0}

        def _handler(url: Any) -> Any:
            calls["n"] += 1
            return _Resp([{"time_tag": "2026-07-17T12:00:00", "Kp": 4.0, "a_running": 15}])

        _patch_http(monkeypatch, _handler)
        first = asyncio.run(_run_fetch_kp(collector))
        second = asyncio.run(_run_fetch_kp(collector))
        assert first == second
        assert calls["n"] == 1  # second served from cache

    def test_fetch_all_transport_error_returns_defaults(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        collector = SpaceWeatherCollector()

        class _BoomClient:
            def __init__(self, **_kw: object) -> None:
                pass

            async def __aenter__(self) -> Any:
                raise RuntimeError("no network")

            async def __aexit__(self, *_a: object) -> Any:
                return None

        monkeypatch.setattr(httpx, "AsyncClient", _BoomClient)
        kp, solar, wind = asyncio.run(collector._fetch_all())
        assert kp == {"kp": 2.0, "ap": 10.0}
        assert wind["speed"] == 400.0

    def test_fetch_kp_http_error_returns_default(self, monkeypatch: pytest.MonkeyPatch) -> None:
        collector = SpaceWeatherCollector()

        def _handler(_url: Any) -> Any:
            raise httpx.HTTPError("boom")

        _patch_http(monkeypatch, _handler)
        result = asyncio.run(_run_fetch_kp(collector))
        assert result == {"kp": 2.0, "ap": 10.0}


async def _run_fetch_kp(collector: Any) -> Any:
    async with httpx.AsyncClient() as client:
        return await collector._fetch_kp_index(client)


async def _run_fetch_solar(collector: Any) -> Any:
    async with httpx.AsyncClient() as client:
        return await collector._fetch_solar_data(client)


async def _run_fetch_wind(collector: Any) -> Any:
    async with httpx.AsyncClient() as client:
        return await collector._fetch_solar_wind(client)


class TestSolarAndWindFetch:
    def test_solar_and_wind_success(self, monkeypatch: pytest.MonkeyPatch) -> None:
        collector = SpaceWeatherCollector()

        def _handler(url: Any) -> Any:
            if "solar-cycle" in url:
                return _Resp([{"time-tag": "2026-06", "ssn": 70.0, "f10.7": 155.0}])
            return _Resp(
                [
                    {
                        "time_tag": "2026-07-17T11:50:00",
                        "proton_speed": 480.0,
                        "proton_density": 6.0,
                    },
                    {
                        "time_tag": "2026-07-17T11:49:00",
                        "proton_speed": -1.0,
                        "proton_density": -1.0,
                    },
                ]
            )

        _patch_http(monkeypatch, _handler)
        solar = asyncio.run(_run_fetch_solar(collector))
        wind = asyncio.run(_run_fetch_wind(collector))
        assert solar["f10_7"] == 155.0
        assert solar["sunspot"] == 70.0
        assert wind["speed"] == 480.0
        assert wind["density"] == 6.0

    def test_solar_sentinel_rows_skipped_to_newest_real(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The monthly product marks not-yet-observed values with -1.0.
        collector = SpaceWeatherCollector()

        def _handler(_url: Any) -> Any:
            return _Resp(
                [
                    {"time-tag": "2026-05", "ssn": 61.0, "f10.7": 141.0},
                    {"time-tag": "2026-06", "ssn": -1.0, "f10.7": -1.0},
                ]
            )

        _patch_http(monkeypatch, _handler)
        solar = asyncio.run(_run_fetch_solar(collector))
        assert solar == {"f10_7": 141.0, "sunspot": 61.0}

    def test_wind_all_invalid_returns_default(self, monkeypatch: pytest.MonkeyPatch) -> None:
        collector = SpaceWeatherCollector()

        def _handler(_url: Any) -> Any:
            return _Resp(
                [{"time_tag": "2026-07-17T11:50:00", "proton_speed": -1.0, "proton_density": -1.0}]
            )

        _patch_http(monkeypatch, _handler)
        wind = asyncio.run(_run_fetch_wind(collector))
        assert wind == {"density": 5.0, "speed": 400.0, "bz": 0.0}


# --- Aspects and stars ---


class TestAspects:
    def _positions(self) -> Any:
        return {
            "sun": CelestialPosition(body="sun", longitude=0.0, longitude_speed=1.0),
            "moon": CelestialPosition(body="moon", longitude=120.0, longitude_speed=13.0),
            "mars": CelestialPosition(body="mars", longitude=90.0, longitude_speed=0.5),
        }

    def test_major_aspects(self) -> None:
        aspects = RealtimeAspectCalculator().calculate_aspects(self._positions())
        names = {a["aspect"] for a in aspects}
        assert "trine" in names  # sun-moon 120°
        assert "square" in names  # sun-mars 90°

    def test_minor_aspects_included(self) -> None:
        # moon-mars are 30° apart (semi-sextile, a minor aspect).
        aspects = RealtimeAspectCalculator().calculate_aspects(
            self._positions(), include_minor=True
        )
        assert any(a["nature"] == "minor" for a in aspects)

    def test_star_conjunction(self) -> None:
        # Sirius sits at 104.082° of the J2000 equinox and 104.45° of the 2026 equinox.
        positions = {"venus": CelestialPosition(body="venus", longitude=104.45)}
        conj = RealtimeAspectCalculator().check_star_conjunctions(positions, _DT, orb=0.05)
        sirius = next(c for c in conj if c["star"] == "sirius")
        assert sirius["star_longitude"] == pytest.approx(104.45, abs=0.01)
        at_j2000 = datetime(2000, 1, 1, 12, tzinfo=UTC)
        assert RealtimeAspectCalculator().check_star_conjunctions(positions, at_j2000, 0.05) == []

    def test_no_star_conjunction_when_far(self) -> None:
        positions = {"venus": CelestialPosition(body="venus", longitude=10.0)}
        assert RealtimeAspectCalculator().check_star_conjunctions(positions, _DT) == []


# --- Provider ---


def _provider_with_mocked_sw(monkeypatch: Any, kp: float = 3.0) -> CGPRealtimeProvider:
    provider = CGPRealtimeProvider()

    async def _sw() -> Any:
        return SpaceWeatherData(kp_index=kp, geomagnetic_level=SpaceWeatherLevel.QUIET)

    monkeypatch.setattr(provider.space_weather, "get_space_weather", _sw)
    return provider


class TestProvider:
    def test_realtime_data_assembled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        provider = _provider_with_mocked_sw(monkeypatch)
        data = asyncio.run(provider.get_realtime_data(_DT))
        assert isinstance(data, CGPRealtimeData)
        assert len(data.positions) == len(CGPRealtimeProvider.MAIN_BODIES)

    def test_realtime_data_caches_without_dt(self, monkeypatch: pytest.MonkeyPatch) -> None:
        provider = _provider_with_mocked_sw(monkeypatch)
        first = asyncio.run(provider.get_realtime_data())
        second = asyncio.run(provider.get_realtime_data())
        assert second is first

    def test_force_refresh_bypasses_cache(self, monkeypatch: pytest.MonkeyPatch) -> None:
        provider = _provider_with_mocked_sw(monkeypatch)
        first = asyncio.run(provider.get_realtime_data())
        second = asyncio.run(provider.get_realtime_data(force_refresh=True))
        assert second is not first

    def test_modulation_params(self, monkeypatch: pytest.MonkeyPatch) -> None:
        provider = _provider_with_mocked_sw(monkeypatch)
        params = asyncio.run(provider.get_cgp_modulation_params(_DT))
        assert "lunar_phase" in params
        assert "cgp_intensity" in params
        assert "harmony_score" in params

    def test_sw_modulation_bands(self) -> None:
        high = CGPRealtimeProvider._calculate_sw_modulation(SpaceWeatherData(kp_index=7.0))
        low = CGPRealtimeProvider._calculate_sw_modulation(SpaceWeatherData(kp_index=1.0))
        mid = CGPRealtimeProvider._calculate_sw_modulation(SpaceWeatherData(kp_index=3.0))
        assert high > 1.0
        assert low == 0.9
        assert mid == 1.0

    def test_cgp_intensity_with_and_without_stars(self) -> None:
        data = CGPRealtimeData()
        data.current_aspects = [{"nature": "major"}]
        without = CGPRealtimeProvider._calculate_cgp_intensity(data, 0.6, 1.0)
        data.active_stars = [{"star": "sirius"}]
        with_stars = CGPRealtimeProvider._calculate_cgp_intensity(data, 0.6, 1.0)
        assert without > 0.0
        assert with_stars > 0.0

    def test_harmony_score_harmonic(self) -> None:
        aspects = [{"aspect_type": "trine", "strength": 0.8}]
        assert CGPRealtimeProvider._harmony_score(aspects) == 1.0

    def test_harmony_score_tense(self) -> None:
        aspects = [{"aspect_type": "square", "strength": 0.8}]
        assert CGPRealtimeProvider._harmony_score(aspects) == 0.0

    def test_harmony_score_no_aspects(self) -> None:
        assert CGPRealtimeProvider._harmony_score([]) == 0.5


# --- Module-level singleton and wrappers ---


class TestModuleLevel:
    def test_provider_singleton(self) -> None:
        rt._provider_instance = None
        first = get_cgp_provider()
        second = get_cgp_provider()
        assert first is second

    def test_get_current_cgp_data(self, monkeypatch: pytest.MonkeyPatch) -> None:
        provider = _provider_with_mocked_sw(monkeypatch)
        monkeypatch.setattr(rt, "_provider_instance", provider)
        data = asyncio.run(get_current_cgp_data())
        assert "timestamp" in data
        assert "space_weather" in data

    def test_get_cgp_modulation(self, monkeypatch: pytest.MonkeyPatch) -> None:
        provider = _provider_with_mocked_sw(monkeypatch)
        monkeypatch.setattr(rt, "_provider_instance", provider)
        params = asyncio.run(get_cgp_modulation())
        assert "cgp_intensity" in params


# --- Additional fetch and edge coverage ---


class TestFetchEdges:
    def test_solar_and_wind_use_cache(self, monkeypatch: pytest.MonkeyPatch) -> None:
        collector = SpaceWeatherCollector()
        calls = {"solar": 0, "wind": 0}

        def _handler(url: Any) -> Any:
            if "solar-cycle" in url:
                calls["solar"] += 1
                return _Resp([{"time-tag": "2026-06", "ssn": 60.0, "f10.7": 140.0}])
            calls["wind"] += 1
            return _Resp(
                [{"time_tag": "2026-07-17T11:50:00", "proton_speed": 470.0, "proton_density": 6.0}]
            )

        _patch_http(monkeypatch, _handler)
        asyncio.run(_run_fetch_solar(collector))
        asyncio.run(_run_fetch_solar(collector))
        asyncio.run(_run_fetch_wind(collector))
        asyncio.run(_run_fetch_wind(collector))
        assert calls["solar"] == 1
        assert calls["wind"] == 1

    def test_non_list_responses_return_defaults(self, monkeypatch: pytest.MonkeyPatch) -> None:
        collector = SpaceWeatherCollector()

        def _handler(_url: Any) -> Any:
            return _Resp({"not": "a list"})

        _patch_http(monkeypatch, _handler)
        assert asyncio.run(_run_fetch_kp(collector)) == {"kp": 2.0, "ap": 10.0}
        assert asyncio.run(_run_fetch_solar(collector)) == {"f10_7": 100.0, "sunspot": 50}
        assert asyncio.run(_run_fetch_wind(collector)) == {
            "density": 5.0,
            "speed": 400.0,
            "bz": 0.0,
        }

    def test_solar_and_wind_http_errors_return_defaults(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        collector = SpaceWeatherCollector()

        def _handler(_url: Any) -> Any:
            raise httpx.HTTPError("boom")

        _patch_http(monkeypatch, _handler)
        assert asyncio.run(_run_fetch_solar(collector)) == {"f10_7": 100.0, "sunspot": 50}
        assert asyncio.run(_run_fetch_wind(collector)) == {
            "density": 5.0,
            "speed": 400.0,
            "bz": 0.0,
        }

    def test_harmony_score_neutral_aspect_is_half(self) -> None:
        # quincunx is neither harmonic nor tense → no harmony/tension accrued.
        aspects = [{"aspect_type": "quincunx", "strength": 0.5}]
        assert CGPRealtimeProvider._harmony_score(aspects) == 0.5

    def test_fallback_position_north_node(self, monkeypatch: pytest.MonkeyPatch) -> None:
        pos = _fallback_calc(monkeypatch).get_position(CelestialBody.NORTH_NODE, _DT)
        assert pos.body == "north_node"
