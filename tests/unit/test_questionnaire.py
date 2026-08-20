# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Questionnaire

from __future__ import annotations

from typing import Any

from fluctara.personalization.questionnaire import QuestionnaireManager, Timing


def _mgr() -> Any:
    return QuestionnaireManager()


def test_list_templates() -> None:
    templates = _mgr().list_templates()
    assert len(templates) == 2
    ids = {t.id for t in templates}
    assert "pre_session_v1" in ids
    assert "post_session_v1" in ids


def test_get_template() -> None:
    t = _mgr().get_template("pre_session_v1")
    assert t is not None
    assert t.timing == Timing.PRE
    assert len(t.questions) == 8


def test_get_nonexistent_template() -> None:
    assert _mgr().get_template("nonexistent") is None


def test_submit_response() -> None:
    mgr = _mgr()
    qr = mgr.submit(
        "pre_session_v1",
        {"mood_baseline": 7, "stress_baseline": 3},
        session_id="sess123",
        timing=Timing.PRE,
    )
    assert qr.id is not None
    assert qr.template_id == "pre_session_v1"
    assert qr.session_id == "sess123"
    assert mgr.get_response(qr.id) is qr
    assert mgr.get_response("nonexistent") is None


def test_unknown_template_defaults_to_pre_session_timing() -> None:
    response = _mgr().submit("custom_template", {"mood": 7})

    assert response.timing == Timing.PRE


def test_get_for_session() -> None:
    mgr = _mgr()
    mgr.submit("pre_session_v1", {"mood_baseline": 7}, session_id="s1")
    mgr.submit("post_session_v1", {"mood_post": 8}, session_id="s1")
    mgr.submit("pre_session_v1", {"mood_baseline": 5}, session_id="s2")
    results = mgr.get_for_session("s1")
    assert len(results) == 2


def test_compute_statistics() -> None:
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


def test_statistics_no_data() -> None:
    stats = _mgr().compute_statistics(["none"])
    assert stats["pre_count"] == 0
    assert stats["post_count"] == 0
    assert stats["changes"] == {}
