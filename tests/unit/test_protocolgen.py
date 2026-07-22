# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Protocolgen

from __future__ import annotations

from fluctara.protocolgen.blueprints import BlueprintGenerator, SessionGoal


def test_generate_blueprint_default() -> None:
    eng = BlueprintGenerator()
    bp = eng.generate_blueprint("relaxation")
    assert bp.blueprint_id
    assert bp.goal == "relaxation"
    assert bp.status == "ready"
    assert len(bp.stages) == 5
    assert bp.total_duration_seconds == 1800


def test_generate_blueprint_custom_duration() -> None:
    eng = BlueprintGenerator()
    bp = eng.generate_blueprint("focus", duration_seconds=600)
    assert bp.total_duration_seconds == 600
    assert sum(s["duration_seconds"] for s in bp.stages) == 600


def test_blueprint_from_template() -> None:
    eng = BlueprintGenerator()
    tpl = eng.create_template(
        "My Template",
        "sleep",
        [
            {"stage": "warmup", "duration_seconds": 60, "target_hz": 10, "intensity": 0.3},
            {"stage": "deepening", "duration_seconds": 120, "target_hz": 3, "intensity": 0.7},
        ],
    )
    bp = eng.generate_blueprint("sleep", template_id=tpl.template_id, duration_seconds=900)
    assert bp.template_id == tpl.template_id
    assert len(bp.stages) == 2


def test_get_blueprint() -> None:
    eng = BlueprintGenerator()
    bp = eng.generate_blueprint("meditation")
    result = eng.get_blueprint(bp.blueprint_id)
    assert result is not None
    assert result["goal"] == "meditation"
    assert eng.get_blueprint("nonexistent") is None


def test_list_blueprints_user_filter() -> None:
    eng = BlueprintGenerator()
    eng.generate_blueprint("focus", user_id="u1")
    eng.generate_blueprint("sleep", user_id="u2")
    eng.generate_blueprint("focus", user_id="u1")
    all_bps = eng.list_blueprints()
    assert len(all_bps) == 3
    u1_bps = eng.list_blueprints(user_id="u1")
    assert len(u1_bps) == 2


def test_update_status() -> None:
    eng = BlueprintGenerator()
    bp = eng.generate_blueprint("relaxation")
    result = eng.update_status(bp.blueprint_id, "active")
    assert result is not None
    assert result["status"] == "active"
    assert eng.update_status("nonexistent", "active") is None


def test_create_and_list_templates() -> None:
    eng = BlueprintGenerator()
    s1 = [{"stage": "warmup", "duration_seconds": 60, "target_hz": 10, "intensity": 0.3}]
    s2 = [{"stage": "deepening", "duration_seconds": 120, "target_hz": 3, "intensity": 0.7}]
    eng.create_template("T1", "focus", s1)
    eng.create_template("T2", "sleep", s2)
    all_tpls = eng.list_templates()
    assert len(all_tpls) == 2
    focus_tpls = eng.list_templates(goal="focus")
    assert len(focus_tpls) == 1


def test_record_and_list_outcomes() -> None:
    eng = BlueprintGenerator()
    bp = eng.generate_blueprint("focus", user_id="u1")
    rec = eng.record_outcome(bp.blueprint_id, "u1", completed=True, self_report_score=8.0)
    assert rec.outcome_id
    assert rec.goal == "focus"
    outcomes = eng.list_outcomes(user_id="u1")
    assert len(outcomes) == 1


def test_predict_efficacy_no_data() -> None:
    eng = BlueprintGenerator()
    result = eng.predict_efficacy("focus")
    assert result["confidence"] == 0.0
    assert result["sample_size"] == 0


def test_predict_efficacy_with_outcomes() -> None:
    eng = BlueprintGenerator()
    bp = eng.generate_blueprint("focus", user_id="u1")
    eng.record_outcome(bp.blueprint_id, "u1", True, 9.0)
    eng.record_outcome(bp.blueprint_id, "u1", True, 7.0)
    result = eng.predict_efficacy("focus", "u1")
    assert result["predicted_score"] == 8.0
    assert result["confidence"] > 0


def test_recommend_goals() -> None:
    eng = BlueprintGenerator()
    recs = eng.recommend_goals("u1")
    assert len(recs) >= 6
    assert all("goal" in r for r in recs)


def test_available_goals() -> None:
    eng = BlueprintGenerator()
    goals = eng.available_goals()
    goal_names = [g["goal"] for g in goals]
    assert "relaxation" in goal_names
    assert "focus" in goal_names
    assert "sleep" in goal_names


def test_all_goal_profiles_produce_stages() -> None:
    eng = BlueprintGenerator()
    for goal in SessionGoal:
        bp = eng.generate_blueprint(goal.value)
        assert len(bp.stages) >= 1
