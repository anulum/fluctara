# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal audio schedule
"""Generate a repeatable weekly plan from the account's explicit preferences.

Observation signals only shorten optional slots; they never assert a medical state. No
audio plays automatically and calendar reminders only work after the user imports the file.
"""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)
from sqlalchemy.orm import Session

from fluctara.cosmic.solar_day import SolarDay, build_brac_ultradian_day, compute_solar_day
from fluctara.db.persistent import PersistentEngineMixin
from fluctara.scheduling.schedule_rules import DEFAULT_RULES, RULES, applied_rules

GOALS = frozenset({"focus", "wind_down"})


class SchedulePreferences(BaseModel):
    """Account-owned inputs. All times are local wall times in ``time_zone``."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    time_zone: StrictStr = Field(min_length=1, max_length=64)
    wake_time: time
    sleep_time: time
    quiet_start: time
    quiet_end: time
    goals: list[StrictStr] = Field(default_factory=lambda: ["focus", "wind_down"], min_length=1)
    meq_score: StrictInt | None = Field(default=None, ge=16, le=86)
    reminder_minutes: StrictInt = Field(default=10, ge=0, le=60)
    rules: dict[StrictStr, StrictBool] = Field(default_factory=lambda: dict(DEFAULT_RULES))
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)

    @field_validator("wake_time", "sleep_time", "quiet_start", "quiet_end", mode="before")
    @classmethod
    def strict_wall_time_input(cls, value: Any) -> Any:
        """Reject numeric or byte inputs before local wall-time parsing."""
        if not isinstance(value, str | time):
            raise ValueError("use local HH:MM time without seconds or offset")
        return value

    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def strict_finite_coordinate(cls, value: Any) -> float | None:
        """Reject booleans, strings and non-finite coordinates before range checks."""
        if value is None:
            return None
        if (
            isinstance(value, bool)
            or not isinstance(value, int | float)
            or not math.isfinite(value)
        ):
            raise ValueError("coordinates must be finite numbers")
        return float(value)

    @model_validator(mode="after")
    def paired_coordinates(self) -> SchedulePreferences:
        """Require latitude and longitude to be supplied together or both omitted."""
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be provided together")
        return self

    @field_validator("time_zone")
    @classmethod
    def valid_zone(cls, value: str) -> str:
        """Require an IANA time zone known to this runtime."""
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("unknown IANA time zone") from exc
        return value

    @field_validator("wake_time", "sleep_time", "quiet_start", "quiet_end")
    @classmethod
    def minute_precision(cls, value: time) -> time:
        """Reject seconds, microseconds, and offsets in local wall times."""
        if value.second or value.microsecond or value.tzinfo is not None:
            raise ValueError("use local HH:MM time without seconds or offset")
        return value

    @field_validator("goals")
    @classmethod
    def valid_goals(cls, value: list[str]) -> list[str]:
        """Require a non-duplicated subset of supported scheduling goals."""
        if len(value) != len(set(value)) or not set(value) <= GOALS:
            raise ValueError("goals must be unique and supported")
        return value

    @field_validator("rules")
    @classmethod
    def valid_rules(cls, value: dict[str, bool]) -> dict[str, bool]:
        """Require one value for every named scheduling rule."""
        if set(value) != set(RULES):
            raise ValueError("provide each named rule once")
        return value


class AudioScheduleStore(PersistentEngineMixin):
    """One sealed preference record per owner, covered by generic export/erasure."""

    _engine_name = "audio_schedule"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Initialise the owner-scoped persistent audio schedule store."""
        self._init_persistent(db)

    def get(self, user_id: str) -> SchedulePreferences | None:
        """Load the owner's preferences, adding defaults for older stored rows."""
        record = self._load_owned("preferences", user_id, user_id)
        if record is None:
            return None
        # Older local preference rows may omit newer opt-in rules or retain retired keys.
        stored_rules = record.get("rules") or {}
        record = {
            **record,
            "rules": {
                name: stored_rules.get(name, default) for name, default in DEFAULT_RULES.items()
            },
        }
        return SchedulePreferences.model_validate(record)

    def save(self, user_id: str, preferences: SchedulePreferences) -> SchedulePreferences:
        """Persist the owner's validated preferences at rest."""
        self._store("preferences", user_id, preferences.model_dump(mode="json"), user_id=user_id)
        return preferences

    def delete(self, user_id: str) -> bool:
        """Remove the owner's preference row and report whether it existed."""
        return self._delete_owned("preferences", user_id, user_id)


