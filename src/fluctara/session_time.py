# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Absolute start times shared by score selection and feature replay
"""Interpret session clock values without consulting the host's local time zone."""

from __future__ import annotations

from datetime import UTC, datetime

from fluctara.utc_instants import utc_instant


def as_utc(value: datetime) -> datetime:
    """Treat offset-free session times as UTC and convert offset-aware times to UTC."""
    if value.tzinfo is UTC:
        return value
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return utc_instant(value, "session time needs a UTC offset")


def session_instant(value: datetime | str | None) -> datetime | None:
    """Read a stored session start, leaving missing or unrepresentable times unknown."""
    try:
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        return as_utc(value) if isinstance(value, datetime) else None
    except ValueError:
        return None
