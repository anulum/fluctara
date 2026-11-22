# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Contract between the static biofeedback page and the API
"""The static biofeedback page calls a live route and reads fields it returns.

It used to poll ``/api/v1/biometrics/snapshot``, which does not exist, so the page reported
"Offline" twice a second and no card ever filled.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.biometrics.processing import _HAS_RUST
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_ROOT = Path(__file__).resolve().parents[2] / "src" / "fluctara" / "static"
_PANEL = (_ROOT / "js" / "biofeedback.js").read_text(encoding="utf-8")
_PAGE = (_ROOT / "biofeedback.html").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise the panel's calls; the biometric choice has its own tests."""
    monkeypatch.setattr("fluctara.api.v1.biometrics.require_biometric_choice", lambda user_id: None)


@pytest.fixture
def client() -> TestClient:
    """Return a client authenticated as one account with an empty HRV buffer."""
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('biofeedback_page', _AUTH_SECRET)}"
    return c


def _panel_calls() -> list[tuple[str, str]]:
    """Return every ``api.get``/``api.post`` call in the panel as (method, path)."""
    return [
        (method.upper(), path) for method, path in re.findall(r"api\.(get|post)\('([^']+)'", _PANEL)
    ]


def _fields_read(prefix: str) -> set[str]:
    """Return the attribute names the panel reads from ``prefix``."""
    return set(re.findall(rf"(?<![\w.]){re.escape(prefix)}\.([a-z0-9_]+)", _PANEL))


def _metrics_shown() -> set[str]:
    """Return the metric names the page's cards display."""
    return set(re.findall(r'data-metric="([a-z0-9_]+)"', _PAGE))


def test_panel_calls_only_routes_that_answer(client: TestClient) -> None:
    """The one route the panel calls exists.

    It answers 200 where the compiled engine is present and 503 where it is not; either way the
    route is real, and the page reports what it got rather than a permanent "Offline".
    """
    calls = _panel_calls()
    assert calls == [("GET", "/api/v1/biometrics/hrv/analyze")]
    for method, path in calls:
        assert client.request(method, path).status_code in {200, 503}, (method, path)


@pytest.mark.skipif(not _HAS_RUST, reason="HRV analysis needs the compiled engine")
def test_panel_reads_fields_the_route_returns(client: TestClient) -> None:
    """Every field read from the response exists, in both the empty and the analysed answer."""
    empty = client.get("/api/v1/biometrics/hrv/analyze").json()
    assert empty["status"] == "insufficient_data"
    assert {"status", "buffer_len"} <= set(empty)

    for interval in (800.0, 820.0, 810.0, 790.0, 805.0, 815.0, 795.0, 800.0, 810.0, 805.0):
        assert (
            client.post("/api/v1/biometrics/hrv/add", json={"rr_ms": interval}).status_code == 200
        )
    analysed = client.get("/api/v1/biometrics/hrv/analyze").json()
    assert "status" not in analysed
    assert _fields_read("hrv") - {"status", "buffer_len"} <= set(analysed)


@pytest.mark.skipif(not _HAS_RUST, reason="HRV analysis needs the compiled engine")
def test_every_card_is_filled_from_the_response(client: TestClient) -> None:
    """Each card the page shows is written by the panel and named by the route's answer."""
    metrics = _metrics_shown()
    assert metrics == {"hrv_rmssd", "coherence_score", "stress_index", "autonomic_state"}
    for metric in metrics:
        assert f"updateMetric('{metric}'" in _PANEL

    for interval in (800.0, 820.0, 810.0, 790.0, 805.0, 815.0, 795.0, 800.0, 810.0, 805.0):
        client.post("/api/v1/biometrics/hrv/add", json={"rr_ms": interval})
    analysed = client.get("/api/v1/biometrics/hrv/analyze").json()
    assert {"rmssd_ms", "coherence_score", "stress_index", "state"} <= set(analysed)


def test_the_page_reports_an_unreadable_buffer_instead_of_going_quiet() -> None:
    """Whatever the route answers, the page says what happened, and clears the cards.

    A deployment without the compiled engine answers 503, which reaches the panel as a failed
    read; the status line must name it rather than leave the last values on screen.
    """
    assert "Could not read your HRV buffer" in _PANEL
    assert "Waiting for R-R intervals" in _PANEL
    assert _PANEL.count("clearMetrics()") >= 3


def test_the_page_names_no_route_that_does_not_exist(client: TestClient) -> None:
    """The route the page used to poll is still absent, and no call addresses it."""
    assert all("snapshot" not in path for _method, path in _panel_calls())
    assert client.get("/api/v1/biometrics/snapshot").status_code == 404
