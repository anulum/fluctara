# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGM Report Compat Routes Tests
"""Integration tests for the 3 /api/v2/cgm-report/* compat routes."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET


@pytest.fixture
def report_consent(grant_biometrics: Callable[[str], None]) -> None:
    """Let supplied readings reach the report parser for the authenticated caller."""
    grant_biometrics("test_user")


def _readings(count: int = 10, start_glucose: float = 120.0) -> list[dict[str, object]]:
    now = datetime.now(UTC)
    return [
        {
            "timestamp": (now - timedelta(minutes=i * 5)).isoformat(),
            "glucose_mg_dl": start_glucose + i,
            "provider": "test",
        }
        for i in range(count)
    ]


class TestStatus:
    """The status route."""

    def test_status_shape(self, client: TestClient) -> None:
        """Status lists formats and that account readings are unavailable."""
        body = client.get("/api/v2/cgm-report/status").json()
        assert body["status"] == "operational"
        assert body["pdf_available"] is False
        assert body["account_readings_available"] is False
        assert "html" in body["supported_formats"]
        assert "json" in body["supported_formats"]

    def test_status_requires_identity(self, app: FastAPI) -> None:
        """Status refuses an anonymous caller."""
        # The status route was reachable without a token while the sibling
        # generate routes gated; a token-less client is now refused with 401.
        anon = TestClient(app)
        assert anon.get("/api/v2/cgm-report/status").status_code == 401


class TestGenerateForAccount:
    """The account has no CGM readings, so a report of them is refused."""

    @pytest.mark.parametrize(
        "params",
        [{}, {"format": "json", "days": 1}, {"format": "pdf"}, {"include_recommendations": False}],
    )
    def test_generate_is_refused(
        self, client: TestClient, params: dict[str, str | int | float | bool | None]
    ) -> None:
        """Every format answers 501 and points to generate-from-data."""
        r = client.get("/api/v2/cgm-report/generate", params=params)
        assert r.status_code == 501
        body = r.json()
        assert body["provider"] == "cgm"
        assert body["integration"] == "not_integrated"
        assert "/api/v2/cgm-report/generate-from-data" in body["requirement"]
        assert "dexcom_g7" not in r.text

    @pytest.mark.parametrize("days", [0, 100])
    def test_days_are_still_validated(self, client: TestClient, days: int) -> None:
        """Out-of-range days are 422 before the refusal."""
        assert client.get("/api/v2/cgm-report/generate", params={"days": days}).status_code == 422


class TestGenerateFromData:
    """Reports built from caller-supplied readings."""

    @pytest.mark.usefixtures("report_consent")
    def test_generate_from_data_html(self, client: TestClient) -> None:
        """The HTML report names the token's account, not a query user."""
        r = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=_readings(),
            params={"user_id": "alice"},
        )
        assert r.status_code == 200
        assert "text/html" in r.headers["content-type"]
        assert "test_user" in r.text

    def test_generate_from_data_json(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """The JSON report counts the supplied readings."""
        path = "/api/v2/cgm-report/generate-from-data"
        rows = _readings()
        refused = client.post(path, json=rows, params={"format": "json"})
        assert refused.status_code == 403
        assert refused.json()["detail"]["reason"] == "missing_grant"
        grant_biometrics("test_user")
        r = client.post(path, json=rows, params={"format": "json"})
        assert r.status_code == 200
        body = r.json()
        assert body["statistics"]["count"] == 10
        assert body["statistics"]["mean_mg_dl"] > 0

    @pytest.mark.usefixtures("report_consent")
    def test_generate_from_data_mixed_naive_and_aware_timestamps(self, client: TestClient) -> None:
        """Naive and aware timestamps can be mixed."""
        # A mix of offset-naive and offset-aware ISO timestamps must not raise a
        # "can't compare offset-naive and offset-aware datetimes" TypeError → 500;
        # the span computation normalises every timestamp to UTC.
        readings = [
            {"timestamp": "2026-01-01T10:00:00", "glucose_mg_dl": 120.0, "provider": "t"},
            {"timestamp": "2026-01-01T10:05:00+00:00", "glucose_mg_dl": 122.0, "provider": "t"},
            {"timestamp": "2026-01-02T09:00:00", "glucose_mg_dl": 118.0, "provider": "t"},
        ]
        r = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=readings,
            params={"format": "json"},
        )
        assert r.status_code == 200
        assert r.json()["statistics"]["count"] == 3

    @pytest.mark.usefixtures("report_consent")
    def test_generate_from_data_recommendations(self, client: TestClient) -> None:
        """An elevated mean produces the elevated-glucose note."""
        # Provide elevated glucose readings → expect "elevated" rec
        body = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=_readings(count=20, start_glucose=200.0),
            params={"format": "json"},
        ).json()
        assert any("elevated" in r.lower() or "above" in r.lower() for r in body["recommendations"])

    @pytest.mark.usefixtures("report_consent")
    def test_generate_from_data_hyperglycaemia(self, client: TestClient) -> None:
        """Readings above 250 mg/dL produce the hyperglycaemia note."""
        # Provide readings >250 → expect "Hyperglycaemia events detected"
        body = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=_readings(count=20, start_glucose=260.0),
            params={"format": "json"},
        ).json()
        assert any("hyperglycaemia" in r.lower() for r in body["recommendations"])

    @pytest.mark.usefixtures("report_consent")
    def test_generate_from_data_hypoglycaemia(self, client: TestClient) -> None:
        """Readings below 70 mg/dL produce the hypoglycaemia note."""
        body = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=_readings(count=20, start_glucose=50.0),
            params={"format": "json"},
        ).json()
        assert any("hypoglycaemia" in r.lower() for r in body["recommendations"])

    @pytest.mark.usefixtures("report_consent")
    def test_generate_from_data_in_range(self, client: TestClient) -> None:
        """Readings in range produce the in-range note."""
        # 100-119 mg/dL — well within range, no flags
        body = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=_readings(count=20, start_glucose=100.0),
            params={"format": "json"},
        ).json()
        assert body["statistics"]["time_in_range_percent"] == 100.0
        assert any("target ranges" in r.lower() for r in body["recommendations"])

    @pytest.mark.usefixtures("report_consent")
    def test_generate_from_data_pdf_fallback(self, client: TestClient) -> None:
        """A PDF request returns HTML with the unavailable notice."""
        r = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=_readings(),
            params={"format": "pdf"},
        )
        assert r.status_code == 200
        assert "text/html" in r.headers["content-type"]

    @pytest.mark.usefixtures("report_consent")
    def test_generate_from_data_unknown_format(self, client: TestClient) -> None:
        """An unknown format returns HTML."""
        r = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=_readings(),
            params={"format": "xml"},
        )
        assert r.status_code == 200
        assert "text/html" in r.headers["content-type"]

    def test_generate_from_data_empty(self, client: TestClient) -> None:
        """No readings is 400."""
        r = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=[],
        )
        assert r.status_code == 400

    def test_html_escapes_the_account_name(
        self, app: FastAPI, grant_biometrics: Callable[[str], None]
    ) -> None:
        """An account name with markup is escaped in the HTML report."""
        grant_biometrics("<b>x</b>")
        c = TestClient(app)
        c.headers["Authorization"] = f"Bearer {create_token('<b>x</b>', _AUTH_SECRET)}"
        r = c.post(
            "/api/v2/cgm-report/generate-from-data", json=_readings(), params={"format": "pdf"}
        )
        assert r.status_code == 200
        assert "<b>x</b>" not in r.text
        assert "&lt;b&gt;x&lt;/b&gt;" in r.text
        assert "data-pdf-unavailable='true'" in r.text


