# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Research

from __future__ import annotations

from typing import Any

import pytest

from fluctara.research.suite import ResearchSuite


def _setup() -> Any:
    eng = ResearchSuite()
    inst = eng.register_institution("MIT", "US", irb_name="MIT IRB")
    researcher = eng.register_researcher(
        "Dr. Smith",
        "smith@mit.edu",
        inst.institution_id,
    )
    return eng, inst, researcher


def test_register_institution() -> None:
    eng = ResearchSuite()
    inst = eng.register_institution("Stanford", "US")
    assert inst.institution_id
    assert inst.name == "Stanford"


def test_list_institutions() -> None:
    eng = ResearchSuite()
    eng.register_institution("A", "US")
    eng.register_institution("B", "UK")
    assert len(eng.list_institutions()) == 2


def test_register_researcher() -> None:
    eng, inst, _ = _setup()
    r = eng.register_researcher("Dr. Y", "y@mit.edu", inst.institution_id)
    assert r is not None
    assert r.institution_id == inst.institution_id
    assert eng.register_researcher("Dr. Z", "z@z.com", "bad_id") is None


def test_list_researchers() -> None:
    eng, inst, _ = _setup()
    eng.register_researcher("Dr. B", "b@mit.edu", inst.institution_id)
    result = eng.list_researchers(institution_id=inst.institution_id)
    assert len(result) == 2


def test_create_study() -> None:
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


def test_get_study() -> None:
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    result = eng.get_study(study.study_id)
    assert result is not None
    assert eng.get_study("nonexistent") is None


def test_list_studies_by_status() -> None:
    eng, inst, researcher = _setup()
    eng.create_study("A", researcher.researcher_id, inst.institution_id)
    eng.create_study("B", researcher.researcher_id, inst.institution_id)
    assert len(eng.list_studies()) == 2
    assert len(eng.list_studies(status="draft")) == 2


def test_advance_study_status() -> None:
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    advanced = eng.advance_study_status(study.study_id, "irb_pending")
    assert advanced is not None
    assert advanced.status == "irb_pending"
    assert eng.advance_study_status(study.study_id, "completed") is None


def test_set_irb_approval() -> None:
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    irb = eng.set_irb_approval(study.study_id, "IRB-001", "2026-01-01", "2027-01-01")
    assert irb is not None
    assert irb["protocol_number"] == "IRB-001"
    assert eng.set_irb_approval("bad", "X", "a", "b") is None


def test_enroll_and_withdraw_participant() -> None:
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    p = eng.enroll_participant(study.study_id, "adult_18_30")
    assert p is not None
    assert p.status == "enrolled"
    withdrawn = eng.withdraw_participant(p.participant_id)
    assert withdrawn.status == "withdrawn"
    assert withdrawn.withdrawn_date is not None
    assert eng.enroll_participant("bad_study") is None


def test_record_adverse_event() -> None:
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    p = eng.enroll_participant(study.study_id)
    event = eng.record_adverse_event(p.participant_id, "Headache", "mild")
    assert event is not None
    assert event["severity"] == "mild"
    assert eng.record_adverse_event("bad", "X", "mild") is None


def test_an_adverse_event_severity_outside_the_vocabulary_is_refused() -> None:
    """The suite no longer records an omitted or unknown severity as mild."""
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    p = eng.enroll_participant(study.study_id)
    with pytest.raises(ValueError, match="urgent_help_suggested"):
        eng.record_adverse_event(p.participant_id, "Headache", "grade 2")
    assert p.adverse_events == []
    urgent = eng.record_adverse_event(p.participant_id, "Chest pain", "urgent_help_suggested")
    assert urgent is not None and urgent["severity"] == "urgent_help_suggested"


def test_record_and_get_datapoints() -> None:
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    p = eng.enroll_participant(study.study_id)
    dp = eng.record_datapoint(study.study_id, p.participant_id, "evs_avg", 72.5)
    assert dp is not None
    assert dp.quality_score == 1.0
    data = eng.get_study_data(study.study_id, metric="evs_avg")
    assert len(data) == 1
    assert eng.record_datapoint("bad", "bad", "x", 0) is None


def test_create_and_list_publications() -> None:
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    pub = eng.create_publication(study.study_id, "Sleep Results", journal="Nature")
    assert pub is not None
    assert pub.journal == "Nature"
    pubs = eng.list_publications(study_id=study.study_id)
    assert len(pubs) == 1
    assert eng.create_publication("bad", "X") is None


def test_list_templates() -> None:
    eng = ResearchSuite()
    templates = eng.list_templates()
    assert len(templates) == 3
    result = eng.get_template("tpl-focus-rct")
    assert result is not None
    assert eng.get_template("nonexistent") is None


def test_export_study_data() -> None:
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    p = eng.enroll_participant(study.study_id)
    eng.record_datapoint(study.study_id, p.participant_id, "score", 85.0)
    export = eng.export_study_data(study.study_id)
    assert export["record_count"] == 1


def test_study_statistics() -> None:
    eng, inst, researcher = _setup()
    study = eng.create_study("T", researcher.researcher_id, inst.institution_id)
    p = eng.enroll_participant(study.study_id)
    eng.record_datapoint(study.study_id, p.participant_id, "evs", 70.0)
    eng.record_datapoint(study.study_id, p.participant_id, "evs", 80.0)
    stats = eng.get_study_statistics(study.study_id)
    assert stats is not None
    assert stats["total_participants"] == 1
    assert stats["metrics"]["evs"] == {
        "count": 2,
        "participants": 1,
        "mean": 75.0,
        "std": 7.0711,
        "min": 70.0,
        "max": 80.0,
    }
    assert eng.get_study_statistics("bad") is None


def test_dashboard() -> None:
    eng, inst, researcher = _setup()
    eng.create_study("A", researcher.researcher_id, inst.institution_id)
    eng.create_study("B", researcher.researcher_id, inst.institution_id)
    dash = eng.get_dashboard()
    assert dash["total_studies"] == 2
    assert dash["total_researchers"] == 1


def test_unfiltered_listings_missing_entities_and_completed_transition() -> None:
    """Cover unfiltered listings, participant listing, missing lookups and study completion."""
    eng, inst, researcher = _setup()
    assert len(eng.list_researchers()) == 1

    study = eng.create_study("Full Lifecycle", researcher.researcher_id, inst.institution_id)
    assert study is not None
    assert eng.advance_study_status("missing-study", "irb_pending") is None
    for status in ("irb_pending", "recruiting", "active", "completed"):
        updated = eng.advance_study_status(study.study_id, status)
        assert updated is not None
        assert updated.status == status
    assert study.completed_at is not None

    participant = eng.enroll_participant(study.study_id, "adult_30_45")
    assert participant is not None
    listed_participants = eng.list_participants(study.study_id)
    assert [p["participant_id"] for p in listed_participants] == [participant.participant_id]
    assert eng.withdraw_participant("missing-participant") is None

    pub = eng.create_publication(study.study_id, "Completion Report")
    assert pub is not None
    assert len(eng.list_publications()) == 1
