# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Outcome Tracker

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from fluctara.clinical.outcomes import OutcomeTracker


def _tracker() -> Any:
    return OutcomeTracker(":memory:")


def test_record_outcome() -> None:
    t = _tracker()
    o = t.record(protocol_id="instant_calm", duration_s=600.0, evs_grade="B", evs_avg=65.0)
    assert o.protocol_id == "instant_calm"
    assert o.evs_grade == "B"


def test_get_by_session_id() -> None:
    t = _tracker()
    o = t.record(protocol_id="instant_calm", duration_s=300.0)
    found = t.get(o.session_id)
    assert found is not None
    assert found.session_id == o.session_id


def test_list_recent_ordered() -> None:
    t = _tracker()
    t.record(protocol_id="a", duration_s=100.0)
    t.record(protocol_id="b", duration_s=200.0)
    recent = t.list_recent(10)
    assert len(recent) == 2
    assert recent[0].protocol_id == "b"


def test_compliance_summary() -> None:
    t = _tracker()
    t.record(protocol_id="a", duration_s=600.0, evs_grade="A", evs_avg=80.0)
    t.record(protocol_id="b", duration_s=400.0, evs_grade="B", evs_avg=60.0)
    summary = t.compliance_summary()
    assert summary["total_sessions"] == 2
    assert summary["avg_evs"] == 70.0
    assert summary["grade_distribution"]["A"] == 1
    assert summary["grade_distribution"]["B"] == 1


def test_grade_distribution() -> None:
    t = _tracker()
    for g in ["A", "A", "B", "C"]:
        t.record(protocol_id="x", duration_s=100.0, evs_grade=g)
    dist = t.compliance_summary()["grade_distribution"]
    assert dist["A"] == 2
    assert dist["B"] == 1


def test_empty_tracker_defaults() -> None:
    t = _tracker()
    summary = t.compliance_summary()
    assert summary["total_sessions"] == 0
    assert summary["avg_evs"] == 0.0


class TestOwnerScoping:
    """The owner opt-in confines reads to one user while unscoped callers see all."""

    def test_record_binds_owner_and_get_is_scoped(self) -> None:
        t = _tracker()
        o = t.record(protocol_id="p", duration_s=100.0, user_id="alice")
        # The owner (or an unscoped internal caller) sees it; another user does not.
        assert t.get(o.session_id, user_id="alice") is not None
        assert t.get(o.session_id, user_id="bob") is None
        assert t.get(o.session_id) is not None

    def test_list_recent_is_scoped(self) -> None:
        t = _tracker()
        t.record(protocol_id="a", duration_s=100.0, user_id="alice")
        t.record(protocol_id="b", duration_s=200.0, user_id="bob")
        assert len(t.list_recent(user_id="alice")) == 1
        assert len(t.list_recent(user_id="bob")) == 1
        # Unscoped callers (recommender, research export) still see everything.
        assert len(t.list_recent()) == 2

    def test_compliance_summary_is_scoped(self) -> None:
        t = _tracker()
        t.record(protocol_id="a", duration_s=600.0, evs_grade="A", evs_avg=80.0, user_id="alice")
        t.record(protocol_id="b", duration_s=400.0, evs_grade="B", evs_avg=60.0, user_id="bob")
        assert t.compliance_summary(user_id="alice")["total_sessions"] == 1
        assert t.compliance_summary(user_id="alice")["avg_evs"] == 80.0
        assert t.compliance_summary()["total_sessions"] == 2


class TestLegacyMigration:
    """A pre-ownership table gains the user_id column; legacy rows fail closed."""

    def test_migration_adds_user_id_and_legacy_rows_are_invisible(self, tmp_path: Path) -> None:
        db = tmp_path / "legacy.db"
        conn = sqlite3.connect(str(db))
        conn.execute(
            "CREATE TABLE outcomes ("
            "session_id TEXT PRIMARY KEY, protocol_id TEXT NOT NULL, duration_s REAL NOT NULL, "
            "evs_grade TEXT, evs_avg REAL DEFAULT 0.0, evs_peak REAL DEFAULT 0.0, "
            "band_powers_json TEXT DEFAULT '{}', hrv_json TEXT, "
            "adaptation_count INTEGER DEFAULT 0, timestamp TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO outcomes (session_id, protocol_id, duration_s, evs_grade, timestamp) "
            "VALUES ('legacy1', 'p', 100.0, 'C', '2020-01-01T00:00:00+00:00')"
        )
        conn.commit()
        conn.close()

        tracker = OutcomeTracker(db)
        # The migration added the column; the legacy row has a NULL owner, so it is
        # matched by no authenticated caller (fails closed) but stays visible unscoped.
        assert tracker.get("legacy1", user_id="alice") is None
        assert tracker.list_recent(user_id="alice") == []
        assert tracker.get("legacy1") is not None
        assert len(tracker.list_recent()) == 1
        tracker.close()


def test_a_closed_shared_tracker_is_replaced_for_the_next_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Closing the clinical singleton must not leave intelligence writing to that connection."""
    import fluctara.api.v1.clinical as clinical_mod
    import fluctara.api.v1.intelligence as intelligence_mod
    from fluctara.api.v1.clinical import reset_outcome_tracker

    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setattr(clinical_mod, "_tracker", None)
    monkeypatch.setattr(intelligence_mod, "_tracker", None)
    shared = OutcomeTracker(tmp_path / "outcomes.db")
    shared.record(protocol_id="shared", duration_s=1.0, user_id="subject")
    clinical_mod._tracker = shared
    intelligence_mod._tracker = shared

    reset_outcome_tracker()

    assert shared.is_closed()
    assert clinical_mod._tracker is None
    fresh = intelligence_mod._lazy_tracker()
    assert fresh is not shared
    recorded = fresh.record(protocol_id="reopened", duration_s=1.0, user_id="subject")
    assert recorded.protocol_id == "reopened"
    with pytest.raises(sqlite3.ProgrammingError):
        shared.record(protocol_id="closed", duration_s=1.0)
    fresh.close()


def test_a_closed_memory_tracker_with_no_file_stays_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Erasure must not create outcomes.db just because a closed in-memory store is installed."""
    import fluctara.api.v1.clinical as clinical_mod
    from fluctara.api.v1.clinical import existing_outcome_tracker

    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setattr(clinical_mod, "_tracker", None)
    memory = OutcomeTracker(":memory:")
    clinical_mod._tracker = memory
    memory.close()

    assert existing_outcome_tracker() is None
    assert not (tmp_path / "outcomes.db").is_file()
