# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Health observations
"""What one recorded observation is, and the rules every one of them has to satisfy.

A person's wellness record is a series of observations: a rating they entered, a reading a
device produced, a night of sleep, a meal, a supplement taken. Each one carries three things
the product must never lose:

**where the value came from** — ``provenance`` says whether a person typed it, a device
measured it, a connected application supplied it, or this service measured it during a
session. A number is read differently depending on which of those it is, so it is stored
with the value rather than inferred later.

**which choice applies** — an import names the source consent that allows it. A typed
value retains its historical origin label. The tracker checks the account’s current
``PUR-BIOMETRIC`` choice independently of that label.

**what it is a reading of** — a measured observation names a metric this service already
defines, in :mod:`fluctara.predictive.metrics` for device metrics,
:mod:`fluctara.analytics.metric_categories` for resting heart rate and
:mod:`fluctara.wellness.self_ratings` for the 0–10 self-ratings, so a trend over tracker data
is worded by the same direction rules as everywhere else. This module adds no second
catalogue of metrics; it adds the kinds of observation those catalogues do not describe — an
interval such as a night's sleep, and an event such as a meal.

Nothing here stores anything: these are the rules, so the store, the routes and the importers
cannot each decide what a valid observation is.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from fluctara.analytics.metric_categories import CATEGORIES
from fluctara.predictive.metrics import METRICS, MetricDefinition, MetricDirection
from fluctara.wellness.self_ratings import SCALE_MAX, SCALE_MIN, SELF_RATINGS

#: Longest interval a single observation may cover, so one row cannot claim a week of sleep.
MAX_INTERVAL = timedelta(hours=24)

#: How far ahead of the server's clock an observation may be timed, for client clock skew.
MAX_CLOCK_SKEW = timedelta(minutes=5)

#: Longest free text kept on an observation (a meal's description, a note).
MAX_NOTE_CHARACTERS = 500


class Provenance(StrEnum):
    """Where an observation's value came from."""

    SELF_REPORT = "self_report"
    DEVICE = "device"
    CONNECTED_APP = "connected_app"
    SESSION = "session"


#: Provenances requiring a source-specific import consent ID.
CONSENT_REQUIRED = frozenset({Provenance.DEVICE, Provenance.CONNECTED_APP})

#: Origin label for a typed observation. The API checks permission separately.
SELF_REPORT_BASIS = "entered by the account holder"

#: What permits keeping an observation this service measured during a session.
SESSION_BASIS = "measured by this service during the account's own session"


class ObservationKind(StrEnum):
    """The shape of an observation: a reading, a span of time, or something that happened."""

    MEASURE = "measure"
    INTERVAL = "interval"
    EVENT = "event"


@dataclass(frozen=True)
class ObservationType:
    """One kind of thing that can be observed.

    Attributes
    ----------
    type_id : str
        Identifier used on the wire and in storage.
    kind : ObservationKind
        Whether the observation carries a value, a span of time, or neither.
    name : str
        Display name.
    unit : str
        Unit of the value, empty for an event that carries none.
    minimum : float | None
        Lowest value accepted, when the type is bounded.
    maximum : float | None
        Highest value accepted, when the type is bounded.
    definition : MetricDefinition | None
        The metric this type is a reading of, when one of the registries defines it. Trends
        over these observations are worded by that definition's direction.
    """

    type_id: str
    kind: ObservationKind
    name: str
    unit: str
    minimum: float | None = None
    maximum: float | None = None
    definition: MetricDefinition | None = None


def _rating_type(metric_id: str) -> ObservationType:
    """Build the observation type for one 0–10 self-rating."""
    definition = SELF_RATINGS[metric_id]
    return ObservationType(
        type_id=metric_id,
        kind=ObservationKind.MEASURE,
        name=definition.name,
        unit=definition.unit,
        minimum=SCALE_MIN,
        maximum=SCALE_MAX,
        definition=definition,
    )


