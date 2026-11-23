# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Group Sessions

from __future__ import annotations

from typing import Any

import pytest

from fluctara.sessions.group import GroupRoomManager, RoomStatus
from tests.group_clock_support import install_group_clock


def _mgr() -> Any:
    return GroupRoomManager()


def test_create_room() -> None:
    room = _mgr().create_room("host1", "instant_calm", 5)
    assert room.room_id is not None
    assert room.status == RoomStatus.WAITING


def test_join_room() -> None:
    mgr = _mgr()
    room = mgr.create_room("host1")
    assert mgr.join_room(room.room_id, "u1", "Alice") is True
    assert len(mgr.get_room(room.room_id).participants) == 1


def test_join_full_room() -> None:
    mgr = _mgr()
    room = mgr.create_room("host1", max_participants=2)
    mgr.join_room(room.room_id, "u1", "Alice")
    mgr.join_room(room.room_id, "u2", "Bob")
    assert mgr.join_room(room.room_id, "u3", "Carol") is False


def test_no_duplicate_join() -> None:
    mgr = _mgr()
    room = mgr.create_room("host1")
    mgr.join_room(room.room_id, "u1", "Alice")
    assert mgr.join_room(room.room_id, "u1", "Alice") is False


def test_start_room() -> None:
    mgr = _mgr()
    room = mgr.create_room("host1")
    assert mgr.start_room(room.room_id, "host1") is True
    assert mgr.get_room(room.room_id).status == RoomStatus.ACTIVE


def test_start_wrong_host() -> None:
    mgr = _mgr()
    room = mgr.create_room("host1")
    assert mgr.start_room(room.room_id, "intruder") is False


def test_end_room() -> None:
    mgr = _mgr()
    room = mgr.create_room("host1")
    mgr.start_room(room.room_id, "host1")
    ended = mgr.end_room(room.room_id)
    assert ended.status == RoomStatus.ENDED


def test_update_evs() -> None:
    mgr = _mgr()
    room = mgr.create_room("host1")
    mgr.join_room(room.room_id, "u1", "Alice")
    assert mgr.update_evs(room.room_id, "u1", 75.0) is True
    assert mgr.get_room(room.room_id).participants[0].evs_score == 75.0


def test_group_evs_avg(monkeypatch: pytest.MonkeyPatch) -> None:
    """Three sharers give the released band one whole tick after the set formed."""
    clock = install_group_clock(monkeypatch)
    mgr = _mgr()
    room = mgr.create_room("host1")
    mgr.join_room(room.room_id, "u1", "A")
    mgr.join_room(room.room_id, "u2", "B")
    mgr.join_room(room.room_id, "u3", "C")
    for uid, score in (("u1", 80.0), ("u2", 60.0), ("u3", 70.0)):
        mgr.update_evs(room.room_id, uid, score)
    assert mgr.group_evs_avg(room.room_id, "host1") is None
    for uid in ("u1", "u2", "u3"):
        mgr.set_share(room.room_id, uid, "aggregate")
    assert mgr.group_evs_avg(room.room_id, "host1") is None
    clock.advance_ticks(2)
    assert mgr.group_evs_avg(room.room_id, "host1") == 70.0
