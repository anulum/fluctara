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
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

import fluctara.cosmic.realtime as rt
from fluctara.cosmic.astrology import Planet, all_positions
from fluctara.cosmic.ephemeris import SpkEphemeris
from fluctara.cosmic.realtime import (
    SOLAR_CYCLE_FAILED,
    SPACE_WEATHER_NOT_MEASURED,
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
from fluctara.spaceweather.noaa_feed import KP_URL, WIND_URL, NoaaSwpcFeed
from fluctara.spaceweather.observation import KpIndex, SolarWind, SpaceWeatherObservation
from fluctara.spaceweather.provider import (
    FEED_DISABLED,
    FEED_FAILED,
    SpaceWeatherProvider,
    install_shared_provider,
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
        """Measured values pass through; unmeasured quantities are null with their reason."""
        d = SpaceWeatherData(kp_index=5.0, geomagnetic_level=SpaceWeatherLevel.STORM).to_dict()
        assert (d["status"], d["kp_index"], d["geomagnetic_level"]) == ("available", 5.0, "storm")
        assert d["schumann_frequency"] is None and d["imf_bz"] is None and d["ap_index"] is None
        assert set(SPACE_WEATHER_NOT_MEASURED) <= set(d["not_measured"])
        assert "schumann_resonance" in d["not_measured"]
        empty = SpaceWeatherData().to_dict()
        assert (empty["status"], empty["kp_index"], empty["geomagnetic_level"]) == (
            "unavailable",
            None,
            None,
        )
        partial = SpaceWeatherData(kp_index=2.0, unavailable={"solar_cycle": "x"})
        assert partial.status == "partial"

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


_NOW = 1_789_000_000.0
_SOLAR_URL = "https://services.swpc.noaa.gov/json/solar-cycle/observed-solar-cycle-indices.json"


def _noaa_time(epoch: float) -> str:
    """A NOAA ``time_tag`` (naive UTC ISO) for ``epoch``."""
    return datetime.fromtimestamp(epoch, UTC).replace(tzinfo=None).isoformat()


def _transport(status: int = 200, wind: list[dict[str, Any]] | None = None) -> httpx.MockTransport:
    """A real HTTP transport serving the three NOAA products, or ``status`` for every request."""
    kp_rows = [{"time_tag": _noaa_time(_NOW - 60), "estimated_kp": 5.33}]
    wind_rows = wind or [
        {
            "time_tag": _noaa_time(_NOW - 30),
            "active": True,
            "source": "SOLAR1",
            "proton_speed": 610.0,
            "proton_density": 4.5,
            "proton_temperature": 120000.0,
        }
    ]
    solar_rows = [
        {"time-tag": "2026-10", "ssn": 112.0, "f10.7": 151.0},
        {"time-tag": "2026-11", "ssn": -1.0, "f10.7": -1.0},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        """Serve each NOAA product, or ``status`` for every request."""
        if status != 200:
            return httpx.Response(status)
        url = str(request.url)
        if url == KP_URL:
            return httpx.Response(200, json=kp_rows)
        if url == WIND_URL:
            return httpx.Response(200, json=wind_rows)
        assert url == _SOLAR_URL
        return httpx.Response(200, json=solar_rows)

    return httpx.MockTransport(handler)


def _collector(
    transport: httpx.MockTransport, clock: list[float] | None = None
) -> SpaceWeatherCollector:
    """A collector reading NOAA through ``transport`` with the live feed path and a fixed clock."""
    times = clock if clock is not None else [_NOW]
    feed = NoaaSwpcFeed(transport=transport, now=lambda: times[0])
    return SpaceWeatherCollector(
        provider=SpaceWeatherProvider(feed=feed), transport=transport, now=lambda: times[0]
    )


class _Sequence:
    """A provider returning the given observations in turn."""

    def __init__(self, *observations: SpaceWeatherObservation) -> None:
        self._observations = list(observations)

    def get_observation(self) -> SpaceWeatherObservation:
        """Return the next observation."""
        return self._observations.pop(0)


def _measured(kp: float = 3.0, at: float = _NOW - 60) -> SpaceWeatherObservation:
    """A measured observation with Kp ``kp`` observed at ``at``."""
    return SpaceWeatherObservation(
        "noaa_swpc", KpIndex(kp, at), SolarWind(450.0, 5.0, 1e5, at + 10, "SOLAR1")
    )


class TestSpaceWeatherCollector:
    """Measured values from NOAA, or an explicit absence; never a default."""

    def test_measured_values_with_their_age(self) -> None:
        """A full NOAA answer gives every measured value with its observation time and age."""
        data = asyncio.run(_collector(_transport()).get_space_weather())
        assert (data.status, data.kp_index, data.geomagnetic_level) == (
            "available",
            5.33,
            SpaceWeatherLevel.STORM,
        )
        assert data.kp_age_s == 60.0 and data.kp_observed_at == _iso_of(_NOW - 60)
        assert (data.solar_wind_speed, data.solar_wind_density) == (610.0, 4.5)
        assert (data.solar_wind_spacecraft, data.solar_wind_age_s) == ("SOLAR1", 30.0)
        assert (data.solar_flux_f10_7, data.sunspot_number, data.solar_cycle_month) == (
            151.0,
            112.0,
            "2026-10",
        )
        assert data.unavailable == {} and data.last_observed == {}

    def test_a_503_from_noaa_is_unavailable_not_defaults(self) -> None:
        """Every NOAA product answering 503 gives an unavailable state with reasons, no values."""
        data = asyncio.run(_collector(_transport(status=503)).get_space_weather())
        assert data.status == "unavailable"
        assert data.unavailable == {
            "kp": FEED_FAILED,
            "solar_wind": FEED_FAILED,
            "solar_cycle": SOLAR_CYCLE_FAILED,
        }
        d = data.to_dict()
        for key in ("kp_index", "solar_flux_f10_7", "sunspot_number", "solar_wind_speed"):
            assert d[key] is None, key
        for key in ("solar_wind_density", "imf_bz", "schumann_frequency", "geomagnetic_level"):
            assert d[key] is None, key

    def test_inactive_spacecraft_rows_are_skipped(self) -> None:
        """Rows NOAA marks inactive are skipped for the operational spacecraft's row."""
        wind = [
            {
                "time_tag": _noaa_time(_NOW - 10),
                "active": False,
                "source": "IMAP",
                "proton_speed": 380.0,
                "proton_density": 112.0,
                "proton_temperature": 90000.0,
            },
            {
                "time_tag": _noaa_time(_NOW - 20),
                "active": True,
                "source": "SOLAR1",
                "proton_speed": 520.0,
                "proton_density": 4.4,
                "proton_temperature": 110000.0,
            },
        ]
        data = asyncio.run(_collector(_transport(wind=wind)).get_space_weather())
        assert (data.solar_wind_spacecraft, data.solar_wind_density) == ("SOLAR1", 4.4)
        assert data.solar_wind_age_s == 20.0

    def test_a_failure_reports_the_age_of_the_last_measurement(self) -> None:
        """After a failure the last measurement's time and age are reported, not its values."""
        clock = [_NOW]
        collector = SpaceWeatherCollector(
            provider=_Sequence(_measured(), SpaceWeatherObservation.unavailable(FEED_FAILED)),
            transport=_transport(status=503),
            now=lambda: clock[0],
        )
        first = asyncio.run(collector.get_space_weather())
        assert first.kp_index == 3.0 and first.last_observed == {}
        clock[0] = _NOW + 600
        second = asyncio.run(collector.get_space_weather())
        assert second.kp_index is None and second.status == "unavailable"
        assert second.last_observed["kp"] == {"observed_at": _iso_of(_NOW - 60), "age_s": 660.0}
        assert second.last_observed["solar_wind"]["age_s"] == 650.0
        assert "solar_cycle" not in second.last_observed

    def test_the_disabled_feed_reads_nothing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """With the live feed off and no transport, nothing is read and the reason says so."""
        monkeypatch.delenv("FLUCTARA_SPACEWEATHER_LIVE", raising=False)
        requested: list[str] = []

        async def _get(_self: httpx.AsyncClient, url: str, **_kw: Any) -> httpx.Response:
            requested.append(url)
            raise httpx.ConnectError("no network in tests")

        monkeypatch.setattr(httpx.AsyncClient, "get", _get)
        collector = SpaceWeatherCollector(provider=SpaceWeatherProvider(feed=None))
        data = asyncio.run(collector.get_space_weather())
        assert requested == []
        assert data.unavailable == {
            "kp": FEED_DISABLED,
            "solar_wind": FEED_DISABLED,
            "solar_cycle": FEED_DISABLED,
        }

    def test_the_shared_provider_is_the_default(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Without an injected provider the collector reads the shared one."""
        monkeypatch.delenv("FLUCTARA_SPACEWEATHER_LIVE", raising=False)
        install_shared_provider(SpaceWeatherProvider(feed=None))
        try:
            data = asyncio.run(SpaceWeatherCollector().get_space_weather())
        finally:
            install_shared_provider(None)
        assert data.unavailable["kp"] == FEED_DISABLED

    def test_an_observation_without_a_reason_still_says_why(self) -> None:
        """An observation without a reason is still reported as unavailable with one."""
        empty = SpaceWeatherObservation("unavailable", None, None)
        data = asyncio.run(
            SpaceWeatherCollector(
                provider=_Sequence(empty), transport=_transport(status=503)
            ).get_space_weather()
        )
        assert data.unavailable["kp"] == "No fresh measurement."


class TestSolarCycle:
    """The monthly F10.7 and sunspot product."""

    def _rows(self, rows: Any, counter: list[int] | None = None) -> httpx.MockTransport:
        """A transport answering every request with ``rows``, counting requests in ``counter``."""

        def handler(_request: httpx.Request) -> httpx.Response:
            """Answer with ``rows`` and count the request."""
            if counter is not None:
                counter[0] += 1
            return httpx.Response(200, json=rows)

        return httpx.MockTransport(handler)

    def _solar(self, collector: SpaceWeatherCollector) -> tuple[dict[str, Any] | None, str]:
        """Run the solar-cycle read once."""
        return asyncio.run(collector._solar_cycle())

    def test_sentinel_and_malformed_rows_are_skipped_to_the_newest_real(self) -> None:
        """Sentinel, month-less and non-object rows are skipped to the newest observed month."""
        rows = [
            {"time-tag": "2026-08", "ssn": 99.0, "f10.7": 140.0},
            {"time-tag": "2026-09", "ssn": 101.0, "f10.7": 148.0},
            {"ssn": 105.0, "f10.7": 150.0},
            ["2026-10", 1.0, 2.0],
            {"time-tag": "2026-11", "ssn": -1.0, "f10.7": -1.0},
        ]
        collector = SpaceWeatherCollector(provider=_Sequence(), transport=self._rows(rows))
        assert self._solar(collector) == (
            {"f10_7": 148.0, "sunspot": 101.0, "month": "2026-09"},
            "",
        )

    def test_non_list_or_empty_payloads_fail(self) -> None:
        """A non-list, empty or all-sentinel payload is a failure, not a default."""
        for payload in (
            {"not": "a list"},
            [],
            [{"time-tag": "2026-11", "ssn": -1.0, "f10.7": 0.0}],
        ):
            collector = SpaceWeatherCollector(provider=_Sequence(), transport=self._rows(payload))
            assert self._solar(collector) == (None, SOLAR_CYCLE_FAILED)

    def test_a_non_json_body_fails(self) -> None:
        """A body that is not JSON is a failure."""
        transport = httpx.MockTransport(lambda _r: httpx.Response(200, text="<html>"))
        collector = SpaceWeatherCollector(provider=_Sequence(), transport=transport)
        assert self._solar(collector) == (None, SOLAR_CYCLE_FAILED)

    def test_a_success_is_cached_then_expires(self) -> None:
        """A success is served from the cache for 15 minutes and then read again."""
        counter = [0]
        clock = [_NOW]
        rows = [{"time-tag": "2026-10", "ssn": 112.0, "f10.7": 151.0}]
        collector = SpaceWeatherCollector(
            provider=_Sequence(), transport=self._rows(rows, counter), now=lambda: clock[0]
        )
        self._solar(collector)
        self._solar(collector)
        assert counter[0] == 1
        clock[0] = _NOW + 901
        self._solar(collector)
        assert counter[0] == 2

    def test_the_live_feed_flag_enables_the_network_path(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """With the live feed on, the real NOAA URL is requested and a connection error fails."""
        monkeypatch.setenv("FLUCTARA_SPACEWEATHER_LIVE", "1")
        seen: list[str] = []

        async def _get(_self: httpx.AsyncClient, url: str, **_kw: Any) -> httpx.Response:
            seen.append(url)
            raise httpx.ConnectError("offline")

        monkeypatch.setattr(httpx.AsyncClient, "get", _get)
        collector = SpaceWeatherCollector(provider=_Sequence())
        assert self._solar(collector) == (None, SOLAR_CYCLE_FAILED)
        assert seen == [_SOLAR_URL]


def _iso_of(epoch: float) -> str:
    """UTC ISO text of ``epoch``, as the collector writes it."""
    return datetime.fromtimestamp(epoch, UTC).isoformat()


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
