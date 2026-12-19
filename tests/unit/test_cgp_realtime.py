# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test CGP Realtime
"""Exercise realtime ephemerides, aspects, snapshot assembly and modulation.

The JPL DE421 excerpt is checked against Swiss Ephemeris. Collector and weather
serialization contracts live in test_cgp_realtime_weather.
"""

from __future__ import annotations

import asyncio
import importlib
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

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
    SpaceWeatherData,
    SpaceWeatherLevel,
    _angular_separation,
    _normalise_datetime,
    _phase_name,
    get_cgp_modulation,
    get_cgp_provider,
    get_current_cgp_data,
)
from fluctara.spaceweather.provider import (
    FEED_FAILED,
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
        none = CGPRealtimeProvider._calculate_sw_modulation(SpaceWeatherData())
        assert high > 1.0
        assert low == 0.9
        assert mid == 1.0
        assert none == 1.0

    def test_modulation_without_space_weather_is_neutral_and_says_so(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Without space weather the modulation is neutral and says so; nothing is invented."""
        provider = CGPRealtimeProvider()

        async def _sw() -> SpaceWeatherData:
            """Return space weather with no measurement."""
            return SpaceWeatherData(unavailable={"kp": FEED_FAILED})

        monkeypatch.setattr(provider.space_weather, "get_space_weather", _sw)
        params = asyncio.run(provider.get_cgp_modulation_params(_DT))
        assert params["space_weather_status"] == "unavailable"
        assert (params["kp_index"], params["geomagnetic_level"]) == (None, None)
        assert params["space_weather_modulation"] == params["binaural_multiplier"] == 1.0
        assert (params["schumann_frequency"], params["schumann_modulation"]) == (None, None)
        data = asyncio.run(provider.get_realtime_data(_DT))
        assert data.data_freshness["space_weather"] is None
        measured = _provider_with_mocked_sw(monkeypatch, kp=6.0)
        storm = asyncio.run(measured.get_cgp_modulation_params(_DT))
        assert storm["geomagnetic_level"] == "quiet" and storm["space_weather_modulation"] > 1.0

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
    def test_harmony_score_neutral_aspect_is_half(self) -> None:
        # quincunx is neither harmonic nor tense → no harmony/tension accrued.
        aspects = [{"aspect_type": "quincunx", "strength": 0.5}]
        assert CGPRealtimeProvider._harmony_score(aspects) == 0.5

    def test_fallback_position_north_node(self, monkeypatch: pytest.MonkeyPatch) -> None:
        pos = _fallback_calc(monkeypatch).get_position(CelestialBody.NORTH_NODE, _DT)
        assert pos.body == "north_node"
