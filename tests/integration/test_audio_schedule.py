# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal audio schedule integration
"""Exercise the authenticated API, owner storage, tracker signals and weekly plan."""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation
from fluctara.scheduling.audio_schedule import AudioScheduleStore, SchedulePreferences, build_week
from fluctara.server import _AUTH_SECRET, create_app
from tests.account_clock import zone_at_noon

_CLIENT = TestClient(create_app())


def _headers(account: str) -> dict[str, str]:
    """Return Bearer authorisation headers for ``account``."""
    return {"Authorization": f"Bearer {create_token(account, _AUTH_SECRET)}"}


def _prefs(**overrides: Any) -> dict[str, Any]:
    """Build a valid personal audio schedule preferences payload with optional overrides."""
    return {
        "time_zone": "Europe/Zurich",
        "wake_time": "07:00",
        "sleep_time": "23:00",
        "quiet_start": "23:00",
        "quiet_end": "07:00",
        "goals": ["focus", "wind_down"],
        "meq_score": 65,
        "reminder_minutes": 10,
        "rules": {
            "quiet_hours": True,
            "focus": True,
            "wind_down": True,
            "hrv_caution": False,
            "rhr_caution": False,
            "activity_caution": False,
        },
        **overrides,
    }


@contextmanager
def _phi_encryption_key(key: str) -> Iterator[None]:
    """Set ``FLUCTARA_PHI_ENCRYPTION_KEY`` for the block and restore prior env state."""
    had_prior = "FLUCTARA_PHI_ENCRYPTION_KEY" in os.environ
    prior = os.environ.get("FLUCTARA_PHI_ENCRYPTION_KEY", "")
    os.environ["FLUCTARA_PHI_ENCRYPTION_KEY"] = key
    try:
        yield
    finally:
        if had_prior:
            os.environ["FLUCTARA_PHI_ENCRYPTION_KEY"] = prior
        else:
            os.environ.pop("FLUCTARA_PHI_ENCRYPTION_KEY", None)


def test_owner_plan_is_persistent_scoped_and_deletable() -> None:
    """Saved preferences isolate owners, produce 14 weekly slots and clear on delete."""
    alice, bob = (f"schedule_{uuid.uuid4().hex}" for _ in range(2))
    route = "/api/v1/schedule"
    assert _CLIENT.get(f"{route}/week", headers=_headers(alice)).status_code == 404
    assert (
        _CLIENT.put(f"{route}/preferences", json=_prefs(), headers=_headers(alice)).status_code
        == 200
    )
    assert _CLIENT.get(f"{route}/preferences", headers=_headers(bob)).json()["preferences"] is None
    assert _CLIENT.get(f"{route}/week", headers=_headers(bob)).status_code == 404

    plan = _CLIENT.get(f"{route}/week", headers=_headers(alice)).json()
    assert len(plan["slots"]) == 14
    assert {slot["goal"] for slot in plan["slots"]} == {"focus", "wind_down"}
    assert all(slot["remind_at"] < slot["start"] for slot in plan["slots"])
    assert plan["time_zone"] == "Europe/Zurich"
    assert plan["evaluation_route"] == "/experiments"
    assert "calendar" in plan["reminder_delivery"]
    assert (
        _CLIENT.get(f"{route}/preferences", headers=_headers(alice)).json()["preferences"][
            "meq_score"
        ]
        == 65
    )
    assert _CLIENT.delete(f"{route}/preferences", headers=_headers(bob)).json() == {
        "deleted": False
    }
    assert _CLIENT.delete(f"{route}/preferences", headers=_headers(alice)).json() == {
        "deleted": True
    }
    assert _CLIENT.get(f"{route}/week", headers=_headers(alice)).status_code == 404


