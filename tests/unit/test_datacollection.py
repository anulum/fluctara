# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.datacollection.engine import DataCollectionEngine


def test_grant_consent():
    eng = DataCollectionEngine()
    c = eng.grant_consent("u1", "analytics", ip_address="1.2.3.4")
    assert c.consent_id
    assert c.granted is True
    assert c.ip_address == "1.2.3.4"


def test_has_consent():
    eng = DataCollectionEngine()
    assert eng.has_consent("u1", "analytics") is False
    eng.grant_consent("u1", "analytics")
    assert eng.has_consent("u1", "analytics") is True


def test_revoke_consent():
    eng = DataCollectionEngine()
    eng.grant_consent("u1", "research")
    assert eng.revoke_consent("u1", "research") is True
    assert eng.has_consent("u1", "research") is False
    assert eng.revoke_consent("u1", "research") is False


def test_get_consents():
    eng = DataCollectionEngine()
    eng.grant_consent("u1", "analytics")
    eng.grant_consent("u1", "research")
    consents = eng.get_consents("u1")
    assert len(consents) == 2


def test_record_outcome():
    eng = DataCollectionEngine()
    o = eng.record_outcome("u1", "sess1", "focus_30", pre_score=3.0, post_score=7.0)
    assert o.outcome_id
    assert o.improvement == 4.0


def test_record_outcome_no_scores():
    eng = DataCollectionEngine()
    o = eng.record_outcome("u1", "sess1", "sleep_45")
    assert o.improvement is None


def test_get_outcomes():
    eng = DataCollectionEngine()
    eng.record_outcome("u1", "s1", "p1")
    eng.record_outcome("u1", "s2", "p2")
    outcomes = eng.get_outcomes("u1")
    assert len(outcomes) == 2


def test_submit_report():
    eng = DataCollectionEngine()
    r = eng.submit_report(
        "u1",
        session_id="s1",
        mood=7,
        stress=3,
        energy=8,
        sleep_quality=9,
        pain_level=1,
        notes="Felt great",
    )
    assert r.report_id
    assert r.mood == 7
    assert r.notes == "Felt great"


def test_get_reports():
    eng = DataCollectionEngine()
    eng.submit_report("u1", mood=5)
    eng.submit_report("u1", mood=8)
    reports = eng.get_reports("u1")
    assert len(reports) == 2


def test_export_user_data():
    eng = DataCollectionEngine()
    eng.grant_consent("u1", "analytics")
    eng.record_outcome("u1", "s1", "p1")
    eng.submit_report("u1", mood=7)
    export = eng.export_user_data("u1")
    assert export["user_id"] == "u1"
    assert len(export["consents"]) == 1
    assert len(export["outcomes"]) == 1
    assert len(export["self_reports"]) == 1


def test_delete_user_data():
    eng = DataCollectionEngine()
    eng.grant_consent("u1", "analytics")
    eng.record_outcome("u1", "s1", "p1")
    eng.submit_report("u1", mood=5)
    result = eng.delete_user_data("u1")
    assert result["consents_deleted"] == 1
    assert result["outcomes_deleted"] == 1
    assert result["reports_deleted"] == 1
    assert eng.get_consents("u1") == []
    assert eng.get_outcomes("u1") == []


def test_delete_empty_user():
    eng = DataCollectionEngine()
    result = eng.delete_user_data("ghost")
    assert result["consents_deleted"] == 0
