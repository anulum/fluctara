# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adaptive learning across account zones
"""Exercise replay and current predictions against a real account."""

import pytest

from fluctara.intelligence.adaptive import OptimizationGoal
from fluctara.intelligence.adaptive_compat import AdaptiveCompatibilityService
from tests.account_clock import create_clock_account, set_local_hour
from tests.unit.test_adaptive_compat import _session


def test_learning_follows_preferences_and_replays_utc_once() -> None:
    """Retain a session's contribution exactly once through restore and a zone change."""
    owner = create_clock_account()
    original = AdaptiveCompatibilityService()
    original.record_session(**_session(owner, parameters={"adaptation_rate": 0.2}))
    profile = original.get_or_create_profile(owner)
    entry = original.last_replay_entry(owner)
    hour = entry[0].timestamp.hour
    set_local_hour(owner, hour, 21)
    service = AdaptiveCompatibilityService()
    service.restore_user(profile, [entry])
    goal = OptimizationGoal.BALANCE_COMFORT
    assert service.optimize_protocol(owner, "alpha_reset", goal)["predicted_effectiveness"] == 26
    assert service.get_user_insights(owner)["best_time_of_day"] == "evening"
    assert profile.morning_effectiveness == 0.5
    assert profile.adaptation_rate == pytest.approx(0.11)
    set_local_hour(owner, hour, 14)
    service.record_session(**_session(owner, session_id="second"))
    assert service.get_user_insights(owner)["best_time_of_day"] == "afternoon"
    assert profile.evening_effectiveness == 0.5
    assert profile.afternoon_effectiveness == pytest.approx(0.52 + 0.11 * 0.18)
    assert service.optimize_protocol(owner, "alpha_reset", goal)["predicted_effectiveness"] == 26.99
    assert profile.sessions_analyzed == 2
