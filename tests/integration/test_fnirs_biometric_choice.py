# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — fNIRS recordings and trainings need the biometric choice and leave with it
"""fNIRS sessions and neurofeedback trainings are brain readings.

Starting a recording, starting a training and feeding values back need ``PUR-BIOMETRIC``
(an explicit grant); withdrawing that choice deletes the account's sessions and trainings
while connected-device records, which are equipment, stay.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.fnirs.suite import FNIRSSuite
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

_engine = create_engine(
    "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _Session()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fresh database and a fresh rights store for every test."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    Base.metadata.drop_all(bind=_engine)
    Base.metadata.create_all(bind=_engine)
    yield
    reset_rights_store()


def _as(user_id: str) -> TestClient:
    client = TestClient(_app)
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


def test_recordings_trainings_and_feedback_need_the_biometric_choice() -> None:
    """Without the choice every collecting route answers 403 and nothing is stored."""
    alice = _as("fn-consent")
    refused = alice.post("/api/v1/fnirs/session/start", json={"device": "generic"})
    assert refused.status_code == 403
    assert refused.json()["detail"]["reason"] == "missing_grant"
    assert refused.json()["detail"]["purpose"] == "PUR-BIOMETRIC"
    assert alice.post("/api/v1/fnirs/training/start", json={"session_id": "s1"}).status_code == 403
    assert (
        alice.post("/api/v1/fnirs/training/t1/feedback", json={"values": {"hbo": 0.1}}).status_code
        == 403
    )
    with _Session() as db:
        assert FNIRSSuite(db).list_sessions(user_id="fn-consent") == []


def test_withdrawal_deletes_recordings_and_trainings_but_keeps_devices() -> None:
    """Granted, the routes record; withdrawn, the readings go and the equipment stays."""
    _grant_biometric("fn-withdraw")
    alice = _as("fn-withdraw")
    device = alice.post("/api/v1/fnirs/device/connect", json={"device": "sensai"})
    assert device.status_code == 200
    session_id = alice.post("/api/v1/fnirs/session/start", json={"device": "generic"}).json()["id"]
    training_id = alice.post(
        "/api/v1/fnirs/training/start", json={"session_id": session_id}
    ).json()["id"]
    fed = alice.post(
        f"/api/v1/fnirs/training/{training_id}/feedback", json={"values": {"hbo": 0.2}}
    )
    assert fed.status_code == 200

    withdrawn = alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC")
    assert withdrawn.json() == {"withdrawn": True}

    assert alice.get("/api/v1/fnirs/session/active").json()["sessions"] == []
    _grant_biometric("fn-withdraw")
    gone = alice.post(
        f"/api/v1/fnirs/training/{training_id}/feedback", json={"values": {"hbo": 0.3}}
    )
    assert gone.status_code == 404
    assert len(alice.get("/api/v1/fnirs/device/list").json()["devices"]) == 1


def test_forget_biometric_counts_only_the_owners_records() -> None:
    """Another account's readings are untouched and the count says what went."""
    with _Session() as db:
        suite = FNIRSSuite(db)
        mine = suite.start_session("fn-mine", "generic", None)
        suite.start_session("fn-other", "generic", None)
        suite.neurofeedback.start_training(mine["id"], "focus_training", "fn-mine", 3)
        assert suite.forget_biometric("fn-mine") == 2
        assert suite.forget_biometric("fn-mine") == 0
        assert len(suite.list_sessions(user_id="fn-other")) == 1


@pytest.mark.parametrize(
    ("route", "readings", "field", "expected", "example"),
    [
        ("activation", {"baseline": 2.0, "current": 1.0}, "delta", -1.0, 0.5),
        ("laterality", {"left": 1.0, "right": 3.0}, "laterality_index", -0.5, 0.2),
    ],
)
def test_cortical_comparison_choice(
    route: str, readings: dict[str, float], field: str, expected: float, example: float
) -> None:
    """Only the consenting account may submit readings. Fixed examples stay available."""
    path = f"/api/v1/fnirs/analyze/{route}"
    alice = _as("fn-compare")
    refused = alice.post(path, json=readings)
    assert refused.status_code == 403
    assert refused.json()["detail"]["reason"] == "missing_grant"
    assert refused.json()["detail"]["purpose"] == "PUR-BIOMETRIC"
    assert alice.get(path).json()[field] == example

    _grant_biometric("fn-compare")
    assert alice.post(path, json=readings).json()[field] == expected
    assert _as("fn-other").post(path, json=readings).status_code == 403

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }
    assert alice.post(path, json=readings).status_code == 403
    assert alice.get(path).json()[field] == example
