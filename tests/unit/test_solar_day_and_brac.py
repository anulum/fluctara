# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Solar Day, BRAC Ultradian Schedule, Chronotype Wrap & ARSIS EVS Tests
"""Verify Meeus/NOAA solar timing, 90-minute BRAC, chronotype wrap, and ARSIS."""

from __future__ import annotations

import uuid
from datetime import date, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from fluctara.cosmic.solar_day import (
    BRAC_ACTIVE_MINUTES,
    BRAC_RECOVERY_MINUTES,
    build_brac_ultradian_day,
    compute_solar_day,
)
from fluctara.db.engine import init_db, sqlite_url_for_path
from fluctara.intelligence import arsis
from fluctara.intelligence.arsis_closedloop_compat import _bridges
from fluctara.intelligence.arsis_observations import ScoreSource
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.protocols.chronotype import Chronotype, profile_from_sleep_logs
from fluctara.scheduling.audio_schedule import SchedulePreferences, build_week
from fluctara.server import create_app
from tests.account_clock import nearest_day_without


def _minutes_of_day(hour: int, minute: int) -> float:
    """Convert local HH:MM into fractional minutes since midnight."""
    return hour * 60.0 + minute


def _dt_minutes(dt_obj: object) -> float:
    """Extract fractional local minutes since midnight from a datetime object."""
    from datetime import datetime

    assert isinstance(dt_obj, datetime)
    return dt_obj.hour * 60.0 + dt_obj.minute + dt_obj.second / 60.0


@pytest.mark.parametrize(
    ("city", "day", "lat", "lon", "tz", "exp_rise", "exp_noon", "exp_set"),
    [
        # Reference USNO/NOAA solar times (within +/- 2.0 min across hemispheres & seasons)
        (
            "Zurich summer",
            date(2026, 6, 21),
            47.3769,
            8.5417,
            "Europe/Zurich",
            (5, 29),
            (13, 27),
            (21, 26),
        ),
        (
            "Zurich winter",
            date(2026, 12, 21),
            47.3769,
            8.5417,
            "Europe/Zurich",
            (8, 12),
            (12, 24),
            (16, 36),
        ),
        (
            "London equinox",
            date(2026, 3, 20),
            51.4769,
            0.0,
            "Europe/London",
            (6, 3),
            (12, 7),
            (18, 13),
        ),
        (
            "New York summer",
            date(2026, 6, 21),
            40.7128,
            -74.0060,
            "America/New_York",
            (5, 25),
            (12, 58),
            (20, 31),
        ),
        (
            "Sydney Dec solstice",
            date(2026, 12, 21),
            -33.8688,
            151.2093,
            "Australia/Sydney",
            (5, 41),
            (12, 54),
            (20, 6),
        ),
        (
            "Tokyo equinox",
            date(2026, 9, 22),
            35.6762,
            139.6503,
            "Asia/Tokyo",
            (5, 29),
            (11, 34),
            (17, 38),
        ),
    ],
)
def test_compute_solar_day_matches_usno_noaa_within_two_minutes(
    city: str,
    day: date,
    lat: float,
    lon: float,
    tz: str,
    exp_rise: tuple[int, int],
    exp_noon: tuple[int, int],
    exp_set: tuple[int, int],
) -> None:
    """Verify Meeus/NOAA apparent sunrise, solar noon, and sunset within +/-2 minutes."""
    solar = compute_solar_day(day, lat, lon, tz)
    assert solar.regime == "normal", city
    assert solar.sunrise is not None and solar.sunset is not None
    assert solar.solar_noon.date() == day
    assert abs(_dt_minutes(solar.sunrise) - _minutes_of_day(*exp_rise)) <= 2.0, (
        city,
        solar.sunrise,
    )
    assert abs(_dt_minutes(solar.solar_noon) - _minutes_of_day(*exp_noon)) <= 2.0, (
        city,
        solar.solar_noon,
    )
    assert abs(_dt_minutes(solar.sunset) - _minutes_of_day(*exp_set)) <= 2.0, (city, solar.sunset)
    assert solar.daylight_minutes > 300.0
    payload = solar.to_dict()
    assert payload["model"] == "meeus_noaa_zenith_90_833"
    assert payload["sunrise"] is not None