def _metric_type(metric_id: str, minimum: float, maximum: float) -> ObservationType:
    """Build the observation type for one device metric, bounded to a plausible range."""
    definition = METRICS[metric_id]
    return ObservationType(
        type_id=metric_id,
        kind=ObservationKind.MEASURE,
        name=definition.name,
        unit=definition.unit,
        minimum=minimum,
        maximum=maximum,
        definition=definition,
    )


_TYPES: tuple[ObservationType, ...] = (
    # Self-ratings, on the 0–10 scale the rest of the product uses.
    *(_rating_type(metric_id) for metric_id in SELF_RATINGS),
    # Device and application metrics this service already defines.
    _metric_type("hrv_rmssd", 0.0, 500.0),
    _metric_type("heart_rate", 20.0, 250.0),
    ObservationType(
        "resting_hr",
        ObservationKind.MEASURE,
        "Resting heart rate",
        "bpm",
        20.0,
        250.0,
        CATEGORIES["resting_hr"],
    ),
    _metric_type("sleep_score", 0.0, 100.0),
    # Readings no existing registry describes; their bounds are the plausible human range,
    # wide enough not to reject an athlete or a child and narrow enough to catch a unit error.
    ObservationType("steps", ObservationKind.MEASURE, "Steps", "count", 0.0, 200_000.0),
    ObservationType("body_mass", ObservationKind.MEASURE, "Body mass", "kg", 2.0, 400.0),
    ObservationType(
        "respiratory_rate", ObservationKind.MEASURE, "Respiratory rate", "breaths/min", 4.0, 60.0
    ),
    ObservationType("sleep_duration", ObservationKind.MEASURE, "Hours slept", "hours", 0.0, 24.0),
    # Spans of time.
    ObservationType("sleep_session", ObservationKind.INTERVAL, "Sleep", "seconds"),
    ObservationType("activity_session", ObservationKind.INTERVAL, "Activity", "seconds"),
    # Things that happened at a moment.
    ObservationType("meal", ObservationKind.EVENT, "Meal", ""),
    ObservationType("supplement_intake", ObservationKind.EVENT, "Supplement taken", ""),
)

#: Every observation type, by identifier.
OBSERVATION_TYPES: dict[str, ObservationType] = {t.type_id: t for t in _TYPES}


def observation_type(type_id: str) -> ObservationType | None:
    """Return the type recorded under ``type_id``, or ``None`` when it is not one we keep."""
    return OBSERVATION_TYPES.get(type_id)


def direction_of(type_id: str) -> MetricDirection:
    """Return how a change in this observation is worded, neutral when nothing defines it."""
    entry = OBSERVATION_TYPES.get(type_id)
    if entry is None or entry.definition is None:
        return MetricDirection.NEUTRAL
    return entry.definition.direction


class ObservationRefused(ValueError):
    """An observation cannot be recorded as given, and the message says why."""


def parse_moment(value: str, field: str) -> datetime:
    """Parse one ISO 8601 moment that carries a time zone offset."""
    try:
        moment = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ObservationRefused(f"{field} is not an ISO 8601 moment") from exc
    if moment.tzinfo is None:
        raise ObservationRefused(f"{field} needs a time zone offset")
    return moment


def _check_value(entry: ObservationType, value: float | None) -> float | None:
    """Return the value to store for ``entry``, refusing one outside its bounds."""
    if entry.kind is ObservationKind.EVENT:
        if value is not None:
            raise ObservationRefused(f"{entry.type_id} carries no value")
        return None
    if value is None:
        raise ObservationRefused(f"{entry.type_id} needs a value")
    if not math.isfinite(value):
        raise ObservationRefused(f"{entry.type_id} needs a finite value")
    if entry.minimum is not None and value < entry.minimum:
        raise ObservationRefused(f"{entry.type_id} below {entry.minimum} {entry.unit}")
    if entry.maximum is not None and value > entry.maximum:
        raise ObservationRefused(f"{entry.type_id} above {entry.maximum} {entry.unit}")
    return float(value)


