# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.personalization.questionnaire import QuestionnaireManager, Timing


def _mgr():
    return QuestionnaireManager()


def test_list_templates():
    templates = _mgr().list_templates()
    assert len(templates) == 2
    ids = {t.id for t in templates}
    assert "pre_session_v1" in ids
    assert "post_session_v1" in ids


def test_get_template():
    t = _mgr().get_template("pre_session_v1")
    assert t is not None
    assert t.timing == Timing.PRE
    assert len(t.questions) == 8


def test_get_nonexistent_template():
    assert _mgr().get_template("nonexistent") is None


def test_submit_response():
    mgr = _mgr()
    qr = mgr.submit(
        "pre_session_v1",
        {"mood_baseline": 7, "stress_baseline": 3},
        session_id="sess123",
    )
    assert qr.id is not None
    assert qr.template_id == "pre_session_v1"
    assert qr.session_id == "sess123"


def test_get_for_session():
    mgr = _mgr()
    mgr.submit("pre_session_v1", {"mood_baseline": 7}, session_id="s1")
    mgr.submit("post_session_v1", {"mood_post": 8}, session_id="s1")
    mgr.submit("pre_session_v1", {"mood_baseline": 5}, session_id="s2")
    results = mgr.get_for_session("s1")
    assert len(results) == 2


def test_compute_statistics():
    mgr = _mgr()
    mgr.submit("pre_session_v1", {"mood_baseline": 5, "stress_baseline": 7}, session_id="s1")
    mgr.submit(
        "post_session_v1",
        {"mood_post": 8, "stress_post": 3, "session_quality": 9, "would_repeat": "Definitely yes"},
        session_id="s1",
    )
    stats = mgr.compute_statistics(["s1"])
    assert stats["total_sessions"] == 1
    assert stats["pre_count"] == 1
    assert stats["post_count"] == 1
    assert stats["changes"]["mood"] == 3.0
    assert stats["changes"]["stress"] == -4.0
    assert stats["avg_session_quality"] == 9.0
    assert stats["would_repeat_pct"] == 100.0


def test_statistics_no_data():
    stats = _mgr().compute_statistics(["none"])
    assert stats["pre_count"] == 0
    assert stats["post_count"] == 0
    assert stats["changes"] == {}