def test_compute_solar_day_polar_regimes_and_validation() -> None:
    """Handle Arctic/Antarctic polar day, polar night, geographic poles, and invalid inputs."""
    summer_arctic = compute_solar_day(date(2026, 6, 21), 69.6492, 18.9553, "Europe/Oslo")
    assert summer_arctic.regime == "polar_day"
    assert summer_arctic.sunrise is None and summer_arctic.sunset is None
    assert summer_arctic.daylight_minutes == 1440.0
    assert summer_arctic.to_dict()["sunrise"] is None

    winter_arctic = compute_solar_day(date(2026, 12, 21), 69.6492, 18.9553, "Europe/Oslo")
    assert winter_arctic.regime == "polar_night"
    assert winter_arctic.sunrise is None and winter_arctic.sunset is None
    assert winter_arctic.daylight_minutes == 0.0

    north_pole_summer = compute_solar_day(date(2026, 6, 21), 90.0, 0.0, "UTC")
    assert north_pole_summer.regime == "polar_day"
    south_pole_june = compute_solar_day(date(2026, 6, 21), -90.0, 0.0, "UTC")
    assert south_pole_june.regime == "polar_night"

    # Negative UTC offset crossing date line (Pacific/Honolulu) tests utc_midnight date alignment.
    honolulu = compute_solar_day(date(2026, 6, 21), 21.3069, -157.8583, "Pacific/Honolulu")
    assert honolulu.regime == "normal"
    assert honolulu.solar_noon.date() == date(2026, 6, 21)

    with pytest.raises(ValueError, match="latitude_deg"):
        compute_solar_day(date(2026, 6, 21), 91.0, 0.0, "UTC")
    with pytest.raises(ValueError, match="longitude_deg"):
        compute_solar_day(date(2026, 6, 21), 0.0, 181.0, "UTC")


def test_build_brac_ultradian_day_across_timezones_dst_and_solar_windows() -> None:
    """Verify Kleitman 90-minute BRAC blocks across normal, DST-transition, and polar days."""
    solar = compute_solar_day(date(2026, 6, 21), 47.3769, 8.5417, "Europe/Zurich")
    blocks = build_brac_ultradian_day(
        date(2026, 6, 21), "Europe/Zurich", time(5, 0), time(23, 0), solar_day=solar
    )
    assert blocks[0].phase == "focus"
    assert blocks[0].duration_minutes == BRAC_ACTIVE_MINUTES
    assert blocks[0].solar_window == "pre_dawn"
    assert blocks[1].phase == "recovery"
    assert blocks[1].duration_minutes == BRAC_RECOVERY_MINUTES
    assert blocks[-1].phase == "wind_down"
    assert blocks[-1].cycle_index == 0
    assert blocks[-1].duration_minutes == 60
    windows = {b.solar_window for b in blocks}
    assert {"pre_dawn", "morning_light", "midday", "afternoon", "evening_after_sunset"} <= windows
    assert blocks[0].to_dict()["phase"] == "focus"

    # Spring-forward 23h DST day in Europe/Zurich (2026-03-29): positive durations.
    dst_blocks = build_brac_ultradian_day(
        date(2026, 3, 29), ZoneInfo("Europe/Zurich"), time(1, 0), time(22, 0)
    )
    assert len(dst_blocks) >= 10
    assert all(b.duration_minutes > 0 for b in dst_blocks)
    assert all(b.solar_window == "uncalibrated" for b in dst_blocks)

    # Polar day & polar night solar window tagging.
    polar_d = compute_solar_day(date(2026, 6, 21), 69.6492, 18.9553, "Europe/Oslo")
    p_blocks = build_brac_ultradian_day(
        date(2026, 6, 21), "Europe/Oslo", time(7, 0), time(23, 0), solar_day=polar_d
    )
    assert all(b.solar_window == "polar_day" for b in p_blocks)

    polar_n = compute_solar_day(date(2026, 12, 21), 69.6492, 18.9553, "Europe/Oslo")
    pn_blocks = build_brac_ultradian_day(
        date(2026, 12, 21), "Europe/Oslo", time(7, 0), time(23, 0), solar_day=polar_n
    )
    assert all(b.solar_window == "polar_night" for b in pn_blocks)

    # Overnight wake/sleep wrap (sleep_time <= wake_time rolls onto day + 1).
    overnight = build_brac_ultradian_day(
        date(2026, 6, 21), "America/New_York", time(10, 0), time(2, 0)
    )
    assert overnight[-1].end.date() == date(2026, 6, 22)
    # Short waking span hitting loop end before wind-down cleanly.
    short_blocks = build_brac_ultradian_day(date(2026, 6, 21), "UTC", time(8, 0), time(9, 40))
    assert any(b.phase == "focus" for b in short_blocks)
    assert short_blocks[-1].phase == "wind_down"


