# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Readings recorded with an outcome need the biometric choice and leave with it
"""An outcome recorded with readings needs ``PUR-BIOMETRIC``; one without readings does not.

Withdrawing the choice empties the readings of the caller's recorded outcomes and keeps the
outcomes with their scores.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db import engine as engine_module
from fluctara.db.engine import init_db, sqlite_url_for_path
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

_OUTCOMES = "/api/v1/data/outcomes"
_OUTCOME = {"session_id": "s1", "protocol_id": "p1", "pre_score": 3.0, "post_score": 8.0}


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A private database and a fresh rights store; the previous engine comes back after."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setattr(engine_module, "_engine", engine_module._engine)
    monkeypatch.setattr(engine_module, "_SessionLocal", engine_module._SessionLocal)
    init_db(sqlite_url_for_path(tmp_path / "data.sqlite"))
    reset_rights_store()
    yield
    reset_rights_store()


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def test_readings_are_refused_and_plain_outcomes_stay_open() -> None:
    """An outcome with readings answers 403; one without readings is recorded."""
    alice = _as("data-consent")
    refused = alice.post(_OUTCOMES, json={**_OUTCOME, "biometrics": {"hrv": 50}})
    assert refused.status_code == 403
    detail = refused.json()["detail"]
    assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")
    assert alice.post(_OUTCOMES, json=_OUTCOME).status_code == 200


def test_withdrawal_empties_readings_and_keeps_outcomes() -> None:
    """Both outcomes stay; the readings recorded with one of them go."""
    user = "data-withdraw"
    get_rights_store().record_grant(
        user,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )
    alice = _as(user)
    assert alice.post(_OUTCOMES, json={**_OUTCOME, "biometrics": {"hrv": 50}}).status_code == 200
    assert alice.post(_OUTCOMES, json=_OUTCOME).status_code == 200

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    outcomes = alice.get(_OUTCOMES).json()["outcomes"]
    assert [item["biometrics"] for item in outcomes] == [{}, {}]
    assert sorted(item["post_score"] for item in outcomes) == [8.0, 8.0]
