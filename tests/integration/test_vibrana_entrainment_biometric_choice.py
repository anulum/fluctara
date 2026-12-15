# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — VIBRANA entrainment readings need the biometric choice
"""Readings sent to the VIBRANA entrainment bridge are biometric.

``/sync/audio-biometric`` with ``biometrics`` needs ``PUR-BIOMETRIC``; audio alone does not.
Withdrawing the choice clears the caller's last visual parameters, which HRV may have scaled,
and keeps the caller's sync settings.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.vibranaentrainmentcompat as bridge
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_BASE = "/api/v2/vibrana-entrainment"
_AUDIO = {"audio_freq": 10.0, "coherence": 0.6, "amplitude": 0.5}


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Empty bridge state, a fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    bridge._states.clear()
    yield
    bridge._states.clear()
    reset_rights_store()


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _grant(user_id: str) -> None:
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )


def test_readings_are_refused_and_audio_alone_stays_open() -> None:
    """With readings the sync answers 403; audio alone still computes parameters."""
    alice = _as("vibrana-consent")
    refused = alice.post(
        f"{_BASE}/sync/audio-biometric", json={"audio": _AUDIO, "biometrics": {"hrv_rmssd": 60.0}}
    )
    assert refused.status_code == 403
    detail = refused.json()["detail"]
    assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")
    assert alice.post(f"{_BASE}/sync/audio-biometric", json={"audio": _AUDIO}).status_code == 200


def test_withdrawal_clears_the_hrv_scaled_parameters_and_keeps_the_settings() -> None:
    """After a withdrawal the last parameters are gone; the sync mode stays."""
    _grant("vibrana-withdraw")
    alice = _as("vibrana-withdraw")
    configured = alice.post(
        f"{_BASE}/configure", json={"sync_mode": "biometric_adaptive", "harmonic_divisor": 2}
    )
    assert configured.status_code == 200
    scaled = alice.post(
        f"{_BASE}/sync/audio-biometric", json={"audio": _AUDIO, "biometrics": {"hrv_rmssd": 60.0}}
    )
    assert scaled.status_code == 200
    assert bridge._states["vibrana-withdraw"]["last_visual_params"] is not None

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    state = bridge._states["vibrana-withdraw"]
    assert state["last_visual_params"] is None
    assert state["sync_mode"] == "biometric_adaptive"


def test_forgetting_creates_no_state() -> None:
    """Forgetting an account without state or without parameters reports nothing."""
    nobody = cast("Session", None)
    assert bridge.forget_entrainment_biometrics("vibrana-nobody", nobody) == 0
    assert "vibrana-nobody" not in bridge._states
    bridge._states["vibrana-idle"] = bridge._new_state()
    assert bridge.forget_entrainment_biometrics("vibrana-idle", nobody) == 0
