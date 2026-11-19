# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Group-session readings need the biometric choice and leave with it
"""A participant's readings are biometric and every member of the room sees them.

A biometric update needs ``PUR-BIOMETRIC``. Withdrawing the choice clears the account's
readings in every room it takes part in, including rooms led by someone else; membership and
other participants' readings stay.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.multipersoncompat import _MultipersonStore, forget_multiperson_biometrics
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db import engine as engine_module
from fluctara.db.engine import get_session, init_db
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v2/multiperson"
_READINGS = {"heart_rate": 64.0, "hrv": 48.0, "coherence": 0.7}


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A private database and a fresh rights store; the previous engine comes back after."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setattr(engine_module, "_engine", engine_module._engine)
    monkeypatch.setattr(engine_module, "_SessionLocal", engine_module._SessionLocal)
    init_db(f"sqlite:///{tmp_path / 'multiperson.sqlite'}")
    reset_rights_store()
    yield
    reset_rights_store()


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _grant(user_id: str) -> None:
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        PURPOSE_REGISTRY_VERSION,
        granted=True,
        decision_code="test.granted",
    )


def _room(leader: TestClient, *members: tuple[TestClient, str]) -> dict[str, Any]:
    created = leader.post(f"{_BASE}/rooms", json={"name": "Group", "username": "leader"})
    assert created.status_code == 200
    room: dict[str, Any] = created.json()
    for client, name in members:
        joined = client.post(f"{_BASE}/rooms/join/{room['join_code']}", json={"username": name})
        assert joined.status_code == 200
    return room


def _readings(viewer: TestClient, room_id: str) -> dict[str, Any]:
    participants = viewer.get(f"{_BASE}/rooms/{room_id}").json()["participants"]
    return {item["id"]: item["biometrics"] for item in participants}


def test_an_update_is_refused_without_the_choice() -> None:
    """Without the choice the update answers 403 and the slot stays empty."""
    alice = _as("group-consent")
    room = _room(alice)
    refused = alice.post(f"{_BASE}/rooms/{room['id']}/biometrics", json=_READINGS)
    assert refused.status_code == 403
    detail = refused.json()["detail"]
    assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")
    assert _readings(alice, room["id"]) == {"group-consent": None}


def test_withdrawal_clears_the_readings_in_every_room() -> None:
    """The account's readings go from its own room and from a room someone else leads."""
    for user_id in ("group-withdraw", "group-leader"):
        _grant(user_id)
    alice = _as("group-withdraw")
    leader = _as("group-leader")
    own = _room(alice)
    other = _room(leader, (alice, "alice"))
    for room_id in (own["id"], other["id"]):
        sent = alice.post(f"{_BASE}/rooms/{room_id}/biometrics", json=_READINGS)
        assert sent.status_code == 200
    assert leader.post(f"{_BASE}/rooms/{other['id']}/biometrics", json=_READINGS).status_code == 200

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    assert _readings(alice, own["id"]) == {"group-withdraw": None}
    seen_by_leader = _readings(leader, other["id"])
    assert seen_by_leader["group-withdraw"] is None
    assert seen_by_leader["group-leader"] == _READINGS


def test_forgetting_counts_rooms_with_readings_only() -> None:
    """Rooms where the account has no readings are not rewritten or counted."""
    db = get_session()
    try:
        store = _MultipersonStore(db)
        for index, readings in enumerate((_READINGS, None)):
            store.save_room(
                {
                    "room_id": f"room-{index}",
                    "room_code": f"CODE{index}",
                    "leader_id": "group-mine",
                    "participants": {"group-mine": {"biometrics": readings}},
                }
            )
        assert forget_multiperson_biometrics("group-mine", db) == 1
        assert forget_multiperson_biometrics("group-mine", db) == 0
        assert forget_multiperson_biometrics("group-nobody", db) == 0
    finally:
        db.close()
