# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session recordings of readings need the biometric choice and leave with it
"""Recording samples that carry readings need ``PUR-BIOMETRIC``; protocol-only samples do not.

Withdrawing the choice deletes the recording samples of the caller's sessions; the sessions and
other accounts' recordings stay.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.api.v1.sessions import set_store
from fluctara.db.sessions import SessionStore
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

_READING = {"t_s": 1.0, "hrv_rmssd": 44.0, "eeg_alpha": 12.0}
_PROTOCOL_ONLY = {"t_s": 2.0, "phase_name": "induction", "target_hz": 10.0}


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fresh session store, a fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    set_store(SessionStore())
    yield
    reset_rights_store()


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _record(client: TestClient, session_id: str, sample: Mapping[str, object]) -> int:
    response = client.post(
        f"/api/v1/sessions/{session_id}/recording", json={"samples": [dict(sample)]}
    )
    return int(response.status_code)


def test_readings_are_refused_and_protocol_samples_stay_open() -> None:
    """A sample with readings answers 403; a protocol-only sample is recorded."""
    alice = _as("recording-consent")
    session_id = alice.post("/api/v1/sessions", json={}).json()["id"]
    refused = alice.post(f"/api/v1/sessions/{session_id}/recording", json={"samples": [_READING]})
    assert refused.status_code == 403
    detail = refused.json()["detail"]
    assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")
    assert _record(alice, session_id, _PROTOCOL_ONLY) == 200


def test_withdrawal_deletes_the_callers_recordings_only() -> None:
    """The caller's samples go; the session and another account's samples stay."""
    for user_id in ("recording-withdraw", "recording-other"):
        get_rights_store().record_grant(
            user_id,
            "PUR-BIOMETRIC",
            notice_version_for("PUR-BIOMETRIC"),
            granted=True,
            decision_code="test.granted",
        )
    alice = _as("recording-withdraw")
    bob = _as("recording-other")
    mine = alice.post("/api/v1/sessions", json={}).json()["id"]
    theirs = bob.post("/api/v1/sessions", json={}).json()["id"]
    assert _record(alice, mine, _READING) == 200
    assert _record(bob, theirs, _READING) == 200

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    assert alice.get(f"/api/v1/sessions/{mine}/recording").json()["sample_count"] == 0
    assert alice.get(f"/api/v1/sessions/{mine}").status_code == 200
    assert bob.get(f"/api/v1/sessions/{theirs}/recording").json()["sample_count"] == 1
