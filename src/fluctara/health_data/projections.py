# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — What the tracker shows from records it does not own
"""Records a person already keeps elsewhere, shown in the tracker without being copied.

A person who has been using the mood journal should not have to enter their mood twice to see
it in the tracker. The tempting shortcut is to copy those entries into the observation store,
which immediately creates two versions of the same afternoon: one the journal can edit and one
it cannot.

So the tracker *projects* them instead. A projection is built on read from the record that owns
it, carries the same fields an observation carries, and names where the original lives and what
can be done to it there. Nothing is written, nothing is duplicated, and deleting the original in
the journal removes it from the tracker by construction.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from fluctara.health_data.observations import (
    SELF_REPORT_BASIS,
    ObservationKind,
    Provenance,
    observation_type,
)

#: The mood journal, which owns its own entries.
MOOD_JOURNAL = "mood_journal"

#: Where a projected mood entry can be read, changed or removed.
MOOD_JOURNAL_ROUTE = "/api/v1/therapy/mood/entries"

#: Which mood-journal field becomes which observation type.
MOOD_FIELDS: tuple[tuple[str, str], ...] = (
    ("score", "mood"),
    ("energy", "energy"),
    ("anxiety", "anxiety"),
    ("sleep_hours", "sleep_duration"),
)


def _projection(
    *,
    entry_id: str,
    type_id: str,
    value: float,
    moment: str,
    source: str,
    route: str,
) -> dict[str, Any] | None:
    """Return one projected observation, or ``None`` when the type is not one we keep."""
    entry = observation_type(type_id)
    if entry is None:
        return None
    return {
        "id": f"{source}:{entry_id}:{type_id}",
        "type": entry.type_id,
        "kind": ObservationKind.MEASURE.value,
        "unit": entry.unit,
        "value": float(value),
        "started_at": moment,
        "ended_at": None,
        "recorded_at": moment,
        "provenance": Provenance.SELF_REPORT.value,
        "source": source,
        "source_record_id": entry_id,
        "consent_id": None,
        "consent_basis": SELF_REPORT_BASIS,
        "note": "",
        "dedupe_key": "",
        "projected_from": {"record": source, "entry_id": entry_id, "route": route},
    }


def mood_entries_as_observations(
    entries: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Project mood-journal entries as observations of the types they carry.

    One entry yields one observation per field it holds — mood, energy, anxiety and the hours
    slept — each timed at the entry's own moment. An entry missing a field yields nothing for
    it, and a field this service does not record is skipped rather than invented.
    """
    projected: list[dict[str, Any]] = []
    for entry in entries:
        entry_id = str(entry.get("id", ""))
        moment = str(entry.get("timestamp", ""))
        if not entry_id or not moment:
            continue
        for field, type_id in MOOD_FIELDS:
            value = entry.get(field)
            if value is None:
                continue
            record = _projection(
                entry_id=entry_id,
                type_id=type_id,
                value=float(value),
                moment=moment,
                source=MOOD_JOURNAL,
                route=MOOD_JOURNAL_ROUTE,
            )
            if record is not None:
                projected.append(record)
    return projected


def is_projected(record: Mapping[str, Any]) -> bool:
    """Report whether this observation is projected from a record the tracker does not own."""
    return "projected_from" in record


def owning_route(record: Mapping[str, Any]) -> str:
    """Return where a projected observation's original lives, or an empty string."""
    origin = record.get("projected_from")
    if not isinstance(origin, Mapping):
        return ""
    return str(origin.get("route", ""))
