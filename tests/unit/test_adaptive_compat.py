# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adaptive compatibility service tests
"""Behaviour of :mod:`fluctara.intelligence.adaptive_compat` under a controlled clock.

The service reads the wall clock for session timestamps and time-of-day effectiveness,
so every test fixes it; scores are checked against the compiled engine where it is
installed and against its documented rule everywhere.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, tzinfo
from typing import Any, ClassVar, Self

import pytest

from fluctara.intelligence import adaptive_compat
from fluctara.intelligence.adaptive import OptimizationGoal
from fluctara.intelligence.adaptive_compat import (
    AdaptiveCompatibilityService,
    AdaptiveSessionRecord,
    ResponsePattern,
    UserProfile,
    get_adaptive_service,
)
from tests.unit._module_copy import fresh_copy


class _Clock(datetime):
    """A datetime whose ``now`` returns the time a test sets."""

    current: ClassVar[datetime] = datetime(2026, 9, 14, 9, 0, tzinfo=UTC)

    @classmethod
    def now(cls, tz: tzinfo | None = None) -> Self:
        """Return the fixed time."""
        return cls.fromtimestamp(cls.current.timestamp(), tz=UTC)


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> Iterator[type[_Clock]]:
    """Freeze the service's clock at 09:00 UTC for each test."""
    monkeypatch.setattr(adaptive_compat, "datetime", _Clock)
    _Clock.current = datetime(2026, 9, 14, 9, 0, tzinfo=UTC)
    yield _Clock


def _at(hour: int) -> None:
    """Move the frozen clock to ``hour`` o'clock UTC."""
    _Clock.current = datetime(2026, 9, 14, hour, 0, tzinfo=UTC)


def _session(user: str = "u", protocol: str = "alpha_reset", **changes: Any) -> dict[str, Any]:
    """Return a session payload in percentages with optional changes."""
    payload: dict[str, Any] = {
        "session_id": "s",
        "user_id": user,
        "protocol_name": protocol,
        "duration_seconds": 900.0,
        "phases_completed": 3,
        "total_phases": 3,
        "peak_entrainment": 80.0,
        "average_entrainment": 70.0,
        "final_entrainment": 65.0,
        "peak_coherence": 60.0,
        "average_coherence": 55.0,
        "modality_scores": {"audio_binaural": 80.0},
        "user_rating": 4.0,
        "user_comfort": 50.0,
        "parameters": {},
    }
    payload.update(changes)
    return payload


def _record(**changes: Any) -> AdaptiveSessionRecord:
    """Return a stored session record with optional changes."""
    fields: dict[str, Any] = {
        "session_id": "s",
        "user_id": "u",
        "timestamp": datetime(2026, 9, 14, 9, 0, tzinfo=UTC),
        "protocol_name": "alpha_reset",
        "duration_seconds": 900.0,
        "phases_completed": 3,
        "total_phases": 3,
        "peak_entrainment": 80.0,
        "average_entrainment": 70.0,
        "final_entrainment": 65.0,
        "peak_coherence": 60.0,
        "average_coherence": 55.0,
        "modality_scores": {},
    }
    fields.update(changes)
    return AdaptiveSessionRecord(**fields)


def test_scores_accept_ratios_or_percentages_and_clamp_to_the_percentage_range() -> None:
    """Values above one are percentages; percentages are clamped to 0–100."""
    assert adaptive_compat._score_ratio(None) == 0.0
    assert adaptive_compat._score_ratio(0.4) == 0.4
    assert adaptive_compat._score_ratio(1.0) == 1.0
    assert adaptive_compat._score_ratio(40.0) == 0.4
    assert adaptive_compat._score_percent(0.25) == 25.0
    assert adaptive_compat._score_percent(250.0) == 100.0
    assert adaptive_compat._score_percent(-3.0) == 0.0
    assert adaptive_compat._mean([]) == 0.0


def _python_scores(monkeypatch: pytest.MonkeyPatch, record: AdaptiveSessionRecord) -> list[float]:
    """Return the NumPy-free rule's score of ``record`` for every goal."""
    monkeypatch.setattr(adaptive_compat, "_HAS_RUST", False)
    service = AdaptiveCompatibilityService()
    return [service._score_record(record, goal) for goal in OptimizationGoal]


