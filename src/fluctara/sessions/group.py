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

A room's shared EVS average is released, never computed on the spot: in
5-point bands, at most once per 30-second tick of :func:`server_now`, one whole
tick after any change in who shares (:func:`advance_release`, run inside every
mutation that can change it and on every read that shows it). Self-reported calm
and alert (1–5) are released the same way in 0.5-point bands under their own
scope, ``self_report_share``; a check-in note goes at most to the host.
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import Callable
from copy import deepcopy
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.privacy.cleanup_reads import withheld_accounts
from fluctara.refusals import RequestRefusal
from fluctara.sessions.group_state import (
    ALERT_METRIC,
    AVERAGE_BAND,
    AVERAGE_TICK_MS,
    CALM_METRIC,
    DEFAULT_INTENSITY,
    DEFAULT_LEAD_SECONDS,
    EVS_METRIC,
    FEELING_BAND,
    MAX_EVS_SCORE,
    MAX_FEELING,
    MAX_INTENSITY,
    MAX_LEAD_SECONDS,
    MAX_NOTE_LENGTH,
    MAX_PARTICIPANTS,
    MIN_AGGREGATE_SHARERS,
    MIN_EVS_SCORE,
    MIN_FEELING,
    MIN_INTENSITY,
    MIN_LEAD_SECONDS,
    MIN_PARTICIPANTS,
    RELEASED_METRICS,
    ROOM_VISIBILITIES,
    SET_CHANGE_WAIT_TICKS,
    SHARE_SCOPES,
    SYNC_BAND,
    SYNC_METRIC,
    SYNC_MIN_COMMON_TICKS,
    SYNC_RING_TICKS,
    GroupRoom,
    Participant,
    ReleasedMetric,
    RoomStatus,
    RoomVisibility,
    ScoreAnnounced,
    ShareScope,
    _announce,
    _room_from_dict,
    advance_release,
    average_band,
    average_tick,
    epoch_ms,
    server_now,
    synchrony_band,
    synchrony_index,
    synchrony_parts,
    valid_evs_score,
    valid_feeling,
    valid_intensity,
)

# Preserve the group module's public API for REST, WebSocket and research users.
__all__ = [
    "ALERT_METRIC",
    "AVERAGE_BAND",
    "AVERAGE_TICK_MS",
    "CALM_METRIC",
    "DEFAULT_INTENSITY",
    "DEFAULT_LEAD_SECONDS",
    "EVS_METRIC",
    "FEELING_BAND",
    "GroupRoom",
    "GroupRoomManager",
    "JOIN_CODE_ALPHABET",
    "JOIN_CODE_LENGTH",
    "JOIN_FAILURE_LIMIT",
    "JOIN_FAILURE_WINDOW",
    "JoinAttemptsExceededError",
    "MAX_EVS_SCORE",
    "MAX_FEELING",
    "MAX_INTENSITY",
    "MAX_LEAD_SECONDS",
    "MAX_NOTE_LENGTH",
    "MAX_PARTICIPANTS",
    "MIN_AGGREGATE_SHARERS",
    "MIN_EVS_SCORE",
    "MIN_FEELING",
    "MIN_INTENSITY",
    "MIN_LEAD_SECONDS",
    "MIN_PARTICIPANTS",
    "Participant",
    "RELEASED_METRICS",
    "ROOM_VISIBILITIES",
    "ReleasedMetric",
    "RoomStatus",
    "RoomVisibility",
    "SET_CHANGE_WAIT_TICKS",
    "SHARE_SCOPES",
    "SYNC_BAND",
    "SYNC_METRIC",
    "SYNC_MIN_COMMON_TICKS",
    "SYNC_RING_TICKS",
    "ScoreAnnounced",
    "ShareScope",
    "advance_release",
    "average_band",
    "average_tick",
    "epoch_ms",
    "erase_group_seats",
    "export_group_seats",
    "export_hosted_room",
    "forget_group_evs",
    "normalise_join_code",
    "server_now",
    "synchrony_band",
    "synchrony_index",
    "synchrony_parts",
    "valid_evs_score",
    "valid_feeling",
    "valid_intensity",
]