def test_chronotype_profile_from_sleep_logs_circular_midnight_wrap() -> None:
    """Verify sleep logs spanning midnight average circularly instead of flipping to noon."""
    # Two early-bird nights: mid-sleeps at 23:30 (23.5) and 00:30 (0.5) -> circular mean = 00:00!
    # True offset from 04:00 is +4.0 h earlier -> MEQ = 86 (DEFINITE_MORNING), NOT noon/evening!
    profile = profile_from_sleep_logs([3.5, 4.5], [19.5, 20.5])
    assert profile.chronotype == Chronotype.DEFINITE_MORNING
    assert profile.meq_score == 86.0

    # Single extreme early mid-sleep at 23:30 is also DEFINITE_MORNING.
    early = profile_from_sleep_logs([3.5], [19.5])
    assert early.chronotype == Chronotype.DEFINITE_MORNING

    # Late owl with mid-sleep at 06:30 -> DEFINITE_EVENING.
    owl = profile_from_sleep_logs([10.5, 10.5], [2.5, 2.5])
    assert owl.chronotype == Chronotype.DEFINITE_EVENING

    with pytest.raises(ValueError, match="at least one"):
        profile_from_sleep_logs([], [])


def test_arsis_session_evs_learning_sensitivity_profile_and_non_leaking_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify SESSION_EVS ranking, sensitivity_profile demotion, and read-only bridge status."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    init_db(sqlite_url_for_path(tmp_path / "fluctara.db"))
    arsis._service = None
    user_id = f"t36_user_{uuid.uuid4().hex}"
    headers = {"Authorization": f"Bearer {create_token(user_id, get_auth_secret())}"}

    try:
        with TestClient(create_app()) as client:
            # 1. Baseline recommendations before any SESSION_EVS history.
            base_res = client.post(
                "/api/v1/arsis/recommendations",
                json={"requested_goal": "focus", "num_recommendations": 10},
                headers=headers,
            )
            assert base_res.status_code == 200
            base_recs = {r["protocol_name"]: r for r in base_res.json()["recommendations"]}
            target_proto = next(
                r["protocol_name"]
                for r in base_res.json()["recommendations"]
                if r["goal"] == "focus"
            )
            base_conf = base_recs[target_proto]["confidence"]

            # 2. Record ONLY ScoreSource.SESSION_EVS (no USER_RATING!) -> confidence MUST rise!
            svc = arsis.get_arsis_service()
            svc.record_effectiveness(
                user_id,
                target_proto,
                0.95,
                source=ScoreSource.SESSION_EVS,
                source_ref="real-evs-session-1",
            )
            after_evs = client.post(
                "/api/v1/arsis/recommendations",
                json={"requested_goal": "focus", "num_recommendations": 10},
                headers=headers,
            )
            assert after_evs.status_code == 200
            evs_rec = {r["protocol_name"]: r for r in after_evs.json()["recommendations"]}[
                target_proto
            ]
            assert evs_rec["confidence"] > base_conf
            assert any("Session EVS mean" in reason for reason in evs_rec["reasoning"])
            assert evs_rec["parameters"]["history_provenance"] == {
                "user_rating_mean": None,
                "session_evs_mean": 0.95,
            }

            # User stats STILL keep user_rating and session_evs strictly separate!
            stats = client.get(f"/api/v1/arsis/user/{user_id}/stats", headers=headers).json()
            assert stats["average_effectiveness"] is None
            assert stats["score_summaries"]["session_evs"] == {"samples": 1, "mean": 0.95}
            assert stats["score_summaries"]["user_rating"] == {"samples": 0, "mean": None}

            # 3. Adding a USER_RATING alongside SESSION_EVS produces blended provenance.
            r_post = client.post(
                "/api/v1/arsis/effectiveness",
                json={"goal_or_protocol": target_proto, "score": 0.50},
                headers=headers,
            )
            assert r_post.status_code == 200
            blended = client.post(
                "/api/v1/arsis/recommendations",
                json={"requested_goal": "focus", "num_recommendations": 10},
                headers=headers,
            ).json()
            blended_rec = {r["protocol_name"]: r for r in blended["recommendations"]}[target_proto]
            assert any(
                "User rating mean" in reason and "session EVS mean" in reason
                for reason in blended_rec["reasoning"]
            )

            # 4. Setting sensitivity_profile lowers high-frequency protocols cleanly.
            gamma_before = client.post(
                "/api/v1/arsis/recommendations",
                json={"requested_goal": "gamma_stimulation", "num_recommendations": 10},
                headers=headers,
            ).json()
            gamma_proto = next(
                r for r in gamma_before["recommendations"] if r["frequency_hz"] >= 30.0
            )
            pref_res = client.post(
                "/api/v1/arsis/preferences",
                json={
                    "sensitivity_profile": {
                        "max_frequency_hz": 20.0,
                        "gamma_sensitivity": 0.8,
                    }
                },
                headers=headers,
            )
            assert pref_res.status_code == 200
            gamma_after = client.post(
                "/api/v1/arsis/recommendations",
                json={"requested_goal": "gamma_stimulation", "num_recommendations": 10},
                headers=headers,
            ).json()
            gamma_rec_after = {r["protocol_name"]: r for r in gamma_after["recommendations"]}[
                gamma_proto["protocol_name"]
            ]
            assert gamma_rec_after["confidence"] < gamma_proto["confidence"]
            assert "Adjusted for stored sensitivity profile" in gamma_rec_after["reasoning"]

            # 5. Read-only GET /api/v2/arsis-closedloop/status MUST NOT leak into _bridges!
            read_only_user = f"readonly_{uuid.uuid4().hex}"
            ro_headers = {
                "Authorization": f"Bearer {create_token(read_only_user, get_auth_secret())}"
            }
            assert read_only_user not in _bridges
            status_res = client.get("/api/v2/arsis-closedloop/status", headers=ro_headers)
            assert status_res.status_code == 200
            assert status_res.json()["enabled"] is False
            assert read_only_user not in _bridges
    finally:
        if arsis._service is not None:
            arsis._service.close()
        arsis._service = None


