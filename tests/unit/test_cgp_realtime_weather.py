# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Realtime space weather tests
"""Check measured and unavailable weather through the public realtime imports.

Exercise observations, timestamps, cache expiry, malformed rows and transport
failures with fixed clocks and offline NOAA responses.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from fluctara.cosmic.realtime import (
    SOLAR_CYCLE_FAILED,
    SPACE_WEATHER_NOT_MEASURED,
    SpaceWeatherCollector,
    SpaceWeatherData,
    SpaceWeatherLevel,
)
from fluctara.spaceweather.noaa_feed import KP_URL, WIND_URL, NoaaSwpcFeed
from fluctara.spaceweather.observation import KpIndex, SolarWind, SpaceWeatherObservation
from fluctara.spaceweather.provider import (
    FEED_DISABLED,
    FEED_FAILED,
    SpaceWeatherProvider,
    install_shared_provider,
)


class TestWeatherSnapshot:
    """Check the public wire representation of weather values."""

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
