# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Integration Tests for Myography & Baropodometry Routes
"""Real-application REST tests for ``/api/v1/protocol-packages/myography/*``."""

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

_BASE = "/api/v1/protocol-packages/myography"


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


def _semg_payload() -> dict[str, Any]:
    fs_hz = 1000.0
    t = np.arange(500, dtype=np.float64) / fs_hz
    return {
        "samples_uv": (90.0 * np.sin(2.0 * math.pi * 110.0 * t)).tolist(),
        "sampling_rate_hz": fs_hz,
    }


def _baro_payload() -> dict[str, Any]:
    coords = [[-50.0, -100.0], [50.0, -100.0], [50.0, 100.0], [-50.0, 100.0]]
    frames = [
        [120.0, 100.0, 90.0, 110.0],
        [100.0, 130.0, 110.0, 90.0],
        [90.0, 110.0, 140.0, 100.0],
        [110.0, 90.0, 100.0, 130.0],
    ]
    return {
        "sensor_coords_mm": coords,
        "force_frames_n": frames,
        "sampling_rate_hz": 50.0,
    }


def test_myography_routes_auth_biometric_gate_and_refusals() -> None:
    """Profiles require auth; POST routes enforce PUR-BIOMETRIC and refuse invalid payloads."""
    anon = _client(None)
    assert anon.get(f"{_BASE}/profiles").status_code == 401
    assert anon.post(f"{_BASE}/semg", json=_semg_payload()).status_code == 401
    assert anon.post(f"{_BASE}/baropodometry", json=_baro_payload()).status_code == 401

    uid = "myo-consent-user"
    client = _client(uid)
    prof = client.get(f"{_BASE}/profiles")
    assert prof.status_code == 200
    body = prof.json()
    assert len(body["semg_profiles"]) == 5
    assert all(p["qualification_status"] == "NOT_INTEGRATED" for p in body["semg_profiles"])
    assert len(body["baropodometry_profiles"]) == 2
    assert all(
        p["qualification_status"] == "NOT_INTEGRATED" for p in body["baropodometry_profiles"]
    )
    assert body["movella_dot_profile"]["profile_id"] == "movella_dot_9dof"
    assert body["movella_dot_profile"]["qualification_status"] == "ADAPTER_IMPLEMENTED_UNQUALIFIED"

    for path, payload in (("/semg", _semg_payload()), ("/baropodometry", _baro_payload())):
        refused = client.post(f"{_BASE}{path}", json=payload)
        assert refused.status_code == 403
        detail = refused.json()["detail"]
        assert detail["code"] == "privacy_choice_required"
        assert detail["purpose"] == "PUR-BIOMETRIC"

    _grant_biometric(uid)
    semg_ok = client.post(f"{_BASE}/semg", json=_semg_payload())
    assert semg_ok.status_code == 200
    assert semg_ok.json()["jaw_clench_veto"] is True
    assert semg_ok.json()["median_frequency_hz"] == pytest.approx(110.0, abs=3.0)

    semg_flat = client.post(
        f"{_BASE}/semg", json={"samples_uv": [1.0] * 128, "sampling_rate_hz": 1000.0}
    )
    assert semg_flat.status_code == 400
    assert semg_flat.json()["detail"] == "Invalid sEMG waveform or zero-variance input."
    assert client.post(f"{_BASE}/semg", json={**_semg_payload(), "extra": 1}).status_code == 422

    baro_ok = client.post(f"{_BASE}/baropodometry", json=_baro_payload())
    assert baro_ok.status_code == 200
    assert baro_ok.json()["confidence_ellipse_area_mm2"] > 0.0

    baro_bad = client.post(
        f"{_BASE}/baropodometry",
        json={**_baro_payload(), "force_frames_n": [[0.0, 0.0, 0.0, 0.0]] * 4},
    )
    assert baro_bad.status_code == 400
    assert (
        baro_bad.json()["detail"]
        == "Invalid plantar baropodometry sensor geometry or force frames."
    )

    assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }
    assert client.post(f"{_BASE}/semg", json=_semg_payload()).status_code == 403
    assert client.post(f"{_BASE}/baropodometry", json=_baro_payload()).status_code == 403
