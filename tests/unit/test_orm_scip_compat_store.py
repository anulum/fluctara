# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM SCIP Compat Store Tests
"""Store contract for :class:`ORMScipCompatStore`, on both backends.

Every test runs against the in-memory fallback (``db=None``) and a SQLite
session, so the two persistence paths cannot drift: patient CRUD and owner
scoping, the composite session key, protocol deltas, cohort/job records, the
hash-chained audit log, import provenance filtering, and the GDPR cascade's
delete-versus-retain split.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from fluctara.clinical.orm_scip_compat_store import (
    _CHAIN_GENESIS,
    ORMScipCompatStore,
    verify_audit_chain,
)
from fluctara.db.models import Base


@pytest.fixture(params=["memory", "db"])
def store(request: pytest.FixtureRequest) -> Iterator[ORMScipCompatStore]:
    if request.param == "memory":
        yield ORMScipCompatStore()
        return
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        yield ORMScipCompatStore(db=db)
    finally:
        db.close()


def _patient(pid: str, **extra: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "id": pid,
        "user_id": "owner",
        "biological_sex": "female",
        "created_at": "2026-07-16T10:00:00+00:00",
    }
    record.update(extra)
    return record


class TestPatients:
    def test_create_get_and_foreign_is_none(self, store: ORMScipCompatStore) -> None:
        store.create_patient("owner", _patient("p1"))
        loaded = store.get_patient("owner", "p1")
        assert loaded is not None and loaded["biological_sex"] == "female"
        assert store.get_patient("intruder", "p1") is None

    def test_update_merges_and_returns_post_state(self, store: ORMScipCompatStore) -> None:
        store.create_patient("owner", _patient("p1"))
        updated = store.update_patient("owner", "p1", {"height_cm": 170.0})
        assert updated is not None and updated["height_cm"] == 170.0
        reread = store.get_patient("owner", "p1")
        assert reread is not None and reread["height_cm"] == 170.0
        assert reread["biological_sex"] == "female"

    def test_update_absent_or_foreign_returns_none(self, store: ORMScipCompatStore) -> None:
        assert store.update_patient("owner", "ghost", {"x": 1}) is None
        store.create_patient("owner", _patient("p1"))
        assert store.update_patient("intruder", "p1", {"x": 1}) is None

    def test_owned_ids_in_creation_order_and_scoped(self, store: ORMScipCompatStore) -> None:
        store.create_patient("owner", _patient("pb", created_at="2026-07-16T09:00:00+00:00"))
        store.create_patient("owner", _patient("pa", created_at="2026-07-16T11:00:00+00:00"))
        store.create_patient("other", _patient("px"))
        assert store.owned_patient_ids("owner") == ["pb", "pa"]
        assert store.patient_count("owner") == 2
        assert set(store.patients_by_id("owner")) == {"pa", "pb"}


class TestSessions:
    def test_composite_key_isolates_accounts_same_sid(self, store: ORMScipCompatStore) -> None:
        store.record_session("owner", "s1", {"session_id": "s1", "patient_id": "p1", "v": "a"})
        store.record_session("other", "s1", {"session_id": "s1", "patient_id": "q1", "v": "b"})
        owner_sessions = store.sessions_for_owner("owner")
        assert [s["v"] for s in owner_sessions] == ["a"]
        assert [s["v"] for s in store.sessions_for_owner("other")] == ["b"]

    def test_same_account_rerecord_overwrites(self, store: ORMScipCompatStore) -> None:
        store.record_session("owner", "s1", {"session_id": "s1", "patient_id": "p1", "v": 1})
        store.record_session("owner", "s1", {"session_id": "s1", "patient_id": "p1", "v": 2})
        sessions = store.sessions_for_patient("owner", "p1")
        assert len(sessions) == 1 and sessions[0]["v"] == 2

    def test_for_patient_filters_and_orders(self, store: ORMScipCompatStore) -> None:
        store.record_session(
            "owner",
            "late",
            {"session_id": "late", "patient_id": "p1", "recorded_at": "2026-07-16T12:00:00"},
        )
        store.record_session(
            "owner",
            "early",
            {"session_id": "early", "patient_id": "p1", "recorded_at": "2026-07-16T08:00:00"},
        )
        store.record_session(
            "owner",
            "otherpat",
            {"session_id": "otherpat", "patient_id": "p2", "recorded_at": "2026-07-16T09:00:00"},
        )
        assert [s["session_id"] for s in store.sessions_for_patient("owner", "p1")] == [
            "early",
            "late",
        ]
        assert store.session_count("owner") == 3

    def test_protocol_deltas_skip_incomplete_readings(self, store: ORMScipCompatStore) -> None:
        store.record_session(
            "owner",
            "s1",
            {
                "session_id": "s1",
                "patient_id": "p1",
                "protocol_type": "alpha",
                "pre_session_r_global": 0.4,
                "post_session_r_global": 0.6,
            },
        )
        store.record_session(
            "owner",
            "s2",
            {"session_id": "s2", "patient_id": "p1", "protocol_type": "alpha"},
        )
        store.record_session(
            "owner",
            "s3",
            {
                "session_id": "s3",
                "patient_id": "p1",
                "protocol_type": "beta",
                "pre_session_r_global": 0.1,
                "post_session_r_global": 0.9,
            },
        )
        assert store.protocol_deltas("owner", "alpha") == [pytest.approx(0.2)]
        assert store.protocol_deltas("intruder", "alpha") == []


class TestOutcomesAndAdverseEvents:
    def test_outcomes_filtered_by_patient_and_members(self, store: ORMScipCompatStore) -> None:
        store.record_outcome("owner", {"outcome_id": "o1", "patient_id": "p1", "total_score": 5.0})
        store.record_outcome("owner", {"outcome_id": "o2", "patient_id": "p2", "total_score": 7.0})
        assert [o["outcome_id"] for o in store.outcomes_for_patient("owner", "p1")] == ["o1"]
        members = store.outcomes_for_members("owner", ["p1", "p2"])
        assert {o["outcome_id"] for o in members} == {"o1", "o2"}
        assert store.outcomes_for_members("intruder", ["p1", "p2"]) == []

    def test_adverse_events_for_patient(self, store: ORMScipCompatStore) -> None:
        store.record_adverse_event(
            "owner",
            {"ae_id": "a1", "patient_id": "p1", "event_type": "headache", "severity": "mild"},
        )
        events = store.adverse_events_for_patient("owner", "p1")
        assert [a["ae_id"] for a in events] == ["a1"]
        assert store.adverse_events_for_patient("owner", "p2") == []

    def test_an_adverse_event_severity_outside_the_vocabulary_stores_nothing(
        self, store: ORMScipCompatStore
    ) -> None:
        """A missing or unknown severity raises; the patient has no adverse event."""
        for entry in (
            {"ae_id": "a1", "patient_id": "p1"},
            {"ae_id": "a2", "patient_id": "p1", "severity": "MODERATE"},
        ):
            with pytest.raises(ValueError, match="urgent_help_suggested"):
                store.record_adverse_event("owner", entry)
        assert store.adverse_events_for_patient("owner", "p1") == []


class TestCohortsAndJobs:
    def test_cohort_round_trip_owner_scoped(self, store: ORMScipCompatStore) -> None:
        store.create_cohort("owner", {"cohort_id": "c1", "member_ids": ["p1"]})
        cohort = store.get_cohort("owner", "c1")
        assert cohort is not None and cohort["member_ids"] == ["p1"]
        assert store.get_cohort("intruder", "c1") is None

    def test_job_lifecycle_transition(self, store: ORMScipCompatStore) -> None:
        store.save_job("owner", {"job_id": "j1", "status": "completed"})
        moved = store.update_job("owner", "j1", {"status": "running"})
        assert moved is not None and moved["status"] == "running"
        reread = store.get_job("owner", "j1")
        assert reread is not None and reread["status"] == "running"
        assert store.update_job("owner", "ghost", {"status": "x"}) is None
        assert store.update_job("intruder", "j1", {"status": "x"}) is None


class TestAuditChain:
    def test_appends_link_and_verify(self, store: ORMScipCompatStore) -> None:
        store.append_audit("owner", "p1", "write", "2026-07-16T10:00:00+00:00")
        store.append_audit("owner", "p1", "read", "2026-07-16T10:01:00+00:00")
        entries = store.audit_entries("owner", "p1")
        assert [e["action"] for e in entries] == ["write", "read"]
        assert entries[0]["prev_hash"] == _CHAIN_GENESIS
        assert entries[1]["prev_hash"] == entries[0]["entry_hash"]
        intact, head = verify_audit_chain(entries)
        assert intact is True and head == entries[-1]["entry_hash"]

    def test_foreign_reader_sees_no_entries(self, store: ORMScipCompatStore) -> None:
        store.append_audit("owner", "p1", "write", "2026-07-16T10:00:00+00:00")
        assert store.audit_entries("intruder", "p1") == []

    def test_empty_log_is_intact_at_genesis(self, store: ORMScipCompatStore) -> None:
        assert store.audit_entries("owner", "p_none") == []
        assert verify_audit_chain([]) == (True, _CHAIN_GENESIS)


class TestVerifyAuditChain:
    def _chain(self) -> list[dict[str, Any]]:
        store = ORMScipCompatStore()
        store.append_audit("owner", "p1", "write", "t0")
        store.append_audit("owner", "p1", "read", "t1")
        return store.audit_entries("owner", "p1")

    def test_modified_field_breaks(self) -> None:
        entries = self._chain()
        entries[0]["action"] = "delete"
        assert verify_audit_chain(entries)[0] is False

    def test_reordered_entries_break(self) -> None:
        entries = self._chain()
        assert verify_audit_chain(list(reversed(entries)))[0] is False

    def test_missing_hash_fields_break_without_crashing(self) -> None:
        entries = self._chain()
        del entries[1]["entry_hash"]
        assert verify_audit_chain(entries)[0] is False

    def test_prefix_of_a_valid_chain_verifies(self) -> None:
        # Documented limitation: tail truncation is undetectable without an
        # external anchor — a prefix is itself a valid chain.
        entries = self._chain()
        assert verify_audit_chain(entries[:1])[0] is True


class TestImports:
    def test_provenance_filtered_by_patient_and_owner(self, store: ORMScipCompatStore) -> None:
        store.record_import(
            "owner",
            {"import_id": "i1", "patient_id": "P1", "imported_at": "2026-07-16T10:00:00"},
        )
        store.record_import(
            "owner",
            {"import_id": "i2", "patient_id": "P2", "imported_at": "2026-07-16T10:01:00"},
        )
        assert [i["import_id"] for i in store.imports_for_patient("owner", "P1")] == ["i1"]
        assert store.imports_for_patient("intruder", "P1") == []


class TestGDPRCascade:
    def test_removes_patient_sessions_outcomes_counts(self, store: ORMScipCompatStore) -> None:
        store.create_patient("owner", _patient("p1"))
        store.record_session("owner", "s1", {"session_id": "s1", "patient_id": "p1"})
        store.record_session("owner", "s2", {"session_id": "s2", "patient_id": "p1"})
        store.record_session("owner", "keep", {"session_id": "keep", "patient_id": "p2"})
        store.record_outcome("owner", {"outcome_id": "o1", "patient_id": "p1"})
        store.record_adverse_event("owner", {"ae_id": "a1", "patient_id": "p1", "severity": "mild"})

        assert store.delete_patient_cascade("owner", "p1") == (2, 1)
        assert store.get_patient("owner", "p1") is None
        assert store.sessions_for_patient("owner", "p1") == []
        assert store.outcomes_for_patient("owner", "p1") == []
        # Retained: the other patient's session and the adverse event.
        assert [s["session_id"] for s in store.sessions_for_owner("owner")] == ["keep"]
        assert len(store.adverse_events_for_patient("owner", "p1")) == 1

    def test_absent_or_foreign_returns_none(self, store: ORMScipCompatStore) -> None:
        assert store.delete_patient_cascade("owner", "ghost") is None
        store.create_patient("owner", _patient("p1"))
        assert store.delete_patient_cascade("intruder", "p1") is None
        assert store.get_patient("owner", "p1") is not None

    def test_counts_only_actual_removals(self, store: ORMScipCompatStore) -> None:
        # A listed record whose payload id diverges from its stored key (or
        # that a concurrent delete already removed) is skipped, not counted
        # and not crashed on — the reported counts are actual removals.
        store.create_patient("owner", _patient("p1"))
        store._store("session", "owner:sX", {"session_id": "sY", "patient_id": "p1"}, "owner")
        store._store("outcome", "oX", {"outcome_id": "oY", "patient_id": "p1"}, "owner")
        assert store.delete_patient_cascade("owner", "p1") == (0, 0)