def test_audio_schedule_week_includes_solar_day_and_brac_blocks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify optional paired lat/lon and 7-day solar/BRAC output on /api/v1/schedule/week."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    init_db(sqlite_url_for_path(tmp_path / "fluctara.db"))
    account = f"brac_sched_{uuid.uuid4().hex}"
    headers = {"Authorization": f"Bearer {create_token(account, get_auth_secret())}"}

    with TestClient(create_app()) as client:
        base_payload = {
            "time_zone": "Europe/Zurich",
            "wake_time": "07:00",
            "sleep_time": "23:00",
            "quiet_start": "23:00",
            "quiet_end": "07:00",
            "goals": ["focus", "wind_down"],
            "meq_score": 55,
            "reminder_minutes": 10,
            "rules": {
                "quiet_hours": True,
                "focus": True,
                "wind_down": True,
                "hrv_caution": False,
                "rhr_caution": False,
                "activity_caution": False,
            },
        }
        # Half-pair coordinate is rejected with 422.
        bad = client.put(
            "/api/v1/schedule/preferences",
            json={**base_payload, "latitude": 47.3769},
            headers=headers,
        )
        assert bad.status_code == 422

        # Paired coordinates succeed and populate solar_day + brac_blocks for all 7 days.
        ok = client.put(
            "/api/v1/schedule/preferences",
            json={**base_payload, "latitude": 47.3769, "longitude": 8.5417},
            headers=headers,
        )
        assert ok.status_code == 200
        week = client.get("/api/v1/schedule/week", headers=headers).json()
        assert len(week["ultradian_days"]) == 7
        first_day = week["ultradian_days"][0]
        assert first_day["solar_day"]["regime"] == "normal"
        assert first_day["solar_day"]["sunrise"] is not None
        assert len(first_day["brac_blocks"]) >= 8

    # Without coordinates, solar_day is None while brac_blocks remain populated.
    prefs = SchedulePreferences.model_validate(base_payload)
    built = build_week(prefs, date(2026, 6, 15), [])
    assert len(built["ultradian_days"]) == 7
    assert built["ultradian_days"][0]["solar_day"] is None
    assert len(built["ultradian_days"][0]["brac_blocks"]) >= 8