#: Join-code characters: upper-case letters and digits without the lookalikes I, O, 0, 1.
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
    """Draw a six-character room code from the unambiguous alphabet."""
    return "".join(secrets.choice(JOIN_CODE_ALPHABET) for _ in range(JOIN_CODE_LENGTH))


def _clear_evs(seat: dict[str, Any]) -> bool:
    """Empty a stored seat's scores and sharing choice; return whether it held any."""
    shared = seat.get("share", ShareScope.NONE.value) != ShareScope.NONE.value
    held = seat["evs_score"] is not None or shared or bool(seat.get("evs_ring"))
    if held:
        seat.update(evs_score=None, share=ShareScope.NONE.value, evs_ring=[])
    return held


def _shown_room(data: dict[str, Any]) -> GroupRoom:
    """Build the room as its members may read it.

    A member's score whose erasure after a withdrawal has not finished counts as erased, and
    so does every band that covers it. The stored room keeps it until the erasure succeeds.
    """
    scored = {p["user_id"] for p in data["participants"] if p["evs_score"] is not None}
    if scored and (withheld := withheld_accounts(scored, "PUR-BIOMETRIC")):
        data = deepcopy(data)
        for seat in data["participants"]:
            if seat["user_id"] in withheld:
                _clear_evs(seat)
        advance_release(data, average_tick(server_now()))
    return _room_from_dict(data)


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
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Bind to one database session or keep this manager's rooms in memory."""
        self._init_persistent(db)

    def create_room(
        self,
        host_user_id: str,
        protocol_id: str | None = None,
        max_participants: int = MAX_PARTICIPANTS,
        visibility: str = RoomVisibility.INVITE.value,
        *,
        host_display_name: str | None = None,
    ) -> GroupRoom:
        """Open a waiting room hosted by ``host_user_id`` for 2 to 10 participants.

        ``visibility`` ``friends`` also lists the room to the host's friends. When
        ``host_display_name`` is given, the host is seated immediately in the same
        persist step rather than requiring a second read-modify-write. Raises
        ``ValueError`` for a capacity outside :data:`MIN_PARTICIPANTS` to
        :data:`MAX_PARTICIPANTS` or an unknown visibility.
        """
        if not MIN_PARTICIPANTS <= max_participants <= MAX_PARTICIPANTS:
            raise ValueError(f"max_participants must be {MIN_PARTICIPANTS} to {MAX_PARTICIPANTS}")
        if visibility not in ROOM_VISIBILITIES:
            raise ValueError(f"visibility must be one of: {', '.join(sorted(ROOM_VISIBILITIES))}")
        now_iso = datetime.now(UTC).isoformat()
        participants = (
            [Participant(host_user_id, host_display_name, now_iso)]
            if host_display_name is not None
            else []
        )
        room = GroupRoom(
            room_id=uuid.uuid4().hex[:16],
            host_user_id=host_user_id,
            protocol_id=protocol_id,
            max_participants=max_participants,
            participants=participants,
            created_at=now_iso,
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
            """Reserve an invitation slot only while the host can still invite."""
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
            """Remove this account from the room's invitation list."""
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
                room = _shown_room(data)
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
        if mapping is None:
            self._record_join_failure(user_id)
            return None
        joined = self._join_room_snapshot(
            str(mapping["room_id"]), user_id, display_name, allow_already_seated=True
        )
        if joined is None:
            self._record_join_failure(user_id)
            return None
        return joined

    def _recent_join_failures(self, user_id: str) -> int:
        """Count the account's failed attempts still inside the sliding window."""
        stored = self._load("join_failures", user_id)
        cutoff = datetime.now(UTC) - JOIN_FAILURE_WINDOW
        return sum(1 for at in (stored or {}).get("at", []) if datetime.fromisoformat(at) > cutoff)

    def _record_join_failure(self, user_id: str) -> None:
        """Persist a failed attempt with bounded per-account history."""
        now = datetime.now(UTC)
        cutoff = now - JOIN_FAILURE_WINDOW

        def _add(data: dict[str, Any]) -> dict[str, Any]:
            """Discard expired attempts before recording this failure."""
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
            """Freeze a running room at the host's request."""
            if data["host_user_id"] != host_user_id or data["status"] != RoomStatus.ACTIVE:
                return None
            data["status"] = RoomStatus.PAUSED.value
            data["paused_at"] = paused_at
            return data

        updated = self._mutate("room", room_id, _pause)
        return _shown_room(updated) if updated is not None else None

    def resume_room(self, room_id: str, host_user_id: str) -> GroupRoom | None:
        """Resume a paused room; the host only, else ``None``.

        A pause after playback began adds to ``paused_ms``; a pause during the countdown
        moves the start later by its length instead, so the countdown resumes where it
        stood and every client's ``starts_at_ms`` stays the moment playback begins.
        """
        resumed = datetime.now(UTC)

        def _resume(data: dict[str, Any]) -> dict[str, Any] | None:
            """Resume the countdown or shift playback by the elapsed pause."""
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
        return _shown_room(updated) if updated is not None else None

    def adapt_room(
        self,
        room_id: str,
        host_user_id: str,
        protocol_id: object = None,
        intensity: object = None,
        lead_seconds: int = DEFAULT_LEAD_SECONDS,
    ) -> GroupRoom | None:
        """Change a running or paused room's protocol or intensity; the host only.

        ``intensity`` (0.5–1.5) alone keeps playback where it is. A new ``protocol_id``
        restarts it from the beginning ``lead_seconds`` (2–30) from now, with no paused time
        carried over; a paused room stays paused and counts down from ``lead_seconds`` once
        resumed. ``None`` when ``host_user_id`` is not the host or the room neither runs nor
        is paused. Raises ``ValueError`` when neither is given, the intensity is out of
        range or not a number, the protocol is not a non-empty string, or the lead is out of
        range.
        """
        if protocol_id is None and intensity is None:
            raise RequestRefusal("protocol_id or intensity required")
        level = None if intensity is None else valid_intensity(intensity)
        if intensity is not None and level is None:
            raise RequestRefusal(
                f"intensity must be a number from {MIN_INTENSITY} to {MAX_INTENSITY}"
            )
        if protocol_id is not None and (
            not isinstance(protocol_id, str) or not protocol_id.strip() or len(protocol_id) > 128
        ):
            raise RequestRefusal("protocol_id must be a non-empty string of at most 128 characters")
        if not MIN_LEAD_SECONDS <= lead_seconds <= MAX_LEAD_SECONDS:
            raise RequestRefusal(f"lead_seconds must be {MIN_LEAD_SECONDS} to {MAX_LEAD_SECONDS}")
        now = datetime.now(UTC)
        running = (RoomStatus.ACTIVE.value, RoomStatus.PAUSED.value)

        def _adapt(data: dict[str, Any]) -> dict[str, Any] | None:
            """Apply validated playback changes to the live host session."""
            if data["host_user_id"] != host_user_id or data["status"] not in running:
                return None
            if level is not None:
                data["intensity"] = level
            if protocol_id is not None:
                data["protocol_id"] = protocol_id
                data["started_at"] = (now + timedelta(seconds=lead_seconds)).isoformat()
                data["paused_ms"] = 0
                if data["status"] == RoomStatus.PAUSED.value:
                    data["paused_at"] = now.isoformat()
            return data

        updated = self._mutate("room", room_id, _adapt)
        return _shown_room(updated) if updated is not None else None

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
        return self._join_room_snapshot(room_id, user_id, display_name)

    def _join_room_snapshot(
        self,
        room_id: str,
        user_id: str,
        display_name: str,
        *,
        allow_already_seated: bool = False,
    ) -> GroupRoom | None:
        """Seat ``user_id`` in one mutation and return the resulting room snapshot."""
        joined_at = datetime.now(UTC).isoformat()
        was_invited = False
        already_seated: dict[str, Any] | None = None

        def _join(data: dict[str, Any]) -> dict[str, Any] | None:
            """Commit at most one seat per member within the current capacity."""
            nonlocal was_invited, already_seated
            if data["status"] == RoomStatus.ENDED:
                return None
            if any(p["user_id"] == user_id for p in data["participants"]):
                if allow_already_seated:
                    already_seated = data
                return None
            if len(data["participants"]) >= data["max_participants"]:
                return None
            data["participants"].append(asdict(Participant(user_id, display_name, joined_at)))
            was_invited = user_id in data.get("invited", [])
            data["invited"] = [uid for uid in data.get("invited", []) if uid != user_id]
            return data

        updated = self._mutate("room", room_id, _join)
        if updated is not None:
            if was_invited:
                self._delete("invitation", f"{room_id}:{user_id}")
            return _shown_room(updated)
        return _shown_room(already_seated) if already_seated is not None else None

    def join_room(self, room_id: str, user_id: str, display_name: str) -> bool:
        """Seat ``user_id`` in a room that has not ended and has a free seat.

        ``False`` for an unknown, ended or full room and for an account already seated.
        Taking the seat uses the account's invitation to the room up: the room's invitation
        slot is freed in the same step and the invitation row deleted, so leaving later does
        not bring it back. An account that was not invited touches no invitation row (the
        row exists exactly while the room lists the account). Who may join is the caller's
        check (:meth:`join_by_id`, :meth:`join_by_code`).
        """
        return self._join_room_snapshot(room_id, user_id, display_name) is not None

    def start_room_snapshot(
        self, room_id: str, host_user_id: str, lead_seconds: int = DEFAULT_LEAD_SECONDS
    ) -> GroupRoom | None:
        """Start a waiting room ``lead_seconds`` from now and return its updated snapshot.

        Returns ``None`` when the caller is not the host or the room is not waiting.
        Raises ``ValueError`` for a lead outside :data:`MIN_LEAD_SECONDS` to
        :data:`MAX_LEAD_SECONDS`.
        """
        if not MIN_LEAD_SECONDS <= lead_seconds <= MAX_LEAD_SECONDS:
            raise RequestRefusal(f"lead_seconds must be {MIN_LEAD_SECONDS} to {MAX_LEAD_SECONDS}")
        started_at = (datetime.now(UTC) + timedelta(seconds=lead_seconds)).isoformat()

        def _start(data: dict[str, Any]) -> dict[str, Any] | None:
            """Start only a waiting room belonging to the requester."""
            if data["host_user_id"] != host_user_id:
                return None
            if data["status"] != RoomStatus.WAITING:
                return None
            data["status"] = RoomStatus.ACTIVE.value
            data["started_at"] = started_at
            return data

        updated = self._mutate("room", room_id, _start)
        return _shown_room(updated) if updated is not None else None

    def start_room(
        self, room_id: str, host_user_id: str, lead_seconds: int = DEFAULT_LEAD_SECONDS
    ) -> bool:
        """Start a waiting room ``lead_seconds`` from now; the host only, else ``False``.

        ``started_at`` is that future moment, so every member's client can begin playing
        at the same instant. Raises ``ValueError`` for a lead outside
        :data:`MIN_LEAD_SECONDS` to :data:`MAX_LEAD_SECONDS`.
        """
        return self.start_room_snapshot(room_id, host_user_id, lead_seconds) is not None

    def end_room(self, room_id: str) -> GroupRoom | None:
        """End once and return the latest snapshot, preserving the first end time on retry."""
        existing: dict[str, Any] | None = None

        def _end(data: dict[str, Any]) -> dict[str, Any] | None:
            """Inspect the current version under the room lock before recording completion."""
            nonlocal existing
            if data["status"] == RoomStatus.ENDED:
                existing = data
                return None
            data["status"] = RoomStatus.ENDED.value
            data["ended_at"] = datetime.now(UTC).isoformat()
            return data

        updated = self._mutate("room", room_id, _end)
        snapshot = updated if updated is not None else existing
        return _shown_room(snapshot) if snapshot is not None else None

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
            """Remove a seat and end playback on the host's first departure."""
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
            advance_release(data, average_tick(server_now()))
            return data

        updated = self._mutate("room", room_id, _leave)
        return (_shown_room(updated), ended_now) if updated is not None else None

    def update_evs(self, room_id: str, user_id: str, evs_score: float) -> bool:
        """Store a seated participant's score; ``False`` when they are not seated."""
        return self.store_evs(room_id, user_id, evs_score) is not None

    def store_evs(self, room_id: str, user_id: str, evs_score: float) -> bool | None:
        """Store a seated participant's score; ``None`` if not seated, else average announced.

        :meth:`post_evs` with only the average's announcement.
        """
        posted = self.post_evs(room_id, user_id, evs_score)
        return posted.average if posted is not None else None

    def post_evs(
        self,
        room_id: str,
        user_id: str,
        evs_score: float,
        *,
        verify_choice: Callable[[], None] | None = None,
    ) -> ScoreAnnounced | None:
        """Store a seated participant's score and run the release step.

        Network callers supply ``verify_choice`` to recheck the admitted decision
        against every room version before writing, including contention retries.

        ``None`` when ``user_id`` is not seated; otherwise whether the room should now be
        told of the average band and of the synchrony band: ``True`` when the participant
        shares (``share`` other than ``none``) and the standing band differs from the last band
        announced to the room (then set to it). The band may have been released earlier by a
        read, a share change or a private member's score — none of those announce, so the
        next sharer's score does; a private member's score never does (no timing leak).
        While the participant shares, the score also enters their ring for the synchrony
        index (one entry per tick, the last :data:`SYNC_RING_TICKS` ticks); a private
        member's scores never do.
        """
        tick = average_tick(server_now())
        announced = ScoreAnnounced(average=False, synchrony=False)

        def _update(data: dict[str, Any]) -> dict[str, Any] | None:
            """Record the score and determine which bands may be announced."""
            nonlocal announced
            for p in data["participants"]:
                if p["user_id"] == user_id:
                    if verify_choice is not None:
                        verify_choice()
                    p["evs_score"] = evs_score
                    if p.get("share", ShareScope.NONE.value) != ShareScope.NONE.value:
                        ring = [
                            entry
                            for entry in p.get("evs_ring", [])
                            if tick - SYNC_RING_TICKS < entry[0] < tick
                        ]
                        p["evs_ring"] = [*ring, [tick, evs_score]]
                    advance_release(data, tick)
                    announced = ScoreAnnounced(
                        average=_announce(data, EVS_METRIC, p),
                        synchrony=_announce(data, SYNC_METRIC, p),
                    )
                    return data
            return None

        return announced if self._mutate("room", room_id, _update) is not None else None

    def forget_evs(self, user_id: str) -> int:
        """Clear ``user_id``'s EVS score and sharing choice in every room; returns how many changed.

        The score is derived from EEG and may be shared with other members, so all rooms are
        scanned, not only those the account hosts. The choice returns to ``none``; membership
        and names stay. A released average band that covered the score is dropped with it.
        Even an empty seat advances the room version so a concurrent first score has
        to retry its consent check. The count includes only actual removals.
        """
        cleared = 0
        tick = average_tick(server_now())

        changed = False

        def _clear(data: dict[str, Any]) -> dict[str, Any] | None:
            """Advance the version even for an empty seat to fence a first score in flight."""
            nonlocal changed
            for p in data["participants"]:
                if p["user_id"] != user_id:
                    continue
                changed = _clear_evs(p)
                if changed:
                    advance_release(data, tick)
                return data
            return None

        for room in self._list_entities("room", limit=None):
            if self._mutate("room", room["room_id"], _clear) is not None and changed:
                cleared += 1
        return cleared

    def history_for(self, user_id: str) -> list[dict[str, Any]]:
        """Return the ended rooms ``user_id`` hosted or sits in, newest first, as they may see them.

        Each has the room's id, host, protocol, start, end and member count, the account's
        own seat (or ``None`` for a host without one) and the bands as that account may
        receive them now — from the room's live release state, so a later withdrawal, a
        leave or a post-session check-in is already reflected; never another member's
        values. Rooms stay until their host deletes them (owner decision 2026-11-23); a
        member who leaves an ended room drops out of its history.
        """
        rooms: list[dict[str, Any]] = []
        for room in self.ended_rooms():
            seated = any(p.user_id == user_id for p in room.participants)
            if room.host_user_id != user_id and not seated:
                continue
            own = next((row for row in room.roster_for(user_id) if row["user_id"] == user_id), None)
            rooms.append(
                {
                    "room_id": room.room_id,
                    "host_user_id": room.host_user_id,
                    "protocol_id": room.protocol_id,
                    "created_at": room.created_at,
                    "started_at": room.started_at,
                    "ended_at": room.ended_at,
                    "members": len(room.participants),
                    "seat": own,
                    "group_avg": room.shared_average_for(user_id),
                    "group_sync": room.shared_sync_for(user_id),
                    **{
                        f"group_{name}": band
                        for name, band in room.shared_feeling_for(user_id).items()
                    },
                }
            )
        return sorted(rooms, key=lambda row: row["created_at"], reverse=True)

    def ended_rooms(self) -> list[GroupRoom]:
        """Return every ended room as a read would show it now; nothing is written.

        The release step a read would run is applied to each listed copy only, so the bands
        are those a refresh at this tick would give.
        """
        tick = average_tick(server_now())
        rooms: list[GroupRoom] = []
        for data in self._list_entities("room", limit=None):
            if data["status"] != RoomStatus.ENDED.value:
                continue
            advance_release(data, tick)
            rooms.append(_shown_room(data))
        return rooms

    def delete_room(self, room_id: str, host_user_id: str) -> bool:
        """Delete a waiting or ended room whole with its join code and invitations; host only.

        ``False`` for anyone else, an unknown room, and a room that runs or is paused (end it
        first). Seats, scores, self-report and notes go with it; nothing is kept.
        """
        room = self.get_room(room_id)
        deletable = (RoomStatus.WAITING, RoomStatus.ENDED)
        if room is None or room.host_user_id != host_user_id or room.status not in deletable:
            return False
        for invitee in room.invited:
            self._delete("invitation", f"{room_id}:{invitee}")
        self._delete("join_code", room.join_code)
        return self._delete("room", room_id)

    def seats_of(self, user_id: str) -> list[dict[str, Any]]:
        """Return ``user_id``'s own places in rooms other accounts host, for a data export.

        Each entry has the room's id, host and status, the account's own seat (name, join
        time, score and its choice, calm, alert, note and their choice, and while the score
        is shared the ring of its recent scores for the synchrony index) or ``None``, and
        whether the account is still listed as invited — never another participant's data.
        Rooms the account hosts are its own rows and are exported whole with them.
        """
        places: list[dict[str, Any]] = []
        for data in self._list_entities("room", limit=None):
            if data["host_user_id"] == user_id:
                continue
            seat = next((p for p in data["participants"] if p["user_id"] == user_id), None)
            invited = user_id in data.get("invited", [])
            if seat is None and not invited:
                continue
            places.append(
                {
                    "room_id": data["room_id"],
                    "host_user_id": data["host_user_id"],
                    "status": data["status"],
                    "seat": seat,
                    "invited": invited,
                }
            )
        return places

    def erase_member(self, user_id: str) -> int:
        """Remove ``user_id``'s seat and invitation slot from every room another account hosts.

        For an erasure: the account's name, score, self-report and note go with the seat, a
        released band that covered them is dropped (:func:`advance_release`), and the room
        stays for the others. Returns how many rooms changed. Rooms the account hosts are
        its own rows and are deleted with them.
        """
        tick = average_tick(server_now())

        def _erase(data: dict[str, Any]) -> dict[str, Any] | None:
            """Erase another account's seat and outstanding invitation."""
            if data["host_user_id"] == user_id:
                return None
            seats = [p for p in data["participants"] if p["user_id"] != user_id]
            invited = [uid for uid in data.get("invited", []) if uid != user_id]
            if len(seats) == len(data["participants"]) and invited == data.get("invited", []):
                return None
            data["participants"], data["invited"] = seats, invited
            advance_release(data, tick)
            return data

        erased = 0
        for room in self._list_entities("room", limit=None):
            if self._mutate("room", room["room_id"], _erase) is not None:
                erased += 1
        return erased

    def get_room(self, room_id: str) -> GroupRoom | None:
        """Read a snapshot without advancing release ticks, or return None if missing."""
        data = self._load("room", room_id)
        return _shown_room(data) if data is not None else None

    def refresh_room(self, room_id: str) -> GroupRoom | None:
        """Return the room after running the release step for now; ``None`` if missing.

        Every surface that shows the average reads the room through this, so a release due
        since the last write happens on a read as well (no timers; idempotent within a tick).
        """
        tick = average_tick(server_now())
        unchanged: dict[str, Any] | None = None

        def _advance(data: dict[str, Any]) -> dict[str, Any] | None:
            """Advance due releases without writing an unchanged snapshot."""
            nonlocal unchanged
            if advance_release(data, tick):
                return data
            unchanged = data
            return None

        updated = self._mutate("room", room_id, _advance)
        snapshot = updated if updated is not None else unchanged
        return _shown_room(snapshot) if snapshot is not None else None

    def group_evs_avg(self, room_id: str, viewer: str) -> float | None:
        """Return the room's average band as ``viewer`` may get it; ``None`` for a missing room."""
        room = self.refresh_room(room_id)
        return room.shared_average_for(viewer) if room is not None else None

    def set_share(
        self,
        room_id: str,
        user_id: str,
        share: str,
        *,
        verify_choice: Callable[[], None] | None = None,
    ) -> bool:
        """Set the participant's :class:`ShareScope`; ``False`` when they are not in the room.

        Network callers supply ``verify_choice`` for non-private scopes on every write attempt.
        Choosing ``none`` also clears the participant's synchrony ring, so a later share
        starts from fresh scores. Raises ``ValueError`` for a scope outside :data:`SHARE_SCOPES`.
        """
        if share not in SHARE_SCOPES:
            raise RequestRefusal(f"share must be one of: {', '.join(sorted(SHARE_SCOPES))}")

        tick = average_tick(server_now())

        def _set(data: dict[str, Any]) -> dict[str, Any] | None:
            """Update the score scope and clear samples on withdrawal."""
            for p in data["participants"]:
                if p["user_id"] == user_id:
                    if verify_choice is not None:
                        verify_choice()
                    p["share"] = share
                    if share == ShareScope.NONE.value:
                        p["evs_ring"] = []
                    advance_release(data, tick)
                    return data
            return None

        return self._mutate("room", room_id, _set) is not None

    def set_self_report_share(self, room_id: str, user_id: str, share: str) -> bool:
        """Set with whom the participant shares self-report; ``False`` when not seated.

        Self-report (calm, alert, the check-in note) is not scored from a body signal, so it
        needs no biometric choice and a withdrawal of that choice leaves it alone. Raises
        ``ValueError`` for a scope outside :data:`SHARE_SCOPES`.
        """
        if share not in SHARE_SCOPES:
            raise RequestRefusal(f"share must be one of: {', '.join(sorted(SHARE_SCOPES))}")
        tick = average_tick(server_now())

        def _set(data: dict[str, Any]) -> dict[str, Any] | None:
            """Update the check-in scope and refresh the shared bands."""
            for p in data["participants"]:
                if p["user_id"] == user_id:
                    p["self_report_share"] = share
                    advance_release(data, tick)
                    return data
            return None

        return self._mutate("room", room_id, _set) is not None

    def store_feeling(
        self, room_id: str, user_id: str, calm: object = None, alert: object = None
    ) -> bool | None:
        """Store a seated participant's calm and alert (1–5, either may be left out).

        Only while the room has not ended. ``None`` when ``user_id`` is not seated or the room
        ended; otherwise whether a released calm or alert band changed with it. Raises
        ``ValueError`` when neither is given or one is not a whole number from 1 to 5.
        """
        values = _feeling_values(calm, alert)
        changed = self._report(room_id, user_id, values, frozenset(_REPORTING_STATUSES))
        return None if changed is None else changed[1]

    def check_in(
        self,
        room_id: str,
        user_id: str,
        calm: object = None,
        alert: object = None,
        note: str | None = None,
    ) -> tuple[GroupRoom, bool] | None:
        """Record a seated participant's check-in while the room runs, is paused or has ended.

        ``calm`` and ``alert`` as :meth:`store_feeling`; ``note`` up to
        :data:`MAX_NOTE_LENGTH` characters once its surrounding spaces are dropped (an empty
        note clears it). Returns the room and whether a released band changed, or ``None``
        when ``user_id`` is not seated or the room is still waiting; only the calm / alert
        written here can announce a band (a note alone never does). Raises ``ValueError``
        for an invalid value, a note too long, or nothing to record.
        """
        values: dict[str, Any] = {}
        if calm is not None or alert is not None:
            values = _feeling_values(calm, alert)
        if note is not None:
            text = note.strip()
            if len(text) > MAX_NOTE_LENGTH:
                raise RequestRefusal(f"note must be at most {MAX_NOTE_LENGTH} characters")
            values["note"] = text or None
        if not values:
            raise RequestRefusal("a check-in needs calm, alert or a note")
        changed = self._report(room_id, user_id, values, frozenset(_CHECK_IN_STATUSES))
        if changed is None:
            return None
        return _shown_room(changed[0]), changed[1]

    def _report(
        self, room_id: str, user_id: str, values: dict[str, Any], statuses: frozenset[str]
    ) -> tuple[dict[str, Any], bool] | None:
        """Write self-report ``values`` onto a seat when the room's status is in ``statuses``."""
        tick = average_tick(server_now())
        changed = False

        def _write(data: dict[str, Any]) -> dict[str, Any] | None:
            """Commit a seated member's report only in an eligible room state."""
            nonlocal changed
            if data["status"] not in statuses:
                return None
            for p in data["participants"]:
                if p["user_id"] == user_id:
                    p.update(values)
                    advance_release(data, tick)
                    written = [m for m in (CALM_METRIC, ALERT_METRIC) if m.value in values]
                    told = [_announce(data, metric, p) for metric in written]
                    changed = any(told)
                    return data
            return None

        updated = self._mutate("room", room_id, _write)
        return (updated, changed) if updated is not None else None


#: Statuses in which a participant may report how they feel, and check in.
_REPORTING_STATUSES = (RoomStatus.WAITING.value, RoomStatus.ACTIVE.value, RoomStatus.PAUSED.value)
_CHECK_IN_STATUSES = (RoomStatus.ACTIVE.value, RoomStatus.PAUSED.value, RoomStatus.ENDED.value)


def _feeling_values(calm: object, alert: object) -> dict[str, int]:
    """Return the given calm / alert as stored values; ``ValueError`` if none or one is invalid."""
    if calm is None and alert is None:
        raise RequestRefusal("calm or alert required")
    values: dict[str, int] = {}
    for name, raw in (("calm", calm), ("alert", alert)):
        if raw is None:
            continue
        value = valid_feeling(raw)
        if value is None:
            raise RequestRefusal(
                f"calm and alert must be whole numbers from {MIN_FEELING} to {MAX_FEELING}"
            )
        values[name] = value
    return values


def export_hosted_room(data: dict[str, Any], host_user_id: str) -> dict[str, Any]:
    """Return a stored room as its host may receive it in a data export.

    The host's own view (:meth:`GroupRoom.view_for`): other members' scores, calm, alert
    and notes only where they share them with the host, never their sharing choices, and
    none of the room's release state.
    """
    return _shown_room(data).view_for(host_user_id)


def export_group_seats(user_id: str, db: Session) -> list[dict[str, Any]]:
    """Return ``user_id``'s places in rooms other accounts host (subject-rights export)."""
    return GroupRoomManager(db).seats_of(user_id)


def erase_group_seats(user_id: str, db: Session) -> int:
    """Remove ``user_id``'s places from rooms other accounts host (subject-rights erasure)."""
    return GroupRoomManager(db).erase_member(user_id)


def forget_group_evs(user_id: str, db: Session) -> int:
    """Clear ``user_id``'s EVS score and choice in every group room (biometric forgetter)."""
    return GroupRoomManager(db).forget_evs(user_id)
