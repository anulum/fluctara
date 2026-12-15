# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test DataCollection ORM Engine
"""Tests for the ORM-backed data collection store.

Covers consent recording and revocation (by id and by purpose, including the
no-match path), consent listing and the has-consent check, data point storage
and deletion, session outcomes, self-report submission, the user-data export
bundle, the delete-user-data acknowledgement, and the not-found return on
revoking an unknown consent. Each test runs against a fresh in-memory SQLite
database via the PersistentEngineMixin.
"""

from __future__ import annotations

import time

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.datacollection.orm_store import ORMDataCollectionStore
from fluctara.db.models import Base
from tests.orm_session_support import owned_session
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return owned_session(engine)


def _engine() -> ORMDataCollectionStore:
    return ORMDataCollectionStore(db=_db())


class TestORMDataCollectionConsent:
    def test_record_revoke_and_list(self) -> None:
        eng = _engine()
        c = eng.record_consent("u1", "s1", scope="partial")
        assert c["scope"] == "partial"
        # Foreign user cannot revoke another user's consent when owner-scoped.
        assert eng.revoke_consent(c["consent_id"], user_id="u2") is None
        revoked = eng.revoke_consent(c["consent_id"], user_id="u1")
        assert must(revoked)["granted"] is False
        assert len(eng.list_consents(user_id="u1")) == 1
        c2 = eng.record_consent("u1", "s2")
        assert must(eng.revoke_consent(c2["consent_id"]))["granted"] is False

    def test_grant_and_revoke_by_purpose(self) -> None:
        eng = _engine()
        eng.grant_consent("u1", "research", ip_address="1.2.3.4")
        eng.grant_consent("u1", "research", ip_address="1.2.3.5")
        eng.grant_consent("u1", "analytics")
        assert eng.has_consent("u1", "research") is True
        assert eng.revoke_consent_by_purpose("u1", "research") is True
        assert eng.has_consent("u1", "research") is False
        # A revocation leaves other purposes alone, and a second one finds nothing active.
        assert eng.has_consent("u1", "analytics") is True
        assert eng.revoke_consent_by_purpose("u1", "research") is False
        assert len(eng.get_consents("u1")) == 3

    def test_revoke_by_purpose_no_match(self) -> None:
        eng = _engine()
        eng.grant_consent("u1", "research")
        assert eng.revoke_consent_by_purpose("u1", "marketing") is False

    def test_revoke_consent_not_found(self) -> None:
        assert _engine().revoke_consent("bad") is None


class TestORMDataCollectionData:
    def test_data_points(self) -> None:
        eng = _engine()
        dp = eng.store_data_point("u1", "hr", 72.0, tags={"context": "rest"})
        assert dp["metric"] == "hr"
        assert len(eng.list_data_points("u1")) == 1
        assert eng.delete_data_point(dp["data_point_id"], user_id="u2") is False
        assert eng.delete_data_point(dp["data_point_id"], user_id="u1") is True
        assert len(eng.list_data_points("u1")) == 0
        dp2 = eng.store_data_point("u1", "hr", 70.0)
        assert eng.delete_data_point(dp2["data_point_id"]) is True

    def test_outcomes_and_reports(self) -> None:
        eng = _engine()
        out = eng.record_outcome("u1", "s1", "p1", 5.0, 8.0, {"hr": 72})
        assert out["post_score"] == 8.0
        assert len(eng.get_outcomes("u1")) == 1
        rep = eng.submit_report("u1", "s1", 7, 3, 5, 8, 2, "felt good")
        assert rep["mood"] == 7
        assert len(eng.get_reports("u1")) == 1

    def test_export_and_delete(self) -> None:
        eng = _engine()
        eng.grant_consent("u1", "research")
        eng.record_outcome("u1", "s1", "p1", 5.0, 8.0, {})
        eng.submit_report("u1", "s1", 7, 3, 5, 8, 2, "u1")
        eng.store_data_point("u1", "hr", 68.0)
        eng.grant_consent("u2", "research")
        eng.store_data_point("u2", "hr", 75.0)
        bundle = eng.export_user_data("u1", fmt="csv")
        assert bundle["format"] == "csv"
        assert len(bundle["consents"]) == 1
        assert len(bundle["outcomes"]) == 1
        assert len(bundle["reports"]) == 1
        assert len(bundle["data_points"]) == 1
        assert eng.delete_user_data("u1") == {"deleted": True, "user_id": "u1"}
        erased = eng.export_user_data("u1")
        assert erased["consents"] == []
        assert erased["outcomes"] == []
        assert erased["reports"] == []
        assert erased["data_points"] == []
        # u2's data is unaffected by u1's erasure.
        u2_bundle = eng.export_user_data("u2")
        assert len(u2_bundle["consents"]) == 1
        assert len(u2_bundle["data_points"]) == 1


class TestORMDataCollectionPerformance:
    """Data point storage persists on the telemetry-ingest path."""

    def test_store_budget(self) -> None:
        """400 writes and one listing stay within the calling thread's CPU budget.

        The budget is measured as this thread's CPU time, not wall-clock time: in a
        long single-process suite, another thread holding the GIL stretches the
        wall clock by tens of times while the store's own work is unchanged. The
        in-memory store does no I/O, so its whole cost is CPU on this thread.
        """
        eng = _engine()
        start = time.thread_time()
        for i in range(400):
            eng.store_data_point("u1", "hr", 60.0 + i % 40)
        eng.list_data_points("u1", limit=100)
        elapsed = time.thread_time() - start
        assert elapsed < perf_budget(6.0), f"datacollection orm too slow: {elapsed:.3f}s"