def test_solar_day_date_line_and_brac_short_span_edges() -> None:
    """Exercise UTC+14 / UTC−12 transit shifts, polar shoulders, and minimal BRAC spans."""
    # Pacific/Kiritimati (+14h) & Pacific/Pago_Pago (-11h) at mismatched longitude exercise rollover
    east = compute_solar_day(date(2026, 6, 21), 1.8721, -157.363, "Pacific/Kiritimati")
    assert east.solar_noon.date() == date(2026, 6, 21)
    west = compute_solar_day(date(2026, 6, 21), -14.271, 170.702, "Pacific/Pago_Pago")
    assert west.solar_noon.date() == date(2026, 6, 21)
    # Baker Island in Etc/GMT+12 (UTC−12): initial UTC noon rolls onto day + 1 and shifts back.
    baker = compute_solar_day(date(2026, 6, 21), 0.1936, -176.4769, "Etc/GMT+12")
    assert baker.regime == "normal"
    assert baker.solar_noon.date() == date(2026, 6, 21)
    # Arctic Circle shoulder dates: noon is normal while sunrise or sunset enters polar day.
    post_solstice = compute_solar_day(date(2026, 6, 30), 66.0, 0.0, "UTC")
    assert post_solstice.regime == "normal"
    assert post_solstice.sunrise is not None and post_solstice.sunset is not None
    assert post_solstice.sunrise < post_solstice.solar_noon < post_solstice.sunset
    assert post_solstice.daylight_minutes > 1300.0
    pre_solstice = compute_solar_day(date(2026, 6, 11), 66.05, 0.0, "UTC")
    assert pre_solstice.regime == "normal"
    assert pre_solstice.sunrise is not None and pre_solstice.sunset is not None
    assert pre_solstice.sunrise < pre_solstice.solar_noon < pre_solstice.sunset
    assert pre_solstice.daylight_minutes > 1300.0
    # Direct nonexistent spring-forward DST wall times skip the day cleanly.
    assert (
        build_brac_ultradian_day(date(2026, 3, 8), "America/Los_Angeles", time(2, 30), time(22, 0))
        == []
    )
    assert (
        build_brac_ultradian_day(date(2026, 3, 7), "America/Los_Angeles", time(18, 0), time(2, 30))
        == []
    )
    # Sub-minute same-day waking window yields zero whole minutes and returns empty.
    assert build_brac_ultradian_day(date(2026, 6, 21), "UTC", time(8, 0, 0), time(8, 0, 30)) == []
    # Very short wake span (< 15 min total before wind-down) & sub-10m recovery remainder
    tiny = build_brac_ultradian_day(date(2026, 6, 21), "UTC", time(8, 0), time(9, 10))
    assert len(tiny) == 1 and tiny[0].phase == "wind_down"
    short_rec = build_brac_ultradian_day(date(2026, 6, 21), "UTC", time(8, 0), time(10, 15))
    assert [b.phase for b in short_rec] == ["focus", "wind_down"]
    # DST fall-back / zero-duration guard when wake equals sleep_utc cannot happen (rolls +1 day),
    # whereas 10-minute waking window yields empty blocks cleanly.
    micro = build_brac_ultradian_day(date(2026, 6, 21), "UTC", time(8, 0), time(8, 10))
    assert micro == []


