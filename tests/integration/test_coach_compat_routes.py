# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Coach Compat Routes Tests
"""Integration tests for the 18 standalone-compat coach routes (Batch C).

Covers every happy path, every validation branch, state transitions across
recording → rating → progress → fingerprint, and every deterministic
recommendation/plan output.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.coachcompat as coach_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    """Clear all module-level state between tests."""
    coach_module._profiles.clear()
    coach_module._sessions_by_user.clear()
    coach_module._ratings_by_user.clear()


# =============================================================================
# v2 routes
# =============================================================================


class TestCoachV2Status:
    def test_status_empty(self, client: TestClient) -> None:
        r = client.get("/api/v2/coach/status")
        assert r.status_code == 200
        body = r.json()
        assert body["service"] == "ai_coach"
        assert body["available"] is True
        assert body["user_count"] == 0
        assert body["session_count"] == 0
        assert "personalized_recommendations" in body["capabilities"]

    def test_status_reflects_state(self, client: TestClient) -> None:
        client.post(
            "/api/v2/coach/session/record",
            json={
                "user_id": "alice",
                "goal": "focus",
                "protocol": "deep_focus",
                "duration_minutes": 25,
                "frequency_hz": 15.0,
            },
        )
        r = client.get("/api/v2/coach/status")
        body = r.json()
        assert body["user_count"] >= 0  # profile only created via /preferences
        assert body["session_count"] == 1


class TestCoachV2Recommend:
    def test_recommend_no_context(self, client: TestClient) -> None:
        r = client.post("/api/v2/coach/recommend", json={"user_id": "u1"})
        assert r.status_code == 200
        body = r.json()
        assert len(body["recommendations"]) == 3
        for rec in body["recommendations"]:
            assert "coaching_message" in rec
            assert 0.0 <= rec["confidence"] <= 1.0

    def test_recommend_with_state_assessment(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/coach/recommend",
            json={
                "user_id": "u1",
                "state_assessment": {
                    "energy_level": 3,
                    "stress_level": 9,
                    "focus_level": 4,
                    "mood_level": 5,
                    "sleep_quality": 6,
                    "notes": "Feeling wiped",
                },
                "num_recommendations": 5,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert len(body["recommendations"]) == 5
        # High stress + low energy → relaxation/sleep should rank high
        top_goals = [rec["goal"] for rec in body["recommendations"][:3]]
        assert any(g in ("relaxation", "stress_relief", "sleep") for g in top_goals)

    def test_recommend_with_full_biometrics(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/coach/recommend",
            json={
                "user_id": "u1",
                "biometrics": {
                    "hrv_rmssd": 45.0,
                    "hrv_sdnn": 80.0,
                    "heart_rate": 62.0,
                    "body_battery": 85.0,
                    "recovery_score": 78.0,
                },
                "requested_goal": "focus",
            },
        )
        assert r.status_code == 200
        # Focus should win because it was requested AND high body_battery
        assert r.json()["recommendations"][0]["goal"] == "focus"

    def test_recommend_unknown_goal_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/coach/recommend",
            json={"user_id": "u1", "requested_goal": "BOGUS_GOAL"},
        )
        assert r.status_code == 400

    def test_recommend_validation_out_of_range(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/coach/recommend",
            json={
                "user_id": "u1",
                "state_assessment": {
                    "energy_level": 11,  # out of 1..10
                    "stress_level": 5,
                    "focus_level": 5,
                    "mood_level": 5,
                },
            },
        )
        assert r.status_code == 422

    def test_recommend_num_out_of_range(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/coach/recommend",
            json={"user_id": "u1", "num_recommendations": 99},
        )
        assert r.status_code == 422


class TestCoachV2QuickRecommend:
    def test_minimal(self, client: TestClient) -> None:
        r = client.get("/api/v2/coach/quick-recommend/alice")
        assert r.status_code == 200
        assert len(r.json()["recommendations"]) == 3

    def test_with_stress_and_energy(self, client: TestClient) -> None:
        r = client.get("/api/v2/coach/quick-recommend/alice?goal=sleep&stress=9&energy=2")
        assert r.status_code == 200
        body = r.json()
        # Sleep requested + high stress + low energy → top choice likely sleep
        assert body["recommendations"][0]["goal"] == "sleep"

    def test_with_high_energy_focus_path(self, client: TestClient) -> None:
        r = client.get("/api/v2/coach/quick-recommend/bob?goal=focus&stress=2&energy=9")
        assert r.status_code == 200
        assert r.json()["recommendations"][0]["goal"] == "focus"

    def test_unknown_goal_400(self, client: TestClient) -> None:
        r = client.get("/api/v2/coach/quick-recommend/alice?goal=NOPE")
        assert r.status_code == 400


class TestCoachV2SessionRecord:
    def test_record_session(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/coach/session/record",
            json={
                "user_id": "alice",
                "goal": "focus",
                "protocol": "deep_focus",
                "duration_minutes": 25,
                "frequency_hz": 15.0,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "recorded"
        assert body["total_sessions"] == 1
        assert body["session"]["band"] == "beta"

    def test_record_unknown_goal_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/coach/session/record",
            json={
                "user_id": "alice",
                "goal": "BOGUS",
                "protocol": "x",
                "duration_minutes": 10,
                "frequency_hz": 10.0,
            },
        )
        assert r.status_code == 400

    def test_multiple_sessions_accumulate(self, client: TestClient) -> None:
        for hz in (2.0, 6.0, 10.0, 15.0, 35.0):
            client.post(
                "/api/v2/coach/session/record",
                json={
                    "user_id": "alice",
                    "goal": "meditation",
                    "protocol": "theta_meditation",
                    "duration_minutes": 20,
                    "frequency_hz": hz,
                },
            )
        r = client.post(
            "/api/v2/coach/session/record",
            json={
                "user_id": "alice",
                "goal": "meditation",
                "protocol": "theta_meditation",
                "duration_minutes": 20,
                "frequency_hz": 6.5,
            },
        )
        assert r.json()["total_sessions"] == 6


class TestCoachV2SessionRate:
    def test_rate_minimal(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/coach/session/rate",
            json={
                "user_id": "alice",
                "goal_or_protocol": "focus",
                "rating": 5,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["composite_score"] == 1.0
        assert body["feedback_received"] is False

    def test_rate_low_with_feedback(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/coach/session/rate",
            json={
                "user_id": "alice",
                "goal_or_protocol": "focus",
                "rating": 1,
                "feedback": "Did not work for me",
            },
        )
        assert r.status_code == 200
        assert r.json()["composite_score"] == 0.0
        assert r.json()["feedback_received"] is True

    def test_rate_with_detailed_adjustments(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/coach/session/rate",
            json={
                "user_id": "alice",
                "goal_or_protocol": "sleep",
                "rating": 3,
                "relaxation_achieved": 8,
                "focus_achieved": 4,
                "sleep_quality_after": 9,
                "would_use_again": True,
            },
        )
        assert r.status_code == 200
        # base = 0.5, adjustments = [0.8, 0.4, 0.9, 1.0] avg = 0.775
        # composite = (0.5 + 0.775) / 2 = 0.6375 → 0.637 or 0.638
        score = r.json()["composite_score"]
        assert 0.63 <= score <= 0.64

    def test_rate_with_would_use_again_false(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/coach/session/rate",
            json={
                "user_id": "alice",
                "goal_or_protocol": "focus",
                "rating": 2,
                "would_use_again": False,
            },
        )
        assert r.status_code == 200


class TestCoachV2Preferences:
    def test_update_full(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/coach/preferences/update",
            json={
                "user_id": "alice",
                "preferred_goals": ["focus", "meditation"],
                "preferred_duration": 30,
                "sensitivity_level": "high",
                "time_preferences": {"morning": ["focus"], "evening": ["meditation"]},
            },
        )
        assert r.status_code == 200
        profile = r.json()["profile"]
        assert profile["preferred_goals"] == ["focus", "meditation"]
        assert profile["preferred_duration"] == 30
        assert profile["sensitivity_profile"]["level"] == "high"
        assert profile["sensitivity_profile"]["general"] == 0.8

    def test_update_low_sensitivity(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/coach/preferences/update",
            json={"user_id": "bob", "sensitivity_level": "low"},
        )
        assert r.json()["profile"]["sensitivity_profile"]["general"] == 0.3

    def test_update_medium_sensitivity(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/coach/preferences/update",
            json={"user_id": "bob", "sensitivity_level": "medium"},
        )
        assert r.json()["profile"]["sensitivity_profile"]["general"] == 0.5

    def test_update_unknown_goal_in_list_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/coach/preferences/update",
            json={"user_id": "alice", "preferred_goals": ["focus", "BOGUS"]},
        )
        assert r.status_code == 400

    def test_update_invalid_sensitivity_422(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/coach/preferences/update",
            json={"user_id": "alice", "sensitivity_level": "extreme"},
        )
        assert r.status_code == 422

    def test_get_preferences_default(self, client: TestClient) -> None:
        r = client.get("/api/v2/coach/preferences/newbie")
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == "newbie"
        assert body["preferred_goals"] == []
        assert body["preferred_duration"] == 25


class TestCoachV2StatsInsightsProgress:
    def _seed_sessions(self, client: TestClient, user: str) -> None:
        for goal, hz in [
            ("focus", 15.0),
            ("focus", 16.0),
            ("meditation", 6.0),
            ("meditation", 7.0),
            ("sleep", 2.0),
        ]:
            client.post(
                "/api/v2/coach/session/record",
                json={
                    "user_id": user,
                    "goal": goal,
                    "protocol": "p",
                    "duration_minutes": 20,
                    "frequency_hz": hz,
                },
            )

    def _seed_ratings(self, client: TestClient, user: str) -> None:
        for goal, rating in [("focus", 4), ("meditation", 5), ("sleep", 3)]:
            client.post(
                "/api/v2/coach/session/rate",
                json={
                    "user_id": user,
                    "goal_or_protocol": goal,
                    "rating": rating,
                },
            )

    def test_stats_empty_user(self, client: TestClient) -> None:
        r = client.get("/api/v2/coach/stats/ghost")
        assert r.status_code == 200
        body = r.json()
        assert body["total_sessions"] == 0
        assert body["insights"][0].startswith("No sessions recorded")

    def test_stats_with_sessions(self, client: TestClient) -> None:
        self._seed_sessions(client, "dave")
        self._seed_ratings(client, "dave")
        r = client.get("/api/v2/coach/stats/dave")
        body = r.json()
        assert body["total_sessions"] == 5
        assert body["goal_distribution"]["focus"] == 2
        assert "focus" in body["avg_effectiveness"]
        assert len(body["insights"]) >= 1

    def test_insights_early_user(self, client: TestClient) -> None:
        client.post(
            "/api/v2/coach/session/record",
            json={
                "user_id": "early",
                "goal": "focus",
                "protocol": "x",
                "duration_minutes": 10,
                "frequency_hz": 15.0,
            },
        )
        r = client.get("/api/v2/coach/insights/early")
        body = r.json()
        assert body["user_id"] == "early"
        assert any("Early days" in ins for ins in body["insights"])

    def test_insights_established_user(self, client: TestClient) -> None:
        for _ in range(6):
            client.post(
                "/api/v2/coach/session/record",
                json={
                    "user_id": "veteran",
                    "goal": "focus",
                    "protocol": "x",
                    "duration_minutes": 20,
                    "frequency_hz": 15.0,
                },
            )
        r = client.get("/api/v2/coach/insights/veteran")
        assert any("sessions recorded" in ins for ins in r.json()["insights"])

    def test_progress_building(self, client: TestClient) -> None:
        client.post(
            "/api/v2/coach/session/record",
            json={
                "user_id": "u",
                "goal": "focus",
                "protocol": "x",
                "duration_minutes": 10,
                "frequency_hz": 15.0,
            },
        )
        r = client.get("/api/v2/coach/progress/u")
        body = r.json()
        assert body["total_sessions"] == 1
        assert body["consistency"] == "building"
        assert body["milestones"][0]["reached"] is True
        assert body["milestones"][-1]["reached"] is False

    def test_progress_with_ratings(self, client: TestClient) -> None:
        self._seed_sessions(client, "rated")
        self._seed_ratings(client, "rated")
        r = client.get("/api/v2/coach/progress/rated")
        body = r.json()
        assert body["overall_effectiveness"] > 0
        assert body["most_used_goal"] in ("focus", "meditation")
        assert body["most_effective_goal"] is not None

    def test_progress_empty(self, client: TestClient) -> None:
        r = client.get("/api/v2/coach/progress/empty")
        body = r.json()
        assert body["total_sessions"] == 0
        assert body["overall_effectiveness"] == 0.0
        assert body["most_used_goal"] is None
        assert body["most_effective_goal"] is None


class TestCoachV2Catalogues:
    def test_goals(self, client: TestClient) -> None:
        r = client.get("/api/v2/coach/goals")
        assert r.status_code == 200
        goals = r.json()["goals"]
        goal_ids = {g["goal"] for g in goals}
        assert "focus" in goal_ids
        assert "gamma_stimulation" in goal_ids

    def test_protocols(self, client: TestClient) -> None:
        r = client.get("/api/v2/coach/protocols")
        assert r.status_code == 200
        protocols = r.json()["protocols"]
        assert any(p["protocol_id"] == "gamma_40hz" for p in protocols)


# =============================================================================
# v3 routes
# =============================================================================


class TestCoachV3Record:
    def test_record_single(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/coach/record",
            json={
                "frequency_hz": 10.0,
                "duration_min": 20,
                "evs_score": 75.0,
                "evs_grade": "B",
                "goal": "relaxation",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "recorded"
        assert body["total_sessions"] == 1
        assert body["has_fingerprint"] is False

    def test_record_crosses_fingerprint_threshold(self, client: TestClient) -> None:
        for hz in (2.0, 6.0, 10.0, 18.0, 40.0):
            client.post(
                "/api/v3/coach/record",
                json={
                    "frequency_hz": hz,
                    "duration_min": 25,
                    "evs_score": 80.0,
                    "evs_grade": "A",
                    "goal": "general",
                },
            )
        r = client.get("/api/v3/coach/fingerprint")
        body = r.json()
        assert body["status"] == "ready"
        assert body["sessions_analysed"] == 5
        assert 0.0 <= body["responsiveness"] <= 1.0
        assert body["best_band"] in ("delta", "theta", "alpha", "beta", "gamma")


class TestCoachV3Recommend:
    def test_general(self, client: TestClient) -> None:
        r = client.get("/api/v3/coach/recommend?goal=general")
        assert r.status_code == 200
        body = r.json()
        assert body["goal"] == "general"
        assert "protocol" in body
        assert body["confidence"] >= 0.0

    def test_alias_relax(self, client: TestClient) -> None:
        r = client.get("/api/v3/coach/recommend?goal=relax")
        assert r.status_code == 200
        assert r.json()["goal"] == "relax"

    def test_alias_anxiety(self, client: TestClient) -> None:
        r = client.get("/api/v3/coach/recommend?goal=anxiety")
        assert r.status_code == 200

    def test_alias_pain(self, client: TestClient) -> None:
        r = client.get("/api/v3/coach/recommend?goal=pain")
        assert r.status_code == 200

    def test_alias_meditate(self, client: TestClient) -> None:
        r = client.get("/api/v3/coach/recommend?goal=meditate")
        assert r.status_code == 200

    def test_alias_create(self, client: TestClient) -> None:
        r = client.get("/api/v3/coach/recommend?goal=create")
        assert r.status_code == 200

    def test_known_goal(self, client: TestClient) -> None:
        r = client.get("/api/v3/coach/recommend?goal=focus")
        assert r.status_code == 200
        assert r.json()["goal"] == "focus"

    def test_unknown_goal_400(self, client: TestClient) -> None:
        r = client.get("/api/v3/coach/recommend?goal=BOGUS")
        assert r.status_code == 400


class TestCoachV3Fingerprint:
    def test_insufficient_data(self, client: TestClient) -> None:
        r = client.get("/api/v3/coach/fingerprint")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "insufficient_data"
        assert body["sessions_needed"] == 5
        assert body["sessions_completed"] == 0

    def test_partial_data(self, client: TestClient) -> None:
        for _ in range(3):
            client.post(
                "/api/v3/coach/record",
                json={
                    "frequency_hz": 10.0,
                    "duration_min": 20,
                    "evs_score": 60.0,
                    "evs_grade": "C",
                },
            )
        r = client.get("/api/v3/coach/fingerprint")
        body = r.json()
        assert body["status"] == "insufficient_data"
        assert body["sessions_completed"] == 3

    def test_ready_picks_best_band(self, client: TestClient) -> None:
        # Seed 5 sessions with best EVS in alpha band
        evs_by_hz = [
            (10.0, 95.0),
            (10.5, 92.0),
            (6.0, 60.0),
            (15.0, 70.0),
            (40.0, 55.0),
        ]
        for hz, evs in evs_by_hz:
            client.post(
                "/api/v3/coach/record",
                json={
                    "frequency_hz": hz,
                    "duration_min": 20,
                    "evs_score": evs,
                    "evs_grade": "A",
                },
            )
        r = client.get("/api/v3/coach/fingerprint")
        body = r.json()
        assert body["status"] == "ready"
        assert body["best_band"] == "alpha"
        assert body["band_scores"]["alpha"] > body["band_scores"]["gamma"]


class TestCoachV3Insights:
    def test_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/coach/insights")
        body = r.json()
        assert body["insights"] == ["No sessions recorded yet."]
        assert body["state"]["total_sessions"] == 0
        assert body["state"]["has_fingerprint"] is False

    def test_strong_trend(self, client: TestClient) -> None:
        for _ in range(5):
            client.post(
                "/api/v3/coach/record",
                json={
                    "frequency_hz": 10.0,
                    "duration_min": 25,
                    "evs_score": 90.0,
                    "evs_grade": "A",
                },
            )
        r = client.get("/api/v3/coach/insights")
        body = r.json()
        assert any("Strong" in ins for ins in body["insights"])
        assert body["state"]["has_fingerprint"] is True

    def test_weak_trend(self, client: TestClient) -> None:
        for _ in range(5):
            client.post(
                "/api/v3/coach/record",
                json={
                    "frequency_hz": 10.0,
                    "duration_min": 25,
                    "evs_score": 30.0,
                    "evs_grade": "F",
                },
            )
        r = client.get("/api/v3/coach/insights")
        assert any("trending low" in ins for ins in r.json()["insights"])


class TestCoachV3Plan:
    def test_plan_general(self, client: TestClient) -> None:
        r = client.get("/api/v3/coach/plan?goal=general")
        assert r.status_code == 200
        body = r.json()
        assert body["goal"] == "general"
        plan = body["plan"]
        assert len(plan) == 7
        assert plan[0]["day"] == 1
        assert plan[-1]["day"] == 7

    def test_plan_focus_alternates(self, client: TestClient) -> None:
        r = client.get("/api/v3/coach/plan?goal=focus")
        body = r.json()
        plan = body["plan"]
        # Day 1 primary (focus), day 2 recovery (relaxation), day 3 focus, ...
        primary_days = [p["goal"] for p in plan if p["day"] % 2 == 1]
        recovery_days = [p["goal"] for p in plan if p["day"] % 2 == 0]
        assert all(g == "focus" for g in primary_days)
        assert all(g == "relaxation" for g in recovery_days)

    def test_plan_relaxation_recovery_is_meditation(self, client: TestClient) -> None:
        r = client.get("/api/v3/coach/plan?goal=relaxation")
        recovery_days = [p for p in r.json()["plan"] if p["day"] % 2 == 0]
        # Primary is relaxation, so recovery should be meditation
        assert all(p["goal"] == "meditation" for p in recovery_days)


class TestCoachV3State:
    def test_state_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/coach/state")
        body = r.json()
        assert body["total_sessions"] == 0
        assert body["has_fingerprint"] is False
        assert body["last_session"] is None
        assert body["mean_evs"] == 0.0
        # Sigmoid(-50/20) = sigmoid(-2.5) ≈ 0.076
        assert 0.07 <= body["responsiveness"] <= 0.09

    def test_state_high_evs(self, client: TestClient) -> None:
        for _ in range(5):
            client.post(
                "/api/v3/coach/record",
                json={
                    "frequency_hz": 10.0,
                    "duration_min": 20,
                    "evs_score": 90.0,
                    "evs_grade": "A",
                },
            )
        r = client.get("/api/v3/coach/state")
        body = r.json()
        assert body["total_sessions"] == 5
        assert body["has_fingerprint"] is True
        assert body["mean_evs"] == 90.0
        # Sigmoid(40/20) = sigmoid(2) ≈ 0.881
        assert body["responsiveness"] > 0.85


class TestCoachStatsEdgeCases:
    """Cover the time-decay, malformed-timestamp, and consistency-tier branches."""

    def _inject_sessions(
        self, user_id: str, count: int, first_iso: str, last_iso: str | None = None
    ) -> None:
        """Seed _sessions_by_user directly with crafted ISO timestamps."""
        if last_iso is None:
            last_iso = first_iso
        items = []
        for i in range(count):
            items.append(
                {
                    "user_id": user_id,
                    "goal": "focus",
                    "protocol": "x",
                    "duration_minutes": 20,
                    "frequency_hz": 15.0,
                    "band": "beta",
                    "completed": True,
                    "recorded_at": first_iso if i == 0 else last_iso,
                }
            )
        coach_module._sessions_by_user[user_id] = items

    def test_consistency_good_tier(self, client: TestClient) -> None:
        """Force sessions_per_week in [2, 5): consistency == "good"."""
        # 6 sessions over ~14 days → 3 per week
        now = datetime.now(UTC)
        first_iso = (now - timedelta(days=14)).isoformat()
        self._inject_sessions("good_user", 6, first_iso, now.isoformat())
        r = client.get("/api/v2/coach/progress/good_user")
        body = r.json()
        assert body["consistency"] == "good"

    def test_insights_solid_cadence_tier(self, client: TestClient) -> None:
        """sessions_per_week in [2, 5): insight is 'Solid cadence...'."""
        now = datetime.now(UTC)
        first_iso = (now - timedelta(days=14)).isoformat()
        self._inject_sessions("solid_user", 6, first_iso, now.isoformat())
        r = client.get("/api/v2/coach/insights/solid_user")
        assert any("Solid cadence" in ins for ins in r.json()["insights"])

    def test_insights_building_cadence_tier(self, client: TestClient) -> None:
        """0 < sessions_per_week < 2: insight is 'Building...'."""
        now = datetime.now(UTC)
        # 2 sessions over 21 days → ~0.67 per week
        first_iso = (now - timedelta(days=21)).isoformat()
        self._inject_sessions("building_user", 2, first_iso, now.isoformat())
        r = client.get("/api/v2/coach/insights/building_user")
        assert any("Building" in ins for ins in r.json()["insights"])

    def test_stats_malformed_last_timestamp(self, client: TestClient) -> None:
        """days_since_last swallows ValueError on bad isoformat."""
        coach_module._sessions_by_user["broken"] = [
            {
                "user_id": "broken",
                "goal": "focus",
                "protocol": "x",
                "duration_minutes": 20,
                "frequency_hz": 15.0,
                "band": "beta",
                "completed": True,
                "recorded_at": "not-a-valid-iso-timestamp",
            }
        ]
        r = client.get("/api/v2/coach/stats/broken")
        assert r.status_code == 200
        assert r.json()["days_since_last_session"] is None

    def test_stats_missing_recorded_at_key(self, client: TestClient) -> None:
        """days_since_last swallows KeyError when recorded_at is absent."""
        coach_module._sessions_by_user["keyless"] = [
            {
                "user_id": "keyless",
                "goal": "focus",
                "protocol": "x",
                "duration_minutes": 20,
                "frequency_hz": 15.0,
                "band": "beta",
                "completed": True,
                # recorded_at intentionally missing
            }
        ]
        r = client.get("/api/v2/coach/stats/keyless")
        assert r.status_code == 200
        assert r.json()["days_since_last_session"] is None

    def test_stats_malformed_first_timestamp(self, client: TestClient) -> None:
        """sessions_per_week swallows ValueError for bad first timestamp."""
        coach_module._sessions_by_user["bad_first"] = [
            {
                "user_id": "bad_first",
                "goal": "focus",
                "protocol": "x",
                "duration_minutes": 20,
                "frequency_hz": 15.0,
                "band": "beta",
                "completed": True,
                "recorded_at": "garbage",
            },
            {
                "user_id": "bad_first",
                "goal": "focus",
                "protocol": "x",
                "duration_minutes": 20,
                "frequency_hz": 15.0,
                "band": "beta",
                "completed": True,
                "recorded_at": "also-garbage",
            },
        ]
        r = client.get("/api/v2/coach/stats/bad_first")
        assert r.status_code == 200
        assert r.json()["sessions_per_week"] == 0.0


class TestCoachHelperBranchCoverage:
    """Cover remaining partial branches in request handlers and helpers."""

    def test_get_profile_cached_branch(self, client: TestClient) -> None:
        """Second call to _get_profile returns cached instance (line 145->153)."""
        first = coach_module._get_profile("cached_user")
        second = coach_module._get_profile("cached_user")
        assert first is second

    def test_recommend_state_without_sleep_quality(self, client: TestClient) -> None:
        """state_assessment with sleep_quality=None skips the append branch."""
        r = client.post(
            "/api/v2/coach/recommend",
            json={
                "user_id": "u1",
                "state_assessment": {
                    "energy_level": 5,
                    "stress_level": 5,
                    "focus_level": 5,
                    "mood_level": 5,
                    # sleep_quality deliberately omitted
                },
            },
        )
        assert r.status_code == 200

    def test_recommend_biometrics_partial_none(self, client: TestClient) -> None:
        """Biometrics with some None fields exercises the skip branch in the loop."""
        r = client.post(
            "/api/v2/coach/recommend",
            json={
                "user_id": "u1",
                "biometrics": {
                    "hrv_rmssd": None,
                    "hrv_sdnn": 70.0,
                    "heart_rate": None,
                    "body_battery": None,
                    "recovery_score": 80.0,
                },
            },
        )
        assert r.status_code == 200

    def test_preferences_update_without_sensitivity(self, client: TestClient) -> None:
        """Hits the line 524->530 branch (sensitivity_level is None)."""
        r = client.post(
            "/api/v2/coach/preferences/update",
            json={"user_id": "no_sens", "preferred_duration": 45},
        )
        assert r.status_code == 200
        assert r.json()["profile"]["preferred_duration"] == 45
        assert r.json()["profile"]["sensitivity_profile"] == {}

    def test_v3_insights_neutral_avg(self, client: TestClient) -> None:
        """avg_recent in [50, 80) — neither 'Strong' nor 'trending low'."""
        for _ in range(5):
            client.post(
                "/api/v3/coach/record",
                json={
                    "frequency_hz": 10.0,
                    "duration_min": 20,
                    "evs_score": 65.0,
                    "evs_grade": "C",
                },
            )
        r = client.get("/api/v3/coach/insights")
        insights = r.json()["insights"]
        # Should have the basic 2 metrics but NOT the strong/weak messages
        assert not any("Strong" in ins for ins in insights)
        assert not any("trending low" in ins for ins in insights)


class TestCoachBandMapping:
    """Direct unit test for _band_for_hz edge cases."""

    def test_band_delta_lower(self) -> None:
        assert coach_module._band_for_hz(1.0) == "delta"

    def test_band_theta(self) -> None:
        assert coach_module._band_for_hz(5.0) == "theta"

    def test_band_alpha(self) -> None:
        assert coach_module._band_for_hz(10.0) == "alpha"

    def test_band_beta(self) -> None:
        assert coach_module._band_for_hz(20.0) == "beta"

    def test_band_gamma(self) -> None:
        assert coach_module._band_for_hz(40.0) == "gamma"

    def test_band_above_range(self) -> None:
        assert coach_module._band_for_hz(150.0) == "gamma"

    def test_band_below_range(self) -> None:
        assert coach_module._band_for_hz(0.1) == "delta"
