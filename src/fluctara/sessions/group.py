# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Group
"""Group/multiperson session management: rooms, participants, synchronised start.

The manager persists every room through :class:`PersistentEngineMixin`
(engine ``"group"``), so a circle created on one surface — the REST routes or
the ``/ws/group`` socket — is the same room on the other, and it survives a
process restart. One room is one ``room`` entity keyed by its unguessable
``room_id``; the host is mirrored on the store's owner column for inspection,
while read access stays member-confined in the route/WS logic via
:meth:`GroupRoom.has_member` (a room is a shared resource, not an owner-scoped
one). Callers receive value snapshots reconstructed from the store, never
aliases of live state: mutate through the manager, then re-read.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class RoomStatus(StrEnum):
    WAITING = "waiting"
    ACTIVE = "active"
    ENDED = "ended"


@dataclass
class Participant:
    user_id: str
    display_name: str
    joined_at: str = ""
    evs_score: float | None = None


@dataclass
class GroupRoom:
    room_id: str
    host_user_id: str
    protocol_id: str | None
    max_participants: int = 10
    status: RoomStatus = RoomStatus.WAITING
    participants: list[Participant] = field(default_factory=list)
    created_at: str = ""
    started_at: str | None = None
    ended_at: str | None = None

    def has_member(self, user_id: str) -> bool:
        """True if the user hosts the room or has joined as a participant.

        Membership is the read/lifecycle authorisation boundary for the REST
        group-room routes: the host — who holds the room even before taking a
        participant slot — and every joined participant may read the roster and
        end the room, while an account that is neither is treated exactly as if
        the room did not exist (no existence oracle). The `/ws/group` socket
        already confines these actions to the room the connection created or
        joined, so this predicate is the REST-side counterpart of that rule.
        """
        return self.host_user_id == user_id or any(p.user_id == user_id for p in self.participants)


def _room_from_dict(data: dict[str, Any]) -> GroupRoom:
    """Rebuild a :class:`GroupRoom` snapshot from its stored payload."""
    return GroupRoom(
        room_id=data["room_id"],
        host_user_id=data["host_user_id"],
        protocol_id=data["protocol_id"],
        max_participants=data["max_participants"],
        status=RoomStatus(data["status"]),
        participants=[Participant(**p) for p in data["participants"]],
        created_at=data["created_at"],
        started_at=data["started_at"],
        ended_at=data["ended_at"],
    )


class GroupRoomManager(PersistentEngineMixin):
    """Room lifecycle over the persistent store.

    Every mutation runs through :meth:`PersistentEngineMixin._mutate` with its
    guard inside the callback, so the decision is taken against the live stored
    state under the per-key lock: two concurrent joins cannot both pass the
    capacity check and overfill the room (the in-memory predecessor's
    check-then-append race), and a start racing an end cannot revive an ended
    room. A missing room folds into the same ``False``/``None`` the guards
    return, so callers never learn whether a rejected id exists.
    """

    _engine_name = "group"

    def __init__(self, db: Session | None = None) -> None:
        self._init_persistent(db)

    def create_room(
        self, host_user_id: str, protocol_id: str | None = None, max_participants: int = 10
    ) -> GroupRoom:
        room = GroupRoom(
            room_id=uuid.uuid4().hex[:16],
            host_user_id=host_user_id,
            protocol_id=protocol_id,
            max_participants=max_participants,
            created_at=datetime.now(UTC).isoformat(),
        )
        payload = asdict(room)
        # Normalise the enum to its wire value so both storage backends hold
        # the identical payload shape a JSON round-trip would produce.
        payload["status"] = room.status.value
        self._store("room", room.room_id, payload, user_id=host_user_id)
        return room

    def join_room(self, room_id: str, user_id: str, display_name: str) -> bool:
        joined_at = datetime.now(UTC).isoformat()

        def _join(data: dict[str, Any]) -> dict[str, Any] | None:
            if data["status"] == RoomStatus.ENDED:
                return None
            if len(data["participants"]) >= data["max_participants"]:
                return None
            if any(p["user_id"] == user_id for p in data["participants"]):
                return None
            data["participants"].append(asdict(Participant(user_id, display_name, joined_at)))
            return data

        return self._mutate("room", room_id, _join) is not None

    def start_room(self, room_id: str, host_user_id: str) -> bool:
        started_at = datetime.now(UTC).isoformat()

        def _start(data: dict[str, Any]) -> dict[str, Any] | None:
            if data["host_user_id"] != host_user_id:
                return None
            if data["status"] != RoomStatus.WAITING:
                return None
            data["status"] = RoomStatus.ACTIVE.value
            data["started_at"] = started_at
            return data

        return self._mutate("room", room_id, _start) is not None

    def end_room(self, room_id: str) -> GroupRoom | None:
        ended_at = datetime.now(UTC).isoformat()

        def _end(data: dict[str, Any]) -> dict[str, Any]:
            data["status"] = RoomStatus.ENDED.value
            data["ended_at"] = ended_at
            return data

        updated = self._mutate("room", room_id, _end)
        return _room_from_dict(updated) if updated is not None else None

    def update_evs(self, room_id: str, user_id: str, evs_score: float) -> bool:
        def _update(data: dict[str, Any]) -> dict[str, Any] | None:
            for p in data["participants"]:
                if p["user_id"] == user_id:
                    p["evs_score"] = evs_score
                    return data
            return None

        return self._mutate("room", room_id, _update) is not None

    def forget_evs(self, user_id: str) -> int:
        """Clear ``user_id``'s EVS score in every room; returns how many rooms held one.

        The score is scored from EEG, and every member of a room can read it, so all rooms
        are scanned, not only those the account hosts. Membership and names stay.
        """
        cleared = 0

        def _clear(data: dict[str, Any]) -> dict[str, Any] | None:
            for p in data["participants"]:
                if p["user_id"] == user_id and p["evs_score"] is not None:
                    p["evs_score"] = None
                    return data
            return None

        for room in self._list_entities("room", limit=None):
            if self._mutate("room", room["room_id"], _clear) is not None:
                cleared += 1
        return cleared

    def get_room(self, room_id: str) -> GroupRoom | None:
        data = self._load("room", room_id)
        return _room_from_dict(data) if data is not None else None

    def group_evs_avg(self, room_id: str) -> float | None:
        data = self._load("room", room_id)
        if data is None:
            return None
        scores = [p["evs_score"] for p in data["participants"] if p["evs_score"] is not None]
        return float(sum(scores) / len(scores)) if scores else None


def forget_group_evs(user_id: str, db: Session) -> int:
    """Clear ``user_id``'s EVS score in every group room (the ``PUR-BIOMETRIC`` forgetter)."""
    return GroupRoomManager(db).forget_evs(user_id)
