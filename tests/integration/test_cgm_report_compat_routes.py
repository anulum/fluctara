# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGM Report Compat Routes Tests
"""Integration tests for the 3 /api/v2/cgm-report/* compat routes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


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
    def test_status_shape(self, client: TestClient) -> None:
        body = client.get("/api/v2/cgm-report/status").json()
        assert body["status"] == "operational"
        assert body["pdf_available"] is False
        assert "html" in body["supported_formats"]
        assert "json" in body["supported_formats"]


class TestGenerateDemo:
    def test_generate_html_default(self, client: TestClient) -> None:
        r = client.get("/api/v2/cgm-report/generate")
        assert r.status_code == 200
        assert "text/html" in r.headers["content-type"]
        assert "CGM Report" in r.text
        assert "default_user" in r.text

    def test_generate_html_with_user(self, client: TestClient) -> None:
        r = client.get(
            "/api/v2/cgm-report/generate",
            params={"user_id": "alice", "days": 3},
        )
        assert r.status_code == 200
        assert "alice" in r.text

    def test_generate_json(self, client: TestClient) -> None:
        r = client.get("/api/v2/cgm-report/generate", params={"format": "json", "days": 1})
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == "default_user"
        assert "statistics" in body
        assert body["statistics"]["count"] > 0
        assert "recommendations" in body

    def test_generate_pdf_falls_back_to_html(self, client: TestClient) -> None:
        r = client.get("/api/v2/cgm-report/generate", params={"format": "pdf", "days": 1})
        assert r.status_code == 200
        assert "text/html" in r.headers["content-type"]
        # PDF fallback notice is rendered into the HTML
        assert "pdf-unavailable" in r.text or "PDF rendering" in r.text

    def test_generate_html_no_recommendations_renders(self, client: TestClient) -> None:
        # Cover the branch where _render_html is called WITHOUT recommendations
        r = client.get(
            "/api/v2/cgm-report/generate",
            params={"days": 1, "include_recommendations": False},
        )
        assert r.status_code == 200
        assert "<h2>Recommendations</h2>" not in r.text

    def test_generate_unknown_format_defaults_to_html(self, client: TestClient) -> None:
        r = client.get("/api/v2/cgm-report/generate", params={"format": "xml"})
        assert r.status_code == 200
        assert "text/html" in r.headers["content-type"]

    def test_generate_too_many_days(self, client: TestClient) -> None:
        r = client.get("/api/v2/cgm-report/generate", params={"days": 100})
        assert r.status_code == 422

    def test_generate_zero_days(self, client: TestClient) -> None:
        r = client.get("/api/v2/cgm-report/generate", params={"days": 0})
        assert r.status_code == 422

    def test_generate_no_recommendations(self, client: TestClient) -> None:
        body = client.get(
            "/api/v2/cgm-report/generate",
            params={
                "format": "json",
                "days": 1,
                "include_recommendations": False,
            },
        ).json()
        assert "recommendations" not in body


class TestGenerateFromData:
    def test_generate_from_data_html(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=_readings(),
            params={"user_id": "alice"},
        )
        assert r.status_code == 200
        assert "text/html" in r.headers["content-type"]
        assert "alice" in r.text

    def test_generate_from_data_json(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=_readings(),
            params={"format": "json"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["statistics"]["count"] == 10
        assert body["statistics"]["mean_mg_dl"] > 0

    def test_generate_from_data_recommendations(self, client: TestClient) -> None:
        # Provide elevated glucose readings → expect "elevated" rec
        body = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=_readings(count=20, start_glucose=200.0),
            params={"format": "json"},
        ).json()
        assert any("elevated" in r.lower() or "above" in r.lower() for r in body["recommendations"])

    def test_generate_from_data_hyperglycaemia(self, client: TestClient) -> None:
        # Provide readings >250 → expect "Hyperglycaemia events detected"
        body = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=_readings(count=20, start_glucose=260.0),
            params={"format": "json"},
        ).json()
        assert any(
            "hyperglycaemia" in r.lower() for r in body["recommendations"]
        )

    def test_generate_from_data_hypoglycaemia(self, client: TestClient) -> None:
        body = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=_readings(count=20, start_glucose=50.0),
            params={"format": "json"},
        ).json()
        assert any("hypoglycaemia" in r.lower() for r in body["recommendations"])

    def test_generate_from_data_in_range(self, client: TestClient) -> None:
        # 100-119 mg/dL — well within range, no flags
        body = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=_readings(count=20, start_glucose=100.0),
            params={"format": "json"},
        ).json()
        assert body["statistics"]["time_in_range_percent"] == 100.0
        assert any("target ranges" in r.lower() for r in body["recommendations"])

    def test_generate_from_data_pdf_fallback(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=_readings(),
            params={"format": "pdf"},
        )
        assert r.status_code == 200
        assert "text/html" in r.headers["content-type"]

    def test_generate_from_data_unknown_format(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=_readings(),
            params={"format": "xml"},
        )
        assert r.status_code == 200
        assert "text/html" in r.headers["content-type"]

    def test_generate_from_data_empty(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/cgm-report/generate-from-data",
            json=[],
        )
        assert r.status_code == 400
