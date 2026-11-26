# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Space Weather Route Contract Tests
"""HTTP contract of ``/api/v1/spaceweather``, ``/api/v2/space-weather`` and the alert routes.

The provider is replaced by one reading a fake feed, so a measured and an unavailable state
can both be driven through the real application. Values appear only with a measurement;
correlations with account data, recommendations, Schumann readings and HRV adjustments
answer 501.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.spaceweather.noaa_feed import LiveReadings
from fluctara.spaceweather.observation import BASIS, NOT_MEASURED, KpIndex, SolarWind
from fluctara.spaceweather.provider import (
    FEED_DISABLED,
    SpaceWeatherProvider,
    install_shared_provider,
)


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise the calculations; the biometric choice has its own tests."""
    monkeypatch.setattr(
        "fluctara.api.v1.spaceweatheralerts.require_biometric_choice", lambda user_id: None
    )


_OBSERVED = 1_789_000_000.0


class _Feed:
    """A feed returning one preset reading pair, or nothing."""

    def __init__(self, readings: LiveReadings | None) -> None:
        """Serve ``readings``."""
        self.readings = readings

    def fetch(self) -> LiveReadings | None:
        """Return the preset readings."""
        return self.readings


def _readings(kp: float = 6.33, speed: float = 650.0) -> LiveReadings:
    """Return a measured storm with fast solar wind."""
    return LiveReadings(
        KpIndex(kp, _OBSERVED),
        SolarWind(speed, 4.2, 150_000.0, _OBSERVED + 5, "SOLAR1"),
    )


@pytest.fixture(scope="module")
def app() -> FastAPI:
    """Build the application once for the module."""
    return create_app()


