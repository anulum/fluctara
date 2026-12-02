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

import math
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


#: One release tick of a room's shared average, in ms: the average a member may see
#: changes at most once a tick (owner decision 2026-11-22).
AVERAGE_TICK_MS = 30_000
#: The released average is rounded to a multiple of this on the 0–100 EVS scale.
AVERAGE_BAND = 5.0
#: After the sharing set changes, its first band comes this many ticks after the tick of
#: the change, so one whole tick passes without a release (owner decision 2026-11-22).
SET_CHANGE_WAIT_TICKS = 2
#: The range of an EVS score a member may post: the session EVS scale.
MIN_EVS_SCORE = 0.0
MAX_EVS_SCORE = 100.0
#: The self-report scale for calm and alert: whole numbers from 1 to 5.
MIN_FEELING = 1
MAX_FEELING = 5
#: Released calm and alert averages are rounded to a multiple of this.
FEELING_BAND = 0.5
#: Longest check-in note, after surrounding spaces are dropped.
MAX_NOTE_LENGTH = 280
#: Bounds of the playback intensity a host may set for everyone (1.0 is as made).
MIN_INTENSITY = 0.5
MAX_INTENSITY = 1.5
DEFAULT_INTENSITY = 1.0
#: Ticks of each sharer's scores kept for the synchrony index (5 minutes).
SYNC_RING_TICKS = 10
#: Fewest ticks two sharers must have in common for their correlation to count.
SYNC_MIN_COMMON_TICKS = 6
#: The released synchrony index is rounded to tenths.
SYNC_BAND = 0.1


def server_now() -> datetime:
    """Return the server clock now, in UTC: the one clock the average release reads."""
    return datetime.now(UTC)


def average_tick(moment: datetime) -> int:
    """Return the release tick ``moment`` falls in: whole :data:`AVERAGE_TICK_MS` since epoch."""
    return epoch_ms(moment) // AVERAGE_TICK_MS


def average_band(average: float, band: float = AVERAGE_BAND) -> float:
    """Return ``average`` rounded to the nearest multiple of ``band``, halves upwards."""
    return band * math.floor(average / band + 0.5)


def valid_evs_score(value: object) -> float | None:
    """Return ``value`` as a score when it is a real number from 0 to 100, else ``None``.

    Booleans are refused although Python counts them as integers; NaN and the infinities
    fail the range check.
    """
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not MIN_EVS_SCORE <= value <= MAX_EVS_SCORE:
        return None
    return float(value)


def valid_intensity(value: object) -> float | None:
    """Return ``value`` when it is a real number from 0.5 to 1.5 (not a boolean), else ``None``."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if MIN_INTENSITY <= value <= MAX_INTENSITY else None


def valid_feeling(value: object) -> int | None:
    """Return ``value`` when it is a whole number from 1 to 5 (not a boolean), else ``None``."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if MIN_FEELING <= value <= MAX_FEELING else None


def _scope_shows(owner: str, scope: str, viewer: str, host: str) -> bool:
    """Say whether a score ``owner`` shares under ``scope`` is shown to ``viewer``."""
    if owner == viewer or scope == ShareScope.ROOM.value:
        return True
    return scope == ShareScope.HOST.value and viewer == host


@dataclass(frozen=True)
class ReleasedMetric:
    """One averaged response of a room: the participant field, its scope and its stored state."""

    value: str
    scope: str
    state: str
    pending: str
    announced: str
    band: float
    kind: str = "mean"


#: The EVS score, shared under ``share`` (needs the biometric choice).
EVS_METRIC = ReleasedMetric(
    "evs_score", "share", "release", "pending_release", "announced_band", AVERAGE_BAND
)
#: Self-reported calm and alert, shared under ``self_report_share`` (not biometric).
CALM_METRIC = ReleasedMetric(
    "calm", "self_report_share", "calm_release", "calm_pending", "calm_announced", FEELING_BAND
)
ALERT_METRIC = ReleasedMetric(
    "alert", "self_report_share", "alert_release", "alert_pending", "alert_announced", FEELING_BAND
)
#: How together the room is: the synchrony of the EVS sharers' recent scores.
SYNC_METRIC = ReleasedMetric(
    "evs_ring", "share", "sync_release", "sync_pending", "sync_announced", SYNC_BAND, "synchrony"
)
#: Every averaged response a room releases, in the order the release step runs them.
RELEASED_METRICS = (EVS_METRIC, CALM_METRIC, ALERT_METRIC, SYNC_METRIC)


