# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local-timezone DST-safe streak boundaries and non-punitive rest day tests
"""Verify local IANA time zone alignment, DST transitions, and non-punitive rest days."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.rewards.listening import (
    MAX_REST_DAYS_PER_WEEK,
    Interval,
    RestDayLimitError,
    apply_listening,
    current_streak,
    longest_streak,
    new_listening_state,
    reconcile_time_zone,
    record_rest_day,
    resolve_time_zone,
    rest_days_in_iso_week,
    split_by_local_day,
)
from fluctara.rewards.store import RewardsStore
from fluctara.scheduling.audio_schedule import AudioScheduleStore, SchedulePreferences
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/gamification"


def _make_db() -> tuple[Any, Session]:
    """Create an isolated in-memory SQLite database with the full schema."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    return engine, sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()


class TestLocalTimeZoneAndDstBoundaries:
    """IANA time zone validation and DST-safe local day interval splitting."""

    def test_resolve_time_zone_accepts_iana_and_zoneinfo_and_rejects_invalid(self) -> None:
        """Valid IANA names and ZoneInfo objects resolve cleanly; blank/unknown raise ValueError."""
        assert resolve_time_zone(None) == ZoneInfo("UTC")
        la = ZoneInfo("America/Los_Angeles")
        assert resolve_time_zone(la) is la
        assert resolve_time_zone("  America/Los_Angeles  ") == la
        with pytest.raises(ValueError, match="non-empty"):
            resolve_time_zone("   ")
        with pytest.raises(ValueError, match="unknown IANA time zone"):
            resolve_time_zone("Mars/Olympus_Mons")

    def test_los_angeles_late_evening_stays_on_same_local_day_not_utc_tomorrow(self) -> None:
        """23:30–23:55 PDT in America/Los_Angeles (06:30Z next day) stays on the local day."""
        la = ZoneInfo("America/Los_Angeles")
        start_local = datetime(2026, 9, 15, 23, 30, tzinfo=la)
        end_local = datetime(2026, 9, 15, 23, 55, tzinfo=la)
        assert start_local.astimezone(UTC).date() == date(2026, 9, 16)

        state = new_listening_state()
        award = apply_listening(
            state,
            receipt_id="la-evening",
            receipt_created_at=start_local.astimezone(UTC),
            intervals=[Interval(start_local.astimezone(UTC), end_local.astimezone(UTC))],
            now=end_local.astimezone(UTC),
            time_zone="America/Los_Angeles",
        )
        assert award.new_seconds == 1500.0
        assert list(state["days"]) == ["2026-09-15"]
        assert state["active_runs"] == [["2026-09-15", "2026-09-15"]]
        # At 23:59 PDT on Sep 15 (06:59Z Sep 16), local today is still Sep 15.
        assert (
            current_streak(
                state,
                datetime(2026, 9, 15, 23, 59, tzinfo=la).astimezone(UTC),
                time_zone="America/Los_Angeles",
            )
            == 1
        )

    def test_los_angeles_afternoon_across_utc_midnight_is_not_split(self) -> None:
        """16:50–17:10 PDT crosses UTC midnight (23:50Z–00:10Z) yet belongs to one LA day."""
        la = ZoneInfo("America/Los_Angeles")
        start_utc = datetime(2026, 9, 15, 23, 50, tzinfo=UTC)
        end_utc = datetime(2026, 9, 16, 0, 10, tzinfo=UTC)
        by_day = split_by_local_day([Interval(start_utc, end_utc)], la)
        assert by_day == {date(2026, 9, 15): 1200.0}

    def test_dst_spring_forward_and_fall_back_and_midnight_transition(self) -> None:
        """23-hour spring-forward, 25-hour fall-back, and midnight-DST transitions stay exact."""
        la = ZoneInfo("America/Los_Angeles")
        # 2026-03-08 spring forward: 01:30 PST (09:30Z) -> 03:30 PDT (10:30Z) is 1 real hour.
        sf_start = datetime(2026, 3, 8, 9, 30, tzinfo=UTC)
        sf_end = datetime(2026, 3, 8, 10, 30, tzinfo=UTC)
        assert split_by_local_day([Interval(sf_start, sf_end)], la) == {date(2026, 3, 8): 3600.0}

        # 2026-11-01 fall back: 00:30 PDT (07:30Z) -> 02:30 PST (10:30Z) is 3 real hours on Nov 1.
        fb_start = datetime(2026, 11, 1, 7, 30, tzinfo=UTC)
        fb_end = datetime(2026, 11, 1, 10, 30, tzinfo=UTC)
        assert split_by_local_day([Interval(fb_start, fb_end)], la) == {date(2026, 11, 1): 10800.0}

        # Midnight-DST jump in America/Havana (2026-03-08 00:00 -> 01:00 CDT).
        havana = ZoneInfo("America/Havana")
        hv_start = datetime(2026, 3, 8, 4, 30, tzinfo=UTC)  # 2026-03-07 23:30 CST
        hv_end = datetime(2026, 3, 8, 5, 30, tzinfo=UTC)  # 2026-03-08 01:30 CDT
        assert split_by_local_day([Interval(hv_start, hv_end)], havana) == {
            date(2026, 3, 7): 1800.0,
            date(2026, 3, 8): 1800.0,
        }

    def test_cross_timezone_same_utc_instant_diverges_honestly(self) -> None:
        """At 2026-09-16T06:30Z it is Sep 15 in Los Angeles and Sep 16 in Auckland."""
        instant = datetime(2026, 9, 16, 6, 30, tzinfo=UTC)
        span = Interval(instant, instant + timedelta(minutes=10))
        assert split_by_local_day([span], "America/Los_Angeles") == {date(2026, 9, 15): 600.0}
        assert split_by_local_day([span], "Pacific/Auckland") == {date(2026, 9, 16): 600.0}


