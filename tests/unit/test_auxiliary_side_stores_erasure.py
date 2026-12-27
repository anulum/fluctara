# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Auxiliary Rights Component: Outcome and ARSIS Side Stores
"""``CMP-AUXILIARY`` exports and erases the outcome and ARSIS side databases.

Account erasure used to reach neither ``outcomes.db`` (the outcome rows kept protocol,
duration and time after the readings were reset) nor ``arsis_profiles.db``. The adapter is
driven here over real SQLite files through the stores' public methods. The getters that
answer "no store yet" are checked in a fresh interpreter and, after the public resets, in
this one; neither creates a database.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.api.v1.clinical import existing_outcome_tracker, reset_outcome_tracker
from fluctara.clinical.outcomes import OutcomeTracker
from fluctara.db.sessions import SessionStore
from fluctara.intelligence.arsis import ARSISService, existing_arsis_service, reset_arsis_service
from fluctara.privacy.adapters import AuxiliaryStoreRightsAdapter
from fluctara.privacy.registry import COMPONENT_BY_ID, MANIFEST_VERSION
from fluctara.privacy.rights import ComponentStatus, RightsOperation


def test_the_component_names_both_side_stores() -> None:
    """The manifest lists the outcome and ARSIS families under ``CMP-AUXILIARY`` since ``.3``."""
    families = COMPONENT_BY_ID["CMP-AUXILIARY"].families
    assert {"clinical_session_outcomes", "arsis_profiles"} <= set(families)
    assert tuple(int(part) for part in re.split(r"[-.]", MANIFEST_VERSION)) >= (2026, 11, 24, 3)


def test_the_adapter_exports_and_erases_only_the_subjects_side_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Access lists the subject's outcomes and profile; erasure removes them from disk only."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    sessions = SessionStore(tmp_path / "sessions.db")
    tracker = OutcomeTracker(tmp_path / "outcomes.db")
    arsis = ARSISService()
    try:
        tracker.record(protocol_id="calm", duration_s=600.0, user_id="subject-a")
        tracker.record(protocol_id="focus", duration_s=300.0, user_id="subject-a")
        tracker.record(protocol_id="calm", duration_s=900.0, user_id="subject-b")
        for subject, goal in (("subject-a", "focus"), ("subject-b", "relax")):
            arsis.update_preferences(
                user_id=subject,
                preferred_goals=[goal],
                circadian_preferences=None,
                sensitivity_profile=None,
            )
        adapter = AuxiliaryStoreRightsAdapter(lambda: sessions, lambda: tracker, lambda: arsis)

        exported = adapter.process(RightsOperation.ACCESS, "subject-a", "job-a")
        assert exported.status == ComponentStatus.COMPLETED
        assert exported.record_count == 3
        rows = exported.artifact
        assert isinstance(rows, list)
        outcomes = [
            row["clinical_session_outcome"] for row in rows if "clinical_session_outcome" in row
        ]
        assert [o["protocol_id"] for o in outcomes] == ["calm", "focus"]
        assert all(o["legacy_arsis_annotation"] is False for o in outcomes)
        profiles = [row["arsis_profile"] for row in rows if "arsis_profile" in row]
        assert [p["user_id"] for p in profiles] == ["subject-a"]
        assert "subject-b" not in str(rows)

        erased = adapter.process(RightsOperation.ERASURE, "subject-a", "job-b")
        assert (erased.status, erased.action_code, erased.record_count) == (
            ComponentStatus.COMPLETED,
            "auxiliary.erased",
            3,
        )
        assert tracker.list_recent(user_id="subject-a") == []
        assert arsis.export_user("subject-a") is None
        assert [o.protocol_id for o in tracker.list_recent(user_id="subject-b")] == ["calm"]
        assert arsis.export_user("subject-b") is not None
        assert adapter.process(RightsOperation.ERASURE, "subject-a", "job-c").record_count == 0

        reopened = OutcomeTracker(tmp_path / "outcomes.db")
        try:
            assert reopened.export_subject("subject-a") == []
            assert len(reopened.export_subject("subject-b")) == 1
        finally:
            reopened.close()
    finally:
        tracker.close()
        arsis.close()
        sessions.close()


def test_an_adapter_without_side_store_getters_keeps_its_session_scope(tmp_path: Path) -> None:
    """Without side stores, the adapter exports and erases only sessions, as before."""
    sessions = SessionStore(tmp_path / "sessions.db")
    try:
        sessions.create(protocol_id="calm", user_id="subject-a")
        adapter = AuxiliaryStoreRightsAdapter(lambda: sessions, lambda: None, lambda: None)
        exported = adapter.process(RightsOperation.ACCESS, "subject-a", "job-a")
        assert exported.record_count == 1
        assert all("session" in row for row in exported.artifact or [])
        erased = adapter.process(RightsOperation.ERASURE, "subject-a", "job-b")
        assert erased.record_count == 1
        assert sessions.list_recent_for_user("subject-a", limit=10) == []
    finally:
        sessions.close()


def test_a_subject_without_side_rows_exports_nothing_from_live_stores(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Live stores that hold nothing for the subject add no rows and count nothing."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    sessions = SessionStore(tmp_path / "sessions.db")
    tracker = OutcomeTracker(tmp_path / "outcomes.db")
    arsis = ARSISService()
    try:
        tracker.record(protocol_id="calm", duration_s=60.0, user_id="someone-else")
        adapter = AuxiliaryStoreRightsAdapter(lambda: sessions, lambda: tracker, lambda: arsis)
        exported = adapter.process(RightsOperation.ACCESS, "subject-c", "job-a")
        assert (exported.status, exported.record_count, exported.artifact) == (
            ComponentStatus.COMPLETED,
            0,
            [],
        )
    finally:
        tracker.close()
        arsis.close()
        sessions.close()


def test_no_side_store_is_created_when_none_was_used(tmp_path: Path) -> None:
    """In a process that never used either store, both getters answer ``None``, creating nothing."""
    script = (
        "from fluctara.api.v1.clinical import existing_outcome_tracker; "
        "from fluctara.intelligence.arsis import existing_arsis_service; "
        "print(existing_outcome_tracker() is None, existing_arsis_service() is None)"
    )
    env = {**os.environ, "FLUCTARA_DB_PATH": str(tmp_path / "app.db")}
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=300, env=env
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "True True"
    assert not (tmp_path / "outcomes.db").exists()
    assert not (tmp_path / "arsis_profiles.db").exists()


def test_the_getters_open_a_store_that_already_exists(tmp_path: Path) -> None:
    """When the files exist, a fresh process gets stores that hold the earlier rows."""
    seed = OutcomeTracker(tmp_path / "outcomes.db")
    seed.record(protocol_id="calm", duration_s=60.0, user_id="subject-a")
    seed.close()
    script = (
        "from fluctara.api.v1.clinical import existing_outcome_tracker; "
        "t = existing_outcome_tracker(); print(len(t.export_subject('subject-a')))"
    )
    env = {**os.environ, "FLUCTARA_DB_PATH": str(tmp_path / "app.db")}
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=300, env=env
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "1"


@pytest.fixture
def fresh_side_stores(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """No live tracker or ARSIS service, and an empty data directory; restored afterwards."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    reset_outcome_tracker()
    reset_arsis_service()
    try:
        yield tmp_path
    finally:
        reset_outcome_tracker()
        reset_arsis_service()