def _holds(value: Any, metric: ReleasedMetric) -> bool:
    """Say whether a participant's ``value`` of ``metric`` counts: a value, or a long ring."""
    if metric.kind == "synchrony":
        return isinstance(value, list) and len(value) >= SYNC_MIN_COMMON_TICKS
    return value is not None


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    """Return the Pearson correlation of two equal-length series; ``None`` if either is flat.

    Flat is decided on the values themselves, not on a computed variance: the mean of six
    equal decimals can miss them by one unit in the last place, and two such rounding
    residues would otherwise correlate perfectly. A variance too small to represent counts
    as flat too.
    """
    if min(xs) == max(xs) or min(ys) == max(ys):
        return None
    n = len(xs)
    mean_x, mean_y = sum(xs) / n, sum(ys) / n
    cov = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True))
    spread = math.sqrt(sum((x - mean_x) ** 2 for x in xs) * sum((y - mean_y) ** 2 for y in ys))
    if spread == 0:
        return None
    return max(-1.0, min(1.0, cov / spread))


def synchrony_parts(rings: dict[str, list[list[float]]]) -> tuple[float | None, set[str]]:
    """Return the mean pairwise correlation of ``[tick, score]`` rings and who takes part.

    Each pair is correlated over the ticks both have, and counts only with at least
    :data:`SYNC_MIN_COMMON_TICKS` of them and neither series flat. The keys that take part in
    at least one pair that counts are returned with the mean; the mean is ``None`` unless at
    least :data:`MIN_AGGREGATE_SHARERS` take part. A sharer whose series is flat, or who went
    silent and no longer shares enough ticks with the others, takes no part.
    """
    series = {key: {int(tick): float(score) for tick, score in ring} for key, ring in rings.items()}
    keys = sorted(series)
    correlations: list[float] = []
    taking_part: set[str] = set()
    for i, first in enumerate(keys):
        for second in keys[i + 1 :]:
            common = sorted(series[first].keys() & series[second].keys())
            if len(common) < SYNC_MIN_COMMON_TICKS:
                continue
            r = _pearson([series[first][t] for t in common], [series[second][t] for t in common])
            if r is not None:
                correlations.append(r)
                taking_part |= {first, second}
    if len(taking_part) < MIN_AGGREGATE_SHARERS:
        return None, taking_part
    return sum(correlations) / len(correlations), taking_part


def synchrony_index(rings: list[list[list[float]]]) -> float | None:
    """Return the mean pairwise correlation of the rings (:func:`synchrony_parts`), or ``None``."""
    return synchrony_parts({str(i): ring for i, ring in enumerate(rings)})[0]


def synchrony_band(index: float) -> float:
    """Return ``index`` rounded to tenths (halves upwards) within −1…1.

    Counted in whole tenths (an integer), so the wire value is the closest float to a
    decimal tenth and a zero is always ``0.0``, never ``-0.0``.
    """
    tenths = max(-10, min(10, math.floor(index * 10 + 0.5)))
    return tenths / 10


def _sharing_set(data: dict[str, Any], metric: ReleasedMetric) -> list[list[str]]:
    """Return a stored room's sharers of ``metric`` as sorted ``[user_id, scope]`` pairs.

    A sharer has a scope other than ``none`` and a value; for synchrony, only those who
    take part in a pair that counts (:func:`synchrony_parts`) — so the released set, the
    one-hidden rule and the announcement all cover exactly who is in the index.
    """
    none = ShareScope.NONE.value
    sharers = [
        p
        for p in data["participants"]
        if p.get(metric.scope, none) != none and _holds(p.get(metric.value), metric)
    ]
    if metric.kind == "synchrony":
        taking = synchrony_parts({p["user_id"]: p[metric.value] for p in sharers})[1]
        sharers = [p for p in sharers if p["user_id"] in taking]
    return sorted([p["user_id"], p.get(metric.scope, none)] for p in sharers)