class TestScheduleWeekDstAndQueryContract:
    """Verify unified spring-forward DST skipping, autumn fold duration, and week query params."""

    def test_public_week_route_skips_nonexistent_dst_wake_and_sleep_and_honors_query_params(
        self,
    ) -> None:
        """Week route unifies DST skipping for wake/sleep and honours include_brac/lat/lon."""
        from datetime import datetime, timedelta
        from datetime import time as dt_time

        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.pool import StaticPool

        from fluctara.api.v1.deps import get_current_user_id
        from fluctara.api.v1.schedule import router as schedule_router
        from fluctara.db.deps import get_db
        from fluctara.db.models import Base
        from fluctara.scheduling.audio_schedule import AudioScheduleStore, SchedulePreferences

        engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine)
        db = sessionmaker(bind=engine)()
        uid = "u-dst-contract"

        app = FastAPI()
        app.include_router(schedule_router)
        app.dependency_overrides[get_current_user_id] = lambda: uid
        app.dependency_overrides[get_db] = lambda: db
        client = TestClient(app)

        try:
            # The change to summer time nearest to today, which the route always accepts.
            zone = ZoneInfo("America/Los_Angeles")
            skipped = nearest_day_without(dt_time(2, 30), zone, datetime.now(zone).date())
            assert skipped.weekday() == 6
            monday, saturday, sunday = (
                (skipped - timedelta(days=back)).isoformat() for back in (6, 1, 0)
            )

            # 1. Nonexistent spring-forward wake time 02:30 on that Sunday
            AudioScheduleStore(db).save(
                uid,
                SchedulePreferences(
                    time_zone="America/Los_Angeles",
                    wake_time=dt_time(2, 30),
                    sleep_time=dt_time(22, 0),
                    quiet_start=dt_time(22, 30),
                    quiet_end=dt_time(2, 0),
                ),
            )
            r_wake = client.get("/api/v1/schedule/week", params={"week_start": monday})
            assert r_wake.status_code == 200
            body_wake = r_wake.json()
            sun_wake = next(d for d in body_wake["ultradian_days"] if d["day"] == sunday)
            assert sun_wake["brac_blocks"] == []
            assert not any(s["start"].startswith(sunday) for s in body_wake["slots"])
            mon_wake = next(d for d in body_wake["ultradian_days"] if d["day"] == monday)
            assert len(mon_wake["brac_blocks"]) > 0

            # 2. Nonexistent spring-forward sleep time 02:30 (wake 18:00 -> sleep 02:30 next day)
            AudioScheduleStore(db).save(
                uid,
                SchedulePreferences(
                    time_zone="America/Los_Angeles",
                    wake_time=dt_time(18, 0),
                    sleep_time=dt_time(2, 30),
                    quiet_start=dt_time(3, 0),
                    quiet_end=dt_time(17, 0),
                ),
            )
            r_sleep = client.get("/api/v1/schedule/week", params={"week_start": monday})
            assert r_sleep.status_code == 200
            body_sleep = r_sleep.json()
            sat_sleep = next(d for d in body_sleep["ultradian_days"] if d["day"] == saturday)
            assert sat_sleep["brac_blocks"] == []
            assert not any(
                s["id"].startswith(f"{saturday}:")
                or (s["start"].startswith(f"{saturday}T") and s["start"] >= f"{saturday}T18:00")
                for s in body_sleep["slots"]
            )

            # 3. Query params: include_brac=false, paired lat/lon override, unpaired -> 422
            AudioScheduleStore(db).save(
                uid,
                SchedulePreferences(
                    time_zone="America/Los_Angeles",
                    wake_time=dt_time(7, 0),
                    sleep_time=dt_time(23, 0),
                    quiet_start=dt_time(23, 30),
                    quiet_end=dt_time(6, 30),
                ),
            )
            r_off = client.get(
                "/api/v1/schedule/week",
                params={"week_start": monday, "include_brac": "false"},
            )
            assert r_off.status_code == 200
            assert r_off.json()["ultradian_days"] == []

            r_geo = client.get(
                "/api/v1/schedule/week",
                params={
                    "week_start": monday,
                    "latitude": 34.0522,
                    "longitude": -118.2437,
                },
            )
            assert r_geo.status_code == 200
            assert r_geo.json()["ultradian_days"][0]["solar_day"] is not None
            assert r_geo.json()["ultradian_days"][0]["solar_day"]["regime"] == "normal"

            r_bad_geo = client.get(
                "/api/v1/schedule/week",
                params={"week_start": monday, "latitude": 34.0522},
            )
            assert r_bad_geo.status_code == 422
        finally:
            db.close()
            engine.dispose()