@pytest.fixture(autouse=True)
def reset_provider(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Start each test with a fresh provider and the live feed disabled."""
    monkeypatch.delenv("FLUCTARA_SPACEWEATHER_LIVE", raising=False)
    install_shared_provider(None)
    yield
    install_shared_provider(None)


def _measured(readings: LiveReadings | None = None) -> None:
    """Install a provider whose feed returns ``readings`` (a storm by default)."""
    install_shared_provider(SpaceWeatherProvider(feed=_Feed(readings or _readings())))


def _client(app: FastAPI) -> TestClient:
    """Return an authenticated client."""
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token('sw-user', _AUTH_SECRET)}"
    return client


def _iso(timestamp: float) -> str:
    """Format a UTC epoch as ISO 8601."""
    return datetime.fromtimestamp(timestamp, tz=UTC).isoformat()


def test_current_reports_the_measurement(app: FastAPI) -> None:
    """``/current`` returns the measured Kp, storm level and solar wind with their source."""
    _measured()
    body = _client(app).get("/api/v1/spaceweather/current").json()
    assert body == {
        "data_source": "noaa_swpc",
        "kp": {
            "value": 6.33,
            "timestamp": _OBSERVED,
            "storm_level": "G2",
            "product": "planetary_k_index_1m estimated_kp",
        },
        "solar_wind": {
            "speed_km_s": 650.0,
            "density_cm3": 4.2,
            "temperature_k": 150_000.0,
            "timestamp": _OBSERVED + 5,
            "spacecraft": "SOLAR1",
        },
        "geomagnetic_activity": "storm",
        "unavailable_reason": None,
        "not_measured": NOT_MEASURED,
        "basis": BASIS,
    }


def test_current_without_a_feed_has_no_values(app: FastAPI) -> None:
    """With the feed disabled, ``/current`` carries no values and the reason."""
    body = _client(app).get("/api/v1/spaceweather/current").json()
    assert body["data_source"] == "unavailable"
    assert body["kp"] is None and body["solar_wind"] is None
    assert body["geomagnetic_activity"] is None
    assert body["unavailable_reason"] == FEED_DISABLED


def test_history_is_empty_and_says_why(app: FastAPI) -> None:
    """No history is kept, so none is invented; the day range is still validated."""
    client = _client(app)
    body = client.get("/api/v1/spaceweather/history?days=3").json()
    assert body["days"] == 3 and body["count"] == 0 and body["history"] == []
    assert "no space-weather history" in body["note"]
    assert client.get("/api/v1/spaceweather/history?days=0").status_code == 422


@pytest.mark.parametrize(
    ("method", "path", "phrase"),
    [
        ("get", "/api/v1/spaceweather/correlations", "No correlation"),
        ("get", "/api/v1/spaceweather/correlations/someone", "No correlation"),
        ("get", "/api/v1/spaceweather/recommendations", "no recommendation"),
        ("get", "/api/v1/spaceweather/recommendations/someone", "no recommendation"),
        ("get", "/api/v1/spaceweather/alerts/hrv-correlation", "No correlation"),
        ("get", "/api/v2/space-weather/schumann", "No Schumann"),
        ("get", "/api/v2/space-weather/recommendations", "no recommendation"),
    ],
)
def test_unsupported_claims_answer_501(app: FastAPI, method: str, path: str, phrase: str) -> None:
    """Correlations, recommendations and Schumann readings are not provided."""
    _measured()
    response = getattr(_client(app), method)(path)
    assert response.status_code == 501
    assert phrase in response.json()["detail"]


def test_alerts_evaluate_reports_measured_conditions(app: FastAPI) -> None:
    """A measured G2 storm with 650 km/s wind raises both alerts, without advice."""
    _measured()
    body = _client(app).post("/api/v1/spaceweather/alerts/evaluate").json()
    assert body["alerts"] == [
        {
            "level": "warning",
            "type": "geomagnetic_storm",
            "message": "NOAA geomagnetic storm level G2 (Kp 6.33)",
        },
        {"level": "watch", "type": "high_speed_solar_wind", "message": "Solar wind at 650 km/s"},
    ]
    assert body["alert_count"] == 2
    assert (body["kp"], body["geomagnetic_activity"], body["data_source"]) == (
        6.33,
        "storm",
        "noaa_swpc",
    )
    assert body["high_speed_solar_wind_km_s"] == 600.0


def test_alerts_evaluate_quiet_and_unavailable(app: FastAPI) -> None:
    """Quiet conditions raise no alert; without a measurement there is nothing to report."""
    client = _client(app)
    unavailable = client.post("/api/v1/spaceweather/alerts/evaluate").json()
    assert unavailable["alerts"] == [] and unavailable["kp"] is None
    assert unavailable["unavailable_reason"] == FEED_DISABLED
    install_shared_provider(None)
    _measured(_readings(kp=1.67, speed=380.0))
    quiet = client.post("/api/v1/spaceweather/alerts/evaluate").json()
    assert quiet["alerts"] == [] and quiet["geomagnetic_activity"] == "quiet"


def test_compat_current_and_kp_use_the_measurement(app: FastAPI) -> None:
    """The standalone field names carry the same measurement, or nulls without one."""
    client = _client(app)
    missing = client.get("/api/v2/space-weather/kp").json()
    assert missing["kp_value"] is None and missing["source"] == "unavailable"
    assert client.get("/api/v2/space-weather/current").json()["kp_index"] is None
    _measured()
    current = client.get("/api/v2/space-weather/current").json()
    assert current["source"] == "noaa_swpc"
    assert current["timestamp"] == _iso(_OBSERVED)
    assert current["kp_index"] == {
        "value": 6.33,
        "string": "Kp 6.33",
        "storm_level": "G2",
        "timestamp": _iso(_OBSERVED),
    }
    assert current["solar_wind"]["spacecraft"] == "SOLAR1"
    assert current["not_measured"] == NOT_MEASURED
    kp = client.get("/api/v2/space-weather/kp").json()
    assert (kp["kp_value"], kp["storm_level"], kp["source"]) == (6.33, "G2", "noaa_swpc")


def test_supplied_values_are_evaluated_and_bounded(app: FastAPI) -> None:
    """The alert evaluator reports conditions for supplied values and rejects impossible ones."""
    client = _client(app)
    alerts = client.get("/api/v1/spaceweather/alerts/evaluate?kp=9&solar_wind=700").json()
    assert [a["event_type"] for a in alerts] == ["geomagnetic_storm", "high_speed_solar_wind"]
    assert alerts[0]["severity"] == "alert"
    assert client.get("/api/v1/spaceweather/alerts/evaluate?kp=12").status_code == 422
    assert client.get("/api/v1/spaceweather/alerts/evaluate?solar_wind=-1").status_code == 422


def test_supplied_readings_are_correlated_with_a_p_value(app: FastAPI) -> None:
    """Pairs are correlated; malformed pairs and too few readings are refused."""
    client = _client(app)
    body = client.post(
        "/api/v1/spaceweather/alerts/hrv-correlation",
        json={"readings": [[1, 50], [2, 44], [3, 47], [5, 35]]},
    ).json()
    assert body["sample_count"] == 4
    assert -1.0 < body["correlation_coefficient"] < 0.0
    assert 0.0 < body["p_value"] < 1.0
    short = client.post(
        "/api/v1/spaceweather/alerts/hrv-correlation", json={"readings": [[1, 50], [2, 44]]}
    )
    assert short.json() == {"error": "Insufficient data (need >= 3 readings)"}
    bad = client.post(
        "/api/v1/spaceweather/alerts/hrv-correlation", json={"readings": [[1, 50, 3]]}
    )
    assert bad.status_code == 422


def test_cgp_proxy_returns_the_same_observation(app: FastAPI) -> None:
    """The CGP space-weather route serves the shared observation."""
    _measured()
    client = _client(app)
    assert (
        client.get("/api/v1/cgp/realtime/space-weather").json()
        == client.get("/api/v1/spaceweather/current").json()
    )


def test_no_token_is_rejected(app: FastAPI) -> None:
    """Anonymous requests to the space-weather routes answer 401."""
    anonymous = TestClient(app)
    assert anonymous.get("/api/v1/spaceweather/current").status_code == 401
    assert anonymous.get("/api/v2/space-weather/current").status_code == 401
