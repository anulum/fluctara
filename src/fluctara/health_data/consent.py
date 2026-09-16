# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Consent to keep imported health data
"""What a person allowed us to import, from which source, and until when.

Health data a device or an application produced is kept only while a consent record says so.
A consent names the source it covers and the observation types within it, the moment it was
granted and, once withdrawn, the moment it was withdrawn. It is never edited in place: a
withdrawal is recorded on the same record, so the history of what was permitted stays
readable — which is what an account holder asking "what did I agree to, and when?" needs.

Withdrawing consent stops further imports. It does not by itself delete what was already
imported; erasing that is the privacy pipeline's job, and the routes say which of the two a
caller asked for.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any

from fluctara.health_data.observations import OBSERVATION_TYPES

#: Longest source name accepted, so a record cannot carry a document.
MAX_SOURCE_CHARACTERS = 64

#: Most observation types one consent may cover.
MAX_SCOPE_ENTRIES = 64


class ConsentRefused(ValueError):
    """A consent cannot be recorded as given, and the message says why."""


def normalise_source(source: str) -> str:
    """Return the source name to store, refusing an empty or oversized one."""
    cleaned = source.strip().lower()
    if not cleaned:
        raise ConsentRefused("a consent names the source it covers")
    if len(cleaned) > MAX_SOURCE_CHARACTERS:
        raise ConsentRefused(f"a source name holds at most {MAX_SOURCE_CHARACTERS} characters")
    return cleaned


def normalise_scope(scope: Iterable[str]) -> tuple[str, ...]:
    """Return the observation types a consent covers, refusing an unknown or empty scope."""
    wanted = tuple(dict.fromkeys(entry.strip() for entry in scope if entry.strip()))
    if not wanted:
        raise ConsentRefused("a consent names the observation types it covers")
    if len(wanted) > MAX_SCOPE_ENTRIES:
        raise ConsentRefused(f"a consent covers at most {MAX_SCOPE_ENTRIES} types")
    unknown = [entry for entry in wanted if entry not in OBSERVATION_TYPES]
    if unknown:
        raise ConsentRefused(f"unknown observation type: {unknown[0]}")
    return wanted


def new_consent(
    *, consent_id: str, source: str, scope: Iterable[str], granted_at: str, note: str = ""
) -> dict[str, Any]:
    """Return the record to store for one granted consent."""
    return {
        "id": consent_id,
        "source": normalise_source(source),
        "scope": list(normalise_scope(scope)),
        "granted_at": granted_at,
        "revoked_at": None,
        "note": note,
    }


def is_active(record: dict[str, Any]) -> bool:
    """Report whether a consent record still permits importing."""
    return record.get("revoked_at") is None


def covers(record: dict[str, Any], source: str, type_id: str) -> bool:
    """Report whether an active consent covers this source and observation type."""
    if not is_active(record):
        return False
    if record.get("source") != source:
        return False
    scope: Sequence[str] = record.get("scope", ())
    return type_id in scope


def find_consent(
    records: Iterable[dict[str, Any]], source: str, type_id: str
) -> dict[str, Any] | None:
    """Return the first active consent covering this source and type, or ``None``."""
    for record in records:
        if covers(record, source, type_id):
            return record
    return None


def withdraw(record: dict[str, Any], revoked_at: datetime) -> dict[str, Any]:
    """Return the record with its withdrawal recorded; a second withdrawal keeps the first."""
    if record.get("revoked_at") is not None:
        return record
    return {**record, "revoked_at": revoked_at.isoformat()}