@pytest.mark.usefixtures("report_consent")
class TestGenerateFromDataBadValues:
    """`generate-from-data` accepts a free-form client `list[dict[str, Any]]`;
    Pydantic does not coerce the dict values, so a caller can omit or malform
    ``glucose_mg_dl``/``timestamp``. Those values reach ``float()`` and
    ``datetime.fromisoformat()`` inside helpers — the client must get a 400, not
    a 500 (the fromisoformat/float lived in a helper, so an own-body AST scan
    missed it)."""

    URL = "/api/v2/cgm-report/generate-from-data"

    @pytest.mark.parametrize(
        "bad_glucose",
        ["abc", "", None, True, False, [1, 2], {"nested": 1}],
    )
    def test_non_numeric_glucose_is_400(self, client: TestClient, bad_glucose: object) -> None:
        """A non-numeric glucose value is 400."""
        r = client.post(
            self.URL,
            json=[{"glucose_mg_dl": bad_glucose, "timestamp": "2026-01-01T10:00:00"}],
            params={"format": "json"},
        )
        assert r.status_code == 400
        assert "glucose_mg_dl" in r.json()["detail"]
        assert "numeric" in r.json()["detail"]

    def test_missing_glucose_key_is_400(self, client: TestClient) -> None:
        """A reading without glucose is 400."""
        r = client.post(
            self.URL,
            json=[{"timestamp": "2026-01-01T10:00:00"}],
            params={"format": "json"},
        )
        assert r.status_code == 400
        assert "missing 'glucose_mg_dl'" in r.json()["detail"]

    @pytest.mark.parametrize(
        "bad_ts",
        ["not-a-date", "", 12345, None, [1], "2026-13-99T99:99:99"],
    )
    def test_bad_timestamp_is_400(self, client: TestClient, bad_ts: object) -> None:
        """A malformed timestamp is 400."""
        r = client.post(
            self.URL,
            json=[{"glucose_mg_dl": 120, "timestamp": bad_ts}],
            params={"format": "json"},
        )
        assert r.status_code == 400
        assert "timestamp" in r.json()["detail"]

    def test_missing_timestamp_key_is_400(self, client: TestClient) -> None:
        """A reading without a timestamp is 400."""
        r = client.post(
            self.URL,
            json=[{"glucose_mg_dl": 120}],
            params={"format": "json"},
        )
        assert r.status_code == 400
        assert "missing 'timestamp'" in r.json()["detail"]

    def test_numeric_string_glucose_is_accepted(self, client: TestClient) -> None:
        """A numeric string glucose value is accepted."""
        # A numeric string still coerces cleanly — only genuinely bad input 400s.
        r = client.post(
            self.URL,
            json=[
                {"glucose_mg_dl": "120.5", "timestamp": "2026-01-01T10:00:00"},
                {"glucose_mg_dl": "140", "timestamp": "2026-01-02T10:00:00"},
            ],
            params={"format": "json"},
        )
        assert r.status_code == 200
        assert r.json()["statistics"]["count"] == 2

    def test_first_bad_reading_short_circuits(self, client: TestClient) -> None:
        """One bad reading fails the whole report."""
        # A single bad reading among good ones still surfaces the 400.
        r = client.post(
            self.URL,
            json=[
                {"glucose_mg_dl": 120, "timestamp": "2026-01-01T10:00:00"},
                {"glucose_mg_dl": "oops", "timestamp": "2026-01-02T10:00:00"},
            ],
            params={"format": "json"},
        )
        assert r.status_code == 400


