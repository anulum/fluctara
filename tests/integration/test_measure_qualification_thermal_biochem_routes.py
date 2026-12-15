# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Integration Tests for Thermal, EGG & Sweat Microfluidics Routes
"""Real-application REST tests for ``/api/v1/measure-qualifications/thermal-biochem/*``."""

from __future__ import annotations

import math
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/measure-qualifications/thermal-biochem"


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Isolate app and privacy-rights databases per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    yield
    reset_rights_store()


def _client(user_id: str | None) -> TestClient:
    client = TestClient(create_app())
    if user_id is not None:
        client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _grant_biometric(user_id: str) -> None:
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )


def _egg_payload() -> dict[str, Any]:
    fs_hz = 4.0
    t = np.arange(960, dtype=np.float64) / fs_hz
    return {
        "egg_uv": (120.0 * np.sin(2.0 * math.pi * 0.05 * t)).tolist(),
        "sampling_rate_hz": fs_hz,
    }


def _sweat_payload() -> dict[str, Any]:
    return {
        "sweat_rate_ml_h": 700.0,
        "sodium_mmol_l": 76.0,
        "fluid_loss_ml": 500.0,
        "potassium_mmol_l": 4.8,
    }


def test_thermal_biochem_routes_auth_biometric_gate_and_refusals() -> None:
    """Profiles require auth; EGG (240 s) and sweat POST routes enforce PUR-BIOMETRIC and bounds."""
    anon = _client(None)
    assert anon.get(f"{_BASE}/profiles").status_code == 401
    assert anon.post(f"{_BASE}/egg", json=_egg_payload()).status_code == 401
    assert anon.post(f"{_BASE}/sweat", json=_sweat_payload()).status_code == 401

    uid = "thermal-biochem-user"
    client = _client(uid)
    prof = client.get(f"{_BASE}/profiles")
    assert prof.status_code == 200
    body = prof.json()
    assert len(body["thermal_profiles"]) == 2
    assert all(
        p["qualification_status"] == "ADAPTER_IMPLEMENTED_UNQUALIFIED"
        for p in body["thermal_profiles"]
    )
    assert body["egg_profile"]["profile_id"] == "epigastric_egg_3cpm"
    assert body["egg_profile"]["qualification_status"] == "NOT_INTEGRATED"
    assert len(body["sweat_profiles"]) == 2
    assert all(p["qualification_status"] == "NOT_INTEGRATED" for p in body["sweat_profiles"])

    for path, payload in (("/egg", _egg_payload()), ("/sweat", _sweat_payload())):
        refused = client.post(f"{_BASE}{path}", json=payload)
        assert refused.status_code == 403
        detail = refused.json()["detail"]
        assert detail["code"] == "privacy_choice_required"
        assert detail["purpose"] == "PUR-BIOMETRIC"

    _grant_biometric(uid)
    egg_ok = client.post(f"{_BASE}/egg", json=_egg_payload())
    assert egg_ok.status_code == 200
    assert egg_ok.json()["rhythm_regime"] == "normogastria"

    egg_short = client.post(
        f"{_BASE}/egg",
        json={"egg_uv": [math.sin(i * 0.1) for i in range(240)], "sampling_rate_hz": 4.0},
    )
    assert egg_short.status_code == 400
    assert egg_short.json()["detail"] == "Invalid epigastric EGG waveform, duration, or variance."
    assert client.post(f"{_BASE}/egg", json={**_egg_payload(), "extra": 1}).status_code == 422

    sweat_ok = client.post(f"{_BASE}/sweat", json=_sweat_payload())
    assert sweat_ok.status_code == 200
    assert sweat_ok.json()["electrolyte_balance_state"] == "high_sodium_sweat_loss"

    sweat_bad = client.post(f"{_BASE}/sweat", json={**_sweat_payload(), "sodium_mmol_l": 999.0})
    assert sweat_bad.status_code == 400
    assert (
        sweat_bad.json()["detail"] == "Sweat microfluidic metrics lie outside physiological bounds."
    )

    assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }
    assert client.post(f"{_BASE}/egg", json=_egg_payload()).status_code == 403
    assert client.post(f"{_BASE}/sweat", json=_sweat_payload()).status_code == 403
