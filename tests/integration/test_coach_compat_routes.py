# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Coach Compat Routes Tests
"""Integration tests for the /api/v2/coach/* and /api/v3/coach/* compat routes.

Covers every happy path, every validation branch, state transitions across
recording → rating → progress → fingerprint, and every deterministic
recommendation/plan output. Every per-account route acts on the signed-in account; a
path or body naming another account is refused with 403 (see ``TestAccountBinding``).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.coachcompat as coach_module
import fluctara.api.v1.coachcompat.state as coach_state
from fluctara.api.v1.coachcompat.models import (
    EffectivenessRating,
    SessionRecordRequest,
    V3RecordSessionRequest,
)
from fluctara.api.v1.coachcompat.v2_routes import coach_v2_rate_session, coach_v2_record_session
from fluctara.api.v1.coachcompat.v3_routes import coach_v3_record
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

USER = "test_user"


@pytest.fixture(autouse=True)
def _biometric_choice_given(grant_biometrics: Callable[[str], None]) -> None:
    """Record real choices for the coach accounts submitting scores."""
    grant_biometrics(USER)
    grant_biometrics("alice")


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    """Return a client for the full application without credentials."""
    return TestClient(create_app())


@pytest.fixture
def client(app_client: TestClient) -> TestClient:
    """Return the client signed in as ``USER``."""
    app_client.headers["Authorization"] = f"Bearer {create_token(USER, _AUTH_SECRET)}"
    return app_client


@pytest.fixture(autouse=True)
def reset_state() -> None:
    """Clear all module-level state between tests."""
    coach_module._profiles.clear()
    coach_module._sessions_by_user.clear()
    coach_module._ratings_by_user.clear()
    coach_module._v3_sessions_by_user.clear()


def _bearer(account: str) -> dict[str, str]:
    """Return an authorisation header for ``account``."""
    return {"Authorization": f"Bearer {create_token(account, _AUTH_SECRET)}"}


def _v2_session(**overrides: Any) -> dict[str, Any]:
    """Return a valid v2 session record body for ``USER`` with ``overrides`` applied."""
    body: dict[str, Any] = {
        "user_id": USER,
        "goal": "focus",
        "protocol": "deep_focus",
        "duration_minutes": 25,
        "frequency_hz": 15.0,
    }
    body.update(overrides)
    return body


def _v3_session(**overrides: Any) -> dict[str, Any]:
    """Return a valid v3 session record body with ``overrides`` applied."""
    body: dict[str, Any] = {
        "frequency_hz": 10.0,
        "duration_min": 20,
        "evs_score": 75.0,
        "evs_grade": "B",
    }
    body.update(overrides)
    return body


def _no_coach_data() -> bool:
    """Return whether every coach store is empty."""
    return not (
        coach_module._profiles
        or coach_module._sessions_by_user
        or coach_module._ratings_by_user
        or coach_module._v3_sessions_by_user
    )


# =============================================================================
# v2 routes
# =============================================================================


class TestCoachV2Status:
    """Service status and the profile and session counts it reports."""

    def test_status_empty(self, client: TestClient) -> None:
        """An empty service reports no profiles and no sessions."""
        r = client.get("/api/v2/coach/status")
        assert r.status_code == 200
        body = r.json()
        assert body["service"] == "ai_coach"
        assert body["available"] is True
        assert body["user_count"] == 0
        assert body["session_count"] == 0
        assert "personalized_recommendations" in body["capabilities"]

    def test_status_reflects_state(self, client: TestClient) -> None:
        """Recording a session counts it without creating a profile."""
        client.post("/api/v2/coach/session/record", json=_v2_session())
        body = client.get("/api/v2/coach/status").json()
        assert body["user_count"] == 0
        assert body["session_count"] == 1

    def test_status_counts_v2_and_v3_sessions(self, client: TestClient) -> None:
        """The session count covers both the v2 and the v3 store."""
        client.post("/api/v2/coach/session/record", json=_v2_session())
        client.post("/api/v3/coach/record", json=_v3_session())
        client.post("/api/v3/coach/record", json=_v3_session())
        assert client.get("/api/v2/coach/status").json()["session_count"] == 3

    def test_status_isolates_profiles_and_both_session_versions(self, client: TestClient) -> None:
        """Only the authenticated account contributes to either count."""
        alice = _bearer("alice")

        def counts(account: str) -> tuple[int, int]:
            """Read status with the same query string for both token subjects."""
            response = client.get("/api/v2/coach/status?user_id=alice", headers=_bearer(account))
            assert response.status_code == 200, response.text
            body = response.json()
            profiles, sessions = body["user_count"], body["session_count"]
            assert type(profiles) is int and type(sessions) is int
            return profiles, sessions

        assert client.get("/api/v2/coach/preferences/alice", headers=alice).status_code == 200
        assert (
            client.post("/api/v3/coach/record", headers=alice, json=_v3_session()).status_code
            == 200
        )
        assert counts(USER) == (0, 0)
        assert counts("alice") == (1, 1)

        assert client.post("/api/v2/coach/session/record", json=_v2_session()).status_code == 200
        assert client.post("/api/v3/coach/record", json=_v3_session()).status_code == 200
        assert counts(USER) == (0, 2)
        assert counts("alice") == (1, 1)


class TestCoachV2Recommend:
    """Ranked recommendations from self-assessment, readings and a requested goal."""

    def test_recommend_no_context(self, client: TestClient) -> None:
        """Without context three recommendations with bounded confidence come back."""
        r = client.post("/api/v2/coach/recommend", json={"user_id": USER})
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == USER
        assert len(body["recommendations"]) == 3
        for rec in body["recommendations"]:
            assert "coaching_message" in rec
            assert 0.0 <= rec["confidence"] <= 1.0

    def test_recommend_with_state_assessment(self, client: TestClient) -> None:
        """High stress and low energy rank the calming goals first."""
        r = client.post(
            "/api/v2/coach/recommend",
            json={
                "user_id": USER,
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
        top_goals = [rec["goal"] for rec in body["recommendations"][:3]]
        assert any(g in ("relaxation", "stress_relief", "sleep") for g in top_goals)

    def test_recommend_with_full_biometrics(self, client: TestClient) -> None:
        """A requested goal with a high body battery ranks that goal first."""
        r = client.post(
            "/api/v2/coach/recommend",
            json={
                "user_id": USER,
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
        assert r.json()["recommendations"][0]["goal"] == "focus"

    def test_recommend_unknown_goal_400(self, client: TestClient) -> None:
        """An unknown requested goal is a 400."""
        r = client.post(
            "/api/v2/coach/recommend",
            json={"user_id": USER, "requested_goal": "BOGUS_GOAL"},
        )
        assert r.status_code == 400

    def test_recommend_validation_out_of_range(self, client: TestClient) -> None:
        """A self-assessment level above 10 is a 422."""
        r = client.post(
            "/api/v2/coach/recommend",
            json={
                "user_id": USER,
                "state_assessment": {
                    "energy_level": 11,
                    "stress_level": 5,
                    "focus_level": 5,
                    "mood_level": 5,
                },
            },
        )
        assert r.status_code == 422

    def test_recommend_num_out_of_range(self, client: TestClient) -> None:
        """More than five recommendations is a 422."""
        r = client.post(
            "/api/v2/coach/recommend",
            json={"user_id": USER, "num_recommendations": 99},
        )
        assert r.status_code == 422


class TestCoachV2QuickRecommend:
    """Three recommendations from a goal and 1–10 stress and energy."""

    def test_minimal(self, client: TestClient) -> None:
        """Without parameters three recommendations come back."""
        r = client.get(f"/api/v2/coach/quick-recommend/{USER}")
        assert r.status_code == 200
        assert r.json()["user_id"] == USER
        assert len(r.json()["recommendations"]) == 3

    def test_with_stress_and_energy(self, client: TestClient) -> None:
        """Sleep requested with high stress and low energy ranks sleep first."""
        r = client.get(f"/api/v2/coach/quick-recommend/{USER}?goal=sleep&stress=9&energy=2")
        assert r.status_code == 200
        assert r.json()["recommendations"][0]["goal"] == "sleep"

    def test_with_high_energy_focus_path(self, client: TestClient) -> None:
        """Focus requested with high energy ranks focus first."""
        r = client.get(f"/api/v2/coach/quick-recommend/{USER}?goal=focus&stress=2&energy=9")
        assert r.status_code == 200
        assert r.json()["recommendations"][0]["goal"] == "focus"

    def test_unknown_goal_400(self, client: TestClient) -> None:
        """An unknown goal is a 400."""
        r = client.get(f"/api/v2/coach/quick-recommend/{USER}?goal=NOPE")
        assert r.status_code == 400


class TestCoachV2SessionRecord:
    """Recording v2 sessions."""

    def test_record_session(self, client: TestClient) -> None:
        """A session is recorded with its frequency band."""
        r = client.post("/api/v2/coach/session/record", json=_v2_session())
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "recorded"
        assert body["total_sessions"] == 1
        assert body["session"]["band"] == "beta"
        assert body["session"]["user_id"] == USER

    def test_record_unknown_goal_400(self, client: TestClient) -> None:
        """An unknown goal is a 400 and nothing is stored."""
        r = client.post(
            "/api/v2/coach/session/record",
            json=_v2_session(goal="BOGUS", protocol="x", duration_minutes=10),
        )
        assert r.status_code == 400
        assert _no_coach_data()

    def test_multiple_sessions_accumulate(self, client: TestClient) -> None:
        """Each recorded session raises the account's total by one."""
        for hz in (2.0, 6.0, 10.0, 15.0, 35.0):
            client.post(
                "/api/v2/coach/session/record",
                json=_v2_session(goal="meditation", protocol="theta_meditation", frequency_hz=hz),
            )
        r = client.post(
            "/api/v2/coach/session/record",
            json=_v2_session(goal="meditation", protocol="theta_meditation", frequency_hz=6.5),
        )
        assert r.json()["total_sessions"] == 6