def test_the_getters_answer_none_in_process_and_create_nothing(fresh_side_stores: Path) -> None:
    """Before either store exists, both getters answer ``None`` here too, creating no file."""
    assert existing_outcome_tracker() is None
    assert existing_arsis_service() is None
    assert not (fresh_side_stores / "outcomes.db").exists()
    assert not (fresh_side_stores / "arsis_profiles.db").exists()


def test_legacy_arsis_annotations_are_exported_and_erased_with_the_outcomes(tmp_path: Path) -> None:
    """An outcome linked to a pre-upgrade ARSIS profile is exported as such and erased with it."""
    tracker = OutcomeTracker(tmp_path / "outcomes.db")
    linked = tracker.record("old", 60.0, user_id="owner")
    tracker.record("supplied", 30.0, user_id="owner")
    tracker.close()
    history = [{"session_id": linked.session_id, "protocol": "old", "duration_minutes": 1}]
    with closing(sqlite3.connect(tmp_path / "arsis_profiles.db")) as profiles, profiles:
        profiles.execute("CREATE TABLE arsis_profiles(user_id TEXT, profile_json TEXT)")
        profiles.execute(
            "INSERT INTO arsis_profiles VALUES (?, ?)",
            ("owner", json.dumps({"session_history": history, "outcomes": []})),
        )
    tracker = OutcomeTracker(tmp_path / "outcomes.db")
    try:
        flags = {
            row["protocol_id"]: row["legacy_arsis_annotation"]
            for row in tracker.export_subject("owner")
        }
        assert flags == {"old": True, "supplied": False}
        # Two outcome rows and the one annotation row.
        assert tracker.erase_subject("owner") == 3
        assert tracker.export_subject("owner") == []
    finally:
        tracker.close()
    with closing(sqlite3.connect(tmp_path / "outcomes.db")) as conn, conn:
        assert conn.execute("SELECT COUNT(*) FROM arsis_synthetic_outcomes").fetchone()[0] == 0
