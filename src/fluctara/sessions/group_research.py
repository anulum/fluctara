# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Group Research Records
"""Research records from ended collective sessions, only with each participant's research grant.

The owner decided (2026-11-23) that collective sessions may enter research for participants
with an active research grant. One record per such participant per ended room carries
pseudonyms for the participant and the room (HMAC-SHA256 under a per-export salt, domain
separated, so exports link neither to each other nor to account ids), the protocol, the start
and end to the minute, the member count, the participant's own calm and alert, their own
score only while their biometric choice allows its export, and the room's bands only where
every participant the band covers is itself in the export with that value. Never a note, a
display name or a sharing choice; a participant without the grant produces nothing and is
never inside an exported band. The grants are decided by callables the caller builds from the
processing gate (``tools/group_research_records.py``).
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Callable, Iterable
from typing import Any

from fluctara.sessions.group import (
    ALERT_METRIC,
    CALM_METRIC,
    EVS_METRIC,
    SYNC_METRIC,
    GroupRoom,
    ReleasedMetric,
    RoomStatus,
)

#: The bands a record may carry, with whether each derives from scores (biometric).
RESEARCH_BANDS: tuple[tuple[str, ReleasedMetric, bool], ...] = (
    ("group_avg", EVS_METRIC, True),
    ("group_sync", SYNC_METRIC, True),
    ("group_calm", CALM_METRIC, False),
    ("group_alert", ALERT_METRIC, False),
)


def pseudonym(salt: bytes, domain: str, value: str) -> str:
    """Return a 16-hex-digit pseudonym of ``value`` in ``domain`` under ``salt``.

    Parameters
    ----------
    salt : bytes
        The export's secret salt; never written out.
    domain : str
        ``"participant"`` or ``"room"``, so the two kinds of id never share a pseudonym.
    value : str
        The account or room id.

    Returns
    -------
    str
        The first 16 hex digits of HMAC-SHA256(salt, ``domain:value``).
    """
    digest = hmac.new(salt, f"{domain}:{value}".encode(), hashlib.sha256).hexdigest()
    return digest[:16]


def to_minute(stamp: str | None) -> str | None:
    """Return an ISO-8601 time cut to the minute (``YYYY-MM-DDTHH:MM``), or ``None``.

    Parameters
    ----------
    stamp : str | None
        A stored ISO-8601 time, or ``None``.

    Returns
    -------
    str | None
        The first 16 characters; seconds and the offset (always UTC here) dropped.
    """
    return stamp[:16] if stamp else None


def _band(
    room: GroupRoom,
    metric: ReleasedMetric,
    biometric: bool,
    research_allowed: Callable[[str], bool],
    biometric_allowed: Callable[[str], bool],
) -> float | None:
    """Return ``metric``'s released band if every participant it covers is exportable.

    Covered are those sharing now and those in the released set; each needs the research
    grant and, for a band derived from scores, the biometric choice too.
    """
    release = getattr(room, metric.state) or {}
    band = release.get("band")
    if band is None:
        return None
    covered = {p.user_id for p in room.sharing(metric)}
    covered |= {uid for uid, _ in release.get("set", [])}
    for uid in covered:
        if not research_allowed(uid) or (biometric and not biometric_allowed(uid)):
            return None
    return float(band)


def research_records(
    rooms: Iterable[GroupRoom],
    research_allowed: Callable[[str], bool],
    biometric_allowed: Callable[[str], bool],
    salt: bytes,
) -> list[dict[str, Any]]:
    """Return one research record per consenting participant of every ended room.

    Parameters
    ----------
    rooms : Iterable[GroupRoom]
        Rooms to read, typically :meth:`GroupRoomManager.ended_rooms`; rooms that have not
        ended are skipped.
    research_allowed : Callable[[str], bool]
        Whether an account's research grant allows the export (fail-closed).
    biometric_allowed : Callable[[str], bool]
        Whether an account's biometric choice allows exporting its scores.
    salt : bytes
        The export's secret salt for the pseudonyms.

    Returns
    -------
    list[dict[str, Any]]
        Records with ``participant_id`` and ``room_id`` pseudonyms, ``protocol_id``,
        ``started_at`` and ``ended_at`` to the minute, ``members``, the participant's own
        ``evs_score`` (``None`` without the biometric choice), ``calm`` and ``alert``, and
        ``group_avg`` / ``group_sync`` / ``group_calm`` / ``group_alert`` where exportable.
    """
    records: list[dict[str, Any]] = []
    for room in rooms:
        if room.status is not RoomStatus.ENDED:
            continue
        consenting = [p for p in room.participants if research_allowed(p.user_id)]
        if not consenting:
            continue
        bands = {
            name: _band(room, metric, biometric, research_allowed, biometric_allowed)
            for name, metric, biometric in RESEARCH_BANDS
        }
        for participant in consenting:
            records.append(
                {
                    "participant_id": pseudonym(salt, "participant", participant.user_id),
                    "room_id": pseudonym(salt, "room", room.room_id),
                    "protocol_id": room.protocol_id,
                    "started_at": to_minute(room.started_at),
                    "ended_at": to_minute(room.ended_at),
                    "members": len(room.participants),
                    "evs_score": (
                        participant.evs_score if biometric_allowed(participant.user_id) else None
                    ),
                    "calm": participant.calm,
                    "alert": participant.alert,
                    **bands,
                }
            )
    return records