def test_rules_validation_quiet_hours_and_signal_opt_in(
    grant_biometrics: Callable[[str], None],
) -> None:
    """Require biometric consent as well as the user's schedule signal preferences."""
    account = f"schedule_{uuid.uuid4().hex}"
    route = "/api/v1/schedule"
    headers = _headers(account)
    for bad in (
        _prefs(time_zone="Nowhere/Impossible"),
        _prefs(goals=["focus", "focus"]),
        _prefs(reminder_minutes=61),
        _prefs(rules={"focus": True}),
    ):
        assert _CLIENT.put(f"{route}/preferences", json=bad, headers=headers).status_code == 422
    prefs = _prefs(quiet_start="21:00", quiet_end="09:00")
    assert _CLIENT.put(f"{route}/preferences", json=prefs, headers=headers).status_code == 200
    plan = _CLIENT.get(f"{route}/week", headers=headers).json()
    assert all(slot["goal"] != "focus" for slot in plan["slots"])
    assert all(slot["goal"] != "wind_down" for slot in plan["slots"])

    prefs = _prefs()
    prefs["rules"]["hrv_caution"] = True
    assert _CLIENT.put(f"{route}/preferences", json=prefs, headers=headers).status_code == 200
    grant_biometrics(account)
    now = datetime.now(UTC)
    for index, value in enumerate([40, 40, 40, 60, 60, 60]):
        answer = _CLIENT.post(
            "/api/v1/health-data/observations",
            json={
                "type": "hrv_rmssd",
                "started_at": (now - timedelta(days=index + 1)).isoformat(),
                "value": value,
            },
            headers=headers,
        )
        assert answer.status_code == 201
    plan = _CLIENT.get(f"{route}/week", headers=headers).json()
    assert plan["signals"]["hrv_declining"] is True
    assert all(slot["shortened"] for slot in plan["slots"])

    prefs["rules"]["hrv_caution"] = False
    prefs["rules"]["rhr_caution"] = True
    assert _CLIENT.put(f"{route}/preferences", json=prefs, headers=headers).status_code == 200
    for index, value in enumerate([75, 75, 75, 60, 60, 60]):
        answer = _CLIENT.post(
            "/api/v1/health-data/observations",
            json={
                "type": "resting_hr",
                "started_at": (now - timedelta(days=index + 1, hours=1)).isoformat(),
                "value": value,
            },
            headers=headers,
        )
        assert answer.status_code == 201
    plan = _CLIENT.get(f"{route}/week", headers=headers).json()
    assert plan["signals"]["rhr_rising"] is True
    assert all(slot["shortened"] for slot in plan["slots"])


def test_week_rejects_bad_dates_and_requires_auth() -> None:
    """Unauthenticated callers are refused and malformed or non-Monday dates return 400."""
    account = f"schedule_{uuid.uuid4().hex}"
    assert _CLIENT.get("/api/v1/schedule/preferences").status_code in {401, 403}
    assert (
        _CLIENT.put(
            "/api/v1/schedule/preferences", json=_prefs(), headers=_headers(account)
        ).status_code
        == 200
    )
    for day in ("not-a-date", "2026-09-15", "1900-01-01"):
        assert (
            _CLIENT.get(
                "/api/v1/schedule/week", params={"week_start": day}, headers=_headers(account)
            ).status_code
            == 400
        )


def test_a_week_opens_up_to_366_days_away_and_not_beyond() -> None:
    """The farthest Monday on either side of today opens; the one after it is refused."""
    account = f"schedule_{uuid.uuid4().hex}"
    # At noon in this zone, so the account's date cannot change while the test runs.
    now = datetime.now(UTC)
    zone = zone_at_noon(now.hour)
    today = now.astimezone(ZoneInfo(zone)).date()
    saved = _CLIENT.put(
        "/api/v1/schedule/preferences", json=_prefs(time_zone=zone), headers=_headers(account)
    )
    assert saved.status_code == 200

    last, first = today + timedelta(days=366), today - timedelta(days=366)
    farthest = last - timedelta(days=last.weekday())
    earliest = first + timedelta(days=-first.weekday() % 7)
    for monday, status in (
        (farthest, 200),
        (farthest + timedelta(days=7), 400),
        (earliest, 200),
        (earliest - timedelta(days=7), 400),
    ):
        answer = _CLIENT.get(
            "/api/v1/schedule/week",
            params={"week_start": monday.isoformat()},
            headers=_headers(account),
        )
        assert answer.status_code == status, (monday, today)


def test_preferences_sealed_exported_and_erased_by_owner(tmp_path: Any) -> None:
    """Stored rows seal at rest under the PHI key and support owner portability and erasure."""
    with _phi_encryption_key("outer-schedule-key"), _phi_encryption_key("audio-schedule-test-key"):
        engine = create_engine(sqlite_url_for_path(tmp_path / "schedule.db"))
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            owner, other = "schedule-owner", "schedule-other"
            store = AudioScheduleStore(db)
            store.save(owner, SchedulePreferences.model_validate(_prefs()))
            store.save(other, SchedulePreferences.model_validate(_prefs(wake_time="09:00")))
            row = db.execute(
                select(GenericStore).where(
                    GenericStore.engine == "audio_schedule", GenericStore.user_id == owner
                )
            ).scalar_one()
            assert row.data_json.startswith("phi1:")
            assert "Europe/Zurich" not in row.data_json
            export = GenericStoreRightsAdapter(db).process(
                RightsOperation.PORTABILITY, owner, "job-export"
            )
            assert export.artifact is not None
            assert any(
                item["engine"] == "audio_schedule" and item["data"]["wake_time"] == "07:00:00"
                for item in export.artifact
            )
            GenericStoreRightsAdapter(db).process(RightsOperation.ERASURE, owner, "job-erase")
            assert store.get(owner) is None
            assert store.get(other) is not None
        engine.dispose()


