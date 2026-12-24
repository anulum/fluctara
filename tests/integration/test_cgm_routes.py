# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGM Reports Route Contract Tests
"""Route-level contract for the CGM report surface at ``/api/v1/cgm``.

Real end-to-end tests against ``create_app()`` — no mocks of the business logic; the
routes run the real ``CGMReportBuilder``. No glucose sensor is integrated, so the
adaptation rule runs only on a caller-supplied reading and answers 501 without one.

Covers: the adaptation refusal, the rule across all three glucose bands (hypo / hyper /
in-range) and all trend windows, the fixed demonstration day, the summary (with readings,
without readings, and malformed readings), the hourly profile, and the CSV export.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET

_BASE = "/api/v1/cgm"


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    """Return a client authenticated as ``cgm-user``."""
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token('cgm-user', _AUTH_SECRET)}"
    return c


class TestAdaptation:
    """The adaptation rule runs only on a supplied reading."""

    def test_without_a_reading_is_refused(self, client: TestClient) -> None:
        """No reading answers 501 naming the missing sensor integrations."""
        r = client.post(f"{_BASE}/adaptation", json={})
        assert r.status_code == 501
        body = r.json()
        assert body["provider"] == "cgm"
        assert "glucose_mg_dl" in body["requirement"]
        assert "Dexcom" in body["requirement"]

    @pytest.mark.parametrize(
        ("glucose", "trend", "glucose_range", "action", "recommendation"),
        [
            (
                55.0,
                "falling",
                "below_range",
                "pause",
                "Below 70 mg/dL: the rule pauses entrainment",
            ),
            (69.9, None, "below_range", "pause", "Below 70 mg/dL: the rule pauses entrainment"),
            (
                70.0,
                "stable",
                "in_range",
                "continue",
                "Within 70-180 mg/dL: the rule continues the session",
            ),
            (
                180.0,
                "rising",
                "in_range",
                "continue",
                "Within 70-180 mg/dL: the rule continues the session",
            ),
            (
                180.1,
                "stable",
                "above_range",
                "shift_alpha",
                "Above 180 mg/dL: the rule shifts to alpha-band protocols",
            ),
            (
                105.0,
                None,
                "in_range",
                "continue",
                "Within 70-180 mg/dL: the rule continues the session",
            ),
        ],
    )
    def test_rule_applies_to_the_supplied_reading(
        self,
        client: TestClient,
        grant_biometrics: Callable[[str], None],
        glucose: float,
        trend: str | None,
        glucose_range: str,
        action: str,
        recommendation: str,
    ) -> None:
        """Each position against the consensus range maps to the rule's action, with its basis."""
        params: dict[str, object] = {"glucose_mg_dl": glucose}
        if trend is not None:
            params["trend"] = trend
        grant_biometrics("cgm-user")
        body = client.post(f"{_BASE}/adaptation", json=params).json()
        assert body["current_glucose_mg_dl"] == glucose
        assert body["trend"] == trend
        assert body["source"] == "caller_supplied"
        assert body["glucose_range"] == glucose_range
        assert body["protocol_action"] == action
        assert body["recommendation"] == recommendation
        assert "Battelino" in body["basis"]
        assert "not medical guidance" in body["basis"]
        assert "severity" not in body
        assert "optimal_session_window" not in body

    @pytest.mark.parametrize(
        "params",
        [{"glucose_mg_dl": 0}, {"glucose_mg_dl": "nan"}, {"glucose_mg_dl": 100, "trend": "up"}],
    )
    def test_invalid_inputs_are_422(self, client: TestClient, params: dict[str, object]) -> None:
        """A non-positive or non-finite glucose value or an unknown trend is 422."""
        assert client.post(f"{_BASE}/adaptation", json=params).status_code == 422


class TestDemoReadings:
    """The fixed demonstration day."""

    def test_generates_a_labelled_fixed_day(self, client: TestClient) -> None:
        """Ninety-six labelled readings are identical on every call."""
        body = client.post(f"{_BASE}/demo-readings").json()
        assert body["count"] == 24 * 4  # 15-minute cadence over 24 hours
        assert len(body["readings"]) == body["count"]
        assert body["simulated"] is True
        assert all(r["device"] == "demo_cgm" for r in body["readings"])
        assert client.post(f"{_BASE}/demo-readings").json() == body


@pytest.fixture
def reading_consent(grant_biometrics: Callable[[str], None]) -> None:
    """Record the choice for the account submitting glucose values."""
    grant_biometrics("cgm-user")


class TestSummary:
    """Summaries of supplied readings."""

    def test_summary_with_readings(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """Two readings are summarised."""
        data = {"readings": [{"value_mg_dl": 100}, {"value_mg_dl": 110}]}
        grant_biometrics("different-account")
        for route in ("summary", "hourly", "export/csv"):
            denied = client.post(f"{_BASE}/{route}", json=data)
            assert denied.status_code == 403
            assert denied.json()["detail"]["reason"] == "missing_grant"
        grant_biometrics("cgm-user")
        r = client.post(f"{_BASE}/summary", json=data)
        assert r.status_code == 200
        body = r.json()
        assert body["readings_count"] == 2
        assert body["mean_mg_dl"] == 105.0

    @pytest.mark.usefixtures("reading_consent")
    def test_summary_without_readings_is_an_error(self, client: TestClient) -> None:
        """No readings answers the no-readings error."""
        r = client.post(f"{_BASE}/summary", json={"readings": []})
        assert r.status_code == 200
        assert r.json() == {"error": "No readings"}

    @pytest.mark.parametrize(
        "reading",
        [{"timestamp": "t"}, {"value_mg_dl": "high"}, {"value_mg_dl": "NaN"}],
    )
    def test_malformed_readings_are_422(
        self, client: TestClient, reading: dict[str, object]
    ) -> None:
        """A reading without a finite numeric value is 422 on every route."""
        for path in ("summary", "hourly", "export/csv"):
            r = client.post(f"{_BASE}/{path}", json={"readings": [reading]})
            assert r.status_code == 422, path


@pytest.mark.usefixtures("reading_consent")
class TestHourlyAndExport:
    """Hourly profile and CSV export of supplied readings."""

    def test_hourly_profile(self, client: TestClient) -> None:
        """All 24 hours of the demonstration day have an average."""
        demo = client.post(f"{_BASE}/demo-readings").json()["readings"]
        r = client.post(f"{_BASE}/hourly", json={"readings": demo})
        assert r.status_code == 200
        profile = r.json()
        assert len(profile) == 24
        assert all(value is not None for value in profile.values())

    def test_hourly_profile_leaves_empty_hours_null(self, client: TestClient) -> None:
        """An hour without readings is null."""
        r = client.post(
            f"{_BASE}/hourly",
            json={"readings": [{"value_mg_dl": 90, "timestamp": "2026-01-01T05:00:00Z"}]},
        )
        assert r.json()["5"] == 90.0
        assert r.json()["6"] is None

    def test_csv_export(self, client: TestClient) -> None:
        """The export has a header and one row per reading."""
        demo = client.post(f"{_BASE}/demo-readings").json()["readings"]
        r = client.post(f"{_BASE}/export/csv", json={"readings": demo})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/csv")
        assert len(r.text.splitlines()) == 97
