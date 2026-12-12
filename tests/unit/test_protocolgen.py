# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Protocolgen

"""Exercise blueprint generation, shared templates and per-user outcome summaries."""

from __future__ import annotations

import pytest

from fluctara.protocolgen.blueprints import BlueprintGenerator, InvalidDuration, SessionGoal


def test_generate_blueprint_default() -> None:
    """Check the ready state and default relaxation schedule."""
    eng = BlueprintGenerator()
    bp = eng.generate_blueprint("relaxation")
    assert bp.blueprint_id
    assert bp.goal == "relaxation"
    assert bp.status == "ready"
    assert len(bp.stages) == 5
    assert bp.total_duration_seconds == 1800


def test_generate_blueprint_custom_duration() -> None:
    """Check how the focus profile divides a ten-minute request."""
    eng = BlueprintGenerator()
    bp = eng.generate_blueprint("focus", duration_seconds=600)
    assert bp.total_duration_seconds == 600
    assert sum(s["duration_seconds"] for s in bp.stages) == 600


def test_blueprint_from_template() -> None:
    """Build a session from a shared two-stage sleep template."""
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
    """Distinguish a stored blueprint from an unknown ID."""
    eng = BlueprintGenerator()
    bp = eng.generate_blueprint("meditation")
    result = eng.get_blueprint(bp.blueprint_id)
    assert result is not None
    assert result["goal"] == "meditation"
    assert eng.get_blueprint("nonexistent") is None


def test_list_blueprints_user_filter() -> None:
    """Compare the complete list with a single user's plans."""
    eng = BlueprintGenerator()
    eng.generate_blueprint("focus", user_id="u1")
    eng.generate_blueprint("sleep", user_id="u2")
    eng.generate_blueprint("focus", user_id="u1")
    all_bps = eng.list_blueprints()
    assert len(all_bps) == 3
    u1_bps = eng.list_blueprints(user_id="u1")
    assert len(u1_bps) == 2


def test_update_status() -> None:
    """Update an existing plan and check the missing-plan result."""
    eng = BlueprintGenerator()
    bp = eng.generate_blueprint("relaxation")
    result = eng.update_status(bp.blueprint_id, "active")
    assert result is not None
    assert result["status"] == "active"
    assert eng.update_status("nonexistent", "active") is None


def test_create_and_list_templates() -> None:
    """Filter shared templates by their declared goal."""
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
    """Check that a report inherits its plan's goal and appears in the user history."""
    eng = BlueprintGenerator()
    bp = eng.generate_blueprint("focus", user_id="u1")
    rec = eng.record_outcome(bp.blueprint_id, "u1", completed=True, self_report_score=8.0)
    assert rec.outcome_id
    assert rec.goal == "focus"
    outcomes = eng.list_outcomes(user_id="u1")
    assert len(outcomes) == 1


def test_predict_efficacy_no_data() -> None:
    """Check the sample count and confidence for an empty history."""
    eng = BlueprintGenerator()
    result = eng.predict_efficacy("focus")
    assert result["confidence"] == 0.0
    assert result["sample_size"] == 0


def test_predict_efficacy_with_outcomes() -> None:
    """Average two scores from completed sessions."""
    eng = BlueprintGenerator()
    bp = eng.generate_blueprint("focus", user_id="u1")
    eng.record_outcome(bp.blueprint_id, "u1", True, 9.0)
    eng.record_outcome(bp.blueprint_id, "u1", True, 7.0)
    result = eng.predict_efficacy("focus", "u1")
    assert result["predicted_score"] == 8.0
    assert result["confidence"] > 0


def test_recommend_goals() -> None:
    """Check that each recommendation identifies its goal."""
    eng = BlueprintGenerator()
    recs = eng.recommend_goals("u1")
    assert len(recs) >= 6
    assert all("goal" in r for r in recs)


def test_available_goals() -> None:
    """Expose the standard session goals through the generator."""
    eng = BlueprintGenerator()
    goals = eng.available_goals()
    goal_names = [g["goal"] for g in goals]
    assert "relaxation" in goal_names
    assert "focus" in goal_names
    assert "sleep" in goal_names


def test_all_goal_profiles_produce_stages() -> None:
    """Generate a schedule for every goal, including the custom fallback."""
    eng = BlueprintGenerator()
    for goal in SessionGoal:
        bp = eng.generate_blueprint(goal.value)
        assert len(bp.stages) >= 1


def test_shared_template_scales_stages_without_rewriting_the_original() -> None:
    """Reusing a template at two durations must preserve the original weights."""
    engine = BlueprintGenerator()
    stages = [
        {"stage": "warmup", "duration_seconds": 1},
        {"stage": "plateau", "duration_seconds": 3},
    ]
    template = engine.create_template("Two stages", "focus", stages)
    key = template.template_id
    first = engine.generate_blueprint("custom", 120, "first", key)
    second = engine.generate_blueprint("custom", 600, "second", key)
    assert first.goal == second.goal == "focus"
    assert [stage["duration_seconds"] for stage in first.stages] == [30, 90]
    assert [stage["duration_seconds"] for stage in second.stages] == [150, 450]
    stored = engine.get_template(key)
    assert stored is not None and stored["stages"] == stages
    assert engine.get_template("absent") is None


