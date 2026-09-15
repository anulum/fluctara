# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Contract between the static space-weather panel and the API
"""The static dashboard's space-weather panel calls live routes and reads fields they return."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.spaceweather.observation import KpIndex, SolarWind, SpaceWeatherObservation

_PANEL = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "fluctara"
    / "static"
    / "js"
    / "panels"
    / "spaceweather.js"
).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Return an authenticated client for the full application."""
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


def _panel_calls() -> list[tuple[str, str]]:
    """Return every ``api.get``/``api.post`` call in the panel as (method, path)."""
    return [
        (method.upper(), path) for method, path in re.findall(r"api\.(get|post)\('([^']+)'", _PANEL)
    ]


def _fields_read(prefix: str) -> set[str]:
    """Return the attribute names the panel reads from ``prefix``."""
    return set(re.findall(rf"(?<![\w.]){re.escape(prefix)}\.([a-z0-9_]+)", _PANEL))


def test_panel_calls_only_routes_that_answer(client: TestClient) -> None:
    """Each route the panel calls answers 200 with the method the panel uses."""
    calls = _panel_calls()
    assert calls == [
        ("GET", "/api/v1/spaceweather/current"),
        ("POST", "/api/v1/spaceweather/alerts/evaluate"),
    ]
    for method, path in calls:
        assert client.request(method, path).status_code == 200, (method, path)


def test_panel_reads_fields_the_current_route_returns(client: TestClient) -> None:
    """Top-level, Kp and solar-wind fields read by the panel exist in the response."""
    unavailable = client.get("/api/v1/spaceweather/current").json()
    assert _fields_read("d") - {"alerts"} <= set(unavailable)
    now = 1_789_478_280.0
    measured = SpaceWeatherObservation(
        data_source="noaa_swpc",
        kp=KpIndex(6.33, now),
        solar_wind=SolarWind(612.4, 1.32, 150_000.0, now, "SOLAR1"),
    ).to_dict()
    assert _fields_read("d.kp") <= set(measured["kp"])
    assert _fields_read("d.solar_wind") <= set(measured["solar_wind"])


def test_panel_reads_fields_the_alert_route_returns(client: TestClient) -> None:
    """The alert list, its Kp and each alert's fields match the evaluation response."""
    body = client.post("/api/v1/spaceweather/alerts/evaluate").json()
    assert {"alerts", "kp"} <= set(body)
    assert _fields_read("alert") == {"type", "level", "message"}


def test_panel_never_parses_response_text_as_html() -> None:
    """Values are set as text content, so NOAA strings cannot inject markup."""
    assert "innerHTML" not in _PANEL
    assert "textContent" in _PANEL
