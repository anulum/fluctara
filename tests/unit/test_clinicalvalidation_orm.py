# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test ClinicalValidation ORM Engine
"""Tests for the ORM-backed validation study store.

Covers study creation and listing, participant enrolment by arm, adverse
event reporting, assessment recording with summed scoring, the instrument
helpers, compliance registration and status updates, the compliance report
and audit trail, and the not-found return on an unknown study. Each test runs
against a fresh in-memory SQLite database via the PersistentEngineMixin.
"""

from __future__ import annotations

import json
import time

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.clinicalvalidation.orm_studies import ORMValidationStudyStore
from fluctara.db.models import Base, GenericStore
from fluctara.wellness.questionnaires.scoring import QuestionnaireUnavailableError, ResponseError
from tests.orm_session_support import owned_session
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return owned_session(engine)


def _engine() -> ORMValidationStudyStore:
    return ORMValidationStudyStore(db=_db())


class TestORMClinicalValidation:
    def test_study_and_participants(self) -> None:
        eng = _engine()
        s = eng.create_study("Trial", "Dr PI", arm_count=3)
        sid = s["study_id"]
        assert s["status"] == "draft"
        assert must(eng.get_study(sid))["arm_count"] == 3
        assert len(eng.list_studies()) == 1
        assert len(eng.list_studies(status="draft", limit=1)) == 1
        assert len(eng.list_studies(status="draft", limit=None)) == 1
        assert eng.list_studies(status="completed") == []
        part = eng.enroll_participant(sid, "u1", arm="active")
        assert part["arm"] == "active"
        assert len(eng.list_participants()) == 1
        other = eng.create_study("Other", "Dr PI")
        for _ in range(105):
            eng.enroll_participant(other["study_id"], "u1", arm="control")
        assert [p["participant_id"] for p in eng.list_participants(study_id=sid, limit=None)] == [
            part["participant_id"]
        ]
        assert len(eng.list_participants(study_id=other["study_id"], limit=5)) == 5

    def test_an_unknown_adverse_event_severity_is_refused(self) -> None:
        eng = ORMValidationStudyStore(db=_db())
        s = eng.create_study("T", "PI")
        with pytest.raises(ValueError, match="severity must be one of"):
            eng.report_adverse_event(s["study_id"], "p1", "catastrophic", "fall")
        assert eng.list_adverse_events() == []
        severe = eng.report_adverse_event(s["study_id"], "p1", "severe", "fall")
        assert severe["severity"] == "severe"

    def test_adverse_events_and_assessments(self) -> None:
        db = _db()
        eng = ORMValidationStudyStore(db=db)
        s = eng.create_study("T", "PI")
        ae = eng.report_adverse_event(s["study_id"], "p1", "moderate", "dizziness")
        assert len(eng.list_adverse_events()) == 1
        other_s = eng.create_study("Other", "PI")
        for i in range(105):
            eng.report_adverse_event(other_s["study_id"], f"po{i}", "mild", "fatigue")
        assert [
            a["event_id"] for a in eng.list_adverse_events(study_id=s["study_id"], limit=None)
        ] == [ae["event_id"]]
        assert len(eng.list_adverse_events(study_id=other_s["study_id"], limit=3)) == 3
        counts = eng.dashboard_counts()
        assert counts == {"total_studies": 2, "total_participants": 0, "total_aes": 106}
        assessment = eng.record_assessment("p1", "PHQ-9", [1, 2, 3, 0, 0, 0, 0, 0, 0])
        assert assessment["score"] == 6
        assert assessment["band"] == "mild"
        assert assessment["safety_flags"] == []
        assert "crisis_support" not in assessment
        flagged = eng.record_assessment("p1", "PHQ-9", [0, 0, 0, 0, 0, 0, 0, 0, 1])
        assert flagged["safety_flags"] and "helplines" in flagged["crisis_support"]
        stored = (
            db.query(GenericStore)
            .filter(
                GenericStore.engine == "clinicalvalidation",
                GenericStore.entity_type == "assessment",
                GenericStore.entity_id == flagged["assessment_id"],
            )
            .one()
        )
        assert "crisis_support" not in json.loads(stored.data_json)
        with pytest.raises(ResponseError):
            eng.record_assessment("p1", "PHQ-9", [1, 2, 3])
        with pytest.raises(KeyError):
            eng.record_assessment("p1", "phq9", [0] * 9)

    def test_instruments(self) -> None:
        eng = _engine()
        # The catalogue is the shared clinical instrument library (PHQ-9, GAD-7, …).
        names = {i["instrument_id"] for i in eng.list_instruments()}
        assert {"PHQ-9", "GAD-7"} <= names
        assert must(eng.get_instrument("PHQ-9"))["instrument_id"] == "PHQ-9"
        assert eng.get_instrument("nonexistent") is None
        listed = {i["instrument_id"]: i for i in eng.list_instruments()}
        assert listed["PHQ-9"]["available"] is True
        assert listed["PSS-10"]["available"] is False and listed["PSS-10"]["unavailable_reason"]
        assert must(eng.get_instrument("ISI"))["available"] is False
        assert eng.score_instrument("PHQ-9", [1, 2, 3, 0, 0, 0, 0, 0, 0])["score"] == 6
        with pytest.raises(QuestionnaireUnavailableError):
            eng.score_instrument("PSS-10", [0] * 10)
        with pytest.raises(KeyError):
            eng.score_instrument("phq9", [0] * 9)

    def test_get_participant_direct_and_owned(self) -> None:
        eng = _engine()
        s = eng.create_study("T", "PI", user_id="alice")
        sid = s["study_id"]
        p = eng.enroll_participant(sid, "alice")
        pid = p["participant_id"]
        eng.report_adverse_event(sid, pid, "mild", "headache", user_id="alice")
        # In-process read (no owner) and owner-scoped read both resolve the record.
        assert must(eng.get_participant(pid))["participant_id"] == pid
        assert must(eng.get_participant(pid, user_id="alice"))["participant_id"] == pid
        # A foreign owner cannot resolve or enumerate alice's study, participant, or AE.
        assert eng.get_participant(pid, user_id="bob") is None
        assert eng.get_study(sid, user_id="bob") is None
        assert must(eng.get_study(sid, user_id="alice"))["study_id"] == sid
        assert eng.list_studies(user_id="bob") == []
        assert len(eng.list_studies(user_id="alice")) == 1
        assert eng.list_participants(user_id="bob", study_id=sid) == []
        assert len(eng.list_participants(user_id="alice", study_id=sid)) == 1
        assert eng.list_adverse_events(user_id="bob", study_id=sid) == []
        assert len(eng.list_adverse_events(user_id="alice", study_id=sid)) == 1
        assert eng.dashboard_counts(user_id="bob") == {
            "total_studies": 0,
            "total_participants": 0,
            "total_aes": 0,
        }
        assert eng.dashboard_counts(user_id="alice") == {
            "total_studies": 1,
            "total_participants": 1,
            "total_aes": 1,
        }

    def test_compliance(self) -> None:
        eng = _engine()
        s = eng.create_study("T", "PI")
        sid = s["study_id"]
        reg = eng.register_compliance(sid, "EU")
        assert reg["status"] == "registered"
        upd = eng.update_compliance_status(sid, "gdpr", "compliant")
        assert upd["status"] == "compliant"
        assert eng.get_compliance_report(sid)["status"] == "pending"
        assert eng.get_audit_trail(sid) == []
        # Owner-scoped registration is atomic: a foreign account cannot clobber it.
        owned_sid = eng.create_study("Owned", "PI", user_id="alice")["study_id"]
        eng.register_compliance(owned_sid, "US", user_id="alice")
        with pytest.raises(PermissionError, match="already registered"):
            eng.register_compliance(owned_sid, "EU", user_id="bob")
        assert eng.compliance_owner(owned_sid) == "alice"

    def test_get_study_not_found(self) -> None:
        assert _engine().get_study("bad") is None


class TestORMClinicalValidationPerformance:
    """Participant enrolment persists on the clinical-trial path."""

    def test_enrol_budget(self) -> None:
        eng = _engine()
        s = eng.create_study("T", "PI")
        sid = s["study_id"]
        start = time.perf_counter()
        for i in range(300):
            eng.enroll_participant(sid, f"u{i}")
        eng.list_participants(limit=100)
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"clinicalvalidation orm too slow: {elapsed:.3f}s"
