# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Sleep ORM Engine
"""Tests for the ORM-backed sleep store.

Covers the sleep-session lifecycle with stage updates and an explicitly unknown score, the
stop alias and session listing, circadian profiles with the recommendation
across all day phases, the lucid-dream session lifecycle with cue sending and
report capture, and the not-found returns across stage update, session end,
cue and dream stop. Each test runs against an owned real SQLite database, or
a specifically named disposable PostgreSQL database under explicit qualification.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session

from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base
from fluctara.sleep.orm_store import ORMSleepStore
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


@pytest.fixture
def store(tmp_path: Path) -> Iterator[ORMSleepStore]:
    """Own and close a disposable real SQLite session for each store workflow."""
    url = os.environ.get("FLUCTARA_SLEEP_TEST_DB_URL", sqlite_url_for_path(tmp_path / "sleep.db"))
    if url.startswith("postgresql"):
        assert (make_url(url).database or "").startswith("sleep_observation_"), (
            "Owned test DB required"
        )
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        yield ORMSleepStore(db)
    if url.startswith("postgresql"):
        Base.metadata.drop_all(engine)
    engine.dispose()


class TestORMSleepSessions:
    def test_session_lifecycle(self, store: ORMSleepStore) -> None:
        eng = store
        s = eng.start_sleep_session("n3")
        sid = s["session_id"]
        eng.update_stage(sid, "n3", 30.0)
        eng.update_stage(sid, "rem", 20.0)
        ended = eng.end_sleep_session(sid)
        assert must(ended)["sleep_score"] is None
        assert must(ended)["measurement_source"] == "user_report"
        assert eng.get_sleep_session(sid) is not None
        assert len(eng.list_sleep_sessions()) == 1

    def test_stop_alias(self, store: ORMSleepStore) -> None:
        """The stop spelling persists one completion timestamp without inventing measured sleep."""
        eng = store
        s = eng.start_sleep_session()
        stopped = eng.stop_sleep_session(s["session_id"])
        assert stopped is not None
        assert stopped["session_id"] == s["session_id"]
        assert stopped["ended_at"] is not None
        assert stopped["measurement_source"] == "user_report"
        assert stopped["sleep_score"] is None
        assert eng.get_sleep_session(s["session_id"]) == stopped
        assert eng.stop_sleep_session(s["session_id"]) == stopped

    def test_update_stage_other_stage(self, store: ORMSleepStore) -> None:
        # A non-deep, non-REM stage updates current_stage without the minute tallies.
        eng = store
        s = eng.start_sleep_session()
        result = eng.update_stage(s["session_id"], "n2", 15.0)
        assert must(result)["current_stage"] == "n2"

    def test_session_not_found(self, store: ORMSleepStore) -> None:
        eng = store
        assert eng.update_stage("bad", "n3") is None
        assert eng.end_sleep_session("bad") is None

    def test_owner_scoped_session_load(self, store: ORMSleepStore) -> None:
        # An owner-scoped session loads for its owner and folds a foreign owner
        # into the same None a missing id returns (foreign == missing).
        eng = store
        sid = eng.start_sleep_session("n3", owner="u1")["session_id"]
        assert eng.get_sleep_session(sid, owner="u1") is not None
        assert eng.get_sleep_session(sid, owner="stranger") is None


class TestORMSleepCircadian:
    def test_profile_and_recommendation(self, store: ORMSleepStore) -> None:
        eng = store
        eng.set_circadian_profile("u1", "early")
        assert eng.get_circadian_profile("u1") is not None
        rec = eng.get_circadian_recommendation("u1", 8)
        assert "protocol" in rec

    def test_recommendation_all_phases(self, store: ORMSleepStore) -> None:
        eng = store
        eng.set_circadian_profile("u1", "intermediate", "07:00", "23:00")
        for hour in (7, 12, 16, 21, 2):
            rec = eng.get_circadian_recommendation("u1", hour)
            assert "phase" in rec

    def test_recommendation_without_profile_does_not_save_defaults(
        self, store: ORMSleepStore
    ) -> None:
        # Default editorial inputs are ephemeral, not a recorded personal profile.
        rec = store.get_circadian_recommendation("nouser", 8)
        assert store.get_circadian_profile("nouser") is None
        assert "phase" in rec


class TestORMSleepDreams:
    def test_dream_lifecycle(self, store: ORMSleepStore) -> None:
        eng = store
        d = eng.start_dream_session("lucid_induction")
        sid = d["session_id"]
        assert eng.send_lucidity_cue(sid) is not None
        stopped = eng.stop_dream_session(sid, "flew over mountains")
        assert stopped is not None
        assert len(eng.list_dream_sessions()) == 1

    def test_dream_not_found(self, store: ORMSleepStore) -> None:
        eng = store
        assert eng.send_lucidity_cue("bad") is None
        assert eng.stop_dream_session("bad") is None


class TestORMSleepPerformance:
    """Stage updates persist on the live sleep-tracking path."""

    def test_stage_update_budget(self, store: ORMSleepStore) -> None:
        """300 updates keep their processor budget and write to the disk once each.

        The time of the disk is not judged, so the number of commits is counted instead.
        """
        eng = store
        s = eng.start_sleep_session()
        sid = s["session_id"]
        commits: list[int] = []

        def note_commit(_connection: object) -> None:
            """Keep the thread of each commit; another test may have left one that writes."""
            commits.append(threading.get_ident())

        event.listen(Engine, "commit", note_commit)
        try:
            start = time.thread_time()
            for i in range(300):
                eng.update_stage(sid, "n3", float(i % 90))
            elapsed = time.thread_time() - start
        finally:
            event.remove(Engine, "commit", note_commit)
        assert elapsed < perf_budget(6.0), f"sleep orm too slow: {elapsed:.3f}s"
        assert commits.count(threading.get_ident()) == 300


def _external_report(database_url: str, sid: str) -> None:
    """Commit a real report in a separate process, outside local lock stripes."""
    engine = create_engine(database_url)
    try:
        with Session(engine) as db:
            result = ORMSleepStore(db).update_stage(sid, "rem", 7, owner="owner")
            assert result is not None and result["total_rem_min"] == 7
    finally:
        engine.dispose()


def test_real_worker_compare_and_swap_preserves_the_winning_report(tmp_path: Path) -> None:
    """A second real process commits between another worker's read and CAS update.

    WAL permits a reader snapshot while the other process commits. The SQL event
    controls scheduling only; both writes use the public store against real SQL.
    """
    import multiprocessing

    from fluctara.sleep.observations import SleepRecordConflict

    database_url = os.environ.get(
        "FLUCTARA_SLEEP_TEST_DB_URL", sqlite_url_for_path(tmp_path / "workers.db")
    )
    if database_url.startswith("postgresql"):
        assert (make_url(database_url).database or "").startswith("sleep_observation_")
    engine = create_engine(database_url)
    if engine.dialect.name == "sqlite":
        with engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA journal_mode=WAL")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        sid = ORMSleepStore(db).start_sleep_session(owner="owner")["session_id"]
    scheduled = False

    def schedule_other_worker(
        connection: object,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        executemany: bool,
    ) -> None:
        """Schedule the competing public write after SQL has taken its read snapshot."""
        nonlocal scheduled
        if scheduled or not statement.startswith("SELECT"):
            return
        scheduled = True
        worker = multiprocessing.get_context("spawn").Process(
            target=_external_report, args=(database_url, sid)
        )
        worker.start()
        try:
            worker.join(timeout=120)
            assert worker.exitcode == 0
        finally:
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=120)

    event.listen(engine, "after_cursor_execute", schedule_other_worker)
    try:
        with Session(engine) as db, pytest.raises(SleepRecordConflict, match="concurrently"):
            ORMSleepStore(db).update_stage(sid, "n3", 30, owner="owner")
        event.remove(engine, "after_cursor_execute", schedule_other_worker)
        with Session(engine) as db:
            saved = ORMSleepStore(db).get_sleep_session(sid, owner="owner")
            assert saved is not None
            assert saved["total_rem_min"] == 7 and saved["total_deep_min"] == 0
            assert len(saved["stages_history"]) == 1
    finally:
        if database_url.startswith("postgresql"):
            Base.metadata.drop_all(engine)
        engine.dispose()


def test_store_restarts_preserves_snapshots_legacy_fields_and_limits(tmp_path: Path) -> None:
    """Reopened SQL restores opaque historical fields and immutable reported snapshots."""
    import json

    from fluctara.db.models import GenericStore
    from fluctara.sleep.observations import MAX_STAGE_RECORDS, SleepRecordConflict
    from fluctara.sleep.suite import SleepSuite

    url = sqlite_url_for_path(tmp_path / "restart.db")
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(
            GenericStore(
                engine="sleep",
                entity_type="sleep_session",
                entity_id="old",
                user_id="owner",
                data_json=json.dumps(
                    {
                        "session_id": "old",
                        "stages_history": [],
                        "sleep_score": 80,
                        "opaque": {"kept": 1},
                    }
                ),
            )
        )
        db.add(
            GenericStore(
                engine="sleep",
                entity_type="circadian_profile",
                entity_id="owner",
                user_id="owner",
                data_json=json.dumps({"opaque": {"kept": 2}}),
            )
        )
        db.add(
            GenericStore(
                engine="sleep",
                entity_type="dream_session",
                entity_id="full",
                user_id="owner",
                data_json=json.dumps({"session_id": "full", "cue_requests": MAX_STAGE_RECORDS}),
            )
        )
        db.commit()
        records = ORMSleepStore(db)
        changed = records.update_stage("old", "n3", 2, owner="owner")
        assert changed is not None and changed["measurement_source"] == "legacy_unknown"
        assert changed["stages_history"][0]["measurement_source"] == "user_report"
        assert records.set_circadian_profile("owner")["opaque"] == {"kept": 2}
        with pytest.raises(SleepRecordConflict, match="full"):
            records.send_lucidity_cue("full", owner="owner")
    engine.dispose()
    engine = create_engine(url)
    try:
        with Session(engine) as db:
            record = ORMSleepStore(db).get_sleep_session("old", owner="owner")
            assert record is not None and record["opaque"] == {"kept": 1}
            assert record["total_deep_min"] == 2 and record["sleep_score"] is None
            record["stages_history"].clear()
            fresh = ORMSleepStore(db).get_sleep_session("old", owner="owner")
            assert fresh is not None and len(fresh["stages_history"]) == 1
    finally:
        engine.dispose()
    suite = SleepSuite()
    assert suite.stop_sleep_session("missing") is None
    assert suite.stop_dream_session("missing") is None
    first = suite.start_sleep_session()
    second = suite.start_sleep_session()
    assert suite.list_sleep_sessions(1)[0]["session_id"] == second.session_id
    first.stages_history.append({"not": "stored"})
    assert must(suite.get_sleep_session(first.session_id))["stages_history"] == []
    suite.start_dream_session()
    last = suite.start_dream_session()
    assert suite.list_dream_sessions(1)[0]["session_id"] == last.session_id
    memory = ORMSleepStore()
    sid = memory.start_sleep_session(owner="owner")["session_id"]
    assert memory.update_stage(sid, "rem", owner="other") is None
    assert memory.update_stage("absent", "n3") is None
    assert memory.stop_sleep_session(sid, owner="owner") == memory.stop_sleep_session(
        sid, owner="owner"
    )
    assert memory.send_lucidity_cue("absent") is None
    assert memory.stop_dream_session("absent") is None


@pytest.mark.parametrize("stage", ["awake", "n1", "n2", "n3", "rem"])
@pytest.mark.parametrize(
    "protocol", ["lucid_induction", "dream_recall", "nightmare_relief", "creative_incubation"]
)
def test_direct_facade_and_real_sql_have_the_same_report_contract(
    store: ORMSleepStore, stage: str, protocol: str
) -> None:
    """Actual independent public facades agree for every accepted stage and journal intent."""
    from dataclasses import asdict

    from fluctara.sleep.suite import SleepSuite

    direct = SleepSuite()
    sql_sleep = store.start_sleep_session(stage)
    direct_sleep = direct.start_sleep_session(stage)
    sql_report = must(store.update_stage(sql_sleep["session_id"], stage, 12.5))
    direct_report = must(direct.update_stage(direct_sleep.session_id, stage, 12.5))
    for field in [
        "measurement_source",
        "sleep_score",
        "stage",
        "frequency_source",
        "recommended_frequency",
        "total_deep_min",
        "total_rem_min",
    ]:
        assert sql_report[field] == direct_report[field]
    sql_end = must(store.stop_sleep_session(sql_sleep["session_id"]))
    memory_end = asdict(must(direct.stop_sleep_session(direct_sleep.session_id)))
    assert sql_end["sleep_score"] is None and memory_end["sleep_score"] is None
    sql_dream = store.start_dream_session(protocol)
    memory_dream = direct.start_dream_session(protocol)
    sql_cue = must(store.send_lucidity_cue(sql_dream["session_id"]))
    memory_cue = must(direct.send_lucidity_cue(memory_dream.session_id))
    assert {k: v for k, v in sql_cue.items() if k != "session_id"} == {
        k: v for k, v in memory_cue.items() if k != "session_id"
    }
    sql_end = must(store.stop_dream_session(sql_dream["session_id"], "reported lake"))
    memory_end = asdict(must(direct.stop_dream_session(memory_dream.session_id, "reported lake")))
    for field in [
        "dream_report",
        "rem_detected",
        "cue_requests",
        "lucidity_cues_sent",
        "output_emitted",
        "frequency_source",
        "measurement_source",
    ]:
        assert sql_end[field] == memory_end[field]
    sql_profile = store.set_circadian_profile("parity", "evening", "22:30", "07:15")
    memory_profile = asdict(direct.set_circadian_profile("parity", "evening", "22:30", "07:15"))
    assert sql_profile == memory_profile
    for hour in [0, 7, 12, 22, 23]:
        assert store.get_circadian_recommendation(
            "parity", hour
        ) == direct.get_circadian_recommendation("parity", hour)


def test_reused_sql_session_reads_committed_records_with_retained_orm_rows(tmp_path: Path) -> None:
    """A real expire_on_commit=False session cannot return its retained old ORM payload."""
    from sqlalchemy import select

    from fluctara.db.models import GenericStore

    engine = create_engine(sqlite_url_for_path(tmp_path / "retained.db"))
    Base.metadata.create_all(engine)
    try:
        with Session(engine, expire_on_commit=False) as db:
            records = ORMSleepStore(db)
            sid = records.start_sleep_session()["session_id"]
            held_sleep = db.scalars(select(GenericStore).where(GenericStore.entity_id == sid)).one()
            old_sleep_bytes = held_sleep.data_json
            records.update_stage(sid, "n3", 12.5)
            assert records.list_sleep_sessions()[0]["total_deep_min"] == 12.5
            saved = records.get_sleep_session(sid)
            assert saved is not None and saved["total_deep_min"] == 12.5
            assert held_sleep.data_json != old_sleep_bytes
            records.set_circadian_profile("retained", wake_time="07:00")
            held_profile = db.scalars(
                select(GenericStore).where(GenericStore.entity_id == "retained")
            ).one()
            old_profile_bytes = held_profile.data_json
            records.set_circadian_profile("retained", wake_time="08:30")
            profile = records.get_circadian_profile("retained")
            assert profile is not None and profile["wake_time"] == "08:30"
            assert held_profile.data_json != old_profile_bytes
            did = records.start_dream_session()["session_id"]
            held_dream = db.scalars(select(GenericStore).where(GenericStore.entity_id == did)).one()
            old_dream_bytes = held_dream.data_json
            records.send_lucidity_cue(did)
            assert records.list_dream_sessions()[0]["cue_requests"] == 1
            assert held_dream.data_json != old_dream_bytes
    finally:
        engine.dispose()