def test_spring_clock_jump_omits_nonexistent_local_slot() -> None:
    """A slot landing inside a spring-forward DST gap is omitted rather than shifted."""
    rules = _prefs()["rules"]
    rules["quiet_hours"] = False
    preferences = SchedulePreferences.model_validate(
        _prefs(
            wake_time="00:30",
            sleep_time="20:00",
            goals=["focus"],
            meq_score=None,
            rules=rules,
        )
    )
    plan = build_week(preferences, date(2026, 3, 23), [])
    assert len(plan["slots"]) == 6
    assert all(slot["id"] != "2026-03-29:focus" for slot in plan["slots"])


def test_burst_readings_on_one_day_do_not_create_a_trend() -> None:
    """Multiple same-day HRV entries collapse to one daily sample and never trigger a trend."""
    prefs = _prefs()
    prefs["rules"]["hrv_caution"] = True
    preferences = SchedulePreferences.model_validate(prefs)
    observations = [
        {
            "type": "hrv_rmssd",
            "started_at": datetime(2026, 9, 18, hour, tzinfo=UTC).isoformat(),
            "value": 40 if hour > 12 else 60,
        }
        for hour in (8, 9, 10, 16, 17, 18)
    ]
    plan = build_week(preferences, date(2026, 9, 14), observations)
    assert plan["signals"]["hrv_declining"] is None
    assert all(not slot["shortened"] for slot in plan["slots"])


def test_wall_time_precision_dst_wake_gap_disabled_goal_and_evening_meq() -> None:
    """Reject seconds/offsets, skip nonexistent wake times, respect goal rules and evening MEQ."""
    account = f"schedule_{uuid.uuid4().hex}"
    headers = _headers(account)
    for bad_time in ("07:00:30", "07:00+02:00"):
        resp = _CLIENT.put(
            "/api/v1/schedule/preferences",
            json=_prefs(wake_time=bad_time),
            headers=headers,
        )
        assert resp.status_code == 422

    # Sunday 2026-03-29 in Europe/Zurich jumps from 02:00 to 03:00, so wake_time 02:30 is absent.
    dst_rules = {**_prefs()["rules"], "quiet_hours": False, "wind_down": False}
    dst_prefs = SchedulePreferences.model_validate(
        _prefs(
            wake_time="02:30",
            sleep_time="22:00",
            goals=["focus", "wind_down"],
            meq_score=38,
            rules=dst_rules,
        )
    )
    plan = build_week(dst_prefs, date(2026, 3, 23), [])
    assert len(plan["slots"]) == 6
    assert all(slot["goal"] == "focus" for slot in plan["slots"])
    assert all(slot["id"] != "2026-03-29:focus" for slot in plan["slots"])
    # Evening chronotype (meq_score <= 41) shifts focus to wake + 4 hours (06:30).
    assert plan["slots"][0]["start"].startswith("2026-03-23T06:30:00")


