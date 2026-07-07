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
from httpx import Response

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
_IMPOSSIBLE = [
    {"year": 2024, "month": 2, "day": 31},  # 31 February never exists
    {"year": 2023, "month": 2, "day": 29},  # 2023 is not a leap year
    {"year": 2024, "month": 4, "day": 31},  # April has 30 days
    {"year": 2024, "month": 6, "day": 15, "hour": 25.0},  # hour > 23
    {"year": 2024, "month": 6, "day": 15, "hour": -3.0},  # negative hour
]


def _assert_clean_400(resp: Response) -> None:
    assert resp.status_code == 400
    body = resp.json()
    assert isinstance(body, dict)
    assert body["detail"].startswith("Invalid date/time")


class TestChartBadDatetime:
    @pytest.mark.parametrize("payload", _IMPOSSIBLE)
    def test_chart_impossible_moment_is_400(
        self, client: TestClient, payload: dict[str, object]
    ) -> None:
        _assert_clean_400(client.post("/api/v1/cosmic/chart", json=payload))

    @pytest.mark.parametrize("payload", _IMPOSSIBLE)
    def test_arabic_parts_impossible_moment_is_400(
        self, client: TestClient, payload: dict[str, object]
    ) -> None:
        _assert_clean_400(client.post("/api/v1/cosmic/arabic-parts", json=payload))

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
        _assert_clean_400(client.post("/api/v1/cosmic/transits", json=payload))

    def test_transits_bad_transit_moment_is_400(self, client: TestClient) -> None:
        payload = {**self._TRANSIT_OK, "transit_month": 2, "transit_day": 31}
        _assert_clean_400(client.post("/api/v1/cosmic/transits", json=payload))

    def test_transits_bad_transit_hour_is_400(self, client: TestClient) -> None:
        payload = {**self._TRANSIT_OK, "transit_hour": 99.0}
        _assert_clean_400(client.post("/api/v1/cosmic/transits", json=payload))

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

    @pytest.mark.parametrize(
        "args",
        [
            (2024, 2, 31, 12.0),  # ValueError: day out of range
            (2024, 6, 15, 25.0),  # ValueError: hour out of range
            (2024, 6, 15, float("inf")),  # OverflowError: int(inf)
            (2024, 6, 15, float("nan")),  # ValueError: int(nan)
        ],
    )
    def test_bad_moment_raises_http_400(self, args: tuple[int, int, int, float]) -> None:
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as exc:
            _birth_moment(*args)
        assert exc.value.status_code == 400
        assert exc.value.detail.startswith("Invalid date/time")
