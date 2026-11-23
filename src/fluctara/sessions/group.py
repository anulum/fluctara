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

import secrets
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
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


#: Seconds between the host's start and the moment every member begins playing.
MIN_LEAD_SECONDS = 2
MAX_LEAD_SECONDS = 30
DEFAULT_LEAD_SECONDS = 5


def epoch_ms(moment: datetime) -> int:
    """Return ``moment`` as integer milliseconds since the Unix epoch (the wire clock)."""
    return int(moment.timestamp() * 1000)


#: Join-code characters: upper-case letters and digits without the look-alikes I, O, 0, 1.
JOIN_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
#: Join-code length; six of 32 characters is about 30 bits.
JOIN_CODE_LENGTH = 6
#: Failed join-code attempts one account may make within :data:`JOIN_FAILURE_WINDOW`.
JOIN_FAILURE_LIMIT = 10
#: The sliding window the failures are counted in.
JOIN_FAILURE_WINDOW = timedelta(minutes=10)


class JoinAttemptsExceededError(Exception):
    """An account made :data:`JOIN_FAILURE_LIMIT` failed join-code attempts in the window."""


def normalise_join_code(code: str) -> str:
    """Return ``code`` as stored: surrounding spaces dropped, letters upper-cased."""
    return code.strip().upper()


def _new_join_code() -> str:
    return "".join(secrets.choice(JOIN_CODE_ALPHABET) for _ in range(JOIN_CODE_LENGTH))


class RoomVisibility(StrEnum):
    """Who may find and join a room by its id: the invited, or also the host's friends."""

    INVITE = "invite"
    FRIENDS = "friends"


#: The visibilities a host may choose, as their wire values.
ROOM_VISIBILITIES: frozenset[str] = frozenset(v.value for v in RoomVisibility)


