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
from sqlalchemy.orm import Session, sessionmaker

from fluctara.datacollection.orm_store import ORMDataCollectionStore
from fluctara.db.models import Base
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _engine() -> ORMDataCollectionStore:
    return ORMDataCollectionStore(db=_db())


class TestORMDataCollectionConsent:
    def test_record_revoke_and_list(self) -> None:
        eng = _engine()
        c = eng.record_consent("u1", "s1", scope="partial")
        assert c["scope"] == "partial"
        revoked = eng.revoke_consent(c["consent_id"])
        assert must(revoked)["granted"] is False
        assert len(eng.list_consents(user_id="u1")) == 1

    def test_grant_and_revoke_by_purpose(self) -> None:
        eng = _engine()
        eng.grant_consent("u1", "research", ip_address="1.2.3.4")
        assert eng.has_consent("u1", "research") is True
        assert eng.revoke_consent_by_purpose("u1", "research") is True
        assert eng.has_consent("u1", "research") is False
        assert len(eng.get_consents("u1")) == 1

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
        assert eng.delete_data_point(dp["data_point_id"]) is True
        assert len(eng.list_data_points("u1")) == 0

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
        bundle = eng.export_user_data("u1", fmt="csv")
        assert bundle["format"] == "csv"
        assert len(bundle["consents"]) == 1
        assert len(bundle["outcomes"]) == 1
        assert eng.delete_user_data("u1")["deleted"] is True


class TestORMDataCollectionPerformance:
    """Data point storage persists on the telemetry-ingest path."""

    def test_store_budget(self) -> None:
        eng = _engine()
        start = time.perf_counter()
        for i in range(400):
            eng.store_data_point("u1", "hr", 60.0 + i % 40)
        eng.list_data_points("u1", limit=100)
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"datacollection orm too slow: {elapsed:.3f}s"
