# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session history, score selection and replay
"""Verify the projection against the public model and a real session store."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fluctara.db.session_scores import recent_scores
from fluctara.db.sessions import SessionStore
from fluctara.intelligence.session_features import SessionHistory
from fluctara.intelligence.session_predictor import SessionFeatures, SessionPredictor
from fluctara.intelligence.session_projection import project_session_evs
from fluctara.platform.user_store_provider import get_user_store
from tests.account_clock import create_clock_account


def test_history_keeps_the_last_ten_scores_but_all_protocol_counts() -> None:
    """An old peak affects the maximum and mean, without changing the recent slope."""
    history = SessionHistory(ZoneInfo("America/New_York"))
    instant = datetime(2026, 3, 8, 11, tzinfo=UTC)
    history.observe("older", 100.0, None)
    for session in range(10):
        history.observe("focus", float(2 * session), instant - timedelta(days=12 - session))
    history.observe("focus", None, "2026-03-07T12:00:00")
    features = history.features("focus", instant, 17, has_biometric=True)
    assert features == SessionFeatures(
        user_session_count=12,
        protocol_session_count=11,
        avg_prior_evs=190 / 11,
        best_prior_evs=100.0,
        trend_slope=2.0,
        hour_of_day=7,
        is_morning=True,
        duration_min=17,
        has_biometric_device=True,
        experience_sessions=12,
        days_since_last_session=23 / 24,
    )
    history.observe("other", 22.0, "unknown")
    assert history.features("other", instant, 5).days_since_last_session == 7.0
    assert features.user_session_count == 12


def test_running_mean_and_recent_trend_match_batch_calculations() -> None:
    """Check decimal precision as the trend window fills and slides past missing scores."""
    instant = datetime(2026, 3, 8, 11, tzinfo=UTC)
    history = SessionHistory(UTC)
    scores = [55.1, 76.2, 97.3, 98.4, 63.2, 32.1, 75.8, 98.2, 99.1, 57.4, 0.0, 8.6]
    for count, score in enumerate(scores, 1):
        history.observe("focus", score, instant)
        history.observe("other", None, instant)
        features = history.features("focus", instant, 15)
        assert features.avg_prior_evs == sum(scores[:count]) / count

        recent = scores[:count][-10:]
        expected = 0.0
        if len(recent) >= 3:
            centre = (len(recent) - 1) / 2
            mean = sum(recent) / len(recent)
            numerator = sum((i - centre) * (value - mean) for i, value in enumerate(recent))
            expected = numerator / sum((i - centre) ** 2 for i in range(len(recent)))
        assert features.trend_slope == expected


def _score(
    store: SessionStore,
    owner: str | None,
    protocol: str | None,
    duration: float,
    score: float | None,
) -> datetime:
    """Write one session through the same store the server opens."""
    session = store.create(protocol_id=protocol, user_id=owner)
    updated = store.update(session.id, duration_s=duration, evs_avg=score)
    assert updated is not None
    return datetime.fromisoformat(updated.created_at)


def test_score_window_selects_before_limiting_and_survives_reopen(tmp_path: Path) -> None:
    """A later unscored session or another owner cannot crowd out the newest score."""
    database = tmp_path / "sessions.db"
    with closing(SessionStore(database)) as store:
        _score(store, "alice", "old", 600, 52)
        _score(store, "alice", "short", 300, 0)
        _score(store, "alice", "long", 3600, 100)
        _score(store, "bob", "focus", 900, 80)
        _score(store, None, "focus", 900, 90)
        _score(store, "alice", None, 900, 91)
        _score(store, "alice", "   ", 900, 92)
        _score(store, "alice", "focus", 299, 93)
        _score(store, "alice", "focus", 3601, 94)
        _score(store, "alice", "focus", 900, None)
        _score(store, "alice", "focus", 900, 101)
    with closing(SessionStore(database)) as store:
        now = datetime.now(UTC)
        rows = store.recent_scores_for_user("alice", 2, (300, 3600), through=now)
        assert [(r.protocol_id, r.duration_s, r.evs_avg) for r in rows] == [
            ("short", 300, 0),
            ("long", 3600, 100),
        ]
        assert store.recent_scores_for_user("alice", -1, (300, 3600), through=now) == []
        store.forget_recordings("alice")
        assert store.recent_scores_for_user("alice", 10, (300, 3600), through=now) == []
        assert store.recent_scores_for_user("bob", 1, (300, 3600), through=now)[0].evs_avg == 80.0


def test_score_cutoff_is_inclusive_in_every_zone() -> None:
    """One stored instant has the same eligible sessions on either side of UTC."""
    with closing(SessionStore()) as store:
        instant = _score(store, "alice", "focus", 900, 72.5)
        for zone in ("America/Los_Angeles", "Asia/Kathmandu", "UTC"):
            local = instant.astimezone(ZoneInfo(zone))
            rows = store.recent_scores_for_user("alice", 1, (300, 3600), through=local)
            assert [row.evs_avg for row in rows] == [72.5]
            before = (instant - timedelta(microseconds=1)).astimezone(ZoneInfo(zone))
            assert store.recent_scores_for_user("alice", 1, (300, 3600), through=before) == []


def test_replay_orders_mixed_timestamps_before_selecting_the_window(tmp_path: Path) -> None:
    """Compare instants across legacy offsets and break exact ties in insertion order."""
    cases = (
        ("2026-03-08T07:00:00+00:00", 21),
        ("2026-03-08T08:45:00+01:00", 62),
        ("2026-03-08T07:50:00.000000+00:00", 39),
        ("2026-03-08T03:50:00-04:00", 73),
        ("2026-03-08T07:50:00+00:00", 84),
        ("2026-03-08T07:50:00.000001+00:00", 95),
        ("2026-03-08T07:50:00.000002", 19),
        ("2026-03-08T03:50:00.000003-04:00", 30),
        ("0001-01-01T00:00:00+01:00", 41),
    )
    database = tmp_path / "offsets.db"
    with closing(SessionStore(database)) as store:
        ids = [store.create("focus", user_id="alice").id for _ in cases]
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.executemany(
            "UPDATE sessions SET created_at=?, duration_s=900, evs_avg=? WHERE id=?",
            [(stamp, score, sid) for (stamp, score), sid in zip(cases, ids, strict=True)],
        )
    with closing(SessionStore(database)) as store:
        cutoff = datetime(2026, 3, 8, 7, 50, 0, 2, tzinfo=UTC)
        exact = cutoff.replace(microsecond=0)
        tied = store.recent_scores_for_user("alice", 3, (300, 3600), through=exact)
        assert [row.evs_avg for row in tied] == [39, 73, 84]
        for n in (1, 3, 5, 20):
            rows = store.recent_scores_for_user("alice", n, (300, 3600), through=cutoff)
            assert [row.evs_avg for row in rows] == [21, 62, 39, 73, 84, 95, 19][-n:]


def test_replay_at_an_earlier_instant_still_finds_the_last_known_score(tmp_path: Path) -> None:
    """Apply the cutoff before limiting and ignore a malformed legacy date during replay."""
    owner = create_clock_account()
    database = tmp_path / "history.db"
    instant = datetime(2026, 3, 8, 8, tzinfo=UTC)
    with closing(SessionStore(database)) as store:
        ids = [store.create("focus", user_id=owner).id for _ in range(5)]
    stamps = (
        (instant - timedelta(days=1)).isoformat(),
        "2026-03-08T07:bad",
        "2026-03-07T22:30:00-11:00",
        (instant + timedelta(seconds=1)).isoformat(),
        "2026-02-30T11:00:00",  # SQLite accepts this form, Python does not.
    )
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.executemany(
            "UPDATE sessions SET created_at=?, duration_s=900, evs_avg=75 WHERE id=?",
            zip(stamps, ids, strict=True),
        )
    with closing(SessionStore(database)) as store:
        scores = store.recent_scores_for_user(owner, 1, (300, 3600), through=instant)
        assert [row.created_at for row in scores] == [stamps[0]]
        result = project_session_evs(
            store, owner, ["focus"], duration_min=15, limit=5, instant=instant
        )["focus"]
        assert result is not None and result["history_count"] == 1


def test_estimate_matches_learning_from_prior_sessions_on_the_account_clock() -> None:
    """A replay cannot see the current label when it computes features for an update."""
    owner = create_clock_account()
    get_user_store().update_preferences(owner, {"time_zone": "Asia/Tokyo"})
    model = SessionPredictor()
    earlier: list[dict[str, Any]] = []
    with closing(SessionStore()) as store:
        for protocol, minutes, evs in [
            ("focus", 15.0, 41.0),
            ("calm", 20.0, 80.0),
            ("focus", 10.0, 0.0),
            ("focus", 30.0, 20.0),
        ]:
            created = _score(store, owner, protocol, minutes * 60, evs)
            before = model.extract_features(earlier, protocol, created, minutes, user_id=owner)
            model.update(before, evs)
            earlier.append({"protocol_id": protocol, "created_at": created, "evs_avg": evs})

        instant = datetime.now(UTC).replace(hour=22) + timedelta(days=1)
        protocols = ["focus", "calm", "new"]
        estimates = project_session_evs(
            store, owner, protocols, duration_min=25.0, limit=10, instant=instant
        )
        for protocol in protocols:
            features = model.extract_features(earlier, protocol, instant, 25.0, user_id=owner)
            assert features.hour_of_day == 7
            assert estimates[protocol] == {
                "kind": "uncalibrated_session_evs",
                "duration_min": 25.0,
                "history_count": 4,
                "predicted_evs": model.predict(features).predicted_evs,
            }
        assert project_session_evs(
            store,
            owner,
            protocols,
            duration_min=25.0,
            limit=10,
            instant=instant - timedelta(days=3),
        ) == dict.fromkeys(protocols)


def test_local_hour_at_the_utc_calendar_bounds() -> None:
    """The account clock wraps even when the local date falls outside years 1 to 9999."""
    west = SessionHistory(ZoneInfo("Etc/GMT+7"))
    east = SessionHistory(ZoneInfo("Asia/Kathmandu"))
    first = west.features("focus", datetime.min.replace(tzinfo=UTC), 15)
    last = east.features("focus", datetime.max.replace(tzinfo=UTC), 15)
    assert first.hour_of_day == 17 and not first.is_evening
    assert last.hour_of_day == 5 and last.is_morning


def test_the_score_window_is_read_through_its_index(tmp_path: Path) -> None:
    """Both halves of the query name the expression that the index holds."""
    path = tmp_path / "sessions.db"
    SessionStore(str(path))
    statements: list[str] = []
    with closing(sqlite3.connect(path)) as conn:
        conn.set_trace_callback(statements.append)
        assert (
            recent_scores(conn, "owner", 5, (300.0, 3600.0), datetime(2026, 3, 8, tzinfo=UTC)) == []
        )
        conn.set_trace_callback(None)
        plan = conn.execute(f"EXPLAIN QUERY PLAN {statements[0]}").fetchall()
    searches = [str(row[3]) for row in plan if "sessions" in str(row[3])]
    assert len(searches) == 2
    assert all("USING INDEX idx_session_owner_score_utc" in search for search in searches)
