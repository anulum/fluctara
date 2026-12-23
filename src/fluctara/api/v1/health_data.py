# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal wellness tracker routes
"""REST routes for a person's own wellness record, under ``/api/v1/health-data``.

Every route acts on the caller's own observations. The tracker checks the current
``PUR-BIOMETRIC`` decision before accepting or showing a typed report. Source imports
have their own consent records. Account export and erasure cover both kinds of
observation in the shared store.

A day is a day in the caller's own time zone, which the caller names: a tracker that cut its
days at the server's midnight would put a late evening in the wrong day for most of the world.
Trends are worded by the same direction rules the rest of the product uses, so rising stress
reads as declining wellbeing here as it does everywhere else.

Importing from a device or an application needs a consent record, which these routes grant and
withdraw; the import itself arrives with the connector work, and
:meth:`fluctara.health_data.store.HealthDataStore.import_observation` is the seam it uses.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1._biometric_write import reserve_biometric_write
from fluctara.api.v1.datacompat import ERASURE_ROUTE
from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import biometric_choice_given
from fluctara.db.deps import Session, get_db
from fluctara.health_data.consent import ConsentRefused
from fluctara.health_data.observations import (
    MAX_NOTE_CHARACTERS,
    OBSERVATION_TYPES,
    ObservationRefused,
    Provenance,
    direction_of,
)
from fluctara.health_data.projections import (
    MOOD_JOURNAL_ROUTE,
    is_projected,
    mood_entries_as_observations,
    owning_route,
)
from fluctara.health_data.report_retention import reserve_tracker
from fluctara.health_data.store import (
    MAX_CONSENTS_PER_ACCOUNT,
    MAX_OBSERVATIONS_PER_ACCOUNT,
    ConsentLimitReached,
    HealthDataStore,
    ObservationLimitReached,
)
from fluctara.predictive.trends import classify_trend, fitted_change_pct
from fluctara.therapy.suite import TherapySuite

router = APIRouter(
    prefix="/api/v1/health-data",
    tags=["health-data"],
    dependencies=[Depends(get_current_user_id)],
)

#: Most observations one request may return.
MAX_PAGE = 500

#: What a trend over tracker data rests on, carried with every trend answer.
TREND_BASIS = "least-squares fit over the account's own recorded observations"

UserId = Annotated[str, Depends(get_current_user_id)]
ObservationId = Annotated[str, Path(min_length=1, max_length=64)]
ConsentId = Annotated[str, Path(min_length=1, max_length=64)]
TypeId = Annotated[str, Path(min_length=1, max_length=64)]


def _store(db: Session = Depends(get_db)) -> HealthDataStore:
    """Return the health-data store bound to the request's database session."""
    return HealthDataStore(db=db)


def _therapy(db: Session = Depends(get_db)) -> TherapySuite:
    """Return the therapy suite, which owns the caller's mood-journal entries."""
    return TherapySuite(db=db)


Store = Annotated[HealthDataStore, Depends(_store)]
Therapy = Annotated[TherapySuite, Depends(_therapy)]

#: Most mood-journal entries read for a projection; one entry becomes up to four observations.
MOOD_PROJECTION_LIMIT = 365


def _projected(therapy: TherapySuite, user_id: str) -> list[dict[str, Any]]:
    """Project the caller's diary only after the route has confirmed permission."""
    return mood_entries_as_observations(therapy.get_mood_entries(user_id, MOOD_PROJECTION_LIMIT))


def _observations(
    store: HealthDataStore,
    therapy: TherapySuite,
    user_id: str,
    *,
    include_reports: bool,
    types: list[str] | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int = MAX_PAGE,
) -> list[dict[str, Any]]:
    """Read a single time window across both of the caller's observation sources."""
    try:
        return store.list_observations(
            user_id,
            types=types,
            since=since,
            until=until,
            limit=limit,
            projected=_projected(therapy, user_id) if include_reports else (),
            include_self_reports=include_reports,
        )
    except ObservationRefused as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


class _Body(BaseModel):
    """Request body that refuses unknown fields."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SelfReportRequest(_Body):
    """One observation the account holder enters themselves."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)

    type: str = Field(min_length=1, max_length=64)
    started_at: str = Field(min_length=1, max_length=64)
    ended_at: str | None = Field(None, min_length=1, max_length=64)
    value: float | None = None
    note: str = Field("", max_length=MAX_NOTE_CHARACTERS)


