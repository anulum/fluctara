# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Clinical Core Compat Store Unit Tests
"""Unit tests for :class:`ORMClinicalCoreCompatStore`.

Exercise the ``db=None`` in-memory fallback: the composite ``(user_id,
study_id)`` keying, owner scoping for studies and consents, and the audit write
reduced to a no-op when no database session is bound. The sealed DB path is
covered end-to-end by the clinical-core compat integration suites.
"""

from __future__ import annotations

from fluctara.clinical.orm_core_compat_store import ORMClinicalCoreCompatStore, _composite_id
from tests.unit._optional import must


def test_composite_id_is_injective_across_owners() -> None:
    # Two owners' identical study id map to distinct composite ids.
    assert _composite_id("alice", "S1") != _composite_id("bob", "S1")
    assert _composite_id("alice", "S1") == "alice:S1"


class TestStudies:
    def test_round_trip_and_owner_scoping(self) -> None:
        store = ORMClinicalCoreCompatStore(db=None)
        assert store.get_study("alice", "S1") is None
        store.save_study("alice", "S1", {"study_id": "S1", "title": "T"})
        assert must(store.get_study("alice", "S1"))["title"] == "T"
        # A different owner's identical study id is a distinct, absent record.
        assert store.get_study("bob", "S1") is None
        # Bob may register the same id independently.
        store.save_study("bob", "S1", {"study_id": "S1", "title": "B"})
        assert must(store.get_study("bob", "S1"))["title"] == "B"
        assert must(store.get_study("alice", "S1"))["title"] == "T"


class TestConsents:
    def test_round_trip_and_owner_scoping(self) -> None:
        store = ORMClinicalCoreCompatStore(db=None)
        assert store.get_consent("alice", "S1") is None
        store.save_consent("alice", "S1", {"consent_id": "c1", "withdrawn": False})
        assert must(store.get_consent("alice", "S1"))["consent_id"] == "c1"
        assert store.get_consent("bob", "S1") is None


class TestAuditNoop:
    def test_record_audit_is_a_noop_without_a_db(self) -> None:
        store = ORMClinicalCoreCompatStore(db=None)
        # The skipped write must not raise.
        store.record_audit("clinicalcore.study.create", "alice", "clinical_study", "S1")
