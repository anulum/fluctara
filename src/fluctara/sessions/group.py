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


class ShareScope(StrEnum):
    """With whom a participant shares their own EVS score in a room; ``none`` by default."""

    NONE = "none"
    AGGREGATE = "aggregate"
    HOST = "host"
    ROOM = "room"


#: The scopes a participant may choose, as their wire values.
SHARE_SCOPES: frozenset[str] = frozenset(scope.value for scope in ShareScope)

#: Room size bounds: two make a group, ten is the most a room holds (owner decision 2026-11-22).
MIN_PARTICIPANTS = 2
MAX_PARTICIPANTS = 10

#: Fewest sharing participants for a group average to be given, so that no single
#: participant's score can be read off it (owner decision 2026-11-22).
MIN_AGGREGATE_SHARERS = 3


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
    share: str = ShareScope.NONE.value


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

    def score_visible_to(self, participant: Participant, viewer: str) -> bool:
        """Say whether ``viewer`` (a member) may see ``participant``'s own score.

        Always the participant; the host when the participant shares with the host or the
        room; every member when they share with the room. ``aggregate`` and ``none`` show the
        score to nobody else.
        """
        if participant.user_id == viewer or participant.share == ShareScope.ROOM.value:
            return True
        return participant.share == ShareScope.HOST.value and viewer == self.host_user_id

    def shared_average_for(self, viewer: str) -> float | None:
        """Return the average of the shared scores as ``viewer`` may receive it.

        Taken over the participants who share at all (``share`` other than ``none``) and have a
        score. ``None`` below :data:`MIN_AGGREGATE_SHARERS` of them, and ``None`` when exactly
        one of them is hidden from ``viewer``: knowing the others, the viewer could subtract
        and read that one score off. With two or more hidden, no single one can be.
        """
        shared = [
            p
            for p in self.participants
            if p.share != ShareScope.NONE.value and p.evs_score is not None
        ]
        if len(shared) < MIN_AGGREGATE_SHARERS:
            return None
        if sum(1 for p in shared if not self.score_visible_to(p, viewer)) == 1:
            return None
        return float(sum(p.evs_score for p in shared if p.evs_score is not None) / len(shared))

    def roster_for(self, viewer: str) -> list[dict[str, Any]]:
        """Return the participants as ``viewer`` may see them.

        Every row has the account id, display name and join time; ``evs_score`` is the score
        only where :meth:`score_visible_to` allows (else ``None``), and only the viewer's own
        row carries ``share``.
        """
        rows: list[dict[str, Any]] = []
        for p in self.participants:
            row: dict[str, Any] = {
                "user_id": p.user_id,
                "display_name": p.display_name,
                "joined_at": p.joined_at,
                "evs_score": p.evs_score if self.score_visible_to(p, viewer) else None,
            }
            if p.user_id == viewer:
                row["share"] = p.share
            rows.append(row)
        return rows

    def view_for(self, viewer: str) -> dict[str, Any]:
        """Return the room's wire shape for ``viewer``, with :meth:`roster_for` as its roster."""
        view = asdict(self)
        view["status"] = self.status.value
        view["participants"] = self.roster_for(viewer)
        return view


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
        self,
        host_user_id: str,
        protocol_id: str | None = None,
        max_participants: int = MAX_PARTICIPANTS,
    ) -> GroupRoom:
        """Open a waiting room hosted by ``host_user_id`` for 2 to 10 participants.

        Raises ``ValueError`` for a capacity outside :data:`MIN_PARTICIPANTS` to
        :data:`MAX_PARTICIPANTS`.
        """
        if not MIN_PARTICIPANTS <= max_participants <= MAX_PARTICIPANTS:
            raise ValueError(f"max_participants must be {MIN_PARTICIPANTS} to {MAX_PARTICIPANTS}")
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

    def leave_room(self, room_id: str, user_id: str) -> tuple[GroupRoom, bool] | None:
        """Remove ``user_id``'s seat with its score and choice; the host leaving ends the room.

        Returns the room after the change and whether this leave ended it, or ``None`` when
        ``user_id`` neither sits in it nor hosts it, or is its host with no seat in a room
        that already ended (nothing left to change). A host who leaves a room that has not
        ended ends it for everyone (a host's socket dropping does not; only this leave).
        """
        ended_at = datetime.now(UTC).isoformat()
        ended_now = False

        def _leave(data: dict[str, Any]) -> dict[str, Any] | None:
            nonlocal ended_now
            seats = [p for p in data["participants"] if p["user_id"] != user_id]
            seated = len(seats) != len(data["participants"])
            ends = data["host_user_id"] == user_id and data["status"] != RoomStatus.ENDED.value
            if not seated and not ends:
                return None
            data["participants"] = seats
            if ends:
                data["status"] = RoomStatus.ENDED.value
                data["ended_at"] = ended_at
                ended_now = True
            return data

        updated = self._mutate("room", room_id, _leave)
        return (_room_from_dict(updated), ended_now) if updated is not None else None

    def update_evs(self, room_id: str, user_id: str, evs_score: float) -> bool:
        def _update(data: dict[str, Any]) -> dict[str, Any] | None:
            for p in data["participants"]:
                if p["user_id"] == user_id:
                    p["evs_score"] = evs_score
                    return data
            return None

        return self._mutate("room", room_id, _update) is not None

    def forget_evs(self, user_id: str) -> int:
        """Clear ``user_id``'s EVS score and sharing choice in every room; returns how many changed.

        The score is scored from EEG and may be shared with other members, so all rooms are
        scanned, not only those the account hosts. The choice returns to ``none``; membership
        and names stay.
        """
        cleared = 0

        def _clear(data: dict[str, Any]) -> dict[str, Any] | None:
            for p in data["participants"]:
                shared = p.get("share", ShareScope.NONE.value) != ShareScope.NONE.value
                if p["user_id"] == user_id and (p["evs_score"] is not None or shared):
                    p["evs_score"] = None
                    p["share"] = ShareScope.NONE.value
                    return data
            return None

        for room in self._list_entities("room", limit=None):
            if self._mutate("room", room["room_id"], _clear) is not None:
                cleared += 1
        return cleared

    def get_room(self, room_id: str) -> GroupRoom | None:
        data = self._load("room", room_id)
        return _room_from_dict(data) if data is not None else None

    def group_evs_avg(self, room_id: str, viewer: str) -> float | None:
        """Return the room's average as ``viewer`` may get it; ``None`` for a missing room."""
        room = self.get_room(room_id)
        return room.shared_average_for(viewer) if room is not None else None

    def set_share(self, room_id: str, user_id: str, share: str) -> bool:
        """Set the participant's :class:`ShareScope`; ``False`` when they are not in the room.

        Raises ``ValueError`` for a scope outside :data:`SHARE_SCOPES`.
        """
        if share not in SHARE_SCOPES:
            raise ValueError(f"share must be one of: {', '.join(sorted(SHARE_SCOPES))}")

        def _set(data: dict[str, Any]) -> dict[str, Any] | None:
            for p in data["participants"]:
                if p["user_id"] == user_id:
                    p["share"] = share
                    return data
            return None

        return self._mutate("room", room_id, _set) is not None


def forget_group_evs(user_id: str, db: Session) -> int:
    """Clear ``user_id``'s EVS score and choice in every group room (biometric forgetter)."""
    return GroupRoomManager(db).forget_evs(user_id)
