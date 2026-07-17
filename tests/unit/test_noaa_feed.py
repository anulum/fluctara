# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — NOAA SWPC Feed Tests
"""Acquisition contract for the live NOAA SWPC feed.

Hermetic (``httpx.MockTransport`` + a fixed clock) pins on
``spaceweather.noaa_feed``: the freshest valid row wins, and every failure
mode — transport error, HTTP error, malformed payload, null/non-finite/
non-physical/boolean values, malformed timestamps, staleness — yields ``None``
rather than a fabricated reading. Row fixtures mirror the payload shapes
verified at source on 2026-07-17 (K-index ascends by time, solar wind
descends).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from fluctara.spaceweather.noaa_feed import (
    KP_URL,
    MAX_AGE_S,
    WIND_URL,
    NoaaSwpcFeed,
)

_NOW = datetime(2026, 7, 17, 12, 0, tzinfo=UTC).timestamp()


def _epoch(tag: str) -> float:
    return datetime.fromisoformat(tag).replace(tzinfo=UTC).timestamp()


# Shapes captured from the live products on 2026-07-17 (truncated).
_KP_ROWS: list[dict[str, Any]] = [
    {"time_tag": "2026-07-17T11:49:00", "kp_index": 1, "estimated_kp": 1.0, "kp": "1P"},
    {"time_tag": "2026-07-17T11:50:00", "kp_index": 1, "estimated_kp": 1.33, "kp": "1P"},
    {"time_tag": "2026-07-17T11:51:00", "kp_index": 1, "estimated_kp": 0.67, "kp": "1M"},
]

_WIND_ROWS: list[dict[str, Any]] = [
    {
        "time_tag": "2026-07-17T11:50:00",
        "active": True,
        "source": "SOLAR1",
        "proton_speed": 371.4,
        "proton_temperature": 84529,
        "proton_density": 2.52,
        "overall_quality": 0,
    },
    {
        "time_tag": "2026-07-17T11:49:00",
        "active": True,
        "source": "SOLAR1",
        "proton_speed": 372.1,
        "proton_temperature": 85100,
        "proton_density": 2.61,
        "overall_quality": 0,
    },
]


def _transport(
    kp: Any = None, wind: Any = None, kp_response: httpx.Response | None = None
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == KP_URL:
            if kp_response is not None:
                return kp_response
            return httpx.Response(200, json=kp if kp is not None else _KP_ROWS)
        assert str(request.url) == WIND_URL
        return httpx.Response(200, json=wind if wind is not None else _WIND_ROWS)

    return httpx.MockTransport(handler)


def _feed(transport: httpx.MockTransport, now: float = _NOW) -> NoaaSwpcFeed:
    return NoaaSwpcFeed(transport=transport, now=lambda: now)


class TestHappyPath:
    def test_fetch_returns_newest_readings(self) -> None:
        readings = _feed(_transport()).fetch()
        assert readings is not None
        # K-index product ascends: the newest row is the LAST one.
        assert readings.kp.value == 0.67
        assert readings.kp.timestamp == _epoch("2026-07-17T11:51:00")
        # Solar-wind product descends: the newest row is the FIRST one.
        assert readings.solar_wind.speed_km_s == 371.4
        assert readings.solar_wind.density_cm3 == 2.52
        assert readings.solar_wind.temperature_k == 84529.0
        assert readings.solar_wind.timestamp == _epoch("2026-07-17T11:50:00")


class TestTransportFailures:
    def test_connect_error_returns_none(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("network down", request=request)

        assert _feed(httpx.MockTransport(handler)).fetch() is None

    def test_http_500_returns_none(self) -> None:
        assert _feed(_transport(kp_response=httpx.Response(500))).fetch() is None

    def test_malformed_json_returns_none(self) -> None:
        assert (
            _feed(_transport(kp_response=httpx.Response(200, content=b"not json"))).fetch() is None
        )

    def test_one_product_failing_fails_the_pair(self) -> None:
        # Kp parses fine but the wind list yields nothing usable.
        assert _feed(_transport(wind=[])).fetch() is None
        assert _feed(_transport(kp=[])).fetch() is None


class TestKpParsing:
    def test_payload_not_a_list_returns_none(self) -> None:
        assert _feed(_transport(kp={"unexpected": "object"})).fetch() is None

    def test_null_and_non_dict_rows_fall_back_to_older(self) -> None:
        rows = [
            *_KP_ROWS[:2],
            "not a dict",
            {"time_tag": "2026-07-17T11:51:00", "estimated_kp": None},
        ]
        readings = _feed(_transport(kp=rows)).fetch()
        assert readings is not None
        assert readings.kp.value == 1.33

    def test_out_of_range_and_string_and_bool_rejected(self) -> None:
        rows = [
            *_KP_ROWS[:1],
            {"time_tag": "2026-07-17T11:50:00", "estimated_kp": 12.0},
            {"time_tag": "2026-07-17T11:51:00", "estimated_kp": "3.5"},
            {"time_tag": "2026-07-17T11:52:00", "estimated_kp": True},
        ]
        readings = _feed(_transport(kp=rows)).fetch()
        assert readings is not None
        assert readings.kp.value == 1.0

    def test_nan_rejected(self) -> None:
        # A literal NaN as it would arrive on the wire — stdlib json parses the
        # non-compliant literal to float("nan"), so the finiteness guard is the
        # only thing standing between it and a snapshot.
        content = (
            b'[{"time_tag": "2026-07-17T11:49:00", "estimated_kp": 1.0},'
            b' {"time_tag": "2026-07-17T11:51:00", "estimated_kp": NaN}]'
        )
        response = httpx.Response(
            200, content=content, headers={"Content-Type": "application/json"}
        )
        readings = _feed(_transport(kp_response=response)).fetch()
        assert readings is not None
        assert readings.kp.value == 1.0

    def test_malformed_time_tag_skipped(self) -> None:
        rows = [*_KP_ROWS[:1], {"time_tag": "yesterday-ish", "estimated_kp": 4.0}]
        readings = _feed(_transport(kp=rows)).fetch()
        assert readings is not None
        assert readings.kp.value == 1.0

    def test_missing_time_tag_skipped(self) -> None:
        rows = [*_KP_ROWS[:1], {"estimated_kp": 4.0}]
        readings = _feed(_transport(kp=rows)).fetch()
        assert readings is not None
        assert readings.kp.value == 1.0

    def test_timezone_aware_time_tag_accepted(self) -> None:
        # The products currently emit naive UTC; an explicit offset must parse
        # identically rather than being double-shifted or rejected.
        rows = [{"time_tag": "2026-07-17T11:51:00+00:00", "estimated_kp": 2.0}]
        readings = _feed(_transport(kp=rows)).fetch()
        assert readings is not None
        assert readings.kp.value == 2.0
        assert readings.kp.timestamp == _epoch("2026-07-17T11:51:00")

    def test_stale_newest_row_returns_none(self) -> None:
        # The newest usable observation is beyond the staleness gate — degrade,
        # do not serve hours-old data as current.
        late = _NOW + MAX_AGE_S + 60.0
        assert _feed(_transport(), now=late).fetch() is None


class TestWindParsing:
    def test_payload_not_a_list_returns_none(self) -> None:
        assert _feed(_transport(wind={"unexpected": 1})).fetch() is None

    def test_null_fields_fall_back_to_next_row(self) -> None:
        rows = [
            {
                "time_tag": "2026-07-17T11:51:00",
                "proton_speed": None,
                "proton_density": None,
                "proton_temperature": None,
            },
            *_WIND_ROWS,
        ]
        readings = _feed(_transport(wind=rows)).fetch()
        assert readings is not None
        assert readings.solar_wind.speed_km_s == 371.4

    def test_non_physical_values_skipped(self) -> None:
        rows = [
            {
                "time_tag": "2026-07-17T11:52:00",
                "proton_speed": -50.0,
                "proton_density": 2.0,
                "proton_temperature": 80000,
            },
            {
                "time_tag": "2026-07-17T11:51:00",
                "proton_speed": 400.0,
                "proton_density": 0.0,
                "proton_temperature": 80000,
            },
            *_WIND_ROWS,
        ]
        readings = _feed(_transport(wind=rows)).fetch()
        assert readings is not None
        assert readings.solar_wind.speed_km_s == 371.4

    def test_non_dict_rows_skipped(self) -> None:
        readings = _feed(_transport(wind=[["array", "row"], *_WIND_ROWS])).fetch()
        assert readings is not None
        assert readings.solar_wind.speed_km_s == 371.4

    def test_stale_newest_row_returns_none(self) -> None:
        stale_only = [
            {
                "time_tag": "2026-07-17T08:00:00",
                "proton_speed": 400.0,
                "proton_density": 3.0,
                "proton_temperature": 90000,
            }
        ]
        assert _feed(_transport(wind=stale_only)).fetch() is None
