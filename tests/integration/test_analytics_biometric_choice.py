# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Readings recorded with a session need the biometric choice and leave with it
"""A session recorded with readings needs ``PUR-BIOMETRIC``; one without readings does not.

Withdrawing the choice empties the readings of the caller's recorded sessions, both in the
database-backed analytics and in the compatibility store, and keeps the sessions.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.analyticscompat import state
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db import engine as engine_module
from fluctara.db.engine import init_db, sqlite_url_for_path
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_READINGS = {"hrv": 55, "resting_hr": 65}


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A private database, an empty compat store and a fresh rights store per test."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setattr(engine_module, "_engine", engine_module._engine)
    monkeypatch.setattr(engine_module, "_SessionLocal", engine_module._SessionLocal)
    init_db(sqlite_url_for_path(tmp_path / "analytics.sqlite"))
    reset_rights_store()
    state._sessions.clear()
    yield
    state._sessions.clear()
    reset_rights_store()


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _compat(user_id: str, biometrics: dict[str, Any]) -> dict[str, Any]:
    now = datetime.now(UTC).isoformat()
    return {
        "user_id": user_id,
        "protocol_type": "instant_calm",
        "started_at": now,
        "ended_at": now,
        "duration_seconds": 600,
        "biometrics": biometrics,
    }


def test_readings_are_refused_and_plain_sessions_stay_open() -> None:
    """A session with readings answers 403 on both paths; without readings it is recorded."""
    user = "analytics-consent"
    alice = _as(user)
    for response in (
        alice.post("/api/v1/analytics/sessions/record", json={"biometrics": _READINGS}),
        alice.post("/api/v3/analytics/sessions/record", json=_compat(user, _READINGS)),
    ):
        assert response.status_code == 403, response.request.url
        detail = response.json()["detail"]
        assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")
    assert alice.post("/api/v1/analytics/sessions/record", json={}).status_code == 200
    plain = alice.post("/api/v3/analytics/sessions/record", json=_compat(user, {}))
    assert plain.status_code == 200


def test_withdrawal_empties_the_readings_and_keeps_the_sessions() -> None:
    """Both stores keep the caller's sessions without their readings."""
    user = "analytics-withdraw"
    get_rights_store().record_grant(
        user,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )
    alice = _as(user)
    recorded = alice.post("/api/v1/analytics/sessions/record", json={"biometrics": _READINGS})
    assert recorded.status_code == 200
    assert alice.post("/api/v1/analytics/sessions/record", json={}).status_code == 200
    compat = alice.post("/api/v3/analytics/sessions/record", json=_compat(user, _READINGS))
    assert compat.status_code == 200

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    sessions = alice.get("/api/v1/analytics/history").json()["sessions"]
    assert [item["biometrics"] for item in sessions] == [{}, {}]
    assert [entry["biometrics"] for entry in state._sessions[user]] == [{}]


def test_the_compat_forgetter_counts_changed_sessions_only() -> None:
    """Sessions without readings are not counted."""
    state._sessions["analytics-plain"] = [{"biometrics": {}}, {"biometrics": {"hrv": 50}}]
    assert state.forget_session_biometrics("analytics-plain", cast("Session", None)) == 1
    assert state.forget_session_biometrics("analytics-plain", cast("Session", None)) == 0
