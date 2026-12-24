# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Readings recorded with a clinical outcome need the biometric choice
"""EVS values computed from EEG, band powers and HRV metrics need ``PUR-BIOMETRIC``.

An outcome with only a protocol and a duration needs no choice. Withdrawing the choice resets
the readings of the caller's outcomes to the no-data values and keeps the outcomes.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import fluctara.api.v1.clinical as clinical
from fluctara.api.v1.privacy import reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET

_PLAIN = {"protocol_id": "deep_focus", "duration_s": 600.0}
_READINGS = {
    **_PLAIN,
    "evs_grade": "B",
    "evs_avg": 0.62,
    "evs_peak": 0.81,
    "band_powers_avg": {"alpha": 12.0},
    "hrv_metrics": {"rmssd": 44.0},
}


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A private outcome store, a fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    previous = clinical._tracker
    clinical._tracker = None
    try:
        yield
    finally:
        clinical.reset_outcome_tracker()
        clinical._tracker = previous
        reset_rights_store()


def _as(app: FastAPI, user_id: str) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def test_readings_are_refused_and_plain_outcomes_stay_open(app: FastAPI) -> None:
    """An outcome with EVS or readings answers 403; protocol and duration alone are recorded."""
    alice = _as(app, "clinical-consent")
    refused = alice.post("/api/v1/clinical/record", json=_READINGS)
    assert refused.status_code == 403
    detail = refused.json()["detail"]
    assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")
    assert alice.post("/api/v1/clinical/record", json=_PLAIN).status_code == 200


def test_withdrawal_resets_readings_and_keeps_outcomes(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """The caller's outcomes keep protocol and duration; another account's keep everything."""
    for user_id in ("clinical-withdraw", "clinical-other"):
        grant_biometrics(user_id)
    alice = _as(app, "clinical-withdraw")
    bob = _as(app, "clinical-other")
    assert alice.post("/api/v1/clinical/record", json=_READINGS).status_code == 200
    assert alice.post("/api/v1/clinical/record", json=_PLAIN).status_code == 200
    assert bob.post("/api/v1/clinical/record", json=_READINGS).status_code == 200

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    denied = alice.post("/api/v1/clinical/record", json=_READINGS)
    assert denied.status_code == 403
    assert [o["evs_grade"] for o in bob.get("/api/v1/clinical/outcomes").json()["outcomes"]] == [
        "B"
    ]
    tracker = clinical._tracker
    assert tracker is not None
    mine = tracker.list_recent(user_id="clinical-withdraw")
    assert [(o.evs_grade, o.evs_avg, o.band_powers_avg, o.hrv_metrics) for o in mine] == [
        ("F", 0.0, {}, None),
        ("F", 0.0, {}, None),
    ]
    assert [o.duration_s for o in mine] == [600.0, 600.0]
    theirs = tracker.list_recent(user_id="clinical-other")
    assert [o.evs_grade for o in theirs] == ["B"]
    assert tracker.forget_biometrics("clinical-withdraw") == 0
