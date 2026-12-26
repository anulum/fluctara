# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Routes that take EEG, fNIRS, glucose, heart or voice readings need the choice
"""EEG, fNIRS, glucose, RMSSD and voice readings need the explicit ``PUR-BIOMETRIC`` choice.

Each operation answers 403 ``privacy_choice_required`` (reason ``missing_grant``) without the
choice and does its work with it. The frontend's fixed-example fNIRS reads stay open, and a
refused CSV export charges no export unit. Withdrawing the choice deletes the measured voice
biomarker history.
"""

from __future__ import annotations

import math
import time
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from fastapi.testclient import TestClient

import fluctara.biometrics.processing as processing
from fluctara.api.v1.export_accounting import EXPORT_RESOURCE
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.billing.resource_ledger import ResourceLedger
from fluctara.config import billing_db_path
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.voiceai.suite import forget_voice_biomarkers

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

pytestmark = pytest.mark.usefixtures("pro_members")

_EEG = [20.0 * math.sin(2 * math.pi * 10.0 * k / 256.0) for k in range(512)]
_GLUCOSE = {
    "readings": [
        {"value_mg_dl": 96.0 + k, "timestamp": f"2026-11-21T{8 + k:02d}:00:00Z"} for k in range(4)
    ]
}
_OPERATIONS: list[tuple[str, dict[str, Any], int]] = [
    (
        "/api/v1/biometrics/loop/adapt",
        {"metrics": [0.8, 0.3, 0.4, 0.5], "time_s": 1.0},
        200 if processing._HAS_RUST else 503,
    ),
    ("/api/v1/protocols/iaf/from-eeg", {"signal": _EEG, "sample_rate": 256.0}, 200),
    (
        "/api/v1/fnirs/analyze/hemodynamics",
        {
            "raw_intensities": [1.0, 1.1, 1.2, 1.0],
            "baseline_intensities": [1.0, 1.0, 1.0, 1.0],
            "wavelengths": [760, 850],
            "separation_mm": 30,
        },
        200,
    ),
    ("/api/v1/fnirs/analyze/signal-quality", {"raw_data": [1.0] * 100, "sampling_rate": 10.0}, 200),
    ("/api/v1/cgm/summary", _GLUCOSE, 200),
    ("/api/v1/cgm/hourly", _GLUCOSE, 200),
    (
        "/api/v1/spaceweather/alerts/hrv-correlation",
        {"readings": [[2.0, 48.0], [4.0, 41.0], [6.0, 35.0]]},
        200,
    ),
    ("/api/v1/voiceai/voice/analyze", {"audio_samples": [0.0] * 50}, 200),
]

_WITHDRAW = "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC"


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    yield
    reset_rights_store()


def _grant(user_id: str) -> None:
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _refused_for_the_choice(response: Any) -> bool:
    detail = response.json()["detail"]
    return response.status_code == 403 and (detail["purpose"], detail["reason"]) == (
        "PUR-BIOMETRIC",
        "missing_grant",
    )


@pytest.mark.parametrize(("path", "body", "granted_status"), _OPERATIONS)
def test_readings_need_the_choice_and_are_used_with_it(
    path: str, body: dict[str, Any], granted_status: int
) -> None:
    """Without the choice the operation is refused; with it the operation runs."""
    assert _refused_for_the_choice(_as("reading-refused").post(path, json=body))
    _grant("reading-granted")
    assert _as("reading-granted").post(path, json=body).status_code == granted_status


def test_the_fixed_fnirs_examples_stay_open() -> None:
    """The frontend's example analyses carry no reading and need no choice."""
    client = _as("reading-example")
    assert client.get("/api/v1/fnirs/analyze/hemodynamics").status_code == 200
    assert client.get("/api/v1/fnirs/analyze/signal-quality").json()["quality"]


def test_withdrawal_deletes_the_voice_biomarker_history() -> None:
    """Analysed recordings leave a history; after the withdrawal it is empty."""
    _grant("voice-withdraw")
    alice = _as("voice-withdraw")
    for _ in range(2):
        analysed = alice.post("/api/v1/voiceai/voice/analyze", json={"audio_samples": [0.0] * 50})
        assert analysed.status_code == 200
    assert len(alice.get("/api/v1/voiceai/voice/history").json()["history"]) == 2

    assert alice.post(_WITHDRAW).json() == {"withdrawn": True}

    assert alice.get("/api/v1/voiceai/voice/history").json() == {"history": []}


def test_forgetting_voice_biomarkers_of_an_account_without_any_removes_nothing() -> None:
    """An account that never analysed a recording has nothing to delete."""
    assert forget_voice_biomarkers("voice-nobody", cast("Session", None)) == 0


def _export_units(owner: str) -> int:
    """Return how many export units ``owner`` has reserved, started or used now."""
    ledger = ResourceLedger(billing_db_path())
    try:
        usage = ledger.usage(owner, EXPORT_RESOURCE, now=int(time.time()))
        return usage.reserved + usage.started + usage.succeeded
    finally:
        ledger.close()


def test_a_refused_glucose_export_charges_nothing(render_client: TestClient) -> None:
    """The CSV export refuses without the choice and charges one unit once it runs."""
    refused = render_client.post("/api/v1/cgm/export/csv", json=_GLUCOSE)
    assert _refused_for_the_choice(refused)
    assert _export_units("test_user") == 0
    _grant("test_user")
    exported = render_client.post("/api/v1/cgm/export/csv", json=_GLUCOSE)
    assert exported.status_code == 200
    assert exported.text.splitlines()[0].startswith("timestamp")
    assert _export_units("test_user") == 1