class RoomStatus(StrEnum):
    """A room's stage: waiting to start, running, paused by the host, or ended."""

    WAITING = "waiting"
    ACTIVE = "active"
    PAUSED = "paused"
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
    join_code: str = ""
    paused_at: str | None = None
    paused_ms: int = 0
    visibility: str = RoomVisibility.INVITE.value
    invited: list[str] = field(default_factory=list)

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
        if viewer != self.host_user_id:
            del view["join_code"]
            del view["invited"]
        return view

    def seats_left(self) -> int:
        """Return how many more participants the room takes."""
        return max(0, self.max_participants - len(self.participants))

    def summary(self) -> dict[str, Any]:
        """Return what a listing shows of the room: never its code, roster or invitations."""
        return {
            "room_id": self.room_id,
            "host_user_id": self.host_user_id,
            "protocol_id": self.protocol_id,
            "status": self.status.value,
            "visibility": self.visibility,
            "seats_left": self.seats_left(),
        }

    def timing(self, now: datetime) -> dict[str, int | None]:
        """Return what a client needs to play in step, all in epoch / plain milliseconds.

        ``server_ms`` is the server's clock now; ``starts_at_ms`` when playback begins (in
        the future during the countdown); ``countdown_ms`` until then — standing still
        while paused, ``0`` once begun or ended; ``position_ms`` as :meth:`position_ms`;
        ``paused_ms`` the pauses after playback began; ``paused_at_ms`` the current pause,
        else ``None``. Before the host starts, the start fields are ``None``.
        """
        starts = datetime.fromisoformat(self.started_at) if self.started_at else None
        paused = datetime.fromisoformat(self.paused_at) if self.paused_at else None
        countdown: int | None = None
        if starts is not None:
            held = paused or now
            countdown = (
                0 if self.status is RoomStatus.ENDED else max(0, epoch_ms(starts) - epoch_ms(held))
            )
        return {
            "server_ms": epoch_ms(now),
            "starts_at_ms": epoch_ms(starts) if starts else None,
            "countdown_ms": countdown,
            "position_ms": self.position_ms(now),
            "paused_ms": self.paused_ms,
            "paused_at_ms": epoch_ms(paused) if paused else None,
        }

    def position_ms(self, now: datetime) -> int | None:
        """Return how far into the session the room is, in ms; ``None`` before the start.

        Counted from ``started_at`` without the paused time; while paused, up to the pause,
        and once ended, up to the end.
        """
        if self.started_at is None:
            return None
        stop = self.paused_at or self.ended_at
        until = datetime.fromisoformat(stop) if stop else now
        elapsed = (until - datetime.fromisoformat(self.started_at)).total_seconds() * 1000
        return max(0, int(elapsed) - self.paused_ms)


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
        join_code=data.get("join_code", ""),
        paused_at=data.get("paused_at"),
        paused_ms=data.get("paused_ms", 0),
        visibility=data.get("visibility", RoomVisibility.INVITE.value),
        invited=list(data.get("invited", [])),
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
        visibility: str = RoomVisibility.INVITE.value,
    ) -> GroupRoom:
        """Open a waiting room hosted by ``host_user_id`` for 2 to 10 participants.

        ``visibility`` ``friends`` also lists the room to the host's friends. Raises
        ``ValueError`` for a capacity outside :data:`MIN_PARTICIPANTS` to
        :data:`MAX_PARTICIPANTS` or an unknown visibility.
        """
        if not MIN_PARTICIPANTS <= max_participants <= MAX_PARTICIPANTS:
            raise ValueError(f"max_participants must be {MIN_PARTICIPANTS} to {MAX_PARTICIPANTS}")
        if visibility not in ROOM_VISIBILITIES:
            raise ValueError(f"visibility must be one of: {', '.join(sorted(ROOM_VISIBILITIES))}")
        room = GroupRoom(
            room_id=uuid.uuid4().hex[:16],
            host_user_id=host_user_id,
            protocol_id=protocol_id,
            max_participants=max_participants,
            created_at=datetime.now(UTC).isoformat(),
            visibility=visibility,
        )
        room.join_code = self._reserve_join_code(room.room_id, host_user_id)
        payload = asdict(room)
        # Normalise the enum to its wire value so both storage backends hold
        # the identical payload shape a JSON round-trip would produce.
        payload["status"] = room.status.value
        self._store("room", room.room_id, payload, user_id=host_user_id)
        return room

    def _reserve_join_code(self, room_id: str, host_user_id: str) -> str:
        """Claim a fresh join code for ``room_id``; a code already taken is drawn again."""
        while True:
            code = _new_join_code()
            claimed = self._store_if_absent(
                "join_code", code, {"room_id": room_id}, user_id=host_user_id
            )
            if claimed.get("room_id") == room_id:
                return code

    def _are_friends(self, first: str, second: str) -> bool:
        """Whether the two accounts are friends in the rewards store; never without a database."""
        if self._db is None:
            return False
        from fluctara.rewards.store import RewardsStore

        return RewardsStore(self._db).are_friends(first, second)

    def may_join_by_id(self, room: GroupRoom, user_id: str) -> bool:
        """Whether ``user_id`` may join ``room`` knowing only its id.

        By id come only members already in the room, and current friends of the host who
        were invited — or, for a ``friends`` room, any current friend of the host. The id
        is handed out in invitations and friends' listings, so it is not a key of its own;
        the room's join code is the way in for anyone the host gives it to.
        """
        if room.has_member(user_id):
            return True
        if not self._are_friends(room.host_user_id, user_id):
            return False
        return room.visibility == RoomVisibility.FRIENDS.value or user_id in room.invited

    def invite(self, room_id: str, host_user_id: str, friend_id: str) -> bool:
        """Invite a friend of the host into a room that has not ended; ``False`` otherwise.

        Only the host invites, only a current friend not already seated, at most
        ``max_participants`` invitations per room; inviting again changes nothing. The invited
        account lists it under :meth:`invitations_for`.
        """
        if friend_id == host_user_id or not self._are_friends(host_user_id, friend_id):
            return False

        def _invite(data: dict[str, Any]) -> dict[str, Any] | None:
            invited = data.setdefault("invited", [])
            if data["host_user_id"] != host_user_id or data["status"] == RoomStatus.ENDED:
                return None
            if any(p["user_id"] == friend_id for p in data["participants"]):
                return None
            if friend_id not in invited and len(invited) >= data["max_participants"]:
                return None
            if friend_id not in invited:
                invited.append(friend_id)
            return data

        if self._mutate("room", room_id, _invite) is None:
            return False
        self._store(
            "invitation",
            f"{room_id}:{friend_id}",
            {"room_id": room_id, "invited_at": datetime.now(UTC).isoformat()},
            user_id=friend_id,
        )
        return True

    def invitations_for(self, user_id: str) -> list[dict[str, Any]]:
        """Return the rooms ``user_id`` is invited to and may still join, as summaries.

        An invitation counts while the room has not ended, still lists the account, the
        account is not seated, and host and account are still friends; one that no longer
        does is deleted when found.
        """
        rooms: list[dict[str, Any]] = []
        for row in self._list_entities("invitation", user_id=user_id, limit=None):
            room = self.get_room(str(row["room_id"]))
            valid = (
                room is not None
                and room.status is not RoomStatus.ENDED
                and user_id in room.invited
                and all(p.user_id != user_id for p in room.participants)
                and self._are_friends(room.host_user_id, user_id)
            )
            if room is not None and valid:
                rooms.append({**room.summary(), "invited_at": row["invited_at"]})
            else:
                self._drop_invitation(str(row["room_id"]), user_id)
        return rooms

    def _drop_invitation(self, room_id: str, user_id: str) -> None:
        """Delete the invitation row and free the room's invitation slot."""
        self._delete("invitation", f"{room_id}:{user_id}")

        def _free(data: dict[str, Any]) -> dict[str, Any]:
            data["invited"] = [uid for uid in data.get("invited", []) if uid != user_id]
            return data

        self._mutate("room", room_id, _free)

    def revoke_invitations_between(self, first: str, second: str) -> int:
        """Take back every invitation either account gave the other; returns how many.

        Called when a friendship ends, so a later friendship does not bring them back and
        the rooms' invitation slots are free again.
        """
        revoked = 0
        for host, invitee in ((first, second), (second, first)):
            for row in self._list_entities("invitation", user_id=invitee, limit=None):
                room = self.get_room(str(row["room_id"]))
                if room is None or room.host_user_id == host:
                    self._drop_invitation(str(row["room_id"]), invitee)
                    revoked += 1
        return revoked

    def friends_rooms(self, user_id: str) -> list[dict[str, Any]]:
        """Return the open ``friends`` rooms hosted by ``user_id``'s friends, as summaries."""
        if self._db is None:
            return []
        from fluctara.rewards.store import RewardsStore

        rooms: list[dict[str, Any]] = []
        for friend in RewardsStore(self._db).friends(user_id)["friends"]:
            for data in self._list_entities("room", user_id=friend, limit=50):
                room = _room_from_dict(data)
                if (
                    room.host_user_id == friend
                    and room.visibility == RoomVisibility.FRIENDS.value
                    and room.status is not RoomStatus.ENDED
                ):
                    rooms.append(room.summary())
        return rooms

    def join_by_code(self, code: str, user_id: str, display_name: str) -> GroupRoom | None:
        """Join the room behind ``code`` (any letter case); ``None`` when it cannot be joined.

        Unknown, ended and full rooms all answer ``None``, and each such answer counts as a
        failed attempt for ``user_id``; an account already seated gets the room back, and a
        host without a seat (a room opened over REST) takes one. Raises
        :class:`JoinAttemptsExceededError` once the account has :data:`JOIN_FAILURE_LIMIT`
        failures within :data:`JOIN_FAILURE_WINDOW`, before looking the code up.
        """
        if self._recent_join_failures(user_id) >= JOIN_FAILURE_LIMIT:
            raise JoinAttemptsExceededError(user_id)
        mapping = self._load("join_code", normalise_join_code(code))
        room = self.get_room(str(mapping["room_id"])) if mapping else None
        seated = room is not None and any(p.user_id == user_id for p in room.participants)
        if room is not None and room.status is not RoomStatus.ENDED and seated:
            return room
        if room is None or not self.join_room(room.room_id, user_id, display_name):
            self._record_join_failure(user_id)
            return None
        return self.get_room(room.room_id)

    def _recent_join_failures(self, user_id: str) -> int:
        stored = self._load("join_failures", user_id)
        cutoff = datetime.now(UTC) - JOIN_FAILURE_WINDOW
        return sum(1 for at in (stored or {}).get("at", []) if datetime.fromisoformat(at) > cutoff)

    def _record_join_failure(self, user_id: str) -> None:
        now = datetime.now(UTC)
        cutoff = now - JOIN_FAILURE_WINDOW

        def _add(data: dict[str, Any]) -> dict[str, Any]:
            recent = [at for at in data.get("at", []) if datetime.fromisoformat(at) > cutoff]
            data["at"] = [*recent, now.isoformat()][-JOIN_FAILURE_LIMIT:]
            return data

        self._mutate(
            "join_failures", user_id, _add, user_id=user_id, create_default=lambda: {"at": []}
        )

    def pause_room(self, room_id: str, host_user_id: str) -> GroupRoom | None:
        """Pause a running room; the host only. ``None`` if not the host's or not running."""
        paused_at = datetime.now(UTC).isoformat()

        def _pause(data: dict[str, Any]) -> dict[str, Any] | None:
            if data["host_user_id"] != host_user_id or data["status"] != RoomStatus.ACTIVE:
                return None
            data["status"] = RoomStatus.PAUSED.value
            data["paused_at"] = paused_at
            return data

        updated = self._mutate("room", room_id, _pause)
        return _room_from_dict(updated) if updated is not None else None

    def resume_room(self, room_id: str, host_user_id: str) -> GroupRoom | None:
        """Resume a paused room; the host only, else ``None``.

        A pause after playback began adds to ``paused_ms``; a pause during the countdown
        moves the start later by its length instead, so the countdown resumes where it
        stood and every client's ``starts_at_ms`` stays the moment playback begins.
        """
        resumed = datetime.now(UTC)

        def _resume(data: dict[str, Any]) -> dict[str, Any] | None:
            if data["host_user_id"] != host_user_id or data["status"] != RoomStatus.PAUSED:
                return None
            paused_at = datetime.fromisoformat(data["paused_at"])
            paused_for = resumed - paused_at
            started = datetime.fromisoformat(data["started_at"]) if data["started_at"] else None
            if started is not None and paused_at < started:
                data["started_at"] = (started + paused_for).isoformat()
            else:
                data["paused_ms"] = data.get("paused_ms", 0) + int(
                    paused_for.total_seconds() * 1000
                )
            data["status"] = RoomStatus.ACTIVE.value
            data["paused_at"] = None
            return data

        updated = self._mutate("room", room_id, _resume)
        return _room_from_dict(updated) if updated is not None else None

    def join_by_id(self, room_id: str, user_id: str, display_name: str) -> GroupRoom | None:
        """Join, or rejoin, the room by its id; ``None`` when ``user_id`` may not.

        An account already seated in a room that has not ended gets the room back, so a
        socket that dropped can attach again. Anyone else needs :meth:`may_join_by_id` and a
        free seat (:meth:`join_room`). Ended, unknown and refused rooms all answer ``None``.
        """
        room = self.get_room(room_id)
        if room is None or room.status is RoomStatus.ENDED:
            return None
        if any(p.user_id == user_id for p in room.participants):
            return room
        if not self.may_join_by_id(room, user_id):
            return None
        return self.get_room(room_id) if self.join_room(room_id, user_id, display_name) else None

    def join_room(self, room_id: str, user_id: str, display_name: str) -> bool:
        """Seat ``user_id`` in a room that has not ended and has a free seat.

        ``False`` for an unknown, ended or full room and for an account already seated.
        Taking the seat uses the account's invitation to the room up: the room's invitation
        slot is freed and the invitation row deleted in the same step, so leaving later does
        not bring it back. Who may join is the caller's check (:meth:`join_by_id`,
        :meth:`join_by_code`).
        """
        joined_at = datetime.now(UTC).isoformat()

        def _join(data: dict[str, Any]) -> dict[str, Any] | None:
            if data["status"] == RoomStatus.ENDED:
                return None
            if len(data["participants"]) >= data["max_participants"]:
                return None
            if any(p["user_id"] == user_id for p in data["participants"]):
                return None
            data["participants"].append(asdict(Participant(user_id, display_name, joined_at)))
            data["invited"] = [uid for uid in data.get("invited", []) if uid != user_id]
            return data

        if self._mutate("room", room_id, _join) is None:
            return False
        self._delete("invitation", f"{room_id}:{user_id}")
        return True

    def start_room(
        self, room_id: str, host_user_id: str, lead_seconds: int = DEFAULT_LEAD_SECONDS
    ) -> bool:
        """Start a waiting room ``lead_seconds`` from now; the host only, else ``False``.

        ``started_at`` is that future moment, so every member's client can begin playing
        at the same instant. Raises ``ValueError`` for a lead outside
        :data:`MIN_LEAD_SECONDS` to :data:`MAX_LEAD_SECONDS`.
        """
        if not MIN_LEAD_SECONDS <= lead_seconds <= MAX_LEAD_SECONDS:
            raise ValueError(f"lead_seconds must be {MIN_LEAD_SECONDS} to {MAX_LEAD_SECONDS}")
        started_at = (datetime.now(UTC) + timedelta(seconds=lead_seconds)).isoformat()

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