def test_night_shift_blocks_use_block_local_date_solar_anchors_and_week_spillover() -> None:
    """Overnight shifts classify post-midnight blocks against the next local date's solar record."""
    from datetime import time as dt_time

    from fluctara.scheduling.audio_schedule import SchedulePreferences, build_week

    la = ZoneInfo("America/Los_Angeles")
    day_solar = compute_solar_day(date(2026, 11, 23), 34.0522, -118.2437, la)
    next_solar = compute_solar_day(date(2026, 11, 24), 34.0522, -118.2437, la)
    assert next_solar.sunrise is not None

    # Direct builder: 18:00 Nov 23 -> 11:00 Nov 24 in Los Angeles
    blocks = build_brac_ultradian_day(
        date(2026, 11, 23),
        la,
        dt_time(18, 0),
        dt_time(11, 0),
        solar_day=day_solar,
    )
    by_start = {b.start.isoformat()[:16]: b.solar_window for b in blocks}
    assert by_start["2026-11-23T18:00"] == "evening_after_sunset"
    assert by_start["2026-11-24T00:00"] == "pre_dawn"
    assert by_start["2026-11-24T06:00"] == "pre_dawn"
    for morning_start in (
        "2026-11-24T07:10",
        "2026-11-24T07:30",
        "2026-11-24T08:40",
        "2026-11-24T09:00",
    ):
        assert by_start[morning_start] == "morning_light", (morning_start, by_start[morning_start])
    assert by_start["2026-11-24T10:00"] == "midday"

    # Without coordinates, overnight blocks stay uncalibrated.
    uncal = build_brac_ultradian_day(
        date(2026, 11, 23),
        la,
        dt_time(18, 0),
        dt_time(11, 0),
        solar_day=None,
    )
    assert all(b.solar_window == "uncalibrated" for b in uncal)

    # Full schedule week API: includes day-7 spillover (Sun Nov 29 18:00 -> Mon Nov 30 11:00)
    prefs = SchedulePreferences(
        time_zone="America/Los_Angeles",
        wake_time=dt_time(18, 0),
        sleep_time=dt_time(11, 0),
        quiet_start=dt_time(11, 30),
        quiet_end=dt_time(17, 30),
        latitude=34.0522,
        longitude=-118.2437,
    )
    week = build_week(prefs, date(2026, 11, 23), [])
    mon = week["ultradian_days"][0]
    mon_morning = [
        b["solar_window"]
        for b in mon["brac_blocks"]
        if b["start"].startswith("2026-11-24T07:")
        or b["start"].startswith("2026-11-24T08:")
        or b["start"].startswith("2026-11-24T09:")
    ]
    assert mon_morning == ["morning_light"] * 4
    sun = week["ultradian_days"][6]
    assert sun["day"] == "2026-11-29"
    sun_spillover_morning = [
        b["solar_window"]
        for b in sun["brac_blocks"]
        if b["start"].startswith("2026-11-30T07:")
        or b["start"].startswith("2026-11-30T08:")
        or b["start"].startswith("2026-11-30T09:")
    ]
    assert sun_spillover_morning == ["morning_light"] * 4

    # Autumn DST night shift (Sat Oct 31 18:00 -> Sun Nov 1 11:00, Los Angeles)
    autumn_week = build_week(prefs, date(2026, 10, 26), [])
    sat_autumn = next(d for d in autumn_week["ultradian_days"] if d["day"] == "2026-10-31")
    sat_blocks = sat_autumn["brac_blocks"]
    assert any(
        b["start"].startswith("2026-11-01T07:") and b["solar_window"] == "morning_light"
        for b in sat_blocks
    )
    assert any(
        b["start"].startswith("2026-11-01T00:") and b["solar_window"] == "pre_dawn"
        for b in sat_blocks
    )
