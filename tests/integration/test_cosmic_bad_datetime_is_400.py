# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Bad Datetime Is 400
"""An impossible birth/transit moment is a 400, never an unhandled 500.

The cosmic chart routes bound ``month`` to 1–12 and ``day`` to 1–31 with
Pydantic, but those bounds cannot reject a day that does not exist in the given
month (31 February) nor an out-of-range or non-finite ``hour`` (``hour`` has no
bound). Each such value reaches ``datetime(...)`` in ``_birth_moment`` and used
to raise ``ValueError``/``OverflowError`` unhandled, surfacing as a 500. The
handler now answers a clean 400 with a descriptive detail, and every valid
moment — including a fractional hour that maps to a minute — still returns 200.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from fluctara.api.v1.cosmic import _birth_moment
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


_VALID_BIRTH = {"year": 1990, "month": 5, "day": 15, "hour": 14.5}
# Combinations that pass the Pydantic month/day/hour bounds but are still
# impossible moments (or an unbounded hour), so they reach datetime() and raise.
_HOUR = "Invalid date/time: the hour must be a finite number from 0 to below 24"
_YEAR = "Invalid date/time: the year must be from 1 to 9999"
_IMPOSSIBLE = [
    # 31 February never exists
    ({"year": 2024, "month": 2, "day": 31}, "Invalid date/time: 2024-02 has no day 31"),
    # 2023 is not a leap year
    ({"year": 2023, "month": 2, "day": 29}, "Invalid date/time: 2023-02 has no day 29"),
    # April has 30 days
    ({"year": 2024, "month": 4, "day": 31}, "Invalid date/time: 2024-04 has no day 31"),
    ({"year": 2024, "month": 6, "day": 15, "hour": 25.0}, _HOUR),  # hour > 23
    ({"year": 2024, "month": 6, "day": 15, "hour": -3.0}, _HOUR),  # negative hour
    ({"year": 0, "month": 6, "day": 15}, _YEAR),  # before datetime's first year
    ({"year": 10_000, "month": 6, "day": 15}, _YEAR),  # after its last year
    ({"year": 2**70, "month": 6, "day": 15}, _YEAR),  # beyond a C integer
]


def _assert_clean_400(resp: Response, detail: str) -> None:
    assert (resp.status_code, resp.json()) == (400, {"detail": detail})


class TestChartBadDatetime:
    @pytest.mark.parametrize(("payload", "detail"), _IMPOSSIBLE)
    def test_chart_impossible_moment_is_400(
        self, client: TestClient, payload: dict[str, object], detail: str
    ) -> None:
        _assert_clean_400(client.post("/api/v1/cosmic/chart", json=payload), detail)

    @pytest.mark.parametrize(("payload", "detail"), _IMPOSSIBLE)
    def test_arabic_parts_impossible_moment_is_400(
        self, client: TestClient, payload: dict[str, object], detail: str
    ) -> None:
        _assert_clean_400(client.post("/api/v1/cosmic/arabic-parts", json=payload), detail)

    def test_chart_valid_fractional_hour_maps_to_minute(self, client: TestClient) -> None:
        resp = client.post("/api/v1/cosmic/chart", json=_VALID_BIRTH)
        assert resp.status_code == 200
        # 14.5 -> 14:30; the response echoes the constructed datetime.
        assert resp.json()["datetime"].startswith("1990-05-15T14:30")


class TestTransitsBadDatetime:
    _TRANSIT_OK = {
        **_VALID_BIRTH,
        "transit_year": 2026,
        "transit_month": 6,
        "transit_day": 30,
        "transit_hour": 12.0,
    }

    def test_transits_bad_natal_moment_is_400(self, client: TestClient) -> None:
        payload = {**self._TRANSIT_OK, "month": 2, "day": 31}
        _assert_clean_400(
            client.post("/api/v1/cosmic/transits", json=payload),
            "Invalid date/time: 1990-02 has no day 31",
        )

    def test_transits_bad_transit_moment_is_400(self, client: TestClient) -> None:
        payload = {**self._TRANSIT_OK, "transit_month": 2, "transit_day": 31}
        _assert_clean_400(
            client.post("/api/v1/cosmic/transits", json=payload),
            "Invalid date/time: 2026-02 has no day 31",
        )

    def test_transits_bad_transit_hour_is_400(self, client: TestClient) -> None:
        payload = {**self._TRANSIT_OK, "transit_hour": 99.0}
        _assert_clean_400(client.post("/api/v1/cosmic/transits", json=payload), _HOUR)

    def test_transits_valid_moment_is_200(self, client: TestClient) -> None:
        resp = client.post("/api/v1/cosmic/transits", json=self._TRANSIT_OK)
        assert resp.status_code == 200
        assert resp.json()["natal_datetime"].startswith("1990-05-15")


class TestBirthMomentHelper:
    """The helper directly, for both branches without an HTTP round-trip."""

    def test_valid_returns_datetime_with_minute(self) -> None:
        dt = _birth_moment(2024, 6, 15, 9.25)
        assert (dt.hour, dt.minute) == (9, 15)

    def test_midnight_zero_hour(self) -> None:
        dt = _birth_moment(2024, 6, 15, 0.0)
        assert (dt.hour, dt.minute) == (0, 0)

    def test_fraction_below_zero_keeps_datetime_acceptance(self) -> None:
        # int(-0.5) is 0, which datetime accepted before; the checks keep that set.
        dt = _birth_moment(2024, 6, 15, -0.5)
        assert (dt.hour, dt.minute) == (0, 30)

    @pytest.mark.parametrize(
        ("args", "detail"),
        [
            ((2024, 2, 31, 12.0), "Invalid date/time: 2024-02 has no day 31"),
            ((2024, 6, 15, 25.0), _HOUR),
            ((2024, 6, 15, float("inf")), _HOUR),  # int(inf) would overflow
            ((2024, 6, 15, float("nan")), _HOUR),  # int(nan) would raise
            ((0, 6, 15, 12.0), _YEAR),
        ],
    )
    def test_bad_moment_raises_http_400(
        self, args: tuple[int, int, int, float], detail: str
    ) -> None:
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as exc:
            _birth_moment(*args)
        assert (exc.value.status_code, exc.value.detail) == (400, detail)