def _local(day: date, clock: time, zone: ZoneInfo) -> datetime | None:
    """Resolve a local wall time in ``zone``, returning ``None`` inside a DST gap."""
    candidate = datetime.combine(day, clock, tzinfo=zone)
    # Skip a non-existent wall time at a DST jump; never silently move a reminder.
    if candidate.astimezone(UTC).astimezone(zone).replace(tzinfo=None) != datetime.combine(
        day, clock
    ):
        return None
    return candidate


def _exists(moment: datetime, zone: ZoneInfo) -> bool:
    """Whether a shifted slot still names an actual local wall time."""
    return moment.astimezone(UTC).astimezone(zone).replace(tzinfo=None) == moment.replace(
        tzinfo=None
    )


def _overlaps_quiet(
    start: datetime, end: datetime, prefs: SchedulePreferences, zone: ZoneInfo
) -> bool:
    """Return whether ``[start, end)`` intersects the owner's local quiet-hours window."""
    for offset in (-1, 0, 1):
        day = start.date() + timedelta(days=offset)
        quiet_start = _local(day, prefs.quiet_start, zone)
        quiet_end_day = day + timedelta(days=prefs.quiet_end <= prefs.quiet_start)
        quiet_end = _local(quiet_end_day, prefs.quiet_end, zone)
        if quiet_start and quiet_end and start < quiet_end and end > quiet_start:
            return True
    return False


def _daily_values(records: list[dict[str, Any]], type_id: str, zone: ZoneInfo) -> list[float]:
    """Use at most one finite reading per local day so burst imports cannot mimic a trend."""
    seen: set[date] = set()
    values: list[float] = []
    for record in sorted(
        records,
        key=lambda item: datetime.fromisoformat(str(item["started_at"])),
        reverse=True,
    ):
        raw_value = record.get("value")
        if (
            record.get("type") != type_id
            or isinstance(raw_value, bool)
            or not isinstance(raw_value, int | float)
            or not math.isfinite(raw_value)
        ):
            continue
        day = datetime.fromisoformat(str(record["started_at"])).astimezone(zone).date()
        if day not in seen:
            seen.add(day)
            values.append(float(raw_value))
    return values


def _declining_hrv(records: list[dict[str, Any]], zone: ZoneInfo) -> bool | None:
    """Report whether the latest 3 daily HRV samples sit below 85% of the prior 3-day mean."""
    values = _daily_values(records, "hrv_rmssd", zone)
    if len(values) < 6:
        return None
    recent, earlier = values[:3], values[3:6]
    baseline = sum(earlier) / 3
    return baseline > 0 and (sum(recent) / 3) < baseline * 0.85


def _rising_rhr(records: list[dict[str, Any]], zone: ZoneInfo) -> bool | None:
    """Report whether the latest 3 daily resting-HR samples exceed 110% of the prior mean."""
    values = _daily_values(records, "resting_hr", zone)
    if len(values) < 6:
        return None
    baseline = sum(values[3:6]) / 3
    return baseline > 0 and (sum(values[:3]) / 3) > baseline * 1.1


def _validate_week_overrides(
    *,
    include_brac: bool,
    latitude: float | None,
    longitude: float | None,
) -> None:
    """Validate direct ``build_week`` boolean and paired geographic coordinate overrides."""
    if not isinstance(include_brac, bool):
        raise ValueError("include_brac must be a boolean")
    if (latitude is None) != (longitude is None):
        raise ValueError("latitude and longitude must be provided together")
    if (
        latitude is not None
        and longitude is not None
        and (
            isinstance(latitude, bool)
            or isinstance(longitude, bool)
            or not isinstance(latitude, int | float)
            or not isinstance(longitude, int | float)
            or not math.isfinite(latitude)
            or not math.isfinite(longitude)
            or not (-90.0 <= float(latitude) <= 90.0)
            or not (-180.0 <= float(longitude) <= 180.0)
        )
    ):
        raise ValueError("latitude must be in [-90, 90] and longitude in [-180, 180]")


