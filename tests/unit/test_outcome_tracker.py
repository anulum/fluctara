# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.clinical.outcomes import OutcomeTracker


def _tracker():
    return OutcomeTracker(":memory:")


def test_record_outcome():
    t = _tracker()
    o = t.record(protocol_id="instant_calm", duration_s=600.0, evs_grade="B", evs_avg=65.0)
    assert o.protocol_id == "instant_calm"
    assert o.evs_grade == "B"


def test_get_by_session_id():
    t = _tracker()
    o = t.record(protocol_id="instant_calm", duration_s=300.0)
    found = t.get(o.session_id)
    assert found is not None
    assert found.session_id == o.session_id


def test_list_recent_ordered():
    t = _tracker()
    t.record(protocol_id="a", duration_s=100.0)
    t.record(protocol_id="b", duration_s=200.0)
    recent = t.list_recent(10)
    assert len(recent) == 2
    assert recent[0].protocol_id == "b"


def test_compliance_summary():
    t = _tracker()
    t.record(protocol_id="a", duration_s=600.0, evs_grade="A", evs_avg=80.0)
    t.record(protocol_id="b", duration_s=400.0, evs_grade="B", evs_avg=60.0)
    summary = t.compliance_summary()
    assert summary["total_sessions"] == 2
    assert summary["avg_evs"] == 70.0
    assert summary["grade_distribution"]["A"] == 1
    assert summary["grade_distribution"]["B"] == 1


def test_grade_distribution():
    t = _tracker()
    for g in ["A", "A", "B", "C"]:
        t.record(protocol_id="x", duration_s=100.0, evs_grade=g)
    dist = t.compliance_summary()["grade_distribution"]
    assert dist["A"] == 2
    assert dist["B"] == 1


def test_empty_tracker_defaults():
    t = _tracker()
    summary = t.compliance_summary()
    assert summary["total_sessions"] == 0
    assert summary["avg_evs"] == 0.0