def test_owner_scoped_reads_updates_and_outcomes() -> None:
    """A different user cannot read or change the plan or infer its goal from a report."""
    engine = BlueprintGenerator()
    key = engine.generate_blueprint("meditation", user_id="author").blueprint_id
    assert engine.get_blueprint(key, owner="other") is None
    assert engine.update_status(key, "archived", owner="other") is None
    original = engine.get_blueprint(key, owner="author")
    assert original is not None and original["status"] == "ready"
    changed = engine.update_status(key, "active", owner="author")
    assert changed is not None and changed["status"] == "active"
    hidden = engine.record_outcome(key, "other", True, 8.0, owner="other")
    missing = engine.record_outcome("absent", "other", True, 8.0, owner="other")
    assert hidden.goal == missing.goal == "unknown"
    assert engine.list_outcomes(user_id="author") == []
    assert {row["outcome_id"] for row in engine.list_outcomes("other")} == {
        hidden.outcome_id,
        missing.outcome_id,
    }


def test_score_uses_only_matching_completed_self_reports() -> None:
    """Filter by user, completion and goal, then cap confidence as reports accumulate."""
    engine = BlueprintGenerator()
    focus = engine.generate_blueprint("focus", user_id="first").blueprint_id
    sleep = engine.generate_blueprint("sleep", user_id="first").blueprint_id
    other = engine.generate_blueprint("focus", user_id="second").blueprint_id
    engine.record_outcome(focus, "first", False, 1.0)
    engine.record_outcome(sleep, "first", True, 2.0)
    engine.record_outcome(other, "second", True, 3.0)
    engine.record_outcome(focus, "first", True, 9.0, evs_score=0.2, owner="first")
    assert engine.predict_efficacy("focus", "first") == {
        "goal": "focus",
        "sample_size": 1,
        "predicted_score": 9.0,
        "confidence": 0.05,
    }
    for _ in range(20):
        engine.record_outcome(focus, "first", True, 8.0)
    result = engine.predict_efficacy("focus", "first")
    assert result["sample_size"] == 21
    assert result["confidence"] == 1.0
    assert result["predicted_score"] == 8.05
    ranked = engine.recommend_goals("first")
    assert ranked[0]["goal"] == "focus"
    assert ranked[-1]["goal"] == "sleep"


def test_every_profile_preserves_short_and_uneven_durations() -> None:
    """Keep the requested length even when there are fewer seconds than stages."""
    engine = BlueprintGenerator()
    for goal in SessionGoal:
        for seconds in (1, 2, 7, 103, 599, 1800):
            plan = engine.generate_blueprint(goal.value, seconds)
            lengths = [stage["duration_seconds"] for stage in plan.stages]
            assert min(lengths) >= 0
            assert sum(lengths) == plan.total_duration_seconds == seconds


def test_template_boundaries_preserve_zero_and_fractional_weights() -> None:
    """Round half-second boundaries up without adding time to a zero-weight stage."""
    engine = BlueprintGenerator()
    template = engine.create_template(
        "Fractional",
        "sleep",
        [{"duration_seconds": value} for value in (0.1, 0, 0.2, 0.3)],
    )
    plan = engine.generate_blueprint("sleep", 3, template_id=template.template_id)
    assert [stage["duration_seconds"] for stage in plan.stages] == [1, 0, 1, 1]


def test_template_default_weight_and_large_integer_precision() -> None:
    """Keep a boundary just below half a second on the earlier whole second."""
    engine = BlueprintGenerator()
    template = engine.create_template(
        "Precise", "focus", [{"duration_seconds": 10**18}, {"duration_seconds": 10**18}, {}]
    )
    plan = engine.generate_blueprint("focus", 1, template_id=template.template_id)
    assert [stage["duration_seconds"] for stage in plan.stages] == [0, 1, 0]


def test_template_without_positive_weights_does_not_invent_stage_time() -> None:
    """Reject empty or all-zero templates before they can produce an incomplete plan."""
    engine = BlueprintGenerator()
    for weights in ([], [0, 0]):
        with pytest.raises(InvalidDuration, match="positive finite sum"):
            engine.create_template(
                "Unscheduled", "custom", [{"duration_seconds": weight} for weight in weights]
            )
    assert engine.list_templates() == []


def test_direct_generation_rejects_boolean_seconds() -> None:
    """The Python interface also requires a whole number of seconds."""
    with pytest.raises(InvalidDuration):
        BlueprintGenerator().generate_blueprint("focus", True)