def _released(
    data: dict[str, Any], metric: ReleasedMetric, sharers: list[list[str]], tick: int
) -> dict[str, Any]:
    """Return a release at ``tick`` over ``sharers``: their band, from 3 sharers.

    The band of their average, or for synchrony of :func:`synchrony_parts` over their rings.
    """
    members = {uid for uid, _ in sharers}
    held = {p["user_id"]: p[metric.value] for p in data["participants"] if p["user_id"] in members}
    band: float | None = None
    if metric.kind == "synchrony":
        index = synchrony_parts(held)[0]
        band = synchrony_band(index) if index is not None else None
    elif len(held) >= MIN_AGGREGATE_SHARERS:
        values = [float(value) for value in held.values()]
        band = average_band(sum(values) / len(values), metric.band)
    return {"tick": tick, "band": band, "set": sharers}


def _advance_metric(data: dict[str, Any], metric: ReleasedMetric, tick: int) -> bool:
    """Run the release step for one ``metric``; ``True`` when it changed the stored state."""
    before = (data.get(metric.state), data.get(metric.pending))
    release: dict[str, Any] = dict(
        data.get(metric.state) or {"tick": None, "band": None, "set": []}
    )
    pending: dict[str, Any] | None = data.get(metric.pending)
    sharers = _sharing_set(data, metric)
    sharing = {uid for uid, _ in sharers}
    if any(uid not in sharing for uid, _ in release["set"]):
        release = {"tick": None, "band": None, "set": []}
    if sharers != release["set"]:
        if pending is None or pending["set"] != sharers:
            pending = {"tick": tick, "set": sharers}
        if tick >= pending["tick"] + SET_CHANGE_WAIT_TICKS:
            release, pending = _released(data, metric, sharers, tick), None
    else:
        pending = None
        if release["tick"] is None or tick > release["tick"]:
            release = _released(data, metric, sharers, tick)
    data[metric.state], data[metric.pending] = release, pending
    if release["band"] is None:
        data[metric.announced] = None
    return (release, pending) != before


def advance_release(data: dict[str, Any], tick: int) -> bool:
    """Run the release step for every averaged response on a stored room; ``True`` if it changed.

    For each of :data:`RELEASED_METRICS` the room keeps its last release (tick, band, the
    sharers it covered with their scopes) and a sharing set seen since that differs from it.
    A band that covers a value no longer shared — its owner left, chose ``none`` or
    withdrew — is dropped at once. A different sharing set waits: it is released from
    :data:`SET_CHANGE_WAIT_TICKS` ticks after the tick it was first seen, and every further
    change restarts the wait. An unchanged set is released once per tick. A release holds
    the band of the sharers' average when at least :data:`MIN_AGGREGATE_SHARERS` share,
    else no band. Runs inside the room's ``_mutate``, so every worker agrees. Once no band
    stands, the last band announced to the room (``announced_band`` and the like, see
    :func:`_announce`) is forgotten too, so the next band is announced.
    """
    changed = [_advance_metric(data, metric, tick) for metric in RELEASED_METRICS]
    return any(changed)


def _announce(data: dict[str, Any], metric: ReleasedMetric, writer: dict[str, Any]) -> bool:
    """Say whether ``writer``'s new value should tell the room of ``metric``'s band; mark it told.

    ``True`` when the writer shares the metric (scope other than ``none``) and holds a value
    for it, a band stands, and it differs from the last band announced. The band may have
    been released earlier by a read, a share change or a private member's value — none of
    those announce, so the next sharer's value does; a private member's value never does
    (no timing leak), and an account without a value for ``metric`` never uses it up.
    """
    band = (data.get(metric.state) or {}).get("band")
    shares = writer.get(metric.scope, ShareScope.NONE.value) != ShareScope.NONE.value
    holds = _holds(writer.get(metric.value), metric)
    if metric.kind == "synchrony":
        holds = any(uid == writer["user_id"] for uid, _ in _sharing_set(data, metric))
    if not shares or not holds or band is None or band == data.get(metric.announced):
        return False
    data[metric.announced] = band
    return True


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
    calm: int | None = None
    alert: int | None = None
    note: str | None = None
    self_report_share: str = ShareScope.NONE.value
    evs_ring: list[list[float]] = field(default_factory=list)


