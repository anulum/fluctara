# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Readings left by the retired multi-person rooms
"""Rooms stored by the retired ``/api/v2/multiperson`` surface may still hold readings.

The routes are gone (2026-11-22), but withdrawing ``PUR-BIOMETRIC`` still clears an
account's readings in every such room, including rooms led by someone else; membership and
other participants' readings stay.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db import engine as engine_module
from fluctara.db.engine import get_session, init_db, sqlite_url_for_path
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.privacy.retired_multiperson import forget_multiperson_biometrics
from fluctara.server import _AUTH_SECRET, create_app

_READINGS = {"heart_rate": 64.0, "hrv": 48.0, "coherence": 0.7}


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A private database and a fresh rights store; the previous engine comes back after."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setattr(engine_module, "_engine", engine_module._engine)
    monkeypatch.setattr(engine_module, "_SessionLocal", engine_module._SessionLocal)
    init_db(sqlite_url_for_path(tmp_path / "multiperson.sqlite"))
    reset_rights_store()
    yield
    reset_rights_store()


def _leftover_room(room_id: str, leader: str, participants: dict[str, Any]) -> None:
    """Store a room as the retired surface left it."""
    db = get_session()
    try:
        room = {"room_id": room_id, "leader_id": leader, "participants": participants}
        db.add(
            GenericStore(
                engine="multiperson_compat",
                entity_type="room",
                entity_id=room_id,
                user_id=leader,
                data_json=json.dumps(room),
            )
        )
        db.commit()
    finally:
        db.close()


def _readings(room_id: str) -> dict[str, Any]:
    db = get_session()
    try:
        row = (
            db.query(GenericStore)
            .filter_by(engine="multiperson_compat", entity_type="room", entity_id=room_id)
            .one()
        )
        participants = json.loads(row.data_json)["participants"]
        return {uid: seat["biometrics"] for uid, seat in participants.items()}
    finally:
        db.close()


def test_the_retired_routes_are_gone() -> None:
    """Nothing answers under the retired prefix any more."""
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token('nobody', _AUTH_SECRET)}"
    assert client.post("/api/v2/multiperson/rooms", json={}).status_code == 404


def test_withdrawal_clears_left_over_readings_in_every_room() -> None:
    """Own room and another leader's room alike; the other participant's readings stay."""
    _leftover_room("own", "group-withdraw", {"group-withdraw": {"biometrics": _READINGS}})
    _leftover_room(
        "other",
        "group-leader",
        {"group-leader": {"biometrics": _READINGS}, "group-withdraw": {"biometrics": _READINGS}},
    )
    get_rights_store().record_grant(
        "group-withdraw",
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token('group-withdraw', _AUTH_SECRET)}"
    assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    assert _readings("own") == {"group-withdraw": None}
    assert _readings("other") == {"group-leader": _READINGS, "group-withdraw": None}


def test_forgetting_counts_rooms_with_readings_only() -> None:
    """Rooms where the account has no readings are not rewritten or counted."""
    _leftover_room("room-0", "group-mine", {"group-mine": {"biometrics": _READINGS}})
    _leftover_room("room-1", "group-mine", {"group-mine": {"biometrics": None}})
    db = get_session()
    try:
        assert forget_multiperson_biometrics("group-mine", db) == 1
        assert forget_multiperson_biometrics("group-mine", db) == 0
        assert forget_multiperson_biometrics("group-nobody", db) == 0
    finally:
        db.close()
