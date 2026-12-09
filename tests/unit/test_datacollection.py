# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Datacollection

from __future__ import annotations

from fluctara.datacollection.collector import DataCollector


def test_grant_consent() -> None:
    eng = DataCollector()
    c = eng.grant_consent("u1", "analytics", ip_address="1.2.3.4")
    assert c.consent_id
    assert c.granted is True
    assert c.ip_address == "1.2.3.4"


def test_has_consent() -> None:
    eng = DataCollector()
    assert eng.has_consent("u1", "analytics") is False
    eng.grant_consent("u1", "analytics")
    eng.grant_consent("u1", "research")
    assert eng.has_consent("u1", "analytics") is True


def test_revoke_consent() -> None:
    eng = DataCollector()
    eng.grant_consent("u1", "research")
    assert eng.revoke_consent("u1", "research") is True
    assert eng.has_consent("u1", "research") is False
    assert eng.revoke_consent("u1", "research") is False


def test_revoke_consent_revokes_every_active_grant() -> None:
    """A purpose granted twice is no longer consented after one revocation."""
    eng = DataCollector()
    eng.grant_consent("u1", "analytics")
    eng.grant_consent("u1", "analytics")
    eng.grant_consent("u1", "research")
    assert eng.revoke_consent("u1", "analytics") is True
    assert eng.has_consent("u1", "analytics") is False
    assert eng.has_consent("u1", "research") is True
    analytics = [c for c in eng.get_consents("u1") if c["purpose"] == "analytics"]
    assert len(analytics) == 2
    assert all(not c["granted"] and c["revoked_at"] for c in analytics)
    assert len({c["revoked_at"] for c in analytics}) == 1
    assert eng.revoke_consent("u1", "analytics") is False


def test_get_consents() -> None:
    eng = DataCollector()
    eng.grant_consent("u1", "analytics")
    eng.grant_consent("u1", "research")
    consents = eng.get_consents("u1")
    assert len(consents) == 2


def test_record_outcome() -> None:
    eng = DataCollector()
    o = eng.record_outcome("u1", "sess1", "focus_30", pre_score=3.0, post_score=7.0)
    assert o.outcome_id
    assert o.improvement == 4.0


def test_record_outcome_no_scores() -> None:
    eng = DataCollector()
    o = eng.record_outcome("u1", "sess1", "sleep_45")
    assert o.improvement is None


def test_get_outcomes() -> None:
    eng = DataCollector()
    eng.record_outcome("u1", "s1", "p1")
    eng.record_outcome("u1", "s2", "p2")
    outcomes = eng.get_outcomes("u1")
    assert len(outcomes) == 2


def test_submit_report() -> None:
    eng = DataCollector()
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


def test_get_reports() -> None:
    eng = DataCollector()
    eng.submit_report("u1", mood=5)
    eng.submit_report("u1", mood=8)
    reports = eng.get_reports("u1")
    assert len(reports) == 2


def test_export_user_data() -> None:
    eng = DataCollector()
    eng.grant_consent("u1", "analytics")
    eng.record_outcome("u1", "s1", "p1")
    eng.submit_report("u1", mood=7)
    export = eng.export_user_data("u1")
    assert export["user_id"] == "u1"
    assert len(export["consents"]) == 1
    assert len(export["outcomes"]) == 1
    assert len(export["self_reports"]) == 1


def test_delete_user_data() -> None:
    eng = DataCollector()
    eng.grant_consent("u1", "analytics")
    eng.record_outcome("u1", "s1", "p1")
    eng.submit_report("u1", mood=5)
    result = eng.delete_user_data("u1")
    assert result["consents_deleted"] == 1
    assert result["outcomes_deleted"] == 1
    assert result["reports_deleted"] == 1
    assert eng.get_consents("u1") == []
    assert eng.get_outcomes("u1") == []


def test_delete_empty_user() -> None:
    eng = DataCollector()
    result = eng.delete_user_data("ghost")
    assert result["consents_deleted"] == 0