class TestReadingCoercers:
    """Direct branch coverage of the two reading coercers."""

    def test_reading_glucose_valid(self) -> None:
        """A numeric string converts to float."""
        from fluctara.api.v1.cgmreportcompat import _reading_glucose

        assert _reading_glucose({"glucose_mg_dl": "99"}) == 99.0

    def test_reading_glucose_missing(self) -> None:
        """A missing glucose value is a 400 HTTPException."""
        from fastapi import HTTPException

        from fluctara.api.v1.cgmreportcompat import _reading_glucose

        with pytest.raises(HTTPException) as exc:
            _reading_glucose({"timestamp": "2026-01-01T00:00:00"})
        assert exc.value.status_code == 400
        assert "missing 'glucose_mg_dl'" in exc.value.detail

    def test_reading_glucose_bad(self) -> None:
        """Null and boolean glucose values raise 400 HTTPException."""
        from fastapi import HTTPException

        from fluctara.api.v1.cgmreportcompat import _reading_glucose

        for bad_val in (None, True, False):
            with pytest.raises(HTTPException) as exc:
                _reading_glucose({"glucose_mg_dl": bad_val})
            assert exc.value.status_code == 400
            assert "numeric" in exc.value.detail

    def test_reading_timestamp_valid(self) -> None:
        """An ISO timestamp parses."""
        from fluctara.api.v1.cgmreportcompat import _reading_timestamp

        assert _reading_timestamp({"timestamp": "2026-01-01T00:00:00"}).year == 2026

    def test_reading_timestamp_missing(self) -> None:
        """A missing timestamp is a 400 HTTPException."""
        from fastapi import HTTPException

        from fluctara.api.v1.cgmreportcompat import _reading_timestamp

        with pytest.raises(HTTPException) as exc:
            _reading_timestamp({"glucose_mg_dl": 120})
        assert exc.value.status_code == 400
        assert "missing 'timestamp'" in exc.value.detail

    def test_reading_timestamp_bad(self) -> None:
        """A non-string timestamp is a 400 HTTPException."""
        from fastapi import HTTPException

        from fluctara.api.v1.cgmreportcompat import _reading_timestamp

        with pytest.raises(HTTPException) as exc:
            _reading_timestamp({"timestamp": 999})
        assert exc.value.status_code == 400
        assert "ISO-8601" in exc.value.detail