def _check_window(
    entry: ObservationType, started_at: datetime, ended_at: datetime | None
) -> datetime | None:
    """Return the end of the observation's window, refusing an impossible one."""
    if entry.kind is not ObservationKind.INTERVAL:
        if ended_at is not None:
            raise ObservationRefused(f"{entry.type_id} covers a moment, not a span")
        return None
    if ended_at is None:
        raise ObservationRefused(f"{entry.type_id} needs an end")
    if ended_at <= started_at:
        raise ObservationRefused("an interval ends after it starts")
    if ended_at - started_at > MAX_INTERVAL:
        raise ObservationRefused(f"an interval covers at most {MAX_INTERVAL}")
    return ended_at


def dedupe_key(type_id: str, provenance: Provenance, source: str, source_record_id: str) -> str:
    """Return the key that identifies the same source record across repeated imports.

    A connected source that hands us the same record twice — a resynchronisation, an overlap
    between pages — must not produce two observations. The key is a digest of the source and
    its own identifier for the record, so two sources can use the same identifier without
    colliding.
    """
    material = "".join((type_id, provenance.value, source, source_record_id))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


def build_observation(
    *,
    observation_id: str,
    type_id: str,
    provenance: Provenance,
    started_at: str,
    recorded_at: str,
    value: float | None = None,
    ended_at: str | None = None,
    source: str = "",
    source_record_id: str = "",
    consent_id: str | None = None,
    note: str = "",
) -> dict[str, Any]:
    """Return the record to store for one observation, or refuse it.

    Parameters
    ----------
    observation_id : str
        Identifier this service gives the observation.
    type_id : str
        One of :data:`OBSERVATION_TYPES`.
    provenance : Provenance
        Where the value came from.
    started_at : str
        When the observation begins, ISO 8601 with a time zone offset.
    recorded_at : str
        When it reached this service, ISO 8601 with a time zone offset.
    value : float | None
        The reading, for a measured observation or an interval's own measure.
    ended_at : str | None
        When an interval ends; refused for anything that covers a moment.
    source : str
        The device or application that produced it; required when it was not self-reported.
    source_record_id : str
        The source's own identifier for the record, used to recognise a repeated import.
    consent_id : str | None
        The consent that permits keeping an imported observation.
    note : str
        Free text the person added.

    Returns
    -------
    dict[str, Any]
        Observation fields ready for submission.

    Raises
    ------
    ObservationRefused
        If the type is unknown, the value is outside its bounds, the window is impossible, the
        moments carry no time zone, the observation is timed in the future, a source is
        missing where one is required, or consent is missing where it is required.
    """
    entry = observation_type(type_id)
    if entry is None:
        raise ObservationRefused(f"unknown observation type: {type_id}")

    started = parse_moment(started_at, "started_at")
    recorded = parse_moment(recorded_at, "recorded_at")
    ended = _check_window(entry, started, parse_moment(ended_at, "ended_at") if ended_at else None)
    horizon = datetime.now(UTC) + MAX_CLOCK_SKEW
    if started > horizon or recorded > horizon:
        raise ObservationRefused("an observation cannot be timed in the future")

    stored_value = _check_value(entry, value)

    if provenance in CONSENT_REQUIRED:
        if not source:
            raise ObservationRefused(f"{provenance.value} observations name their source")
        if not consent_id:
            raise ObservationRefused(f"{provenance.value} observations need a consent record")
        basis = f"consent {consent_id}"
    elif provenance is Provenance.SELF_REPORT:
        basis = SELF_REPORT_BASIS
    else:
        basis = SESSION_BASIS

    if len(note) > MAX_NOTE_CHARACTERS:
        raise ObservationRefused(f"a note holds at most {MAX_NOTE_CHARACTERS} characters")

    return {
        "id": observation_id,
        "type": entry.type_id,
        "kind": entry.kind.value,
        "unit": entry.unit,
        "value": stored_value,
        "started_at": started.isoformat(),
        "ended_at": ended.isoformat() if ended is not None else None,
        "recorded_at": recorded.isoformat(),
        "provenance": provenance.value,
        "source": source,
        "source_record_id": source_record_id,
        "consent_id": consent_id,
        "consent_basis": basis,
        "note": note,
        "dedupe_key": (
            dedupe_key(entry.type_id, provenance, source, source_record_id)
            if source_record_id
            else ""
        ),
    }
