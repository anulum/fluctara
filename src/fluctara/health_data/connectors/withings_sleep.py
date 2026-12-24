# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withings sleep summaries
"""Project completed Withings Sleep v2 summaries into consented tracker records.

See https://developer.withings.com/api-reference/#operation/sleepv2-getsummary.
Sleep time and elapsed time describe different quantities.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fluctara.health_data.connectors.core import ConnectorRefused, ImportRecord
from fluctara.health_data.observations import MAX_INTERVAL, OBSERVATION_TYPES

_FIELDS = {
    "sleep_session": "total_timeinbed",
    "sleep_duration": "total_sleep_time",
    "respiratory_rate": "rr_average",
    "sleep_score": "sleep_score",
}


def sleep_fields(keys: tuple[str, ...]) -> str:
    """Select fields from Getsummary without requesting unrelated night metrics."""
    return ",".join(_FIELDS[key] for key in keys)


def _epoch(value: object) -> datetime:
    """Convert integer Unix seconds to a physical UTC instant."""
    if type(value) is not int:
        raise ConnectorRefused("invalid Withings sleep timestamp")
    return datetime.fromtimestamp(value, UTC)


def _value(key: str, data: dict[str, Any], seconds: float) -> float | None:
    """Keep the elapsed session separate from sleep seconds, score and breathing."""
    if key == "sleep_session":
        return seconds
    value = data.get(_FIELDS[key])
    if value is None:
        return None
    if type(value) is not int:
        raise ConnectorRefused("invalid Withings sleep metric")
    if key == "sleep_duration":
        if value > seconds:
            raise ConnectorRefused("Withings sleep exceeds interval")
        value /= 3600
    entry = OBSERVATION_TYPES[key]
    if entry.minimum is not None and not value >= entry.minimum:
        return None
    if entry.maximum is not None and value > entry.maximum:
        return None
    return float(value)


def sleep_record(
    key: str, point: dict[str, Any], lower: datetime, upper: datetime, horizon: datetime
) -> ImportRecord | None:
    """Select completed nights by start and require the end within the frozen scan."""
    if point["completed"] is not True:
        return None
    start, end = _epoch(point["startdate"]), _epoch(point["enddate"])
    if end <= start or end - start > MAX_INTERVAL:
        raise ConnectorRefused("invalid Withings sleep interval")
    if not lower <= start < upper or end > horizon:
        return None
    identity = point["id"]
    if type(identity) is not int or not 0 < identity < 2**63:
        raise ConnectorRefused("invalid Withings sleep identifier")
    value = _value(key, point.get("data", {}), (end - start).total_seconds())
    if value is None:
        return None
    ended = end.isoformat().replace("+00:00", "Z") if key == "sleep_session" else None
    started = start.isoformat().replace("+00:00", "Z")
    return ImportRecord(key, f"sleep/{identity}", started, value, ended)
