# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGP Score / Transit + Helper Coverage Tests
"""The residual of the Cosmo-Geophysical Parameter surface at ``/api/v1/cgp``.

The temporal chart/transit/progression/return POST routes and the realtime
positions/aspects/status/space-weather routes are pinned in
``test_cgp_verified_temporal.py``, ``test_cgp_realtime.py`` and
``test_cgp_cosmic_influence.py``. This file pins the caller-scoped scalar reads
those leave uncovered — the instantaneous CGP score, the temporal score series,
and the current transit interpretation — plus the pure module helpers those
routes only ever exercise on a single live branch: the eight lunar phase buckets
of ``_moon_phase_name`` and the aspect matcher's major/minor/no-match arms. No
mocks; the routes run the real ``fluctara.cosmic`` engines.

Honest ceiling: the ``full_moon`` arm of ``_significant_dates`` (``cgp.py:258``)
is dead — the loop only advances at local minima of the folded sun-moon
separation (line 245 skips maxima), and a full moon is a maximum, so the
``full_orb`` branch can never be reached. Logged as an E2E finding.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.cgp import _match_aspect, _moon_phase_name, _now_utc
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/cgp"


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('cgp-user', _AUTH_SECRET)}"
    return c


class TestScalarReads:
    def test_instantaneous_score(self, client: TestClient) -> None:
        r = client.get(f"{_BASE}/score")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_temporal_score_series(self, client: TestClient) -> None:
        r = client.get(f"{_BASE}/temporal?hours=2&step=1")
        assert r.status_code == 200
        series = r.json()
        assert isinstance(series, list)
        assert series  # at least one score sample for a 2-hour window

    def test_transit_interpretation(self, client: TestClient) -> None:
        r = client.get(f"{_BASE}/transits")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_realtime_lunar_reports_a_phase(self, client: TestClient) -> None:
        r = client.get(f"{_BASE}/realtime/lunar")
        assert r.status_code == 200
        phase = r.json()["lunar"]["phase_name"]
        assert phase in {
            "new_moon",
            "waxing_crescent",
            "first_quarter",
            "waxing_gibbous",
            "full_moon",
            "waning_gibbous",
            "last_quarter",
            "waning_crescent",
        }


class TestMoonPhaseName:
    """``_moon_phase_name`` classifies a 0–360° angle into eight buckets; the
    realtime route only ever hits the one bucket the live moon is in."""

    @pytest.mark.parametrize(
        ("angle", "expected"),
        [
            (0.0, "new_moon"),
            (45.0, "waxing_crescent"),
            (90.0, "first_quarter"),
            (135.0, "waxing_gibbous"),
            (180.0, "full_moon"),
            (225.0, "waning_gibbous"),
            (270.0, "last_quarter"),
            (315.0, "waning_crescent"),
        ],
    )
    def test_each_phase_bucket(self, angle: float, expected: str) -> None:
        assert _moon_phase_name(angle) == expected

    def test_negative_angle_is_normalised(self) -> None:
        # -10° folds to 350°, which is still the new-moon bucket.
        assert _moon_phase_name(-10.0) == "new_moon"


class TestAspectMatcher:
    def test_major_aspect_matches(self) -> None:
        matched = _match_aspect(0.0)
        assert matched is not None
        assert matched[0] == "conjunction"

    def test_minor_aspect_matched_when_included(self) -> None:
        matched = _match_aspect(150.0, include_minor=True)
        assert matched is not None
        assert matched[0] == "quincunx"

    def test_minor_aspect_excluded_when_disabled(self) -> None:
        # With minor aspects off, a 150° separation (quincunx) matches nothing.
        assert _match_aspect(150.0, include_minor=False) is None

    def test_no_aspect_returns_none(self) -> None:
        assert _match_aspect(75.0) is None


class TestNowUtc:
    def test_returns_timezone_aware_utc(self) -> None:
        now = _now_utc()
        assert now.tzinfo is not None
        offset = now.utcoffset()
        assert offset is not None
        assert offset.total_seconds() == 0