class ConsentRequest(_Body):
    """A consent to import the named observation types from one source."""

    source: str = Field(min_length=1, max_length=64)
    scope: list[str] = Field(min_length=1, max_length=64)
    note: str = Field("", max_length=MAX_NOTE_CHARACTERS)


def _zone(name: str) -> ZoneInfo:
    """Return the named IANA time zone, refusing one this system does not know."""
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"unknown time zone: {name}") from exc


@router.get("/types")
def list_types() -> dict[str, Any]:
    """Return every observation type, its unit, bounds and how a change in it is worded."""
    return {
        "types": [
            {
                "type": entry.type_id,
                "name": entry.name,
                "kind": entry.kind.value,
                "unit": entry.unit,
                "minimum": entry.minimum,
                "maximum": entry.maximum,
                "direction": direction_of(entry.type_id).value,
            }
            for entry in OBSERVATION_TYPES.values()
        ],
        "limits": {
            "observations_per_account": MAX_OBSERVATIONS_PER_ACCOUNT,
            "consents_per_account": MAX_CONSENTS_PER_ACCOUNT,
        },
    }


@router.post("/observations", status_code=201)
def record_observation(request: SelfReportRequest, user_id: UserId, store: Store) -> dict[str, Any]:
    """Accept a report only with current consent, then check its type and bounds."""
    reserve_biometric_write(user_id, lambda: reserve_tracker(store, user_id))
    try:
        return store.record_self_report(
            user_id,
            type_id=request.type,
            started_at=request.started_at,
            value=request.value,
            ended_at=request.ended_at,
            note=request.note,
        )
    except ObservationRefused as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except ObservationLimitReached:
        raise HTTPException(
            status_code=409,
            detail=f"this account holds the most observations we keep "
            f"({MAX_OBSERVATIONS_PER_ACCOUNT}); delete some before recording more",
        ) from None


@router.get("/observations")
def list_observations(
    user_id: UserId,
    store: Store,
    therapy: Therapy,
    type: Annotated[list[str] | None, Query()] = None,
    since: Annotated[str | None, Query(max_length=64)] = None,
    until: Annotated[str | None, Query(max_length=64)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 100,
) -> dict[str, Any]:
    """Return the caller's observations, newest first, filtered by type and window.

    Both bounds are inclusive ISO 8601 instants with a required offset. An invalid
    bound returns 400. Results keep their offsets and are ordered before paging.

    Mood-journal entries appear here too, projected on read and marked with where they live;
    they are not copied into this store, so editing one in the journal changes what is shown.
    """
    records = _observations(
        store,
        therapy,
        user_id,
        include_reports=biometric_choice_given(user_id),
        types=type,
        since=since,
        until=until,
        limit=limit,
    )
    return {"observations": records, "count": len(records)}


@router.get("/observations/{observation_id}")
def get_observation(
    observation_id: ObservationId, user_id: UserId, store: Store, therapy: Therapy
) -> dict[str, Any]:
    """Return one of the caller's observations; 404 when the caller holds no such record."""
    allowed = biometric_choice_given(user_id)
    record = store.get_observation(user_id, observation_id)
    if record is not None and (allowed or record["provenance"] != Provenance.SELF_REPORT):
        return record
    if allowed:
        for projected in _projected(therapy, user_id):
            if projected["id"] == observation_id:
                return projected
    raise HTTPException(status_code=404, detail="Observation not found")


@router.delete("/observations/{observation_id}")
def delete_observation(
    observation_id: ObservationId, user_id: UserId, store: Store, therapy: Therapy
) -> dict[str, Any]:
    """Delete one of the caller's observations.

    A projected entry belongs to the record that owns it, so deleting it here would be a lie:
    the answer is 409 naming where it can be removed. 404 when the caller holds no such record.
    """
    if store.delete_observation(user_id, observation_id):
        return {"deleted": True, "observation_id": observation_id}
    for projected in _projected(therapy, user_id) if biometric_choice_given(user_id) else ():
        if projected["id"] == observation_id:
            raise HTTPException(
                status_code=409,
                detail={
                    "detail": "this entry belongs to the mood journal",
                    "remove_at": owning_route(projected) or MOOD_JOURNAL_ROUTE,
                },
            )
    raise HTTPException(status_code=404, detail="Observation not found")


@router.get("/today")
def observations_today(
    user_id: UserId,
    store: Store,
    therapy: Therapy,
    time_zone: Annotated[str, Query(min_length=1, max_length=64)],
) -> dict[str, Any]:
    """Return the caller's observations of today, in the time zone the caller names.

    The day includes local midnight and excludes the next midnight. An unknown time
    zone returns 400.
    """
    zone = _zone(time_zone)
    now_local = datetime.now(UTC).astimezone(zone)
    day_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0, fold=0)
    day_end = day_start + timedelta(days=1)
    # The query is inclusive. Step back in UTC so a clock change cannot shift the cutoff.
    last_instant = day_end.astimezone(UTC) - timedelta(microseconds=1)
    records = _observations(
        store,
        therapy,
        user_id,
        include_reports=biometric_choice_given(user_id),
        since=day_start.isoformat(),
        until=last_instant.isoformat(),
    )
    by_type: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        by_type.setdefault(str(record["type"]), []).append(record)
    return {
        "time_zone": time_zone,
        "day_start": day_start.isoformat(),
        "day_end": day_end.isoformat(),
        "count": len(records),
        "by_type": by_type,
    }


