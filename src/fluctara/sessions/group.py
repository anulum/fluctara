# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Group
"""Group/multiperson session management: rooms, participants, synchronized start."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum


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


class GroupSessionManager:
    def __init__(self) -> None:
        self._rooms: dict[str, GroupRoom] = {}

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
        self._rooms[room.room_id] = room
        return room

    def join_room(self, room_id: str, user_id: str, display_name: str) -> bool:
        room = self._rooms.get(room_id)
        if room is None or room.status == RoomStatus.ENDED:
            return False
        if len(room.participants) >= room.max_participants:
            return False
        if any(p.user_id == user_id for p in room.participants):
            return False
        room.participants.append(Participant(user_id, display_name, datetime.now(UTC).isoformat()))
        return True

    def start_room(self, room_id: str, host_user_id: str) -> bool:
        room = self._rooms.get(room_id)
        if room is None or room.host_user_id != host_user_id:
            return False
        if room.status != RoomStatus.WAITING:
            return False
        room.status = RoomStatus.ACTIVE
        room.started_at = datetime.now(UTC).isoformat()
        return True

    def end_room(self, room_id: str) -> GroupRoom | None:
        room = self._rooms.get(room_id)
        if room is None:
            return None
        room.status = RoomStatus.ENDED
        room.ended_at = datetime.now(UTC).isoformat()
        return room

    def update_evs(self, room_id: str, user_id: str, evs_score: float) -> bool:
        room = self._rooms.get(room_id)
        if room is None:
            return False
        for p in room.participants:
            if p.user_id == user_id:
                p.evs_score = evs_score
                return True
        return False

    def get_room(self, room_id: str) -> GroupRoom | None:
        return self._rooms.get(room_id)

    def group_evs_avg(self, room_id: str) -> float | None:
        room = self._rooms.get(room_id)
        if room is None:
            return None
        scores = [p.evs_score for p in room.participants if p.evs_score is not None]
        return sum(scores) / len(scores) if scores else None