#: The room fields that hold release state: stored, never shown in a view.
_RELEASE_FIELDS = tuple(
    name for metric in RELEASED_METRICS for name in (metric.state, metric.pending)
)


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
    release: dict[str, Any] | None = None
    pending_release: dict[str, Any] | None = None
    calm_release: dict[str, Any] | None = None
    calm_pending: dict[str, Any] | None = None
    alert_release: dict[str, Any] | None = None
    alert_pending: dict[str, Any] | None = None
    sync_release: dict[str, Any] | None = None
    sync_pending: dict[str, Any] | None = None
    intensity: float = DEFAULT_INTENSITY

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
        return _scope_shows(participant.user_id, participant.share, viewer, self.host_user_id)

    def feeling_visible_to(self, participant: Participant, viewer: str) -> bool:
        """Say whether ``viewer`` may see ``participant``'s self-reported calm and alert.

        The same rule as the score, under the participant's ``self_report_share``.
        """
        scope = participant.self_report_share
        return _scope_shows(participant.user_id, scope, viewer, self.host_user_id)

    def note_visible_to(self, participant: Participant, viewer: str) -> bool:
        """Say whether ``viewer`` may read ``participant``'s check-in note.

        Only its writer, and the host when the participant shares self-report with the host
        or the room; never other members (owner decision via review 2026-11-23).
        """
        if participant.user_id == viewer:
            return True
        shared = participant.self_report_share in (ShareScope.HOST.value, ShareScope.ROOM.value)
        return shared and viewer == self.host_user_id

    def sharing(self, metric: ReleasedMetric) -> list[Participant]:
        """Return the participants whose ``metric`` counts now: shared and held.

        For synchrony, only those taking part in a pair that counts (:func:`synchrony_parts`).
        """
        none = ShareScope.NONE.value
        sharing = [
            p
            for p in self.participants
            if getattr(p, metric.scope) != none and _holds(getattr(p, metric.value), metric)
        ]
        if metric.kind == "synchrony":
            taking = synchrony_parts({p.user_id: p.evs_ring for p in sharing})[1]
            sharing = [p for p in sharing if p.user_id in taking]
        return sharing

    def _released_for(self, metric: ReleasedMetric, viewer: str) -> float | None:
        """Return ``metric``'s released band as ``viewer`` may receive it, else ``None``."""
        release = getattr(self, metric.state) or {}
        band = release.get("band")
        if band is None:
            return None
        sharing = self.sharing(metric)
        if len(sharing) < MIN_AGGREGATE_SHARERS:
            return None
        host = self.host_user_id
        if (
            sum(
                1
                for p in sharing
                if not _scope_shows(p.user_id, getattr(p, metric.scope), viewer, host)
            )
            == 1
        ):
            return None
        hidden = sum(
            1 for uid, scope in release.get("set", []) if not _scope_shows(uid, scope, viewer, host)
        )
        return None if hidden == 1 else float(band)

    def shared_average_for(self, viewer: str) -> float | None:
        """Return the released average band as ``viewer`` may receive it, else ``None``.

        The band is the room's last release (:func:`advance_release`), never the exact
        average. ``None`` before a release with a band, while fewer than
        :data:`MIN_AGGREGATE_SHARERS` share now, and when exactly one sharer — among those
        sharing now, or in the released set under the scopes it was released with — is
        hidden from ``viewer``: knowing the others, the viewer could subtract and read that
        one score off. With two or more hidden, no single one can be.
        """
        return self._released_for(EVS_METRIC, viewer)

    def shared_feeling_for(self, viewer: str) -> dict[str, float | None]:
        """Return the released calm and alert bands as ``viewer`` may receive them.

        Each follows :meth:`shared_average_for`'s rules on its own, in 0.5-point bands.
        """
        return {
            "calm": self._released_for(CALM_METRIC, viewer),
            "alert": self._released_for(ALERT_METRIC, viewer),
        }

    def shared_sync_for(self, viewer: str) -> float | None:
        """Return the released synchrony band (tenths, −1…1) as ``viewer`` may receive it.

        :meth:`shared_average_for`'s rules over the EVS sharers whose recent scores count
        (:func:`synchrony_index`); it appears after about three to four minutes of shared
        scores.
        """
        return self._released_for(SYNC_METRIC, viewer)

    def roster_for(self, viewer: str) -> list[dict[str, Any]]:
        """Return the participants as ``viewer`` may see them.

        Every row has the account id, display name and join time; ``evs_score`` is the score
        only where :meth:`score_visible_to` allows, ``calm`` and ``alert`` only where
        :meth:`feeling_visible_to` allows, ``note`` only where :meth:`note_visible_to` allows
        (else ``None``); only the viewer's own row carries ``share`` and ``self_report_share``.
        """
        rows: list[dict[str, Any]] = []
        for p in self.participants:
            feeling = self.feeling_visible_to(p, viewer)
            row: dict[str, Any] = {
                "user_id": p.user_id,
                "display_name": p.display_name,
                "joined_at": p.joined_at,
                "evs_score": p.evs_score if self.score_visible_to(p, viewer) else None,
                "calm": p.calm if feeling else None,
                "alert": p.alert if feeling else None,
                "note": p.note if self.note_visible_to(p, viewer) else None,
            }
            if p.user_id == viewer:
                row["share"] = p.share
                row["self_report_share"] = p.self_report_share
            rows.append(row)
        return rows

    def view_for(self, viewer: str) -> dict[str, Any]:
        """Return the room's wire shape for ``viewer``, with :meth:`roster_for` as its roster."""
        view = asdict(self)
        view["status"] = self.status.value
        view["participants"] = self.roster_for(viewer)
        for name in _RELEASE_FIELDS:
            del view[name]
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
        intensity=data.get("intensity", DEFAULT_INTENSITY),
        invited=list(data.get("invited", [])),
        **{name: data.get(name) for name in _RELEASE_FIELDS},
    )


