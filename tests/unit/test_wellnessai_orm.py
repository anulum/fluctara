# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test WellnessAI ORM
"""Unit tests for the persistent ORMWellnessAIEngine.

Relocated from the dissolved test_orm_batch5.py bucket (the only cover of this ORM
engine — there was no test_wellnessai_orm.py) and extended to cover get_record and
delete_recommendation.
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base
from fluctara.wellnessai.orm_engine import ORMWellnessAIEngine


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_wellnessai_record():
    eng = ORMWellnessAIEngine(db=_db())
    r = eng.create_record("u1", "stress", 0.7, notes="Work deadline")
    assert r["value"] == 0.7
    records = eng.list_records("u1")
    assert len(records) == 1


def test_wellnessai_recommendation():
    eng = ORMWellnessAIEngine(db=_db())
    rec = eng.create_recommendation("u1", "Try breathing exercises")
    assert rec["title"] == "Try breathing exercises"
    recs = eng.list_recommendations("u1")
    assert len(recs) == 1


def test_wellnessai_get_record_and_delete_recommendation():
    eng = ORMWellnessAIEngine(db=_db())
    r = eng.create_record("u1", "mood", 0.8)
    rid = r.get("record_id") or r.get("id")
    assert eng.get_record(rid) is not None
    assert eng.get_record("no-such-record") is None
    rec = eng.create_recommendation("u1", "Hydrate")
    recid = rec.get("recommendation_id") or rec.get("id")
    assert eng.delete_recommendation(recid) is True
    assert eng.delete_recommendation(recid) is False
