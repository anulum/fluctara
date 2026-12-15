# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Readings sent with session updates and coaching need the biometric choice
"""A coherence reading for the healing simulation, a biometric context for the coach and an
HRV coherence log for an assessment session need ``PUR-BIOMETRIC``.

The same requests without readings stay open. Withdrawing the choice drops the assessment
sessions' biofeedback logs and keeps the other logs.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.chakraassessmentsession as chakra
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db import engine as engine_module
from fluctara.db.engine import init_db, sqlite_url_for_path
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

_CHAKRA = "/api/v1/analytics/session"


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A private database, empty assessment sessions and a fresh rights store per test."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setattr(engine_module, "_engine", engine_module._engine)
    monkeypatch.setattr(engine_module, "_SessionLocal", engine_module._SessionLocal)
    init_db(sqlite_url_for_path(tmp_path / "context.sqlite"))
    reset_rights_store()
    chakra._SESSIONS.clear()
    yield
    chakra._SESSIONS.clear()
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


def test_readings_are_refused_and_plain_requests_stay_open() -> None:
    """Each request with a reading answers 403; without one it works."""
    alice = _as("context-consent")
    assert alice.post("/api/v1/lazarus/sessions/start", json={}).status_code == 200
    coach = alice.post("/api/v1/coach/start", json={}).json()["session_id"]
    chakra_id = alice.post(f"{_CHAKRA}/start").json()["session"]["session_id"]
    for response in (
        alice.post("/api/v1/lazarus/sessions/update", json={"biometric_coherence": 0.6}),
        alice.post(
            f"/api/v1/coach/{coach}/message",
            json={"text": "How am I doing?", "biometric_context": "HRV: 42 ms"},
        ),
        alice.post(f"{_CHAKRA}/{chakra_id}/log/biofeedback", json={"hrv_coherence": 0.7}),
    ):
        assert response.status_code == 403, response.request.url
        detail = response.json()["detail"]
        assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")
    assert alice.post("/api/v1/lazarus/sessions/update", json={"dt": 0.1}).status_code == 200
    message = alice.post(f"/api/v1/coach/{coach}/message", json={"text": "How am I doing?"})
    assert message.status_code == 200


def test_withdrawal_drops_biofeedback_logs_and_keeps_the_others() -> None:
    """The HRV coherence logs go; a frequency log and the session stay."""
    user = "context-withdraw"
    for user_id in (user, "context-other"):
        _grant(user_id)
    alice = _as(user)
    bob = _as("context-other")
    theirs = bob.post(f"{_CHAKRA}/start").json()["session"]["session_id"]
    assert (
        bob.post(f"{_CHAKRA}/{theirs}/log/biofeedback", json={"hrv_coherence": 0.5}).status_code
        == 200
    )
    session_id = alice.post(f"{_CHAKRA}/start").json()["session"]["session_id"]
    logged = alice.post(f"{_CHAKRA}/{session_id}/log/biofeedback", json={"hrv_coherence": 0.7})
    assert logged.status_code == 200
    frequency = alice.post(
        f"{_CHAKRA}/{session_id}/log/frequency", params={"carrier_freq": 200, "beat_freq": 10}
    )
    assert frequency.status_code == 200
    assert alice.post("/api/v1/lazarus/sessions/start", json={}).status_code == 200
    update = alice.post("/api/v1/lazarus/sessions/update", json={"biometric_coherence": 0.6})
    assert update.status_code == 200

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    logs = alice.get(f"{_CHAKRA}/{session_id}").json()["session"]["logs"]
    assert [log["kind"] for log in logs] == ["frequency"]
    their_logs = bob.get(f"{_CHAKRA}/{theirs}").json()["session"]["logs"]
    assert [log["kind"] for log in their_logs] == ["biofeedback"]