class TestNonPunitiveRestDays:
    """Bounded non-punitive rest days preserve streak momentum without inflating counts."""

    def test_rest_day_bridges_gap_without_inflating_active_count_or_xp(self) -> None:
        """Practising Mon, Tue, resting Wed, practising Thu yields a 3-day active streak."""
        state = new_listening_state()
        la = ZoneInfo("America/Los_Angeles")
        for day_num, rid in ((14, "mon"), (15, "tue")):
            t0 = datetime(2026, 9, day_num, 23, 30, tzinfo=la).astimezone(UTC)
            apply_listening(
                state,
                receipt_id=rid,
                receipt_created_at=t0,
                intervals=[Interval(t0, t0 + timedelta(minutes=5))],
                now=t0 + timedelta(minutes=5),
                time_zone=la,
            )

        wed_now = datetime(2026, 9, 16, 20, 0, tzinfo=la).astimezone(UTC)
        recorded = record_rest_day(state, now=wed_now, time_zone=la)
        assert recorded == date(2026, 9, 16)
        # Idempotent on the same day.
        assert record_rest_day(state, now=wed_now, day=date(2026, 9, 16), time_zone=la) == date(
            2026, 9, 16
        )
        assert rest_days_in_iso_week(state, date(2026, 9, 16)) == 1

        # On Thursday morning before practising, rest day keeps the 2-day active streak alive!
        thu_morning = datetime(2026, 9, 17, 9, 0, tzinfo=la).astimezone(UTC)
        assert current_streak(state, thu_morning, time_zone=la) == 2

        # Practising Thursday evening extends active streak to 3 (never 4!).
        thu_eve = datetime(2026, 9, 17, 23, 30, tzinfo=la).astimezone(UTC)
        apply_listening(
            state,
            receipt_id="thu",
            receipt_created_at=thu_eve,
            intervals=[Interval(thu_eve, thu_eve + timedelta(minutes=5))],
            now=thu_eve + timedelta(minutes=5),
            time_zone=la,
        )
        assert current_streak(state, thu_eve + timedelta(minutes=5), time_zone=la) == 3
        assert longest_streak(state) == 3

        # Unbridged Fri/Sat gap resets current_streak to 0 while keeping streak_best.
        sun_now = datetime(2026, 9, 20, 12, 0, tzinfo=la).astimezone(UTC)
        assert current_streak(state, sun_now, time_zone=la) == 0
        assert longest_streak(state) == 3

    def test_rest_day_window_and_weekly_limit_enforced(self) -> None:
        """Out-of-window dates raise ValueError; >2 per ISO week raises RestDayLimitError."""
        state = new_listening_state()
        t_mon = datetime(2026, 9, 14, 12, 0, tzinfo=UTC)
        with pytest.raises(ValueError, match="yesterday, today, or tomorrow"):
            record_rest_day(state, now=t_mon, day=date(2026, 9, 10))
        with pytest.raises(ValueError, match="yesterday, today, or tomorrow"):
            record_rest_day(state, now=t_mon, day=date(2026, 9, 20))

        # Same ISO week (Mon Sep 14, Tue Sep 15 -> 2 allowed; Wed Sep 16 -> 3rd refused).
        record_rest_day(state, now=t_mon, day=date(2026, 9, 14))
        record_rest_day(state, now=t_mon, day=date(2026, 9, 15))
        assert MAX_REST_DAYS_PER_WEEK == 2
        with pytest.raises(RestDayLimitError):
            record_rest_day(state, now=t_mon + timedelta(days=2), day=date(2026, 9, 16))

        # Next ISO week (Mon Sep 21) resets the weekly allowance cleanly.
        t_next_week = datetime(2026, 9, 21, 12, 0, tzinfo=UTC)
        assert record_rest_day(state, now=t_next_week, day=date(2026, 9, 21)) == date(2026, 9, 21)

    def test_adjacent_runs_merge_and_separate_runs_split_honestly(self) -> None:
        """An unbridged gap creates distinct chains; bridging restores one continuous count."""
        state = new_listening_state()
        state["active_runs"] = [
            ["2026-09-01", "2026-09-02"],
            ["2026-09-03", "2026-09-04"],
            ["2026-09-10", "2026-09-11"],
        ]
        assert longest_streak(state) == 4


