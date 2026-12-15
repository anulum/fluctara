# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Research ORM Engine
"""Tests for the ORM-backed research store.

Covers study creation and status advancement, participant enrolment and
withdrawal, protocols, institution and researcher registration with the
institution filter, IRB records, adverse events, datapoints with the
study/metric filters, study statistics and export, publications with the
study filter, templates, the dashboard, and the not-found returns. Each test
runs against a fresh in-memory SQLite database via the PersistentEngineMixin.
"""

from __future__ import annotations

import time

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.db.models import Base
from fluctara.research.orm_store import ORMResearchStore
from tests.orm_session_support import owned_session
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return owned_session(engine)


def _engine() -> ORMResearchStore:
    return ORMResearchStore(db=_db())


class TestORMResearchStudies:
    def test_study_lifecycle(self) -> None:
        eng = _engine()
        s = eng.create_study("Test", "Desc", "u1")
        sid = s["study_id"]
        assert s["status"] == "draft"
        assert must(eng.get_study(sid))["title"] == "Test"
        assert len(eng.list_studies()) == 1
        assert must(eng.advance_status(sid, "active"))["status"] == "active"
        dash = eng.get_dashboard()
        assert dash["total_studies"] == 1

    def test_participants(self) -> None:
        eng = _engine()
        s = eng.create_study("S", owner_id="u1")
        part = eng.add_participant(s["study_id"], "u2", role="control")
        assert part["role"] == "control"
        assert len(eng.list_participants()) == 1
        assert must(eng.withdraw_participant(part["participant_id"]))["status"] == "withdrawn"

    def test_protocols(self) -> None:
        eng = _engine()
        s = eng.create_study("S")
        proto = eng.create_protocol(s["study_id"], "P1", {"hz": 10})
        assert must(eng.get_protocol(proto["protocol_id"]))["name"] == "P1"


class TestORMResearchInstitutions:
    def test_institutions_and_researchers(self) -> None:
        eng = _engine()
        inst = eng.register_institution("MIT", "US", irb_name="MIT IRB")
        iid = inst["institution_id"]
        assert len(eng.list_institutions()) == 1
        eng.register_researcher("Dr A", "a@b.com", iid, orcid="0000")
        eng.register_researcher("Dr B", "b@b.com", "other")
        assert len(eng.list_researchers()) == 2
        assert len(eng.list_researchers(institution_id=iid)) == 1


class TestORMResearchData:
    def test_irb_and_adverse_events(self) -> None:
        eng = _engine()
        s = eng.create_study("S")
        irb = eng.set_irb(s["study_id"], "IRB-001", "2026-01-01")
        assert irb["protocol_number"] == "IRB-001"
        ae = eng.record_adverse_event("p1", "headache", "mild")
        assert ae["severity"] == "mild"

    def test_an_adverse_event_severity_outside_the_vocabulary_stores_nothing(self) -> None:
        """An unknown severity raises before anything is stored for the study."""
        eng = _engine()
        sid = eng.create_study("S")["study_id"]
        with pytest.raises(ValueError, match="urgent_help_suggested"):
            eng.record_adverse_event("p1", "headache", "Mild", study_id=sid)
        assert eng.get_study_statistics(sid)["adverse_events"] == 0

    def test_datapoints_with_filters(self) -> None:
        eng = _engine()
        s = eng.create_study("S")
        sid = s["study_id"]
        eng.record_datapoint(sid, "p1", "hr", 72.0)
        eng.record_datapoint(sid, "p1", "hrv", 50.0)
        assert len(eng.get_study_data(sid)) == 2
        assert len(eng.get_study_data(sid, metric="hr")) == 1
        assert eng.get_study_statistics(sid)["metrics"]["hr"]["mean"] == 72.0
        export = eng.export_study_data(sid, format="csv")
        assert (export.format, export.record_count) == ("csv", 2)

    def test_publications_with_filter(self) -> None:
        eng = _engine()
        s = eng.create_study("S")
        eng.create_publication(s["study_id"], "Paper", journal="Nature", doi="10.x")
        eng.create_publication("other", "Other")
        assert len(eng.list_publications()) == 2
        assert len(eng.list_publications(study_id=s["study_id"])) == 1

    def test_templates(self) -> None:
        eng = _engine()
        assert eng.list_templates() == []
        assert eng.get_template("bad") is None


class TestORMResearchNotFound:
    def test_not_found_paths(self) -> None:
        eng = _engine()
        assert eng.get_study("bad") is None
        assert eng.advance_status("bad", "x") is None
        assert eng.get_protocol("bad") is None


class TestORMResearchPerformance:
    """Study creation and datapoint recording persist on the research path."""

    def test_study_and_datapoint_budget(self) -> None:
        eng = _engine()
        s = eng.create_study("S")
        sid = s["study_id"]
        start = time.perf_counter()
        for i in range(300):
            eng.record_datapoint(sid, "p1", "hr", 60.0 + i % 40)
        eng.get_study_data(sid, metric="hr")
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"research orm too slow: {elapsed:.3f}s"