def test_python_scores_follow_the_documented_rule_per_goal(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each goal weighs clamped percentages as the compiled engine documents."""
    record = _record(duration_seconds=1200.0, user_comfort=0.9)
    scores = dict(zip(OptimizationGoal, _python_scores(monkeypatch, record), strict=True))
    assert scores[OptimizationGoal.MAXIMIZE_ENTRAINMENT] == pytest.approx(80 * 0.6 + 70 * 0.4)
    assert scores[OptimizationGoal.MAXIMIZE_COHERENCE] == 60.0
    assert scores[OptimizationGoal.BALANCE_COMFORT] == pytest.approx(70 * 0.5 + 90 * 0.5)
    assert scores[OptimizationGoal.MINIMIZE_TIME] == pytest.approx(70 / 20 * 100)
    assert scores[OptimizationGoal.DEEP_STATE] == pytest.approx(80 * 0.8 + 60 * 0.2)
    assert scores[OptimizationGoal.QUICK_RECOVERY] == pytest.approx(70 * 0.5 + 65 * 0.5)


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"peak_entrainment": 250.0, "peak_coherence": -4.0, "user_comfort": 180.0},
        {"duration_seconds": 30.0, "average_entrainment": 0.35, "final_entrainment": 0.5},
    ],
)
def test_python_scores_equal_the_compiled_engine(
    monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any]
) -> None:
    """Out-of-range scores are clamped the same way on both backends."""
    if not adaptive_compat._HAS_RUST:
        pytest.skip("parity is measured against the compiled engine")
    record = _record(**changes)
    compiled = [
        AdaptiveCompatibilityService()._score_record(record, goal) for goal in OptimizationGoal
    ]
    assert _python_scores(monkeypatch, record) == pytest.approx(compiled, abs=1e-9)


def test_compiled_scoring_receives_the_goal_code_and_clamped_metrics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The engine call gets goal codes 0–4 (255 for quick recovery) and percentages in order."""
    calls: list[tuple[int, list[float]]] = []

    def score(goal: int, metrics: list[float]) -> float:
        """Record the call and return a marker score."""
        calls.append((goal, metrics))
        return 42.0

    monkeypatch.setattr(adaptive_compat, "_HAS_RUST", True)
    monkeypatch.setattr(adaptive_compat, "_rust_score_record", score, raising=False)
    service = AdaptiveCompatibilityService()
    record = _record(peak_entrainment=250.0, user_comfort=0.9, duration_seconds=600.0)
    assert [service._score_record(record, goal) for goal in OptimizationGoal] == [42.0] * 6
    assert [goal for goal, _ in calls] == [0, 3, 1, 2, 4, 255]
    assert calls[0][1] == [100.0, 70.0, 65.0, 60.0, 90.0, 600.0]


def test_profile_learning_follows_session_scores_comfort_and_parameters() -> None:
    """A session moves modality, time-of-day, intensity, ramp, rate, sensitivity and alpha."""
    service = AdaptiveCompatibilityService()
    service.record_session(
        **_session(
            user_comfort=90.0,
            parameters={
                "ramp_duration": 60.0,
                "adaptation_rate": 0.3,
                "frequency_offset": -1.5,
                "alpha_peak": 10.5,
            },
        )
    )
    profile = service.get_or_create_profile("u")
    assert profile.modality_effectiveness["audio_binaural"] == pytest.approx(0.5 + 0.1 * 0.3)
    assert profile.morning_effectiveness == pytest.approx(0.5 + 0.1 * 0.2)
    assert profile.intensity_preference == pytest.approx(0.55)
    assert profile.optimal_ramp_duration == pytest.approx(30.0 + 0.1 * 30.0)
    assert profile.adaptation_rate == pytest.approx(0.1 + 0.1 * 0.2)
    assert profile.frequency_sensitivity == pytest.approx(1.0 + 0.1 * 0.5)
    assert profile.individual_alpha_freq == 10.5
    _at(14)
    service.record_session(**_session(user_comfort=0.1, parameters={"alpha_peak": 9.5}))
    assert profile.intensity_preference == pytest.approx(0.5)
    assert profile.afternoon_effectiveness > 0.5
    assert profile.individual_alpha_freq == pytest.approx(10.5 + 0.12 * (9.5 - 10.5))
    _at(22)
    before = profile.intensity_preference
    service.record_session(**_session(user_comfort=None))
    service.record_session(**_session(user_comfort=50.0))
    assert profile.evening_effectiveness > 0.5
    assert profile.intensity_preference == before
    assert profile.sessions_analyzed == 4


@pytest.mark.parametrize(
    ("effectiveness", "duration", "pattern"),
    [
        ({}, 300.0, ResponsePattern.FAST_RESPONDER),
        ({}, 2400.0, ResponsePattern.SLOW_RESPONDER),
        ({}, 900.0, ResponsePattern.MULTIMODAL),
        (
            dict.fromkeys(("audio_binaural", "audio_isochronic", "audio_spatial"), 0.9),
            900.0,
            ResponsePattern.AUDIO_DOMINANT,
        ),
        (
            dict.fromkeys(("visual_photic", "visual_color", "visual_geometric"), 0.7)
            | dict.fromkeys(("haptic_apollo", "haptic_vibrotactile"), 0.4),
            1500.0,
            ResponsePattern.ADAPTIVE,
        ),
        (
            dict.fromkeys(("visual_photic", "visual_color", "visual_geometric"), 0.7)
            | dict.fromkeys(("haptic_apollo", "haptic_vibrotactile"), 0.4),
            900.0,
            ResponsePattern.MULTIMODAL,
        ),
    ],
)
def test_response_pattern_follows_group_spread_dominance_and_length(
    effectiveness: dict[str, float], duration: float, pattern: ResponsePattern
) -> None:
    """Even groups classify by length, a strong group dominates, wide spreads adapt."""
    service = AdaptiveCompatibilityService()
    levels = {modality: 0.5 for modality in service.DEFAULT_MODALITIES} | effectiveness
    assert service._classify_response_pattern(levels, duration) is pattern


def test_optimisation_uses_profile_defaults_until_three_sessions() -> None:
    """Short histories get profile-based parameters shaped by the response pattern."""
    service = AdaptiveCompatibilityService()
    first = service.optimize_protocol("u", "alpha_reset", OptimizationGoal.BALANCE_COMFORT)
    assert first["confidence"] == 0.3
    assert first["rationale"] == ["Insufficient session history (0/3)"]
    assert first["optimized_parameters"]["ramp_duration"] == 30.0
    assert first["predicted_effectiveness"] == 25.0
    profile = service.get_or_create_profile("u")
    profile.response_pattern = ResponsePattern.SLOW_RESPONDER
    slow = service.optimize_protocol("u", "alpha_reset", OptimizationGoal.MAXIMIZE_ENTRAINMENT)
    assert slow["optimized_parameters"]["phase_duration_multiplier"] == 1.3
    assert "Extended durations for slow responder" in slow["rationale"]
    profile.response_pattern = ResponsePattern.FAST_RESPONDER
    fast = service.optimize_protocol("u", "alpha_reset", OptimizationGoal.MINIMIZE_TIME)
    assert fast["optimized_parameters"]["phase_duration_multiplier"] == 0.8
    assert "Reduced durations for fast responder" in fast["rationale"]


def test_optimisation_after_three_sessions_applies_the_alpha_peak_to_alpha_protocols() -> None:
    """With history the optimiser suggests parameters, and alpha protocols follow the IAF."""
    service = AdaptiveCompatibilityService()
    for _ in range(3):
        service.record_session(**_session(parameters={"alpha_peak": 11.0}))
        service.record_session(**_session(protocol="theta_drift"))
    alpha = service.optimize_protocol("u", "alpha_reset", OptimizationGoal.DEEP_STATE)
    assert alpha["optimized_parameters"]["frequency_offset"] == pytest.approx(1.0)
    assert "Applied IAF adjustment: 11.00 Hz" in alpha["rationale"]
    assert "Applied morning effectiveness adjustment" in alpha["rationale"]
    theta = service.optimize_protocol("u", "theta_drift", OptimizationGoal.QUICK_RECOVERY)
    assert not any("IAF" in item for item in theta["rationale"])
    assert len(theta["alternative_protocols"]) == 2
    assert "theta_drift" not in theta["alternative_protocols"]


@pytest.mark.parametrize(
    ("goal", "expected"),
    [
        (OptimizationGoal.MAXIMIZE_ENTRAINMENT, {"intensity": 0.6, "adaptation_rate": 0.13}),
        (OptimizationGoal.MINIMIZE_TIME, {"ramp_duration": 24.0, "phase_duration_multiplier": 0.7}),
        (OptimizationGoal.MAXIMIZE_COHERENCE, {"intensity": 0.45, "adaptation_rate": 0.08}),
        (OptimizationGoal.BALANCE_COMFORT, {"intensity": 0.5, "ramp_duration": 40.0}),
        (OptimizationGoal.DEEP_STATE, {"ramp_duration": 60.0, "phase_duration_multiplier": 1.5}),
        (OptimizationGoal.QUICK_RECOVERY, {"ramp_duration": 20.0, "intensity": 0.4}),
    ],
)
def test_goal_adjustments_shift_parameters(
    goal: OptimizationGoal, expected: dict[str, float]
) -> None:
    """Each goal nudges the parameters it cares about within their bounds."""
    service = AdaptiveCompatibilityService()
    profile = service.get_or_create_profile("u")
    params = {
        "intensity": 0.5,
        "ramp_duration": 40.0,
        "frequency_offset": 0.0,
        "adaptation_rate": 0.1,
        "phase_duration_multiplier": 1.0,
    }
    adjusted = service._apply_goal_adjustments(params, goal, profile)
    for key, value in expected.items():
        assert adjusted[key] == pytest.approx(value), key


def test_goal_adjustments_cover_every_goal() -> None:
    """The adjustment chain ends in the last goal, so a new goal must be added there first."""
    assert set(OptimizationGoal) == {
        OptimizationGoal.MAXIMIZE_ENTRAINMENT,
        OptimizationGoal.MINIMIZE_TIME,
        OptimizationGoal.MAXIMIZE_COHERENCE,
        OptimizationGoal.BALANCE_COMFORT,
        OptimizationGoal.DEEP_STATE,
        OptimizationGoal.QUICK_RECOVERY,
    }


@pytest.mark.parametrize(("hour", "note"), [(8, "morning"), (13, "afternoon"), (3, "evening")])
def test_optimisation_uses_utc_without_a_zone(hour: int, note: str) -> None:
    """Effectiveness comes from the bucket of the current UTC hour."""
    service = AdaptiveCompatibilityService()
    profile = service.get_or_create_profile("u")
    profile.morning_effectiveness, profile.afternoon_effectiveness = 0.9, 0.6
    profile.evening_effectiveness = 0.3
    _at(hour)
    result = service.optimize_protocol("u", "alpha_reset", OptimizationGoal.BALANCE_COMFORT)
    assert (
        result["predicted_effectiveness"] == {"morning": 45, "afternoon": 30, "evening": 15}[note]
    )


def test_modality_recommendations_add_target_bonuses_and_synergies_in_order() -> None:
    """Scores add target bonuses and synergy with the best three modalities scored so far.

    As in the original, synergy depends on evaluation order: photic light gains from
    isochronic audio scored before it, while isochronic audio met only binaural audio.
    """
    service = AdaptiveCompatibilityService()
    ranked = service.recommend_modalities("u", "gamma_40", max_modalities=5)
    scores = {item["modality"]: item["score"] for item in ranked}
    assert ranked[0]["modality"] == "visual_photic"
    assert scores["visual_photic"] == pytest.approx(0.5 + 0.2 + 0.25)
    assert scores["audio_isochronic"] == pytest.approx(0.5 + 0.2 - 0.05)
    assert scores["neurofeedback_hrv"] == pytest.approx(0.5 + 0.25)
    assert ranked[0]["recommended_intensity"] == pytest.approx(0.5 * (0.8 + 0.4 * 0.95))
    assert len(service.recommend_modalities("u", "alpha", max_modalities=0)) == 1


@pytest.mark.parametrize(
    ("goal", "pattern", "phases", "ramp_scale"),
    [
        (OptimizationGoal.DEEP_STATE, ResponsePattern.SLOW_RESPONDER, 5, 1.5),
        (OptimizationGoal.QUICK_RECOVERY, ResponsePattern.FAST_RESPONDER, 3, 0.7),
        (OptimizationGoal.BALANCE_COMFORT, ResponsePattern.MULTIMODAL, 4, 1.0),
    ],
)
def test_generated_protocols_follow_goal_structure_and_responder_ramps(
    goal: OptimizationGoal, pattern: ResponsePattern, phases: int, ramp_scale: float
) -> None:
    """Deep state has five phases, quick recovery three, others four; ramps follow the pattern."""
    service = AdaptiveCompatibilityService()
    service.get_or_create_profile("u").response_pattern = pattern
    protocol = service.generate_custom_protocol("u", "theta", 60.0, goal)
    assert len(protocol["phases"]) == phases
    assert sum(phase["duration_seconds"] for phase in protocol["phases"]) == pytest.approx(3600.0)
    assert protocol["phases"][0]["ramp_duration"] == pytest.approx(30.0 * ramp_scale)
    assert protocol["frequency_adjustment"] == 0.0


def test_generated_alpha_protocols_apply_the_alpha_peak() -> None:
    """Alpha and SMR targets shift by the individual alpha frequency."""
    service = AdaptiveCompatibilityService()
    service.get_or_create_profile("u").individual_alpha_freq = 9.2
    for target in ("alpha", "smr"):
        protocol = service.generate_custom_protocol(
            "u", target, 20.0, OptimizationGoal.MAXIMIZE_ENTRAINMENT
        )
        assert protocol["frequency_adjustment"] == pytest.approx(-0.8)


def test_insights_without_history_ask_for_sessions() -> None:
    """A new user gets a prompt instead of figures."""
    insights = AdaptiveCompatibilityService().get_user_insights("u")
    assert insights["sessions_completed"] == 0
    assert insights["recommendations"] == ["Complete a few sessions to build your profile"]


def test_insights_report_percentages_whatever_unit_the_sessions_used() -> None:
    """Ratio and percentage sessions average to one percentage with a matching best session."""
    service = AdaptiveCompatibilityService()
    service.record_session(**_session(average_entrainment=0.9))
    _at(14)
    service.record_session(**_session(average_entrainment=30.0))
    _at(21)
    service.record_session(**_session(average_entrainment=0.3))
    insights = service.get_user_insights("u")
    assert insights["average_entrainment"] == pytest.approx(50.0)
    assert insights["best_session"]["score"] == 90.0
    assert insights["best_time_of_day"] == "morning"
    assert "Average entrainment score: 50.0" in insights["insights"]
    assert "Try increasing intensity gradually" not in insights["recommendations"]


def test_insights_recommendations_follow_pattern_level_and_neurofeedback() -> None:
    """Slow responders, low entrainment and strong neurofeedback each add advice."""
    service = AdaptiveCompatibilityService()
    service.record_session(
        **_session(
            average_entrainment=20.0,
            duration_seconds=2400.0,
            modality_scores={},
            parameters={"alpha_peak": 10.0},
        )
    )
    profile = service.get_or_create_profile("u")
    profile.modality_effectiveness["neurofeedback_eeg"] = 0.8
    insights = service.get_user_insights("u")
    assert profile.response_pattern is ResponsePattern.SLOW_RESPONDER
    assert insights["recommendations"] == [
        "Consider longer session durations for better results",
        "Try increasing intensity gradually",
        "Focus on neurofeedback_eeg which works best for you",
        "You respond well to neurofeedback-based protocols",
    ]
    assert "Your individual alpha frequency: 10.00 Hz" in insights["insights"]


def test_insights_without_advice_report_stable_tuning() -> None:
    """A good, even history needs no change."""
    service = AdaptiveCompatibilityService()
    service.record_session(**_session(average_entrainment=80.0, modality_scores={}))
    assert service.get_user_insights("u")["recommendations"] == [
        "Current protocol tuning is stable; continue building session history"
    ]


def test_profile_export_round_trips_through_import() -> None:
    """An export imported onto another account reproduces the profile there."""
    service = AdaptiveCompatibilityService()
    service.record_session(**_session(parameters={"alpha_peak": 10.4}))
    exported = service.export_profile("u")
    assert exported["session_count"] == 1
    assert service.import_profile(exported, owner="v") is True
    assert service.export_profile("v")["profile"] | {"user_id": "u", "updated_at": ""} == (
        exported["profile"] | {"updated_at": ""}
    )


def test_import_defaults_missing_fields_and_normalises_timestamps() -> None:
    """Missing values take the neutral defaults; naive timestamps are read as UTC."""
    service = AdaptiveCompatibilityService()
    assert service.import_profile({}, owner="u") is False
    assert service.import_profile({"profile": {}}, owner="u") is False
    assert service.import_profile({"profile": {"created_at": "2026-01-02T03:04:05"}}, owner="u")
    profile = service.get_or_create_profile("u")
    assert profile.created_at == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    assert set(profile.modality_effectiveness) == set(service.DEFAULT_MODALITIES)
    assert profile.individual_alpha_freq is None
    aware = "2026-01-02T03:04:05+02:00"
    assert service.import_profile({"profile": {"created_at": aware, "sessions_analyzed": 2}}, "u")
    assert service.get_or_create_profile("u").created_at.utcoffset() is not None
    assert service.import_profile({"profile": {"created_at": ""}}, "u")
    assert service.get_or_create_profile("u").created_at == _Clock.current


def test_restore_replays_history_once_and_leaves_live_users_alone() -> None:
    """Persisted entries rebuild a missing user; a user already live is not overwritten."""
    service = AdaptiveCompatibilityService()
    profile = UserProfile(user_id="r", created_at=_Clock.current, updated_at=_Clock.current)
    entry = (
        _record(user_id="r"),
        {
            "intensity": 0.5,
            "ramp_duration": 30.0,
            "frequency_offset": 0.0,
            "adaptation_rate": 0.1,
            "phase_duration_multiplier": 1.0,
        },
    )
    service.restore_user(profile, [entry])
    assert service.has_user("r")
    service.restore_user(UserProfile("r", _Clock.current, _Clock.current), [entry, entry])
    assert service.get_user_insights("r")["sessions_completed"] == 1
    assert service.last_replay_entry("r")[0].user_id == "r"


def test_service_provider_reuses_one_instance(monkeypatch: pytest.MonkeyPatch) -> None:
    """The provider builds once, handles absent-engine fallback, and erases user state."""
    without = fresh_copy(adaptive_compat, monkeypatch, modules={"fluctara_engine": None})
    assert without._HAS_RUST is False
    assert without.AdaptiveCompatibilityService()._score_record(
        _record(), OptimizationGoal.MAXIMIZE_ENTRAINMENT
    ) == pytest.approx(80 * 0.6 + 70 * 0.4)

    monkeypatch.setattr(adaptive_compat, "_service", None)
    assert adaptive_compat.erase_user_data("p") == 0
    first = get_adaptive_service()
    assert get_adaptive_service() is first
    assert get_adaptive_service().get_profile_payload("p")["profile"]["sessions_analyzed"] == 0
    first.record_session(**_session(user="p"))
    first.record_session(**_session(user="keep"))
    assert adaptive_compat.erase_user_data("p") == 8
    assert not first.has_user("p")
    assert adaptive_compat.erase_user_data("p") == 0
    assert first.has_user("keep")

    empty_service = AdaptiveCompatibilityService()
    empty_service.get_user_insights("empty_hist")
    assert empty_service.erase_user("empty_hist") == 2