@router.get("/trends/{type_id}")
def observation_trend(
    type_id: TypeId,
    user_id: UserId,
    store: Store,
    therapy: Therapy,
    since: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, Any]:
    """Return the trend of one observation type over the caller's own records.

    The inclusive ``since`` bound requires an ISO 8601 instant with an offset.
    An invalid bound returns 400.

    ``trend`` is ``improving``/``declining`` for a type with a direction, ``rising``/``falling``
    for a neutral one, ``stable`` below its significant change, and ``insufficient_data`` with
    fewer than two readings; 400 for a type we do not keep, 409 for one that carries no value.
    """
    entry = OBSERVATION_TYPES.get(type_id)
    if entry is None:
        raise HTTPException(status_code=400, detail=f"unknown observation type: {type_id}")
    if entry.definition is None:
        raise HTTPException(
            status_code=409,
            detail=f"{type_id} carries no metric to trend; it records what happened, not a value",
        )
    records = _observations(
        store,
        therapy,
        user_id,
        include_reports=biometric_choice_given(user_id),
        types=[type_id],
        since=since,
    )
    values = [float(r["value"]) for r in reversed(records) if r.get("value") is not None]
    change_pct = fitted_change_pct(values)
    return {
        "type": type_id,
        "unit": entry.unit,
        "direction": direction_of(type_id).value,
        "trend": (
            classify_trend(entry.definition, values).value
            if len(values) >= 2
            else "insufficient_data"
        ),
        "change_pct": None if change_pct is None else round(change_pct, 2),
        "sample_size": len(values),
        "projected_entries": sum(1 for record in records if is_projected(record)),
        "basis": TREND_BASIS,
    }


@router.post("/consents", status_code=201)
def grant_consent(request: ConsentRequest, user_id: UserId, store: Store) -> dict[str, Any]:
    """Record a consent to import from one source; 400 for an unknown type or empty scope."""
    try:
        return store.grant_consent(
            user_id, source=request.source, scope=request.scope, note=request.note
        )
    except ConsentRefused as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except ConsentLimitReached:
        raise HTTPException(
            status_code=409,
            detail=f"this account holds the most consent records we keep "
            f"({MAX_CONSENTS_PER_ACCOUNT})",
        ) from None


@router.get("/consents")
def list_consents(user_id: UserId, store: Store) -> dict[str, Any]:
    """Return every consent the caller holds, granted or withdrawn, oldest first."""
    records = store.list_consents(user_id)
    return {"consents": records, "count": len(records)}


@router.delete("/consents/{consent_id}")
def withdraw_consent(consent_id: ConsentId, user_id: UserId, store: Store) -> dict[str, Any]:
    """Withdraw one consent, which stops further imports under it.

    Observations already imported stay until they are deleted or the account's data is erased;
    404 when the caller holds no such consent.
    """
    record = store.withdraw_consent(user_id, consent_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Consent not found")
    return {
        "consent": record,
        "imports_stopped": True,
        "existing_observations_kept": store.count_observations(
            user_id, include_self_reports=biometric_choice_given(user_id)
        ),
        "erasure_route": ERASURE_ROUTE,
    }
