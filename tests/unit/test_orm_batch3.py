# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Orm Batch3
"""Tests for Batch 3 ORM engines: clinical cert/validation, datacollection, reporting, research."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.clinicalcert.orm_engine import ORMClinicalCertEngine
from fluctara.clinicalvalidation.orm_engine import ORMClinicalValidationEngine
from fluctara.datacollection.orm_engine import ORMDataCollectionEngine
from fluctara.db.models import Base
from fluctara.reporting.orm_engine import ORMReportingEngine
from fluctara.research.orm_engine import ORMResearchEngine
from fluctara.researchcollab.orm_engine import ORMResearchCollabEngine


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


# --- ClinicalCert ---


def test_clinicalcert_submission():
    db = _db()
    eng = ORMClinicalCertEngine(db=db)
    s = eng.create_submission("u1", "protocol_x")
    assert "submission_id" in s or "id" in s
    db.close()


def test_clinicalcert_trial():
    db = _db()
    eng = ORMClinicalCertEngine(db=db)
    t = eng.register_trial("Effect of 40Hz on alpha", "Anulum", phase=2)
    assert t["title"] == "Effect of 40Hz on alpha"
    db.close()


def test_clinicalcert_get_trial():
    db = _db()
    eng = ORMClinicalCertEngine(db=db)
    t = eng.register_trial("Study A", "Anulum")
    tid = t.get("trial_id") or t.get("id")
    loaded = eng.get_trial(tid)
    assert loaded is not None
    db.close()


def test_clinicalcert_insurance_code():
    db = _db()
    eng = ORMClinicalCertEngine(db=db)
    c = eng.add_insurance_code("90901", "Biofeedback", category="CPT")
    assert c is not None
    codes = eng.list_insurance_codes()
    assert len(codes) >= 1
    db.close()


# --- ClinicalValidation ---


def test_clinicalvalidation_study():
    db = _db()
    eng = ORMClinicalValidationEngine(db=db)
    s = eng.create_study("RCT: Binaural Beats", "Dr. Smith")
    assert "study_id" in s or "id" in s
    sid = s.get("study_id") or s.get("id")
    loaded = eng.get_study(sid)
    assert loaded is not None
    db.close()


def test_clinicalvalidation_participant():
    db = _db()
    eng = ORMClinicalValidationEngine(db=db)
    s = eng.create_study("Test Study", "Dr. PI")
    sid = s.get("study_id") or s.get("id")
    p = eng.enroll_participant(sid, "u1")
    assert p["user_id"] == "u1"
    db.close()


def test_clinicalvalidation_adverse_event():
    db = _db()
    eng = ORMClinicalValidationEngine(db=db)
    ae = eng.report_adverse_event("s1", "p1", "mild", "Mild headache")
    assert ae["description"] == "Mild headache"
    db.close()


def test_clinicalvalidation_list_studies():
    db = _db()
    eng = ORMClinicalValidationEngine(db=db)
    eng.create_study("A", "PI-A")
    eng.create_study("B", "PI-B")
    studies = eng.list_studies()
    assert len(studies) == 2
    db.close()


# --- DataCollection ---


def test_datacollection_consent():
    db = _db()
    eng = ORMDataCollectionEngine(db=db)
    c = eng.record_consent("u1", "study_1", scope="full")
    assert c is not None
    db.close()


def test_datacollection_revoke_consent():
    db = _db()
    eng = ORMDataCollectionEngine(db=db)
    c = eng.record_consent("u1", "study_1")
    cid = c.get("consent_id") or c.get("id")
    result = eng.revoke_consent(cid)
    assert result is not None
    db.close()


def test_datacollection_data_point():
    db = _db()
    eng = ORMDataCollectionEngine(db=db)
    d = eng.store_data_point("u1", "heart_rate", 72.0)
    assert d is not None
    points = eng.list_data_points("u1")
    assert len(points) == 1
    db.close()


def test_datacollection_delete_data_point():
    db = _db()
    eng = ORMDataCollectionEngine(db=db)
    d = eng.store_data_point("u1", "hrv", 45.0)
    dpid = d.get("data_point_id") or d.get("id")
    assert eng.delete_data_point(dpid) is True
    db.close()


# --- Reporting ---


def test_reporting_create():
    db = _db()
    eng = ORMReportingEngine(db=db)
    r = eng.create_report("u1", "Weekly Summary", report_type="session_summary")
    assert r["title"] == "Weekly Summary"
    db.close()


def test_reporting_get():
    db = _db()
    eng = ORMReportingEngine(db=db)
    r = eng.create_report("u1", "Clinical Report")
    rid = r.get("report_id") or r.get("id")
    loaded = eng.get_report(rid, "u1")
    assert loaded is not None
    assert loaded["title"] == "Clinical Report"
    db.close()


def test_reporting_list():
    db = _db()
    eng = ORMReportingEngine(db=db)
    eng.create_report("u1", "A")
    eng.create_report("u1", "B")
    reports = eng.list_reports("u1")
    assert len(reports) == 2
    db.close()


def test_reporting_delete():
    db = _db()
    eng = ORMReportingEngine(db=db)
    r = eng.create_report("u1", "Temp")
    rid = r.get("report_id") or r.get("id")
    assert eng.delete_report(rid, "u1") is True
    assert eng.delete_report(rid, "u1") is False
    db.close()


# --- Research ---


def test_research_study():
    db = _db()
    eng = ORMResearchEngine(db=db)
    s = eng.create_study("Entrainment Efficacy", owner_id="u1")
    assert s["title"] == "Entrainment Efficacy"
    db.close()


def test_research_get_study():
    db = _db()
    eng = ORMResearchEngine(db=db)
    s = eng.create_study("Study A")
    sid = s.get("study_id") or s.get("id")
    loaded = eng.get_study(sid)
    assert loaded is not None
    db.close()


def test_research_participant():
    db = _db()
    eng = ORMResearchEngine(db=db)
    s = eng.create_study("Study A")
    sid = s.get("study_id") or s.get("id")
    p = eng.add_participant(sid, "u1")
    assert p["user_id"] == "u1"
    db.close()


def test_research_protocol():
    db = _db()
    eng = ORMResearchEngine(db=db)
    s = eng.create_study("Study B")
    sid = s.get("study_id") or s.get("id")
    proto = eng.create_protocol(sid, "Protocol Alpha", {"duration": 60})
    assert proto["name"] == "Protocol Alpha"
    db.close()


# --- ResearchCollab ---


def test_researchcollab_create():
    db = _db()
    eng = ORMResearchCollabEngine(db=db)
    c = eng.create_collaboration("Multi-site study", owner_id="u1")
    assert c["title"] == "Multi-site study"
    db.close()


def test_researchcollab_member():
    db = _db()
    eng = ORMResearchCollabEngine(db=db)
    c = eng.create_collaboration("Collab A", owner_id="u1")
    cid = c.get("collab_id") or c.get("id")
    m = eng.add_member(cid, "u2")
    assert m is not None
    db.close()


def test_researchcollab_shared_data():
    db = _db()
    eng = ORMResearchCollabEngine(db=db)
    d = eng.share_data("c1", "u1", "dataset_alpha", {"rows": 1000})
    assert d["label"] == "dataset_alpha"
    db.close()