class TestStoreAndRoutesIntegration:
    """End-to-end RewardsStore + AudioScheduleStore inheritance + live FastAPI routes."""

    def test_store_inherits_audio_schedule_time_zone_and_allows_explicit_override(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Schedule IANA time zone drives streak boundaries until overridden on rewards."""
        engine, db = _make_db()
        try:
            la = ZoneInfo("America/Los_Angeles")
            AudioScheduleStore(db).save(
                "alice",
                SchedulePreferences(
                    wake_time=time(7, 0),
                    sleep_time=time(23, 0),
                    quiet_start=time(22, 30),
                    quiet_end=time(6, 30),
                    time_zone="America/Los_Angeles",
                ),
            )
            store = RewardsStore(db=db)
            now_la = datetime(2026, 9, 15, 23, 45, tzinfo=la).astimezone(UTC)
            monkeypatch.setattr(RewardsStore, "_now", staticmethod(lambda: now_la))

            prefs = store.streak_preferences("alice")
            assert prefs["time_zone"] == "America/Los_Angeles"
            assert prefs["time_zone_source"] == "schedule"
            assert prefs["current_local_day"] == "2026-09-15"

            # Evening award at 23:30–23:45 PDT counts on Sep 15 local (NOT Sep 16 UTC).
            start_utc = datetime(2026, 9, 15, 23, 30, tzinfo=la).astimezone(UTC)
            outcome = store.award_listening(
                "alice",
                receipt_id="r-la",
                receipt_created_at=start_utc,
                intervals=[Interval(start_utc, now_la)],
            )
            assert outcome["progress"]["streak_days"] == 1

            # Explicit rewards override switches source to "rewards".
            updated = store.set_streak_time_zone("alice", "Europe/Bratislava")
            assert updated["time_zone"] == "Europe/Bratislava"
            assert updated["time_zone_source"] == "rewards"
        finally:
            db.close()
            engine.dispose()

    def test_routes_set_time_zone_and_record_rest_days_and_reject_bad_inputs(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """GET/PUT /streak/settings and POST /streak/rest-day enforce auth, IANA & weekly cap."""
        engine, db = _make_db()
        app = create_app()

        def _override() -> Iterator[Session]:
            yield db

        app.dependency_overrides[get_db] = _override
        la = ZoneInfo("America/Los_Angeles")
        fixed_now = datetime(2026, 9, 16, 20, 0, tzinfo=la).astimezone(UTC)  # Wed Sep 16 LA
        monkeypatch.setattr(RewardsStore, "_now", staticmethod(lambda: fixed_now))

        try:
            anon = TestClient(app)
            assert anon.get(f"{_BASE}/streak/settings").status_code == 401

            client = TestClient(app)
            client.headers["Authorization"] = f"Bearer {create_token('alice', _AUTH_SECRET)}"

            # Default is UTC with 0 rest days used.
            r0 = client.get(f"{_BASE}/streak/settings")
            assert r0.status_code == 200
            assert r0.json()["time_zone"] == "UTC"
            assert r0.json()["rest_days_per_week_limit"] == 2

            # Invalid IANA time zone -> 422.
            assert (
                client.put(f"{_BASE}/streak/settings", json={"time_zone": "Not/A_Zone"}).status_code
                == 422
            )

            # Valid IANA time zone -> persisted and reflected on read.
            r_tz = client.put(f"{_BASE}/streak/settings", json={"time_zone": "America/Los_Angeles"})
            assert r_tz.status_code == 200
            assert r_tz.json()["time_zone"] == "America/Los_Angeles"
            assert r_tz.json()["current_local_day"] == "2026-09-16"

            # Malformed date -> 422; out-of-window date -> 422.
            assert (
                client.post(f"{_BASE}/streak/rest-day", json={"day": "2026-13-99"}).status_code
                == 422
            )
            assert (
                client.post(f"{_BASE}/streak/rest-day", json={"day": "2026-09-01"}).status_code
                == 422
            )

            # Record today (default None) and tomorrow (same ISO week) -> both succeed, 0 XP added.
            r_rest1 = client.post(f"{_BASE}/streak/rest-day", json={})
            assert r_rest1.status_code == 200
            assert r_rest1.json()["rest_day"] == "2026-09-16"
            assert r_rest1.json()["progress"]["xp"] == 0
            assert r_rest1.json()["streak"]["rest_days_used_this_week"] == 1

            r_rest2 = client.post(f"{_BASE}/streak/rest-day", json={"day": "2026-09-17"})
            assert r_rest2.status_code == 200
            assert r_rest2.json()["streak"]["rest_days_used_this_week"] == 2

            # 3rd rest day in same ISO week (yesterday Sep 15) -> 409 limit reached.
            r_rest3 = client.post(f"{_BASE}/streak/rest-day", json={"day": "2026-09-15"})
            assert r_rest3.status_code == 409
        finally:
            db.close()
            engine.dispose()


class TestSharedAccountTimeAndReconciliation:
    """Verify shared account time-zone precedence and deterministic transition reconciliation."""

    def test_resolve_time_zone_rejects_non_portable_and_supports_legacy_aliases(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Portable IANA allowlist rejects host-local/Factory and handles both tzdata modes."""
        import fluctara.platform.account_time as account_time

        for bad in ("localtime", "Factory", "../UTC", "Mars/Olympus"):
            with pytest.raises(ValueError):
                resolve_time_zone(bad)

        sample = datetime(2026, 11, 28, 0, 0, tzinfo=UTC)
        kolkata = ZoneInfo("Asia/Kolkata")
        kyiv = ZoneInfo("Europe/Kyiv")

        # Unpatched real-host check: succeeds whether or not tzdata-legacy is installed.
        assert sample.astimezone(resolve_time_zone("Asia/Calcutta")).utcoffset() == (
            sample.astimezone(kolkata).utcoffset()
        )
        assert sample.astimezone(resolve_time_zone("Europe/Kiev")).utcoffset() == (
            sample.astimezone(kyiv).utcoffset()
        )

        # Path A: host tzdata omits legacy links -> canonical IANA target is returned.
        canonical_only = frozenset({"UTC", "Asia/Kolkata", "Europe/Kyiv"})
        monkeypatch.setattr(account_time, "_portable_zone_names", lambda: canonical_only)
        assert resolve_time_zone("Asia/Calcutta").key == "Asia/Kolkata"
        assert resolve_time_zone("Europe/Kiev").key == "Europe/Kyiv"

        # Path B: host tzdata installs legacy links -> requested directly with matching UTC offset.
        with_legacy = frozenset(
            {"UTC", "Asia/Kolkata", "Asia/Calcutta", "Europe/Kyiv", "Europe/Kiev"}
        )
        requested_targets: list[str] = []
        alias_map = {"Asia/Calcutta": "Asia/Kolkata", "Europe/Kiev": "Europe/Kyiv"}

        def _fake_zone_info(key: str) -> ZoneInfo:
            requested_targets.append(key)
            return ZoneInfo(alias_map.get(key, key))

        monkeypatch.setattr(account_time, "_portable_zone_names", lambda: with_legacy)
        monkeypatch.setattr(account_time, "ZoneInfo", _fake_zone_info)
        calcutta = resolve_time_zone("Asia/Calcutta")
        kiev = resolve_time_zone("Europe/Kiev")
        assert requested_targets == ["Asia/Calcutta", "Europe/Kiev"]
        assert sample.astimezone(calcutta).utcoffset() == sample.astimezone(kolkata).utcoffset()
        assert sample.astimezone(kiev).utcoffset() == sample.astimezone(kyiv).utcoffset()

    def test_reconcile_time_zone_re_buckets_midnight_crossing_and_preserves_history(self) -> None:
        """Switching UTC -> LA collapses a UTC-split span into 1 local day and keeps history."""
        state = new_listening_state()
        # Pre-window historical 5-day streak + archived 12-day best streak
        state["active_runs"] = [["2026-10-01", "2026-10-05"]]
        state["longest_streak"] = 12

        now = datetime(2026, 11, 28, 0, 5, tzinfo=UTC)
        apply_listening(
            state,
            receipt_id="r-mid",
            receipt_created_at=datetime(2026, 11, 27, 23, 57, tzinfo=UTC),
            intervals=[
                Interval(
                    datetime(2026, 11, 27, 23, 58, tzinfo=UTC),
                    datetime(2026, 11, 28, 0, 2, tzinfo=UTC),
                )
            ],
            now=now,
            time_zone="UTC",
        )
        assert current_streak(state, now, time_zone="UTC") == 2
        assert state["active_runs"] == [["2026-10-01", "2026-10-05"], ["2026-11-27", "2026-11-28"]]

        changed = reconcile_time_zone(state, now=now, time_zone="America/Los_Angeles")
        assert changed is True
        assert current_streak(state, now, time_zone="America/Los_Angeles") == 1
        assert state["active_runs"] == [["2026-10-01", "2026-10-05"], ["2026-11-27", "2026-11-27"]]
        assert set(state["days"].keys()) == {"2026-11-27"}
        assert state["days"]["2026-11-27"]["seconds"] == pytest.approx(240.0)
        assert longest_streak(state) == 12
        assert state["archived_longest_streak"] == 12

        # Reversing back to UTC within CLAIM_WINDOW restores the 2-day UTC view deterministically
        assert reconcile_time_zone(state, now=now, time_zone="UTC") is True
        assert current_streak(state, now, time_zone="UTC") == 2
        assert longest_streak(state) == 12

    def test_reconcile_time_zone_prunes_beyond_tomorrow_rest_days_and_blocks_future_streak(
        self,
    ) -> None:
        """Rest markers beyond today + 1 in the new zone are dropped; future days never count."""
        state = new_listening_state()
        now = datetime(2026, 11, 28, 0, 5, tzinfo=UTC)
        # In Asia/Tokyo now is 2026-11-28 09:05 -> tomorrow is 2026-11-29
        record_rest_day(state, now=now, day=date(2026, 11, 28), time_zone="Asia/Tokyo")
        record_rest_day(state, now=now, day=date(2026, 11, 29), time_zone="Asia/Tokyo")
        state["active_runs"] = [["2026-11-28", "2026-11-28"]]

        # Defense-in-depth: even before reconciliation, current_streak ignores future active days
        assert current_streak(state, now, time_zone="America/Los_Angeles") == 0

        reconcile_time_zone(state, now=now, time_zone="America/Los_Angeles")
        # In LA today is 2026-11-27: 2026-11-28 (tomorrow) is kept, 2026-11-29 is dropped
        assert state["rest_days"] == ["2026-11-28"]
        assert state["active_runs"] == []

    def test_account_time_zone_precedence_and_sqlite_reconciliation_probe(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Account preference beats schedule; UTC->LA reconciles streak_days and best 2->1."""
        from datetime import time

        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.pool import StaticPool

        import fluctara.platform.user_store_provider as provider
        from fluctara.api.v1.deps import get_current_user_id
        from fluctara.api.v1.rewards import _store
        from fluctara.api.v1.rewards import router as rewards_router
        from fluctara.db.models import Base
        from fluctara.platform.store import UserStore
        from fluctara.scheduling.audio_schedule import AudioScheduleStore, SchedulePreferences

        provider.reset_user_store()
        user_store = UserStore(":memory:")
        provider._store = user_store
        created = user_store.create_user("tz-rewards@example.test", "TZ Rewards", "secret123")
        user_id = created.id
        user_store.update_preferences(user_id, {"time_zone": "Asia/Tokyo"})

        engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine)
        db = sessionmaker(bind=engine)()
        fixed_now = datetime(2026, 11, 28, 0, 5, tzinfo=UTC)
        store = RewardsStore(db)
        monkeypatch.setattr(store, "_now", lambda: fixed_now)

        app = FastAPI()
        app.include_router(rewards_router)
        app.dependency_overrides[get_current_user_id] = lambda: user_id
        app.dependency_overrides[_store] = lambda: store
        client = TestClient(app)

        try:
            # 1. Saved account Asia/Tokyo with NO schedule -> resolves Asia/Tokyo (source: account)
            r0 = client.get(f"{_BASE}/streak/settings")
            assert r0.status_code == 200
            assert r0.json()["time_zone"] == "Asia/Tokyo"
            assert r0.json()["time_zone_source"] == "account"
            assert r0.json()["account_time_zone"] == "Asia/Tokyo"
            assert r0.json()["current_local_day"] == "2026-11-28"

            # 2. Saving a Europe/Berlin audio schedule must NOT override the shared account zone
            AudioScheduleStore(db).save(
                user_id,
                SchedulePreferences(
                    time_zone="Europe/Berlin",
                    wake_time=time(7, 0),
                    sleep_time=time(23, 0),
                    quiet_start=time(22, 30),
                    quiet_end=time(6, 30),
                ),
            )
            r_sched = client.get(f"{_BASE}/streak/settings")
            assert r_sched.status_code == 200
            assert r_sched.json()["time_zone"] == "Asia/Tokyo"
            assert r_sched.json()["time_zone_source"] == "account"

            # 3. Switch to UTC override, award a 4-min UTC-midnight-crossing span -> 2 UTC days
            assert (
                client.put(f"{_BASE}/streak/settings", json={"time_zone": "UTC"}).status_code == 200
            )
            award = store.award_listening(
                user_id,
                receipt_id="rcpt-cross-utc",
                receipt_created_at=datetime(2026, 11, 27, 23, 57, tzinfo=UTC),
                intervals=[
                    Interval(
                        datetime(2026, 11, 27, 23, 58, tzinfo=UTC),
                        datetime(2026, 11, 28, 0, 2, tzinfo=UTC),
                    )
                ],
            )
            earned_xp = award["xp"]
            assert earned_xp >= 40  # 40 listening XP plus first-session achievement XP
            assert award["progress"]["streak_days"] == 2
            assert award["progress"]["streak_best"] == 2

            # 4. Switch to America/Los_Angeles -> reconciles streak_days & best to 1, keeps XP
            r_la = client.put(f"{_BASE}/streak/settings", json={"time_zone": "America/Los_Angeles"})
            assert r_la.status_code == 200
            la_body = r_la.json()
            assert la_body["time_zone"] == "America/Los_Angeles"
            assert la_body["time_zone_source"] == "rewards"
            assert la_body["account_time_zone"] == "Asia/Tokyo"
            assert la_body["current_local_day"] == "2026-11-27"
            assert la_body["streak_days"] == 1
            assert la_body["streak_best"] == 1

            prog = client.get(f"{_BASE}/progress").json()
            assert prog["streak_days"] == 1
            assert prog["streak_best"] == 1
            assert prog["xp"] == earned_xp
            assert prog["sessions_completed"] == 1
            assert prog["listening_minutes"] == 4

            # 5. Clearing override with time_zone=null reverts to shared account zone (Asia/Tokyo)
            r_reset = client.put(f"{_BASE}/streak/settings", json={"time_zone": None})
            assert r_reset.status_code == 200
            assert r_reset.json()["time_zone"] == "Asia/Tokyo"
            assert r_reset.json()["time_zone_source"] == "account"
            assert r_reset.json()["current_local_day"] == "2026-11-28"
            # In Tokyo, [23:58Z, 00:02Z] is [08:58 JST, 09:02 JST] all on 2026-11-28 -> 1 local day!
            assert r_reset.json()["streak_days"] == 1
            assert r_reset.json()["streak_best"] == 1

            # 6. Updating shared account preference directly reconciles reads without override
            user_store.update_preferences(user_id, {"time_zone": "UTC"})
            assert client.get(f"{_BASE}/streak/settings").json()["streak_days"] == 2
            user_store.update_preferences(user_id, {"time_zone": "America/Los_Angeles"})
            assert client.get(f"{_BASE}/streak/settings").json()["streak_days"] == 1
            assert client.get(f"{_BASE}/progress").json()["streak_days"] == 1

            # 7. Yesterday (grace) and Tomorrow (planned) explicit rest-day dates via real route
            r_yest = client.post(f"{_BASE}/streak/rest-day", json={"day": "2026-11-26"})
            assert r_yest.status_code == 200
            assert r_yest.json()["rest_day"] == "2026-11-26"
            assert r_yest.json()["progress"]["xp"] == earned_xp
            r_tom = client.post(f"{_BASE}/streak/rest-day", json={"day": "2026-11-28"})
            assert r_tom.status_code == 200
            assert r_tom.json()["rest_day"] == "2026-11-28"
            assert r_tom.json()["streak"]["rest_days_used_this_week"] == 2
            # 3rd rest day (today 2026-11-27) in same ISO week -> 409
            assert (
                client.post(f"{_BASE}/streak/rest-day", json={"day": "2026-11-27"}).status_code
                == 409
            )
        finally:
            provider.reset_user_store()
            db.close()
            engine.dispose()

    def test_idle_expired_covered_intervals_preserve_historical_best_on_read_and_write(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """After >48h idle with no pruning award, UTC->LA preserves historical streak_best=2."""
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.pool import StaticPool

        import fluctara.platform.user_store_provider as provider
        from fluctara.api.v1.deps import get_current_user_id
        from fluctara.api.v1.rewards import _store
        from fluctara.api.v1.rewards import router as rewards_router
        from fluctara.db.models import Base
        from fluctara.platform.store import UserStore

        provider.reset_user_store()
        user_store = UserStore(":memory:")
        provider._store = user_store
        created = user_store.create_user("idle-tz@example.test", "Idle TZ", "secret123")
        user_id = created.id
        user_store.update_preferences(user_id, {"time_zone": "UTC"})

        engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine)
        db = sessionmaker(bind=engine)()
        clock = [datetime(2026, 11, 28, 0, 5, tzinfo=UTC)]
        store = RewardsStore(db)
        monkeypatch.setattr(store, "_now", lambda: clock[0])

        app = FastAPI()
        app.include_router(rewards_router)
        app.dependency_overrides[get_current_user_id] = lambda: user_id
        app.dependency_overrides[_store] = lambda: store
        client = TestClient(app)

        try:
            award = store.award_listening(
                user_id,
                receipt_id="rcpt-idle-mid",
                receipt_created_at=datetime(2026, 11, 27, 23, 57, tzinfo=UTC),
                intervals=[
                    Interval(
                        datetime(2026, 11, 27, 23, 58, tzinfo=UTC),
                        datetime(2026, 11, 28, 0, 2, tzinfo=UTC),
                    )
                ],
            )
            earned_xp = award["xp"]
            assert award["progress"]["streak_days"] == 2
            assert award["progress"]["streak_best"] == 2

            # Advance clock >72h with no award so covered is not pruned by apply_listening
            clock[0] = datetime(2026, 12, 1, 1, 0, tzinfo=UTC)

            # Read path: switch shared account zone to LA -> historical best stays 2, XP preserved
            user_store.update_preferences(user_id, {"time_zone": "America/Los_Angeles"})
            read_settings = client.get(f"{_BASE}/streak/settings").json()
            read_progress = client.get(f"{_BASE}/progress").json()
            assert read_settings["streak_best"] == 2
            assert read_settings["streak_days"] == 0
            assert read_progress["streak_best"] == 2
            assert read_progress["xp"] == earned_xp

            # Write path: explicit PUT /streak/settings -> historical best stays 2, XP preserved
            write_settings = client.put(
                f"{_BASE}/streak/settings", json={"time_zone": "America/Los_Angeles"}
            ).json()
            write_progress = client.get(f"{_BASE}/progress").json()
            assert write_settings["streak_best"] == 2
            assert write_settings["streak_days"] == 0
            assert write_progress["streak_best"] == 2
            assert write_progress["xp"] == earned_xp
        finally:
            provider.reset_user_store()
            db.close()
            engine.dispose()

    def test_straddling_48h_cutoff_preserves_pre_cutoff_day_and_reprojects_eligible_tail(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An interval straddling the 48h cutoff preserves pre-cutoff days on SQLite/FastAPI."""
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.pool import StaticPool

        import fluctara.platform.user_store_provider as provider
        from fluctara.api.v1.deps import get_current_user_id
        from fluctara.api.v1.rewards import _store
        from fluctara.api.v1.rewards import router as rewards_router
        from fluctara.db.models import Base
        from fluctara.platform.store import UserStore

        provider.reset_user_store()
        user_store = UserStore(":memory:")
        provider._store = user_store
        created = user_store.create_user("straddle-tz@example.test", "Straddle TZ", "secret123")
        user_id = created.id
        user_store.update_preferences(user_id, {"time_zone": "UTC"})

        engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine)
        db = sessionmaker(bind=engine)()
        clock = [datetime(2026, 9, 16, 0, 6, 0, tzinfo=UTC)]
        store = RewardsStore(db)
        monkeypatch.setattr(store, "_now", lambda: clock[0])

        app = FastAPI()
        app.include_router(rewards_router)
        app.dependency_overrides[get_current_user_id] = lambda: user_id
        app.dependency_overrides[_store] = lambda: store
        client = TestClient(app)

        try:
            # 10-minute interval crossing UTC midnight qualifies both Sep 15 and Sep 16 in UTC.
            award = store.award_listening(
                user_id,
                receipt_id="rcpt-straddle-1",
                receipt_created_at=datetime(2026, 9, 15, 23, 54, 0, tzinfo=UTC),
                intervals=[
                    Interval(
                        datetime(2026, 9, 15, 23, 55, 0, tzinfo=UTC),
                        datetime(2026, 9, 16, 0, 5, 0, tzinfo=UTC),
                    )
                ],
            )
            earned_xp = award["progress"]["xp"]
            assert earned_xp == 150
            assert award["progress"]["streak_days"] == 2
            assert award["progress"]["streak_best"] == 2

            # Advance clock to Sep 18 00:01Z: mutable window starts Sep 16 00:01Z, so Sep 15 is
            # wholly outside the window while Sep 16 00:01Z..00:05Z (4 min) remains eligible.
            clock[0] = datetime(2026, 9, 18, 0, 1, 0, tzinfo=UTC)
            resp = client.put(f"{_BASE}/streak/settings", json={"time_zone": "Asia/Tokyo"})
            assert resp.status_code == 200
            settings_body = resp.json()
            progress_body = client.get(f"{_BASE}/progress").json()
            assert settings_body["time_zone"] == "Asia/Tokyo"
            assert settings_body["streak_best"] == 2
            assert progress_body["streak_best"] == 2
            assert progress_body["xp"] == earned_xp

            # Same-day straddle where pre-cutoff portion alone already qualified (>= 3 min).
            state = new_listening_state()
            t0 = datetime(2026, 9, 16, 0, 7, 0, tzinfo=UTC)
            apply_listening(
                state,
                receipt_id="rcpt-same-day-straddle",
                receipt_created_at=datetime(2026, 9, 15, 23, 59, 0, tzinfo=UTC),
                intervals=[
                    Interval(
                        datetime(2026, 9, 16, 0, 0, 0, tzinfo=UTC),
                        datetime(2026, 9, 16, 0, 6, 0, tzinfo=UTC),
                    )
                ],
                now=t0,
                time_zone="UTC",
            )
            assert state["active_runs"] == [["2026-09-16", "2026-09-16"]]
            # Cutoff at Sep 16 00:05:30Z -> 330s pre-cutoff stays locked on Sep 16 and only
            # the 30s eligible tail (< 60s threshold) projects into Sep 15 in Los Angeles.
            reconcile_time_zone(
                state,
                time_zone="America/Los_Angeles",
                now=datetime(2026, 9, 18, 0, 5, 30, tzinfo=UTC),
            )
            assert state["active_runs"] == [["2026-09-16", "2026-09-16"]]
            assert state["longest_streak"] == 1
            assert state["days"]["2026-09-15"]["seconds"] == pytest.approx(30.0)
        finally:
            provider.reset_user_store()
            db.close()
            engine.dispose()


class TestReconcileEdgesAndLegacyZones:
    """Zone reconciliation of long streaks and stepped-back clocks; zones the policy refuses."""

    def test_a_streak_running_into_the_claim_window_keeps_its_earlier_days_on_a_zone_move(
        self,
    ) -> None:
        """A five-day UTC streak re-projected to Los Angeles keeps its pre-window head."""
        state = new_listening_state()
        for offset in range(5):
            day_noon = datetime(2026, 11, 24, 12, 0, tzinfo=UTC) + timedelta(days=offset)
            apply_listening(
                state,
                receipt_id=f"r-noon-{offset}",
                receipt_created_at=day_noon,
                intervals=[Interval(day_noon, day_noon + timedelta(minutes=3))],
                now=day_noon + timedelta(minutes=5),
                time_zone="UTC",
            )
        now = datetime(2026, 11, 28, 12, 5, tzinfo=UTC)
        assert state["active_runs"] == [["2026-11-24", "2026-11-28"]]

        # 12:00 UTC is 04:00 in Los Angeles: the two in-window days are re-bucketed onto the
        # same local dates, and the days before the window must survive the excision.
        assert reconcile_time_zone(state, now=now, time_zone="America/Los_Angeles") is True
        assert state["active_runs"] == [["2026-11-24", "2026-11-28"]]
        assert current_streak(state, now, time_zone="America/Los_Angeles") == 5
        assert longest_streak(state) == 5

    def test_time_recorded_after_a_stepped_back_clock_is_not_booked_on_a_future_day(
        self,
    ) -> None:
        """Covered time stamped after ``now`` earns no day bucket or active day after today."""
        state = new_listening_state()
        recorded_at = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
        apply_listening(
            state,
            receipt_id="r-ahead",
            receipt_created_at=recorded_at,
            intervals=[Interval(recorded_at, recorded_at + timedelta(minutes=3))],
            now=recorded_at + timedelta(minutes=5),
            time_zone="UTC",
        )
        assert state["active_runs"] == [["2026-11-28", "2026-11-28"]]

        stepped_back = datetime(2026, 11, 27, 12, 5, tzinfo=UTC)
        assert reconcile_time_zone(state, now=stepped_back, time_zone="Europe/Berlin") is True
        assert "2026-11-28" not in state["days"]
        assert state["active_runs"] == []
        assert current_streak(state, stepped_back, time_zone="Europe/Berlin") == 0

    def test_a_stored_rewards_zone_the_policy_now_refuses_falls_back_to_the_account_zone(
        self,
    ) -> None:
        """A stored override the portable IANA set no longer lists yields to the account zone."""
        import fluctara.platform.user_store_provider as provider
        from fluctara.platform.store import UserStore

        provider.reset_user_store()
        user_store = UserStore(":memory:")
        provider._store = user_store
        try:
            user_id = user_store.create_user("legacy-tz@example.test", "Legacy", "secret123").id
            user_store.update_preferences(user_id, {"time_zone": "Asia/Tokyo"})
            store = RewardsStore()
            # Loadable by zoneinfo but not a portable zone, like a saved override whose zone a
            # later tzdata release dropped.
            legacy = {**RewardsStore._default_progress(user_id), "streak_time_zone": "Factory"}
            store._store("progress", user_id, legacy, user_id=user_id)

            prefs = store.streak_preferences(user_id)
            assert prefs["time_zone"] == "Asia/Tokyo"
            assert prefs["time_zone_source"] == "account"
        finally:
            provider.reset_user_store()

    def test_a_schedule_zone_the_policy_refuses_falls_back_to_utc(self) -> None:
        """A saved audio schedule zone outside the portable IANA set is not inherited."""
        engine, db = _make_db()
        try:
            AudioScheduleStore(db).save(
                "alice",
                SchedulePreferences(
                    wake_time=time(7, 0),
                    sleep_time=time(23, 0),
                    quiet_start=time(22, 30),
                    quiet_end=time(6, 30),
                    time_zone="Factory",
                ),
            )
            prefs = RewardsStore(db=db).streak_preferences("alice")
            assert prefs["time_zone"] == "UTC"
            assert prefs["time_zone_source"] == "default"
        finally:
            db.close()
            engine.dispose()