def build_week(
    prefs: SchedulePreferences,
    monday: date,
    observations: list[dict[str, Any]],
    *,
    include_brac: bool = True,
    latitude: float | None = None,
    longitude: float | None = None,
) -> dict[str, Any]:
    """Return seven local days; callers pass only the owner's recent observations."""
    _validate_week_overrides(
        include_brac=include_brac,
        latitude=latitude,
        longitude=longitude,
    )
    zone = ZoneInfo(prefs.time_zone)
    hrv_declining = _declining_hrv(observations, zone)
    rhr_rising = _rising_rhr(observations, zone)
    steps = _daily_values(observations, "steps", zone)
    high_activity = max(steps[:7], default=0) >= 15_000 if steps else None
    shorten = (
        (prefs.rules["hrv_caution"] and hrv_declining is True)
        or (prefs.rules["rhr_caution"] and rhr_rising is True)
        or (prefs.rules["activity_caution"] and high_activity is True)
    )
    slots: list[dict[str, Any]] = []
    ultradian_days: list[dict[str, Any]] = []
    eff_lat = float(latitude) if latitude is not None else prefs.latitude
    eff_lon = float(longitude) if longitude is not None else prefs.longitude
    has_coords = eff_lat is not None and eff_lon is not None
    solar_cache: dict[date, SolarDay] = {}

    def _solar_for_date(target_day: date) -> SolarDay:
        """Compute and cache apparent solar timing for ``target_day``."""
        cached = solar_cache.get(target_day)
        if cached is not None:
            return cached
        assert eff_lat is not None and eff_lon is not None
        computed = compute_solar_day(target_day, eff_lat, eff_lon, zone)
        solar_cache[target_day] = computed
        return computed

    for index in range(7):
        day = monday + timedelta(days=index)
        wake = _local(day, prefs.wake_time, zone)
        sleep_day = day + timedelta(days=prefs.sleep_time <= prefs.wake_time)
        sleep = _local(sleep_day, prefs.sleep_time, zone)
        if include_brac:
            solar_info = _solar_for_date(day) if has_coords else None
            brac_blocks = (
                []
                if wake is None or sleep is None
                else build_brac_ultradian_day(
                    day,
                    zone,
                    prefs.wake_time,
                    prefs.sleep_time,
                    solar_day=solar_info,
                    solar_day_lookup=_solar_for_date if has_coords else None,
                )
            )
            ultradian_days.append(
                {
                    "day": day.isoformat(),
                    "solar_day": solar_info.to_dict() if solar_info is not None else None,
                    "brac_blocks": [block.to_dict() for block in brac_blocks],
                }
            )
        if wake is None or sleep is None:
            continue
        for goal in prefs.goals:
            if not prefs.rules[goal]:
                continue
            duration = (15 if shorten else 25) if goal == "focus" else (10 if shorten else 20)
            if goal == "focus":
                # MEQ shifts are an explicit planning preference, not an inferred peak.
                offset = 1 if prefs.meq_score is not None and prefs.meq_score >= 59 else 2
                if prefs.meq_score is not None and prefs.meq_score <= 41:
                    offset = 4
                start = wake + timedelta(hours=offset)
                end = start + timedelta(minutes=duration)
            else:
                end = sleep - timedelta(minutes=30)
                start = end - timedelta(minutes=duration)
            if (
                not _exists(start, zone)
                or not _exists(end, zone)
                or start < wake
                or end > sleep
                or (prefs.rules["quiet_hours"] and _overlaps_quiet(start, end, prefs, zone))
            ):
                continue
            slots.append(
                {
                    "id": f"{day.isoformat()}:{goal}",
                    "goal": goal,
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "remind_at": (start - timedelta(minutes=prefs.reminder_minutes)).isoformat(),
                    "basis": "usual wake time + MEQ preference"
                    if goal == "focus"
                    else "usual sleep time",
                    "shortened": bool(shorten),
                }
            )
    slots.sort(key=lambda item: item["start"])
    return {
        "week_start": monday.isoformat(),
        "time_zone": prefs.time_zone,
        "slots": slots,
        "ultradian_days": ultradian_days,
        "rules": applied_rules(
            prefs.rules,
            {
                "hrv_caution": hrv_declining,
                "rhr_caution": rhr_rising,
                "activity_caution": high_activity,
            },
        ),
        "signals": {
            "hrv_declining": hrv_declining,
            "rhr_rising": rhr_rising,
            "high_activity": high_activity,
        },
        "disclaimer": (
            "Personal planning only; readings do not establish cause, diagnosis or benefit."
        ),
        "reminder_delivery": (
            "Export and import the calendar file to receive reminders from your calendar app."
        ),
        "evaluation_route": "/experiments",
    }
