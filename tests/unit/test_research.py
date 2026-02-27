# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.research.engine import ResearchEngine


def _setup():
    eng = ResearchEngine()
    inst = eng.register_institution("MIT", "US", irb_name="MIT IRB")
    researcher = eng.register_researcher(
        "Dr. Smith",
        "smith@mit.edu",
        inst.institution_id,
    )
    return eng, inst, researcher


def test_register_institution():
    eng = ResearchEngine()
    inst = eng.register_institution("Stanford", "US")
    assert inst.institution_id
    assert inst.name == "Stanford"


def test_list_institutions():
    eng = ResearchEngine()
    eng.register_institution("A", "US")
    eng.register_institution("B", "UK")
    assert len(eng.list_institutions()) == 2


def test_register_researcher():
    eng, inst, _ = _setup()
    r = eng.register_researcher("Dr. Y", "y@mit.edu", inst.institution_id)
    assert r is not None
    assert r.institution_id == inst.institution_id
    assert eng.register_researcher("Dr. Z", "z@z.com", "bad_id") is None


def test_list_researchers():
    eng, inst, _ = _setup()
    eng.register_researcher("Dr. B", "b@mit.edu", inst.institution_id)
    result = eng.list_researchers(institution_id=inst.institution_id)
    assert len(result) == 2


def test_create_study():
    eng, inst, researcher = _setup()
    study = eng.create_study(
        "Sleep RCT",
        researcher.researcher_id,
        inst.institution_id,
        target_enrollment=60,
    )
    assert study is not None
    assert study.status == "draft"
    assert eng.create_study("T", "bad", inst.institution_id) is None


def test_get_study():
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    result = eng.get_study(study.study_id)
    assert result is not None
    assert eng.get_study("nonexistent") is None


def test_list_studies_by_status():
    eng, inst, researcher = _setup()
    eng.create_study("A", researcher.researcher_id, inst.institution_id)
    eng.create_study("B", researcher.researcher_id, inst.institution_id)
    assert len(eng.list_studies()) == 2
    assert len(eng.list_studies(status="draft")) == 2


def test_advance_study_status():
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    advanced = eng.advance_study_status(study.study_id, "irb_pending")
    assert advanced is not None
    assert advanced.status == "irb_pending"
    assert eng.advance_study_status(study.study_id, "completed") is None


def test_set_irb_approval():
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    irb = eng.set_irb_approval(study.study_id, "IRB-001", "2026-01-01", "2027-01-01")
    assert irb is not None
    assert irb["protocol_number"] == "IRB-001"
    assert eng.set_irb_approval("bad", "X", "a", "b") is None


def test_enroll_and_withdraw_participant():
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    p = eng.enroll_participant(study.study_id, "adult_18_30")
    assert p is not None
    assert p.status == "enrolled"
    withdrawn = eng.withdraw_participant(p.participant_id)
    assert withdrawn.status == "withdrawn"
    assert withdrawn.withdrawn_date is not None
    assert eng.enroll_participant("bad_study") is None


def test_record_adverse_event():
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    p = eng.enroll_participant(study.study_id)
    event = eng.record_adverse_event(p.participant_id, "Headache", "mild")
    assert event is not None
    assert event["severity"] == "mild"
    assert eng.record_adverse_event("bad", "X") is None


def test_record_and_get_datapoints():
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    p = eng.enroll_participant(study.study_id)
    dp = eng.record_datapoint(study.study_id, p.participant_id, "evs_avg", 72.5)
    assert dp is not None
    assert dp.quality_score == 1.0
    data = eng.get_study_data(study.study_id, metric="evs_avg")
    assert len(data) == 1
    assert eng.record_datapoint("bad", "bad", "x", 0) is None


def test_create_and_list_publications():
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    pub = eng.create_publication(study.study_id, "Sleep Results", journal="Nature")
    assert pub is not None
    assert pub.journal == "Nature"
    pubs = eng.list_publications(study_id=study.study_id)
    assert len(pubs) == 1
    assert eng.create_publication("bad", "X") is None


def test_list_templates():
    eng = ResearchEngine()
    templates = eng.list_templates()
    assert len(templates) == 3
    result = eng.get_template("tpl-focus-rct")
    assert result is not None
    assert eng.get_template("nonexistent") is None


def test_export_study_data():
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    p = eng.enroll_participant(study.study_id)
    eng.record_datapoint(study.study_id, p.participant_id, "score", 85.0)
    export = eng.export_study_data(study.study_id)
    assert export["record_count"] == 1


def test_study_statistics():
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    p = eng.enroll_participant(study.study_id)
    eng.record_datapoint(study.study_id, p.participant_id, "evs", 70.0)
    eng.record_datapoint(study.study_id, p.participant_id, "evs", 80.0)
    stats = eng.get_study_statistics(study.study_id)
    assert stats is not None
    assert stats["total_participants"] == 1
    assert stats["metrics"]["evs"]["mean"] == 75.0
    assert eng.get_study_statistics("bad") is None


def test_dashboard():
    eng, inst, researcher = _setup()
    eng.create_study("A", researcher.researcher_id, inst.institution_id)
    eng.create_study("B", researcher.researcher_id, inst.institution_id)
    dash = eng.get_dashboard()
    assert dash["total_studies"] == 2
    assert dash["total_researchers"] == 1