class TestCoachV2SessionRate:
    """Rating sessions and the composite effectiveness score."""

    def test_rate_minimal(self, client: TestClient) -> None:
        """A top rating without outcome scores has composite 1.0."""
        r = client.post(
            "/api/v2/coach/session/rate",
            json={"user_id": USER, "goal_or_protocol": "focus", "rating": 5},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["composite_score"] == 1.0
        assert body["feedback_received"] is False

    def test_rate_low_with_feedback(self, client: TestClient) -> None:
        """The lowest rating has composite 0.0 and feedback is acknowledged."""
        r = client.post(
            "/api/v2/coach/session/rate",
            json={
                "user_id": USER,
                "goal_or_protocol": "focus",
                "rating": 1,
                "feedback": "Did not work for me",
            },
        )
        assert r.status_code == 200
        assert r.json()["composite_score"] == 0.0
        assert r.json()["feedback_received"] is True

    def test_rate_with_detailed_adjustments(self, client: TestClient) -> None:
        """Outcome scores average with the rating into the composite."""
        r = client.post(
            "/api/v2/coach/session/rate",
            json={
                "user_id": USER,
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
        # composite = (0.5 + 0.775) / 2 = 0.6375
        score = r.json()["composite_score"]
        assert 0.63 <= score <= 0.64

    def test_rate_with_would_use_again_false(self, client: TestClient) -> None:
        """``would_use_again`` false is accepted."""
        r = client.post(
            "/api/v2/coach/session/rate",
            json={
                "user_id": USER,
                "goal_or_protocol": "focus",
                "rating": 2,
                "would_use_again": False,
            },
        )
        assert r.status_code == 200
        assert len(coach_module._ratings_by_user[USER]) == 1


class TestCoachV2Preferences:
    """Updating and reading the caller's coach profile."""

    def test_update_full(self, client: TestClient) -> None:
        """Every field of the profile can be changed in one request."""
        r = client.post(
            "/api/v2/coach/preferences/update",
            json={
                "user_id": USER,
                "preferred_goals": ["focus", "meditation"],
                "preferred_duration": 30,
                "sensitivity_level": "high",
                "time_preferences": {"morning": ["focus"], "evening": ["meditation"]},
            },
        )
        assert r.status_code == 200
        profile = r.json()["profile"]
        assert profile["user_id"] == USER
        assert profile["preferred_goals"] == ["focus", "meditation"]
        assert profile["preferred_duration"] == 30
        assert profile["sensitivity_profile"]["level"] == "high"
        assert profile["sensitivity_profile"]["general"] == 0.8
        assert profile["circadian_preferences"] == {
            "morning": ["focus"],
            "evening": ["meditation"],
        }

    def test_update_low_sensitivity(self, client: TestClient) -> None:
        """Low sensitivity maps to 0.3."""
        r = client.post(
            "/api/v2/coach/preferences/update",
            json={"user_id": USER, "sensitivity_level": "low"},
        )
        assert r.json()["profile"]["sensitivity_profile"]["general"] == 0.3

    def test_update_medium_sensitivity(self, client: TestClient) -> None:
        """Medium sensitivity maps to 0.5."""
        r = client.post(
            "/api/v2/coach/preferences/update",
            json={"user_id": USER, "sensitivity_level": "medium"},
        )
        assert r.json()["profile"]["sensitivity_profile"]["general"] == 0.5

    def test_update_unknown_goal_in_list_400(self, client: TestClient) -> None:
        """An unknown goal is a 400 and no profile is created."""
        r = client.post(
            "/api/v2/coach/preferences/update",
            json={"user_id": USER, "preferred_goals": ["focus", "BOGUS"]},
        )
        assert r.status_code == 400
        assert not coach_module._profiles

    def test_update_unknown_goal_keeps_existing_goals(self, client: TestClient) -> None:
        """A refused update leaves the stored goals unchanged."""
        client.post(
            "/api/v2/coach/preferences/update",
            json={"preferred_goals": ["sleep"]},
        )
        r = client.post(
            "/api/v2/coach/preferences/update",
            json={"preferred_goals": ["focus", "BOGUS"]},
        )
        assert r.status_code == 400
        assert coach_module._profiles[USER]["preferred_goals"] == ["sleep"]

    def test_update_repeated_goals_are_stored_once(self, client: TestClient) -> None:
        """A goal named twice is kept once, in first-seen order."""
        r = client.post(
            "/api/v2/coach/preferences/update",
            json={"preferred_goals": ["focus", "sleep", "focus"]},
        )
        assert r.json()["profile"]["preferred_goals"] == ["focus", "sleep"]

    def test_update_invalid_sensitivity_422(self, client: TestClient) -> None:
        """A sensitivity outside low/medium/high is a 422."""
        r = client.post(
            "/api/v2/coach/preferences/update",
            json={"user_id": USER, "sensitivity_level": "extreme"},
        )
        assert r.status_code == 422

    def test_get_preferences_default(self, client: TestClient) -> None:
        """A first read returns the default profile for the caller."""
        r = client.get(f"/api/v2/coach/preferences/{USER}")
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == USER
        assert body["preferred_goals"] == []
        assert body["preferred_duration"] == 25


class TestCoachV2StatsInsightsProgress:
    """Statistics, insights and progress derived from recorded sessions and ratings."""

    def _seed_sessions(self, client: TestClient) -> None:
        """Record five sessions over three goals for ``USER``."""
        for goal, hz in [
            ("focus", 15.0),
            ("focus", 16.0),
            ("meditation", 6.0),
            ("meditation", 7.0),
            ("sleep", 2.0),
        ]:
            client.post(
                "/api/v2/coach/session/record",
                json=_v2_session(goal=goal, protocol="p", duration_minutes=20, frequency_hz=hz),
            )

    def _seed_ratings(self, client: TestClient) -> None:
        """Rate three goals for ``USER``."""
        for goal, rating in [("focus", 4), ("meditation", 5), ("sleep", 3)]:
            client.post(
                "/api/v2/coach/session/rate",
                json={"user_id": USER, "goal_or_protocol": goal, "rating": rating},
            )

    def test_stats_empty_user(self, client: TestClient) -> None:
        """Without sessions the first insight says so."""
        r = client.get(f"/api/v2/coach/stats/{USER}")
        assert r.status_code == 200
        body = r.json()
        assert body["total_sessions"] == 0
        assert body["insights"][0].startswith("No sessions recorded")

    def test_stats_with_sessions(self, client: TestClient) -> None:
        """Statistics count sessions per goal and average ratings per goal."""
        self._seed_sessions(client)
        self._seed_ratings(client)
        body = client.get(f"/api/v2/coach/stats/{USER}").json()
        assert body["total_sessions"] == 5
        assert body["goal_distribution"]["focus"] == 2
        assert "focus" in body["avg_effectiveness"]
        assert len(body["insights"]) >= 1

    def test_insights_early_user(self, client: TestClient) -> None:
        """One session gives the early-days insight."""
        client.post(
            "/api/v2/coach/session/record",
            json=_v2_session(protocol="x", duration_minutes=10),
        )
        body = client.get(f"/api/v2/coach/insights/{USER}").json()
        assert body["user_id"] == USER
        assert any("Early days" in ins for ins in body["insights"])

    def test_insights_established_user(self, client: TestClient) -> None:
        """Six sessions give the established-profile insight."""
        for _ in range(6):
            client.post(
                "/api/v2/coach/session/record",
                json=_v2_session(protocol="x", duration_minutes=20),
            )
        r = client.get(f"/api/v2/coach/insights/{USER}")
        assert any("sessions recorded" in ins for ins in r.json()["insights"])

    def test_progress_building(self, client: TestClient) -> None:
        """One session is the building tier with only the first milestone reached."""
        client.post(
            "/api/v2/coach/session/record",
            json=_v2_session(protocol="x", duration_minutes=10),
        )
        body = client.get(f"/api/v2/coach/progress/{USER}").json()
        assert body["user_id"] == USER
        assert body["total_sessions"] == 1
        assert body["consistency"] == "building"
        assert body["milestones"][0]["reached"] is True
        assert body["milestones"][-1]["reached"] is False

    def test_progress_with_ratings(self, client: TestClient) -> None:
        """Ratings give an overall effectiveness and a most effective goal."""
        self._seed_sessions(client)
        self._seed_ratings(client)
        body = client.get(f"/api/v2/coach/progress/{USER}").json()
        assert body["overall_effectiveness"] > 0
        assert body["most_used_goal"] in ("focus", "meditation")
        assert body["most_effective_goal"] is not None

    def test_progress_empty(self, client: TestClient) -> None:
        """Without data progress reports zero and no goals."""
        body = client.get(f"/api/v2/coach/progress/{USER}").json()
        assert body["total_sessions"] == 0
        assert body["overall_effectiveness"] == 0.0
        assert body["most_used_goal"] is None
        assert body["most_effective_goal"] is None

    def test_v3_sessions_do_not_enter_v2_statistics(self, client: TestClient) -> None:
        """v3 records are held apart and leave the v2 statistics untouched."""
        for _ in range(5):
            client.post("/api/v3/coach/record", json=_v3_session())
        body = client.get(f"/api/v2/coach/stats/{USER}").json()
        assert body["total_sessions"] == 0
        assert body["goal_distribution"] == {}


class TestCoachV2Catalogues:
    """The goal and protocol catalogues."""

    def test_goals(self, client: TestClient) -> None:
        """The goal catalogue includes focus and gamma stimulation."""
        r = client.get("/api/v2/coach/goals")
        assert r.status_code == 200
        goal_ids = {g["goal"] for g in r.json()["goals"]}
        assert "focus" in goal_ids
        assert "gamma_stimulation" in goal_ids

    def test_protocols(self, client: TestClient) -> None:
        """The protocol catalogue includes the 40 Hz protocol."""
        r = client.get("/api/v2/coach/protocols")
        assert r.status_code == 200
        assert any(p["protocol_id"] == "gamma_40hz" for p in r.json()["protocols"])


# =============================================================================
# v3 routes
# =============================================================================


class TestCoachV3Record:
    """Recording v3 sessions."""

    def test_record_single(self, client: TestClient) -> None:
        """One session is recorded for the caller without a fingerprint."""
        r = client.post("/api/v3/coach/record", json=_v3_session(goal="relaxation"))
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "recorded"
        assert body["total_sessions"] == 1
        assert body["has_fingerprint"] is False
        assert coach_module._v3_sessions_by_user[USER][0]["user_id"] == USER

    def test_record_crosses_fingerprint_threshold(self, client: TestClient) -> None:
        """Five sessions make the fingerprint ready."""
        for hz in (2.0, 6.0, 10.0, 18.0, 40.0):
            client.post(
                "/api/v3/coach/record",
                json=_v3_session(
                    frequency_hz=hz, duration_min=25, evs_score=80.0, evs_grade="A", goal="general"
                ),
            )
        body = client.get("/api/v3/coach/fingerprint").json()
        assert body["status"] == "ready"
        assert body["sessions_analysed"] == 5
        assert 0.0 <= body["responsiveness"] <= 1.0
        assert body["best_band"] in ("delta", "theta", "alpha", "beta", "gamma")


class TestCoachV3Recommend:
    """The top protocol for a goal or one of its aliases."""

    def test_general(self, client: TestClient) -> None:
        """The general goal returns a protocol with a confidence."""
        r = client.get("/api/v3/coach/recommend?goal=general")
        assert r.status_code == 200
        body = r.json()
        assert body["goal"] == "general"
        assert "protocol" in body
        assert body["confidence"] >= 0.0

    @pytest.mark.parametrize("alias", ["relax", "anxiety", "pain", "meditate", "create"])
    def test_alias(self, client: TestClient, alias: str) -> None:
        """Each goal alias is accepted and echoed."""
        r = client.get(f"/api/v3/coach/recommend?goal={alias}")
        assert r.status_code == 200
        assert r.json()["goal"] == alias

    def test_known_goal(self, client: TestClient) -> None:
        """A catalogue goal is accepted."""
        r = client.get("/api/v3/coach/recommend?goal=focus")
        assert r.status_code == 200
        assert r.json()["goal"] == "focus"

    def test_unknown_goal_400(self, client: TestClient) -> None:
        """An unknown goal is a 400."""
        r = client.get("/api/v3/coach/recommend?goal=BOGUS")
        assert r.status_code == 400


class TestCoachV3Fingerprint:
    """The caller's best band once five sessions are recorded."""

    def test_insufficient_data(self, client: TestClient) -> None:
        """Without sessions five more are needed."""
        r = client.get("/api/v3/coach/fingerprint")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "insufficient_data"
        assert body["sessions_needed"] == 5
        assert body["sessions_completed"] == 0

    def test_partial_data(self, client: TestClient) -> None:
        """Three sessions are reported as completed but insufficient."""
        for _ in range(3):
            client.post("/api/v3/coach/record", json=_v3_session(evs_score=60.0, evs_grade="C"))
        body = client.get("/api/v3/coach/fingerprint").json()
        assert body["status"] == "insufficient_data"
        assert body["sessions_completed"] == 3

    def test_ready_picks_best_band(self, client: TestClient) -> None:
        """The band with the highest EVS scores is the best band."""
        for hz, evs in [(10.0, 95.0), (10.5, 92.0), (6.0, 60.0), (15.0, 70.0), (40.0, 55.0)]:
            client.post(
                "/api/v3/coach/record",
                json=_v3_session(frequency_hz=hz, evs_score=evs, evs_grade="A"),
            )
        body = client.get("/api/v3/coach/fingerprint").json()
        assert body["status"] == "ready"
        assert body["best_band"] == "alpha"
        assert body["band_scores"]["alpha"] > body["band_scores"]["gamma"]


class TestCoachV3Insights:
    """Insights from the caller's most recent EVS scores."""

    def test_empty(self, client: TestClient) -> None:
        """Without sessions the only insight says so."""
        body = client.get("/api/v3/coach/insights").json()
        assert body["insights"] == ["No sessions recorded yet."]
        assert body["state"]["total_sessions"] == 0
        assert body["state"]["has_fingerprint"] is False

    def test_strong_trend(self, client: TestClient) -> None:
        """High recent EVS scores give the strong insight."""
        for _ in range(5):
            client.post(
                "/api/v3/coach/record",
                json=_v3_session(duration_min=25, evs_score=90.0, evs_grade="A"),
            )
        body = client.get("/api/v3/coach/insights").json()
        assert any("Strong" in ins for ins in body["insights"])
        assert body["state"]["has_fingerprint"] is True

    def test_weak_trend(self, client: TestClient) -> None:
        """Low recent EVS scores give the trending-low insight."""
        for _ in range(5):
            client.post(
                "/api/v3/coach/record",
                json=_v3_session(duration_min=25, evs_score=30.0, evs_grade="F"),
            )
        r = client.get("/api/v3/coach/insights")
        assert any("trending low" in ins for ins in r.json()["insights"])

    def test_neutral_average(self, client: TestClient) -> None:
        """A recent mean in [50, 80) gives neither the strong nor the low insight."""
        for _ in range(5):
            client.post("/api/v3/coach/record", json=_v3_session(evs_score=65.0, evs_grade="C"))
        insights = client.get("/api/v3/coach/insights").json()["insights"]
        assert not any("Strong" in ins for ins in insights)
        assert not any("trending low" in ins for ins in insights)


class TestCoachV3Plan:
    """The stateless seven-day plan."""

    def test_plan_general(self, client: TestClient) -> None:
        """The plan covers days one to seven."""
        r = client.get("/api/v3/coach/plan?goal=general")
        assert r.status_code == 200
        body = r.json()
        assert body["goal"] == "general"
        plan = body["plan"]
        assert len(plan) == 7
        assert plan[0]["day"] == 1
        assert plan[-1]["day"] == 7

    def test_plan_focus_alternates(self, client: TestClient) -> None:
        """Odd days hold the goal and even days relaxation."""
        plan = client.get("/api/v3/coach/plan?goal=focus").json()["plan"]
        assert all(p["goal"] == "focus" for p in plan if p["day"] % 2 == 1)
        assert all(p["goal"] == "relaxation" for p in plan if p["day"] % 2 == 0)

    def test_plan_relaxation_recovery_is_meditation(self, client: TestClient) -> None:
        """When the goal is relaxation the recovery days are meditation."""
        r = client.get("/api/v3/coach/plan?goal=relaxation")
        recovery_days = [p for p in r.json()["plan"] if p["day"] % 2 == 0]
        assert all(p["goal"] == "meditation" for p in recovery_days)


class TestCoachV3State:
    """The caller's v3 session count, mean EVS and responsiveness."""

    def test_state_empty(self, client: TestClient) -> None:
        """Without sessions the responsiveness is sigmoid(-2.5)."""
        body = client.get("/api/v3/coach/state").json()
        assert body["total_sessions"] == 0
        assert body["has_fingerprint"] is False
        assert body["last_session"] is None
        assert body["mean_evs"] == 0.0
        assert 0.07 <= body["responsiveness"] <= 0.09

    def test_state_high_evs(self, client: TestClient) -> None:
        """A mean EVS of 90 gives responsiveness sigmoid(2)."""
        for _ in range(5):
            client.post("/api/v3/coach/record", json=_v3_session(evs_score=90.0, evs_grade="A"))
        body = client.get("/api/v3/coach/state").json()
        assert body["total_sessions"] == 5
        assert body["has_fingerprint"] is True
        assert body["mean_evs"] == 90.0
        assert body["responsiveness"] > 0.85


class TestCoachStatsEdgeCases:
    """Time-decay, malformed-timestamp and consistency-tier branches."""

    def _inject_sessions(self, count: int, first_iso: str, last_iso: str) -> None:
        """Seed ``USER``'s v2 sessions directly with crafted ISO timestamps."""
        coach_module._sessions_by_user[USER] = [
            {
                "user_id": USER,
                "goal": "focus",
                "protocol": "x",
                "duration_minutes": 20,
                "frequency_hz": 15.0,
                "band": "beta",
                "completed": True,
                "recorded_at": first_iso if i == 0 else last_iso,
            }
            for i in range(count)
        ]

    def test_consistency_good_tier(self, client: TestClient) -> None:
        """Six sessions over fourteen days are the good tier."""
        now = datetime.now(UTC)
        self._inject_sessions(6, (now - timedelta(days=14)).isoformat(), now.isoformat())
        assert client.get(f"/api/v2/coach/progress/{USER}").json()["consistency"] == "good"

    def test_insights_solid_cadence_tier(self, client: TestClient) -> None:
        """Two to five sessions a week give the solid-cadence insight."""
        now = datetime.now(UTC)
        self._inject_sessions(6, (now - timedelta(days=14)).isoformat(), now.isoformat())
        r = client.get(f"/api/v2/coach/insights/{USER}")
        assert any("Solid cadence" in ins for ins in r.json()["insights"])

    def test_insights_building_cadence_tier(self, client: TestClient) -> None:
        """Fewer than two sessions a week give the building insight."""
        now = datetime.now(UTC)
        self._inject_sessions(2, (now - timedelta(days=21)).isoformat(), now.isoformat())
        r = client.get(f"/api/v2/coach/insights/{USER}")
        assert any("Building" in ins for ins in r.json()["insights"])

    def test_stats_malformed_last_timestamp(self, client: TestClient) -> None:
        """An unparsable last timestamp gives no days-since-last value."""
        self._inject_sessions(1, "not-a-valid-iso-timestamp", "not-a-valid-iso-timestamp")
        r = client.get(f"/api/v2/coach/stats/{USER}")
        assert r.status_code == 200
        assert r.json()["days_since_last_session"] is None

    def test_stats_missing_recorded_at_key(self, client: TestClient) -> None:
        """A session without a timestamp gives no days-since-last value."""
        self._inject_sessions(1, "", "")
        del coach_module._sessions_by_user[USER][0]["recorded_at"]
        r = client.get(f"/api/v2/coach/stats/{USER}")
        assert r.status_code == 200
        assert r.json()["days_since_last_session"] is None

    def test_stats_malformed_first_timestamp(self, client: TestClient) -> None:
        """An unparsable first timestamp gives zero sessions per week."""
        self._inject_sessions(2, "garbage", "also-garbage")
        r = client.get(f"/api/v2/coach/stats/{USER}")
        assert r.status_code == 200
        assert r.json()["sessions_per_week"] == 0.0


class TestCoachHelperBranchCoverage:
    """Remaining branches in request handlers and helpers."""

    def test_get_profile_cached_branch(self) -> None:
        """A second profile lookup returns the stored instance."""
        first = coach_module._get_profile(USER)
        second = coach_module._get_profile(USER)
        assert first is second

    def test_recommend_state_without_sleep_quality(self, client: TestClient) -> None:
        """A self-assessment without sleep quality is accepted."""
        r = client.post(
            "/api/v2/coach/recommend",
            json={
                "state_assessment": {
                    "energy_level": 5,
                    "stress_level": 5,
                    "focus_level": 5,
                    "mood_level": 5,
                },
            },
        )
        assert r.status_code == 200

    def test_recommend_biometrics_partial_none(self, client: TestClient) -> None:
        """Readings with some fields absent are accepted."""
        r = client.post(
            "/api/v2/coach/recommend",
            json={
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
        """An update without sensitivity leaves the sensitivity profile empty."""
        r = client.post(
            "/api/v2/coach/preferences/update",
            json={"preferred_duration": 45},
        )
        assert r.status_code == 200
        assert r.json()["profile"]["preferred_duration"] == 45
        assert r.json()["profile"]["sensitivity_profile"] == {}


class TestCoachBandMapping:
    """Frequency-to-band mapping edges."""

    @pytest.mark.parametrize(
        ("hz", "band"),
        [
            (0.1, "delta"),
            (1.0, "delta"),
            (5.0, "theta"),
            (10.0, "alpha"),
            (20.0, "beta"),
            (40.0, "gamma"),
            (150.0, "gamma"),
        ],
    )
    def test_band(self, hz: float, band: str) -> None:
        """Each frequency maps to its band; out-of-range values clamp to the ends."""
        assert coach_module._band_for_hz(hz) == band


class TestAccountBinding:
    """No route reads or writes another account's coach data."""

    @pytest.mark.parametrize(
        "path",
        [
            "/api/v2/coach/quick-recommend/alice",
            "/api/v2/coach/preferences/alice",
            "/api/v2/coach/stats/alice",
            "/api/v2/coach/insights/alice",
            "/api/v2/coach/progress/alice",
        ],
    )
    def test_reading_another_account_is_forbidden(self, client: TestClient, path: str) -> None:
        """A path naming another account is refused and creates nothing."""
        assert client.get(path).status_code == 403
        assert _no_coach_data()

    @pytest.mark.parametrize(
        ("path", "body"),
        [
            ("/api/v2/coach/recommend", {}),
            ("/api/v2/coach/session/record", _v2_session()),
            ("/api/v2/coach/session/rate", {"goal_or_protocol": "focus", "rating": 4}),
            ("/api/v2/coach/preferences/update", {"preferred_goals": ["focus"]}),
        ],
    )
    def test_writing_as_another_account_is_forbidden(
        self, client: TestClient, path: str, body: dict[str, Any]
    ) -> None:
        """A body naming another account is refused and stores nothing."""
        assert client.post(path, json={**body, "user_id": "alice"}).status_code == 403
        assert _no_coach_data()

    def test_body_without_account_acts_on_caller(self, client: TestClient) -> None:
        """A body naming no account records for the signed-in account."""
        body = _v2_session()
        del body["user_id"]
        r = client.post("/api/v2/coach/session/record", json=body)
        assert r.json()["session"]["user_id"] == USER
        assert list(coach_module._sessions_by_user) == [USER]

    def test_v2_data_stays_with_its_account(self, app_client: TestClient) -> None:
        """One account's sessions, ratings and preferences are invisible to another."""
        alice, mallory = _bearer("alice"), _bearer("mallory")
        app_client.post(
            "/api/v2/coach/session/record",
            headers=alice,
            json=_v2_session(user_id="alice"),
        )
        app_client.post(
            "/api/v2/coach/session/rate",
            headers=alice,
            json={"goal_or_protocol": "focus", "rating": 5},
        )
        app_client.post(
            "/api/v2/coach/preferences/update",
            headers=alice,
            json={"preferred_goals": ["sleep"]},
        )
        assert app_client.get("/api/v2/coach/stats/alice", headers=mallory).status_code == 403
        own = app_client.get("/api/v2/coach/stats/mallory", headers=mallory).json()
        assert own["total_sessions"] == 0
        assert own["avg_effectiveness"] == {}
        mallory_profile = app_client.get("/api/v2/coach/preferences/mallory", headers=mallory)
        assert mallory_profile.json()["preferred_goals"] == []
        alice_stats = app_client.get("/api/v2/coach/stats/alice", headers=alice).json()
        assert alice_stats["total_sessions"] == 1
        assert alice_stats["avg_effectiveness"] == {"focus": 1.0}

    def test_v3_data_stays_with_its_account(self, app_client: TestClient) -> None:
        """One account's v3 sessions give another account no fingerprint or state."""
        alice, mallory = _bearer("alice"), _bearer("mallory")
        for _ in range(5):
            app_client.post("/api/v3/coach/record", headers=alice, json=_v3_session())
        mallory_fingerprint = app_client.get("/api/v3/coach/fingerprint", headers=mallory).json()
        assert mallory_fingerprint["status"] == "insufficient_data"
        assert mallory_fingerprint["sessions_completed"] == 0
        assert app_client.get("/api/v3/coach/state", headers=mallory).json()["total_sessions"] == 0
        mallory_insights = app_client.get("/api/v3/coach/insights", headers=mallory).json()
        assert mallory_insights["insights"] == ["No sessions recorded yet."]
        assert (
            app_client.get("/api/v3/coach/fingerprint", headers=alice).json()["status"] == "ready"
        )


class TestStoreBounds:
    """Each account keeps at most ``MAX_RECORDS_PER_ACCOUNT`` records per store."""

    def test_limit_value(self) -> None:
        """The per-account limit is 10 000 records."""
        assert coach_state.MAX_RECORDS_PER_ACCOUNT == 10_000

    def test_v2_sessions_keep_the_most_recent(self, client: TestClient) -> None:
        """The full v2 store drops the two oldest sessions in insertion order."""
        limit = coach_state.MAX_RECORDS_PER_ACCOUNT
        for hz in (1.0, 2.0):
            coach_v2_record_session(
                SessionRecordRequest.model_validate(_v2_session(frequency_hz=hz)), caller=USER
            )
        sample = SessionRecordRequest.model_validate(_v2_session(frequency_hz=3.0))
        for _ in range(limit - 3):
            coach_v2_record_session(sample, caller=USER)
        totals = [
            client.post("/api/v2/coach/session/record", json=_v2_session(frequency_hz=hz)).json()[
                "total_sessions"
            ]
            for hz in (4.0, 5.0, 6.0)
        ]
        assert totals == [limit, limit, limit]
        kept = [s["frequency_hz"] for s in coach_module._sessions_by_user[USER]]
        assert kept == [3.0] * (limit - 3) + [4.0, 5.0, 6.0]

    def test_ratings_keep_the_most_recent(self, client: TestClient) -> None:
        """An account keeps the newest ratings even when every rating has the same goal."""
        limit = coach_state.MAX_RECORDS_PER_ACCOUNT
        ratings = [
            EffectivenessRating.model_validate({"goal_or_protocol": "focus", "rating": value})
            for value in range(1, 6)
        ]
        for rating in ratings[:2]:
            coach_v2_rate_session(rating, caller=USER)
        for _ in range(limit - 2):
            coach_v2_rate_session(ratings[2], caller=USER)
        for value in (4, 5):
            response = client.post(
                "/api/v2/coach/session/rate",
                json={"goal_or_protocol": "focus", "rating": value},
            )
            assert response.status_code == 200, response.text
        kept = [r["rating"] for r in coach_module._ratings_by_user[USER]]
        assert kept == [3] * (limit - 2) + [4, 5]

    def test_v3_sessions_keep_the_most_recent(self, client: TestClient) -> None:
        """The v3 limit evicts the oldest scores and preserves the fingerprint."""
        limit = coach_state.MAX_RECORDS_PER_ACCOUNT
        first = V3RecordSessionRequest.model_validate(_v3_session(evs_score=10.0))
        coach_v3_record(first, user_id=USER)
        sample = V3RecordSessionRequest.model_validate(_v3_session(evs_score=20.0))
        for _ in range(limit - 2):
            coach_v3_record(sample, user_id=USER)
        for evs in (30.0, 40.0):
            response = client.post("/api/v3/coach/record", json=_v3_session(evs_score=evs))
            assert response.status_code == 200, response.text
            assert response.json()["total_sessions"] == limit
            assert response.json()["has_fingerprint"] is True
        kept = [s["evs_score"] for s in coach_module._v3_sessions_by_user[USER]]
        assert kept == [20.0] * (limit - 2) + [30.0, 40.0]

    def test_fingerprint_needs_five_new_scores_after_withdrawal(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """Retained session settings do not count towards fingerprint readiness."""
        record = "/api/v3/coach/record"
        for _ in range(5):
            response = client.post(record, json=_v3_session())
            assert response.status_code == 200, response.text
        assert response.json()["has_fingerprint"] is True
        withdrawn = client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC")
        assert withdrawn.json()["withdrawn"] is True
        assert client.post(record, json=_v3_session()).status_code == 403
        grant_biometrics(USER)
        state = client.get("/api/v3/coach/state").json()
        assert state["total_sessions"] == 5
        assert state["has_fingerprint"] is False
        assert "evs_score" not in state["last_session"]
        for count in range(1, 6):
            response = client.post(record, json=_v3_session(evs_score=0.0))
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["total_sessions"] == 5 + count
            assert body["has_fingerprint"] is (count == 5)
            assert client.get("/api/v3/coach/state").json()["has_fingerprint"] is (count == 5)


class TestStoredFieldBounds:
    """Fields stored with a record are length-bounded; the limit itself is accepted."""

    @pytest.mark.parametrize(
        ("path", "body"),
        [
            ("/api/v2/coach/session/record", _v2_session(protocol="p" * 129)),
            ("/api/v2/coach/session/record", _v2_session(notes="n" * 501)),
            ("/api/v2/coach/session/rate", {"goal_or_protocol": "g" * 129, "rating": 3}),
            ("/api/v2/coach/preferences/update", {"preferred_goals": ["focus"] * 33}),
            (
                "/api/v2/coach/preferences/update",
                {"time_preferences": {f"slot{i}": [] for i in range(33)}},
            ),
            ("/api/v2/coach/preferences/update", {"time_preferences": {"s" * 33: []}}),
            ("/api/v2/coach/preferences/update", {"time_preferences": {"morning": ["focus"] * 33}}),
            ("/api/v2/coach/preferences/update", {"time_preferences": {"morning": ["g" * 65]}}),
            ("/api/v3/coach/record", _v3_session(attractor="a" * 65)),
            ("/api/v3/coach/record", _v3_session(evs_grade="A" * 9)),
            ("/api/v3/coach/record", _v3_session(goal="g" * 65)),
            ("/api/v3/coach/record", _v3_session(closed_loop_adaptations=-1)),
        ],
    )
    def test_over_the_limit_is_422(
        self, client: TestClient, path: str, body: dict[str, Any]
    ) -> None:
        """A value past its bound is a 422 and nothing is stored."""
        assert client.post(path, json=body).status_code == 422
        assert _no_coach_data()

    @pytest.mark.parametrize(
        ("path", "body"),
        [
            ("/api/v2/coach/session/record", _v2_session(protocol="p" * 128, notes="n" * 500)),
            ("/api/v2/coach/session/rate", {"goal_or_protocol": "g" * 128, "rating": 3}),
            (
                "/api/v2/coach/preferences/update",
                {"time_preferences": {f"s{i:031d}": ["g" * 64] * 32 for i in range(32)}},
            ),
            (
                "/api/v3/coach/record",
                _v3_session(attractor="a" * 64, evs_grade="A" * 8, goal="g" * 64),
            ),
        ],
    )
    def test_at_the_limit_is_accepted(
        self, client: TestClient, path: str, body: dict[str, Any]
    ) -> None:
        """A value exactly at its bound is accepted."""
        assert client.post(path, json=body).status_code == 200


class TestCoachErasure:
    """Account erasure removes the caller's coach profile and records, and counts each."""

    def test_erasure_removes_the_profile_sessions_and_rating_only(self, client: TestClient) -> None:
        """A stored profile, two sessions and a rating count 4; another account keeps its own."""
        assert (
            client.post(
                "/api/v2/coach/preferences/update",
                json={"user_id": USER, "preferred_goals": ["focus"]},
            ).status_code
            == 200
        )
        for _ in range(2):
            assert (
                client.post("/api/v2/coach/session/record", json=_v2_session()).status_code == 200
            )
        rated = client.post(
            "/api/v2/coach/session/rate",
            json={"user_id": USER, "goal_or_protocol": "focus", "rating": 5},
        )
        assert rated.status_code == 200
        other = "coach-erasure-other"
        kept = client.post(
            "/api/v2/coach/preferences/update",
            json={"user_id": other, "preferred_goals": ["meditation"]},
            headers=_bearer(other),
        )
        assert kept.status_code == 200

        assert coach_state.erase_user_data(USER) == 4

        assert client.get(f"/api/v2/coach/stats/{USER}").json()["total_sessions"] == 0
        assert client.get(f"/api/v2/coach/preferences/{USER}").json()["preferred_goals"] == []
        theirs = client.get(f"/api/v2/coach/preferences/{other}", headers=_bearer(other))
        assert theirs.json()["preferred_goals"] == ["meditation"]
