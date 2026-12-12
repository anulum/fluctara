# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal audio schedule routes
"""Authenticated owner-only preferences and an on-demand weekly plan."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import biometric_choice_given
from fluctara.db.deps import Session, get_db
from fluctara.health_data.store import HealthDataStore
from fluctara.scheduling.audio_schedule import AudioScheduleStore, SchedulePreferences, build_week

router = APIRouter(prefix="/api/v1/schedule", tags=["schedule"])
UserId = Annotated[str, Depends(get_current_user_id)]
Db = Annotated[Session, Depends(get_db)]


@router.get("/preferences")
def get_preferences(user_id: UserId, db: Db) -> dict[str, Any]:
    """Return the caller's saved audio schedule preferences, if present."""
    preferences = AudioScheduleStore(db).get(user_id)
    return {"preferences": preferences.model_dump(mode="json") if preferences else None}


@router.put("/preferences")
def save_preferences(request: SchedulePreferences, user_id: UserId, db: Db) -> SchedulePreferences:
    """Replace the caller's audio schedule preferences."""
    return AudioScheduleStore(db).save(user_id, request)


@router.delete("/preferences")
def delete_preferences(user_id: UserId, db: Db) -> dict[str, bool]:
    """Delete the caller's saved audio schedule preferences."""
    return {"deleted": AudioScheduleStore(db).delete(user_id)}


@router.get("/week")
def week(
    user_id: UserId,
    db: Db,
    week_start: Annotated[str | None, Query(max_length=10)] = None,
    include_brac: Annotated[bool, Query()] = True,
    latitude: Annotated[float | None, Query(ge=-90.0, le=90.0)] = None,
    longitude: Annotated[float | None, Query(ge=-180.0, le=180.0)] = None,
) -> dict[str, Any]:
    """Build a requested local-calendar week from preferences and permitted observations."""
    preferences = AudioScheduleStore(db).get(user_id)
    if preferences is None:
        raise HTTPException(404, "Save your schedule preferences first")
    today = datetime.now(ZoneInfo(preferences.time_zone)).date()
    if week_start is None:
        monday = today - timedelta(days=today.weekday())
    else:
        try:
            monday = datetime.strptime(week_start, "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(400, "week_start must be YYYY-MM-DD") from None
        if monday.weekday() != 0 or abs((monday - today).days) > 366:
            raise HTTPException(400, "week_start must be a Monday within one year")
    cutoff = datetime.now(UTC) - timedelta(days=21)
    observations = [
        record
        for record in HealthDataStore(db).list_observations(
            user_id,
            types=["hrv_rmssd", "resting_hr", "steps"],
            limit=500,
            include_self_reports=biometric_choice_given(user_id),
        )
        if datetime.fromisoformat(str(record["started_at"])).astimezone(UTC) >= cutoff
    ]
    observations.sort(
        key=lambda record: datetime.fromisoformat(str(record["started_at"])), reverse=True
    )
    if (latitude is None) != (longitude is None):
        raise HTTPException(422, "latitude and longitude must be provided together")
    return build_week(
        preferences,
        monday,
        observations,
        include_brac=include_brac,
        latitude=latitude,
        longitude=longitude,
    )