def test_strict_preferences_legacy_rule_migration_and_solar_week_contracts(tmp_path: Any) -> None:
    """Enforce strict preferences, legacy rule loading, override validation and solar caching."""
    account = f"schedule_{uuid.uuid4().hex}"
    headers = _headers(account)
    invalid_payloads = (
        _prefs(time_zone="   "),
        _prefs(wake_time=3600),
        _prefs(reminder_minutes=True),
        _prefs(reminder_minutes="10"),
        _prefs(meq_score=True),
        _prefs(meq_score=65.5),
        _prefs(rules={**_prefs()["rules"], "focus": 1}),
        _prefs(rules={**_prefs()["rules"], "focus": "yes"}),
        _prefs(goals=[123]),
        _prefs(latitude=47.3769),
        _prefs(latitude=True, longitude=False),
    )
    for payload in invalid_payloads:
        resp = _CLIENT.put("/api/v1/schedule/preferences", json=payload, headers=headers)
        assert resp.status_code == 422

    with pytest.raises(ValidationError):
        SchedulePreferences.model_validate(_prefs(latitude=float("nan"), longitude=8.5417))

    int_geo = SchedulePreferences.model_validate(_prefs(latitude=47, longitude=8))
    assert int_geo.latitude == 47.0
    assert int_geo.longitude == 8.0

    with _phi_encryption_key("audio-schedule-legacy-key"):
        engine = create_engine(sqlite_url_for_path(tmp_path / "legacy_schedule.db"))
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            store = AudioScheduleStore(db)
            null_rules = {**_prefs(), "rules": None}
            store._store("preferences", "legacy-null", null_rules, user_id="legacy-null")
            retired_rules = {
                **_prefs(),
                "rules": {"focus": False, "retired_experimental_rule": True},
            }
            store._store("preferences", "legacy-retired", retired_rules, user_id="legacy-retired")

            loaded_null = store.get("legacy-null")
            assert loaded_null is not None
            assert loaded_null.rules["focus"] is True
            assert loaded_null.rules["hrv_caution"] is False

            loaded_retired = store.get("legacy-retired")
            assert loaded_retired is not None
            assert loaded_retired.rules["focus"] is False
            assert "retired_experimental_rule" not in loaded_retired.rules
        engine.dispose()

    saved_geo = SchedulePreferences.model_validate(
        _prefs(
            wake_time="18:00",
            sleep_time="02:00",
            quiet_start="03:00",
            quiet_end="17:00",
            latitude=47.3769,
            longitude=8.5417,
        )
    )
    no_brac = build_week(saved_geo, date(2026, 6, 15), [], include_brac=False)
    assert no_brac["ultradian_days"] == []

    with pytest.raises(ValueError, match="include_brac"):
        build_week(saved_geo, date(2026, 6, 15), [], include_brac=cast(Any, 1))
    with pytest.raises(ValueError, match="latitude and longitude must be provided together"):
        build_week(saved_geo, date(2026, 6, 15), [], latitude=-33.8688)
    for bad_lat, bad_lon in (
        (True, 8.5),
        (float("nan"), 8.5),
        (95.0, 8.5),
        (47.0, 190.0),
    ):
        with pytest.raises(ValueError, match="latitude"):
            build_week(saved_geo, date(2026, 6, 15), [], latitude=bad_lat, longitude=bad_lon)

    overnight_plan = build_week(saved_geo, date(2026, 6, 15), [])
    assert len(overnight_plan["ultradian_days"]) == 7
    assert all(day["solar_day"] is not None for day in overnight_plan["ultradian_days"])
    assert all(len(day["brac_blocks"]) > 0 for day in overnight_plan["ultradian_days"])

    override_plan = build_week(
        saved_geo,
        date(2026, 6, 15),
        [],
        latitude=48.2082,
        longitude=16.3738,
    )
    assert len(override_plan["ultradian_days"]) == 7
    assert override_plan["ultradian_days"][0]["solar_day"] is not None

    corrupt_rules = {**_prefs()["rules"], "hrv_caution": True, "activity_caution": True}
    corrupt_prefs = SchedulePreferences.model_validate(_prefs(rules=corrupt_rules))
    base_day = datetime(2026, 9, 14, 10, tzinfo=UTC)
    observations: list[dict[str, Any]] = [
        {
            "type": "hrv_rmssd",
            "started_at": (base_day - timedelta(days=idx + 1)).isoformat(),
            "value": val,
        }
        for idx, val in enumerate([40, 40, 40, 60, 60, 60])
    ]
    observations.extend(
        [
            {
                "type": "hrv_rmssd",
                "started_at": (base_day - timedelta(days=1) + timedelta(hours=2)).isoformat(),
                "value": float("nan"),
            },
            {
                "type": "hrv_rmssd",
                "started_at": (base_day - timedelta(days=2) + timedelta(hours=2)).isoformat(),
                "value": float("inf"),
            },
            {
                "type": "hrv_rmssd",
                "started_at": (base_day - timedelta(days=3) + timedelta(hours=2)).isoformat(),
                "value": True,
            },
            {
                "type": "steps",
                "started_at": (base_day - timedelta(days=1)).isoformat(),
                "value": 16_500,
            },
        ]
    )
    signal_plan = build_week(corrupt_prefs, date(2026, 9, 14), observations)
    assert signal_plan["signals"]["hrv_declining"] is True
    assert signal_plan["signals"]["high_activity"] is True
    assert all(slot["shortened"] for slot in signal_plan["slots"])
