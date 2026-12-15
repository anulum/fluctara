# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Calculators that read HRV, EEG or fNIRS need the biometric choice
"""Stateless calculators keep nothing, but the readings they take are biometric.

The polyvagal classifier, readiness with a pre-session RMSSD, fNIRS fusion, the HRV space-weather
scan and adjustment, and an Apollo recommendation with an HRV value need ``PUR-BIOMETRIC``; the
same requests without readings do not.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

_SAMPLES: list[dict[str, float]] = [
    {
        "kp_index": float(k),
        "rmssd_ms": 45.0 - k,
        "sdnn_ms": 55.0,
        "lf_hf_ratio": 1.1,
        "timestamp": k,
    }
    for k in range(1, 5)
]
_POLYVAGAL = {"rmssd_ms": 42.0, "hf_power": 0.4, "respiratory_rate": 6.0}
_FUSION: dict[str, Any] = {"fnirs": {"hbo": [0.1, 0.2]}, "eeg": {"alpha": 10.0}}
_APOLLO = {"state": "stressed", "time_of_day": "evening"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    yield
    reset_rights_store()


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def test_readings_are_refused_without_the_choice() -> None:
    """Every calculator request that carries readings answers 403."""
    alice = _as("calc-consent")
    for response in (
        alice.post("/api/v1/discovery/polyvagal", json=_POLYVAGAL),
        alice.post("/api/v1/discovery/readiness", json={"pre_hrv_rmssd": 40.0}),
        alice.post("/api/v1/fnirs/fusion/analyze", json=_FUSION),
        alice.post("/api/v1/fnirs/fusion/validate", json=_FUSION),
        alice.post("/api/v1/hrv/scan", json={"samples": _SAMPLES}),
        alice.post("/api/v1/hrv/adjust", json={"samples": _SAMPLES, "solar_wind_speed": 700.0}),
        alice.post("/api/v1/apollo/recommend", json={**_APOLLO, "hrv": 40}),
    ):
        assert response.status_code == 403, response.request.url
        detail = response.json()["detail"]
        assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")


def test_requests_without_readings_stay_open() -> None:
    """Readiness without an RMSSD and Apollo without HRV need no choice."""
    alice = _as("calc-plain")
    assert alice.post("/api/v1/discovery/readiness", json={}).status_code == 200
    assert alice.get("/api/v1/apollo/recommend", params=_APOLLO).status_code == 200
    assert alice.post("/api/v1/apollo/recommend", json=_APOLLO).status_code == 200


def test_an_hrv_value_in_the_url_is_refused() -> None:
    """A reading in the query string would be kept by proxies and logs; only the body takes it."""
    alice = _as("calc-url")
    refused = alice.get("/api/v1/apollo/recommend", params={**_APOLLO, "hrv": 40})
    assert refused.status_code == 400
    assert refused.json() == {
        "detail": "Send an HRV value in the body of POST /api/v1/apollo/recommend."
    }


def test_the_choice_opens_the_calculators() -> None:
    """With the choice the readings are used."""
    get_rights_store().record_grant(
        "calc-granted",
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )
    alice = _as("calc-granted")
    assert alice.post("/api/v1/discovery/polyvagal", json=_POLYVAGAL).status_code == 200
    assert (
        alice.post("/api/v1/discovery/readiness", json={"pre_hrv_rmssd": 40.0}).status_code == 200
    )
    assert alice.post("/api/v1/fnirs/fusion/validate", json=_FUSION).json()["eeg"] is True
    assert alice.post("/api/v1/hrv/scan", json={"samples": _SAMPLES}).status_code == 200
    adjust = alice.post("/api/v1/hrv/adjust", json={"samples": _SAMPLES, "solar_wind_speed": 700.0})
    assert adjust.status_code == 501
    used = alice.post("/api/v1/apollo/recommend", json={**_APOLLO, "hrv": 40})
    assert used.status_code == 200
    assert used.json()["context"]["hrv"] == 40
