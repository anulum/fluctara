# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — A room while the erasure of a member's score is pending
"""Other members never see a score whose erasure after a withdrawal has failed."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_engine, get_session
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.privacy.cleanup_recovery import retry_pending_cleanups
from fluctara.sessions.group import GroupRoomManager

_ROOMS = "/api/v1/sessions/group/rooms"
_WITHDRAW = "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC"
_HOST, *_GUESTS = _MEMBERS = ("room-host", "room-guest-1", "room-guest-2", "room-guest-3")
_LEAVING = _GUESTS[0]
pytestmark = pytest.mark.usefixtures("orm_tenant_storage")


def _token(member: str) -> str:
    """Sign one member in."""
    return create_token(member, get_auth_secret())


@pytest.fixture
def room(client: TestClient, grant_biometrics: Callable[[str], None]) -> str:
    """Seat four members who share their scores with the room, with a released average."""
    with get_session() as db:
        manager = GroupRoomManager(db)
        room_id = manager.create_room(_HOST, host_display_name=_HOST).room_id
        for guest in _GUESTS:
            assert manager.join_room(room_id, guest, guest)
        for score, member in enumerate(_MEMBERS, 70):
            grant_biometrics(member)
            assert manager.set_share(room_id, member, "room")
            assert manager.update_evs(room_id, member, float(score))
        # The first average follows a full tick of 30 s: let the four have shared earlier.
        stored = db.query(GenericStore).filter_by(engine="group", entity_type="room").one()
        data = json.loads(stored.data_json)
        data["pending_release"]["tick"] -= 3
        stored.data_json = json.dumps(data)
        db.commit()
        assert manager.group_evs_avg(room_id, _HOST) == 70.0
    return room_id


def _seen_by_host(client: TestClient, room_id: str) -> dict[str, Any]:
    """Collect the scores and the average that three routes show to the host."""
    headers = {"Authorization": f"Bearer {_token(_HOST)}"}
    views = [
        client.get(f"{_ROOMS}/{room_id}{path}", headers=headers).json()
        for path in ("", "/responses", "/evs")
    ]
    scores = [{p["user_id"]: p["evs_score"] for p in view["participants"]} for view in views[:2]]
    assert scores[0] == scores[1]
    assert views[1]["group_avg"] == views[2]["evs_avg"]
    return {**scores[0], "average": views[2]["evs_avg"]}


def test_a_failed_erasure_hides_the_score_from_the_room(client: TestClient, room: str) -> None:
    """The withdrawal takes effect for the others at once, and the retry erases the score."""
    others = {_HOST: 70.0, _GUESTS[1]: 72.0, _GUESTS[2]: 73.0}
    assert _seen_by_host(client, room) == {**others, _LEAVING: 71.0, "average": 70.0}
    with get_engine().begin() as connection:
        connection.exec_driver_sql(
            "CREATE TRIGGER keep_room BEFORE UPDATE ON generic_store WHEN OLD.engine='group' "
            "BEGIN SELECT RAISE(ABORT, 'the disk is full'); END"
        )
    refused = client.post(_WITHDRAW, headers={"Authorization": f"Bearer {_token(_LEAVING)}"})
    with get_engine().begin() as connection:
        connection.exec_driver_sql("DROP TRIGGER keep_room")
    assert refused.status_code == 503

    assert _seen_by_host(client, room) == {**others, _LEAVING: None, "average": None}
    with client.websocket_connect(f"/ws/group?token={_token(_HOST)}") as socket:
        socket.send_json({"action": "join", "room_id": room, "display_name": _HOST})
        assert socket.receive_json()["type"] == "joined"
        socket.send_json({"action": "status"})
        while (reply := socket.receive_json())["type"] != "room_status":
            assert reply["type"] == "participant_joined"
        assert reply["group_avg"] is None
        seats = reply["participants"]
        assert {p["user_id"]: p["evs_score"] for p in seats} == {**others, _LEAVING: None}

    retry_pending_cleanups()
    with get_session() as db:
        assert GroupRoomManager(db).forget_evs(_LEAVING) == 0


def test_an_unreadable_journal_hides_every_score(
    client: TestClient, room: str, tmp_path: Path
) -> None:
    """Without the journal nobody can say whose score is to be erased."""
    with closing(sqlite3.connect(tmp_path / "rights.db")) as journal:
        journal.execute("ALTER TABLE rights_pending_cleanup RENAME TO moved")
        journal.commit()
        with get_session() as db:
            view = GroupRoomManager(db).get_room(room)
        journal.execute("ALTER TABLE moved RENAME TO rights_pending_cleanup")
        journal.commit()
    assert view is not None
    assert [p.evs_score for p in view.participants] == [None] * 4
    assert _seen_by_host(client, room)[_LEAVING] == 71.0
