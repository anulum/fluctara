# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ARSIS editorial context tests
"""Exercise the public editorial context functions used by the ARSIS service."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from fluctara.intelligence import arsis, arsis_observations
from fluctara.intelligence.arsis_context import (
    biometric_goal_bonus,
    infer_state,
    normalise_goal,
    select_goal,
    time_bucket,
)
from tests.unit._module_copy import fresh_copy


@pytest.mark.parametrize(
    ("hour", "bucket"),
    [
        (0, "late_night"),
        (5, "early_morning"),
        (8, "morning"),
        (12, "afternoon"),
        (17, "evening"),
        (21, "night"),
    ],
)
def test_public_context_clock_buckets(hour: int, bucket: str) -> None:
    """The supplied context clock reaches all existing editorial schedule buckets."""
    assert time_bucket(datetime(2026, 10, 1, hour, tzinfo=UTC)) == bucket


@pytest.mark.parametrize(
    ("biometrics", "state"),
    [
        ({}, "unknown"),
        ({"stress_level": None}, "unknown"),
        ({"stress_level": 70.0}, "stressed"),
        ({"stress_level": 50.0}, "anxious"),
        ({"stress_level": 0.0}, "neutral"),
        ({"recovery_score": 0.0}, "fatigued"),
        ({"body_battery": 0.0}, "fatigued"),
        ({"hrv_rmssd": 50.0}, "calm"),
        ({"heart_rate": 85.0}, "alert"),
        ({"heart_rate": 70.0}, "neutral"),
    ],
)
def test_supplied_context_and_missing_values(
    biometrics: dict[str, float | None], state: str
) -> None:
    """Present zeros and omitted/null observations have distinct editorial semantics."""
    assert infer_state(biometrics) == state


@pytest.mark.parametrize(
    ("hour", "biometrics", "preferences", "goal"),
    [
        (12, {}, [], "focus"),
        (21, {}, [], "relaxation"),
        (12, {}, ["creativity"], "creativity"),
        (12, {"stress_level": 90.0}, [], "stress_relief"),
        (21, {"recovery_score": 0.0}, [], "sleep"),
        (12, {"body_battery": 0.0}, [], "relaxation"),
        (12, {"heart_rate": 100.0}, [], "focus"),
        (5, {"hrv_rmssd": 60.0}, [], "meditation"),
        (12, {"hrv_rmssd": 60.0}, [], "focus"),
    ],
)
def test_public_goal_selection(
    hour: int, biometrics: dict[str, float | None], preferences: list[str], goal: str
) -> None:
    """Stored goals and supplied observations feed editorial selection without defaults."""
    assert (
        select_goal(preferences, {}, biometrics, None, datetime(2026, 10, 1, hour, tzinfo=UTC))
        == goal
    )


def test_requested_and_scheduled_goals_have_priority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Explicit goals, observation fallback, and ARSIS lifecycle/preference getters hold."""
    now = datetime(2026, 10, 1, 12, tzinfo=UTC)
    assert select_goal([], {"afternoon_goal": "sleep"}, {}, "focus", now) == "focus"
    assert select_goal([], {"afternoon_goal": "sleep"}, {}, None, now) == "sleep"
    assert normalise_goal(" relax ") == "relaxation"
    assert normalise_goal(42) is None
    assert normalise_goal("unrecognised") is None

    without_engine = fresh_copy(arsis_observations, monkeypatch, modules={"fluctara_engine": None})
    assert without_engine._rust_weighted_mean is None
    assert without_engine.mean_score([]) is None
    assert without_engine.mean_score([0.25, 0.75]) == pytest.approx(0.5)
    assert arsis_observations.mean_score([0.25, 0.75]) == pytest.approx(0.5)

    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    arsis.reset_arsis_service()
    try:
        assert arsis.existing_arsis_service() is None
        service = arsis.get_arsis_service()
        assert arsis.existing_arsis_service() is service
        assert service.status()["initialized"] is True
        assert len(service.get_available_goals()["goals"]) > 0
        assert len(service.get_available_protocols()["protocols"]) > 0
        service.update_preferences("u-pref", preferred_goals=["focus"])
        prefs = service.get_preferences("u-pref")
        assert prefs["preferred_goals"] == ["focus"]
        prefs["preferred_goals"].append("mutated")
        assert service.get_preferences("u-pref")["preferred_goals"] == ["focus"]
        recs = service.get_recommendations("u-pref", requested_goal="focus", num_recommendations=5)
        assert any(
            "Matches stored user preference" in item["reasoning"]
            for item in recs["recommendations"]
        )
        arsis.reset_arsis_service()
        reopened = arsis.existing_arsis_service()
        assert reopened is not None
        assert reopened.get_preferences("u-pref")["preferred_goals"] == ["focus"]
    finally:
        arsis.reset_arsis_service()


@pytest.mark.parametrize(
    ("goal", "context", "bonus"),
    [
        ("stress_relief", {"stress_level": 55.0}, 0.08),
        ("sleep", {"sleep_quality": 0.0}, 0.10),
        ("sleep", {"body_battery": 0.0}, 0.10),
        ("focus", {"recovery_score": 65.0}, 0.08),
        ("energy", {"body_battery": 0.0}, 0.06),
        ("energy", {"body_battery": 50.0}, 0.0),
        ("sleep", {}, 0.0),
        ("focus", {}, 0.0),
        ("energy", {}, 0.0),
        ("relaxation", {}, 0.0),
        ("creativity", {}, 0.0),
    ],
)
def test_editorial_bonus_requires_supplied_input(
    goal: str, context: dict[str, float | None], bonus: float
) -> None:
    """Only supplied qualifying values contribute to the editorial rank adjustment."""
    assert biometric_goal_bonus(goal, context) == bonus
