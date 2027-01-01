# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Group room state
"""Room projections, playback position and delayed metric releases without persistence."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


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
    """A seated member with independent sharing choices for scores and check-ins."""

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
    """A room snapshot whose viewer projections omit private release state."""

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
        """Check whether the user hosts the room or has joined as a participant.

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
    # Older sockets could save a number or an object in place of a protocol name.
    protocol_id = data["protocol_id"]
    return GroupRoom(
        room_id=data["room_id"],
        host_user_id=data["host_user_id"],
        protocol_id=protocol_id if isinstance(protocol_id, str) else None,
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