@dataclass(frozen=True)
class ScoreAnnounced:
    """What a stored score tells the room: a new average band, a new synchrony band."""

    average: bool
    synchrony: bool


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
            raise ValueError("protocol_id or intensity required")
        level = None if intensity is None else valid_intensity(intensity)
        if intensity is not None and level is None:
            raise ValueError(f"intensity must be a number from {MIN_INTENSITY} to {MAX_INTENSITY}")
        if protocol_id is not None and (
            not isinstance(protocol_id, str) or not protocol_id.strip() or len(protocol_id) > 128
        ):
            raise ValueError("protocol_id must be a non-empty string of at most 128 characters")
        if not MIN_LEAD_SECONDS <= lead_seconds <= MAX_LEAD_SECONDS:
            raise ValueError(f"lead_seconds must be {MIN_LEAD_SECONDS} to {MAX_LEAD_SECONDS}")
        now = datetime.now(UTC)
        running = (RoomStatus.ACTIVE.value, RoomStatus.PAUSED.value)

        def _adapt(data: dict[str, Any]) -> dict[str, Any] | None:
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
            return _room_from_dict(updated)
        return _room_from_dict(already_seated) if already_seated is not None else None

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

        updated = self._mutate("room", room_id, _start)
        return _room_from_dict(updated) if updated is not None else None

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
            advance_release(data, average_tick(server_now()))
            return data

        updated = self._mutate("room", room_id, _leave)
        return (_room_from_dict(updated), ended_now) if updated is not None else None

    def update_evs(self, room_id: str, user_id: str, evs_score: float) -> bool:
        """Store a seated participant's score; ``False`` when they are not seated."""
        return self.store_evs(room_id, user_id, evs_score) is not None

    def store_evs(self, room_id: str, user_id: str, evs_score: float) -> bool | None:
        """Store a seated participant's score; ``None`` if not seated, else average announced.

        :meth:`post_evs` with only the average's announcement.
        """
        posted = self.post_evs(room_id, user_id, evs_score)
        return posted.average if posted is not None else None

    def post_evs(self, room_id: str, user_id: str, evs_score: float) -> ScoreAnnounced | None:
        """Store a seated participant's score and run the release step.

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
            nonlocal announced
            for p in data["participants"]:
                if p["user_id"] == user_id:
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

        The score is scored from EEG and may be shared with other members, so all rooms are
        scanned, not only those the account hosts. The choice returns to ``none``; membership
        and names stay. A released average band that covered the score is dropped with it.
        """
        cleared = 0
        tick = average_tick(server_now())

        def _clear(data: dict[str, Any]) -> dict[str, Any] | None:
            for p in data["participants"]:
                shared = p.get("share", ShareScope.NONE.value) != ShareScope.NONE.value
                held = p["evs_score"] is not None or shared or bool(p.get("evs_ring"))
                if p["user_id"] == user_id and held:
                    p["evs_score"] = None
                    p["share"] = ShareScope.NONE.value
                    p["evs_ring"] = []
                    advance_release(data, tick)
                    return data
            return None

        for room in self._list_entities("room", limit=None):
            if self._mutate("room", room["room_id"], _clear) is not None:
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
            rooms.append(_room_from_dict(data))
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
        data = self._load("room", room_id)
        return _room_from_dict(data) if data is not None else None

    def refresh_room(self, room_id: str) -> GroupRoom | None:
        """Return the room after running the release step for now; ``None`` if missing.

        Every surface that shows the average reads the room through this, so a release due
        since the last write happens on a read as well (no timers; idempotent within a tick).
        """
        tick = average_tick(server_now())
        unchanged: dict[str, Any] | None = None

        def _advance(data: dict[str, Any]) -> dict[str, Any] | None:
            nonlocal unchanged
            if advance_release(data, tick):
                return data
            unchanged = data
            return None

        updated = self._mutate("room", room_id, _advance)
        snapshot = updated if updated is not None else unchanged
        return _room_from_dict(snapshot) if snapshot is not None else None

    def group_evs_avg(self, room_id: str, viewer: str) -> float | None:
        """Return the room's average band as ``viewer`` may get it; ``None`` for a missing room."""
        room = self.refresh_room(room_id)
        return room.shared_average_for(viewer) if room is not None else None

    def set_share(self, room_id: str, user_id: str, share: str) -> bool:
        """Set the participant's :class:`ShareScope`; ``False`` when they are not in the room.

        Choosing ``none`` also clears the participant's synchrony ring, so a later share
        starts from fresh scores. Raises ``ValueError`` for a scope outside :data:`SHARE_SCOPES`.
        """
        if share not in SHARE_SCOPES:
            raise ValueError(f"share must be one of: {', '.join(sorted(SHARE_SCOPES))}")

        tick = average_tick(server_now())

        def _set(data: dict[str, Any]) -> dict[str, Any] | None:
            for p in data["participants"]:
                if p["user_id"] == user_id:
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
            raise ValueError(f"share must be one of: {', '.join(sorted(SHARE_SCOPES))}")
        tick = average_tick(server_now())

        def _set(data: dict[str, Any]) -> dict[str, Any] | None:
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
                raise ValueError(f"note must be at most {MAX_NOTE_LENGTH} characters")
            values["note"] = text or None
        if not values:
            raise ValueError("a check-in needs calm, alert or a note")
        changed = self._report(room_id, user_id, values, frozenset(_CHECK_IN_STATUSES))
        if changed is None:
            return None
        return _room_from_dict(changed[0]), changed[1]

    def _report(
        self, room_id: str, user_id: str, values: dict[str, Any], statuses: frozenset[str]
    ) -> tuple[dict[str, Any], bool] | None:
        """Write self-report ``values`` onto a seat when the room's status is in ``statuses``."""
        tick = average_tick(server_now())
        changed = False

        def _write(data: dict[str, Any]) -> dict[str, Any] | None:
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
        raise ValueError("calm or alert required")
    values: dict[str, int] = {}
    for name, raw in (("calm", calm), ("alert", alert)):
        if raw is None:
            continue
        value = valid_feeling(raw)
        if value is None:
            raise ValueError(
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
    return _room_from_dict(data).view_for(host_user_id)


def export_group_seats(user_id: str, db: Session) -> list[dict[str, Any]]:
    """Return ``user_id``'s places in rooms other accounts host (subject-rights export)."""
    return GroupRoomManager(db).seats_of(user_id)


def erase_group_seats(user_id: str, db: Session) -> int:
    """Remove ``user_id``'s places from rooms other accounts host (subject-rights erasure)."""
    return GroupRoomManager(db).erase_member(user_id)


def forget_group_evs(user_id: str, db: Session) -> int:
    """Clear ``user_id``'s EVS score and choice in every group room (biometric forgetter)."""
    return GroupRoomManager(db).forget_evs(user_id)
