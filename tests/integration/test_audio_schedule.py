# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal audio schedule integration
"""Exercise the authenticated API, owner storage, tracker signals and weekly plan."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation
from fluctara.scheduling.audio_schedule import AudioScheduleStore, SchedulePreferences, build_week
from fluctara.server import _AUTH_SECRET, create_app


def _headers(account: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(account, _AUTH_SECRET)}"}


def _prefs(**overrides: Any) -> dict[str, Any]:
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


def test_owner_plan_is_persistent_scoped_and_deletable() -> None:
    client = TestClient(create_app())
    alice, bob = (f"schedule_{uuid.uuid4().hex}" for _ in range(2))
    route = "/api/v1/schedule"
    assert client.get(f"{route}/week", headers=_headers(alice)).status_code == 404
    assert (
        client.put(f"{route}/preferences", json=_prefs(), headers=_headers(alice)).status_code
        == 200
    )
    assert client.get(f"{route}/preferences", headers=_headers(bob)).json()["preferences"] is None
    assert client.get(f"{route}/week", headers=_headers(bob)).status_code == 404

    plan = client.get(f"{route}/week", headers=_headers(alice)).json()
    assert len(plan["slots"]) == 14
    assert {slot["goal"] for slot in plan["slots"]} == {"focus", "wind_down"}
    assert all(slot["remind_at"] < slot["start"] for slot in plan["slots"])
    assert plan["time_zone"] == "Europe/Zurich"
    assert plan["evaluation_route"] == "/experiments"
    assert "calendar" in plan["reminder_delivery"]
    assert (
        client.get(f"{route}/preferences", headers=_headers(alice)).json()["preferences"][
            "meq_score"
        ]
        == 65
    )
    assert client.delete(f"{route}/preferences", headers=_headers(bob)).json() == {"deleted": False}
    assert client.delete(f"{route}/preferences", headers=_headers(alice)).json() == {
        "deleted": True
    }
    assert client.get(f"{route}/week", headers=_headers(alice)).status_code == 404


def test_rules_validation_quiet_hours_and_signal_opt_in(
    grant_biometrics: Callable[[str], None],
) -> None:
    """Require biometric consent as well as the user's schedule signal preferences."""
    client = TestClient(create_app())
    account = f"schedule_{uuid.uuid4().hex}"
    route = "/api/v1/schedule"
    headers = _headers(account)
    for bad in (
        _prefs(time_zone="Nowhere/Impossible"),
        _prefs(goals=["focus", "focus"]),
        _prefs(reminder_minutes=61),
        _prefs(rules={"focus": True}),
    ):
        assert client.put(f"{route}/preferences", json=bad, headers=headers).status_code == 422
    prefs = _prefs(quiet_start="21:00", quiet_end="09:00")
    assert client.put(f"{route}/preferences", json=prefs, headers=headers).status_code == 200
    plan = client.get(f"{route}/week", headers=headers).json()
    assert all(slot["goal"] != "focus" for slot in plan["slots"])
    assert all(slot["goal"] != "wind_down" for slot in plan["slots"])

    prefs = _prefs()
    prefs["rules"]["hrv_caution"] = True
    assert client.put(f"{route}/preferences", json=prefs, headers=headers).status_code == 200
    grant_biometrics(account)
    now = datetime.now(UTC)
    for index, value in enumerate([40, 40, 40, 60, 60, 60]):
        answer = client.post(
            "/api/v1/health-data/observations",
            json={
                "type": "hrv_rmssd",
                "started_at": (now - timedelta(days=index + 1)).isoformat(),
                "value": value,
            },
            headers=headers,
        )
        assert answer.status_code == 201
    plan = client.get(f"{route}/week", headers=headers).json()
    assert plan["signals"]["hrv_declining"] is True
    assert all(slot["shortened"] for slot in plan["slots"])

    prefs["rules"]["hrv_caution"] = False
    prefs["rules"]["rhr_caution"] = True
    assert client.put(f"{route}/preferences", json=prefs, headers=headers).status_code == 200
    for index, value in enumerate([75, 75, 75, 60, 60, 60]):
        answer = client.post(
            "/api/v1/health-data/observations",
            json={
                "type": "resting_hr",
                "started_at": (now - timedelta(days=index + 1, hours=1)).isoformat(),
                "value": value,
            },
            headers=headers,
        )
        assert answer.status_code == 201
    plan = client.get(f"{route}/week", headers=headers).json()
    assert plan["signals"]["rhr_rising"] is True
    assert all(slot["shortened"] for slot in plan["slots"])


def test_week_rejects_bad_dates_and_requires_auth() -> None:
    client = TestClient(create_app())
    account = f"schedule_{uuid.uuid4().hex}"
    assert client.get("/api/v1/schedule/preferences").status_code in {401, 403}
    assert (
        client.put(
            "/api/v1/schedule/preferences", json=_prefs(), headers=_headers(account)
        ).status_code
        == 200
    )
    for day in ("not-a-date", "2026-09-15", "1900-01-01"):
        assert (
            client.get(
                "/api/v1/schedule/week", params={"week_start": day}, headers=_headers(account)
            ).status_code
            == 400
        )


def test_preferences_sealed_exported_and_erased_by_owner(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "audio-schedule-test-key")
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
    client = TestClient(create_app())
    account = f"schedule_{uuid.uuid4().hex}"
    headers = _headers(account)
    for bad_time in ("07:00:30", "07:00+02:00"):
        resp = client.put(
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
