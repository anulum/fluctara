# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — AI Compat Routes Tests
"""Integration tests for the 13 /api/v3/ai/* standalone-compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.aicompat as ai_module
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise the routes; the biometric choice has its own tests."""
    monkeypatch.setattr("fluctara.api.v1.aicompat.require_biometric_choice", lambda user_id: None)


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> TestClient:
    # A distinct authenticated caller; AI sessions/profiles are module-global.
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    ai_module._sessions.clear()
    ai_module._profiles.clear()


_BIO_BASE = {
    "eeg_alpha": 40.0,
    "eeg_beta": 30.0,
    "eeg_theta": 20.0,
    "eeg_gamma": 10.0,
    "eeg_delta": 5.0,
    "focus_score": 60.0,
    "relaxation_score": 70.0,
    "meditation_score": 50.0,
    "heart_rate": 65.0,
    "hrv_rmssd": 55.0,
    "hrv_coherence": 65.0,
    "stress_index": 40.0,
}


class TestAISession:
    def test_start_session_basic(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai/session/start",
            json={"user_id": "alice", "goal": "focus"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["goal"] == "focus"
        assert body["initial_protocol"]["beat_frequency"] == 15.0
        assert "session_id" in body

    def test_start_session_with_biometrics_and_override(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai/session/start",
            json={
                "user_id": "alice",
                "goal": "relaxation",
                "initial_biometrics": _BIO_BASE,
                "initial_protocol": {"beat_frequency": 8.5, "volume": 0.5, "unknown_key": 1},
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["initial_protocol"]["beat_frequency"] == 8.5
        assert body["initial_protocol"]["volume"] == 0.5
        assert "unknown_key" not in body["initial_protocol"]
        assert body["initial_achievement"] > 0

    def test_start_invalid_goal(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai/session/start",
            json={"user_id": "alice", "goal": "BOGUS"},
        )
        assert r.status_code == 400

    @pytest.mark.parametrize("bad", ["abc", "", "not-a-number", None, [1, 2]])
    def test_start_non_numeric_protocol_override_is_400_not_500(
        self, client: TestClient, bad: object
    ) -> None:
        # ``initial_protocol`` is typed ``dict[str, Any]``: a client can put a
        # non-numeric value on a real protocol key, which used to reach
        # ``float(value)`` unguarded and surface as a 500. It must be a 400.
        r = client.post(
            "/api/v3/ai/session/start",
            json={"user_id": "alice", "goal": "focus", "initial_protocol": {"volume": bad}},
        )
        assert r.status_code == 400
        body = r.json()
        assert isinstance(body, dict)
        assert "volume" in body["detail"]
        assert "numeric" in body["detail"]

    def test_start_non_numeric_on_unknown_key_is_ignored(self, client: TestClient) -> None:
        # A junk value on a key that is not in the default protocol never reaches
        # ``float`` (the ``if key in protocol`` guard drops it), so it is a 200.
        r = client.post(
            "/api/v3/ai/session/start",
            json={
                "user_id": "alice",
                "goal": "focus",
                "initial_protocol": {"not_a_real_key": "abc"},
            },
        )
        assert r.status_code == 200
        assert "not_a_real_key" not in r.json()["initial_protocol"]

    def test_start_numeric_string_override_is_coerced(self, client: TestClient) -> None:
        # A numeric *string* is still a valid float and is accepted (200).
        r = client.post(
            "/api/v3/ai/session/start",
            json={"user_id": "alice", "goal": "focus", "initial_protocol": {"volume": "0.42"}},
        )
        assert r.status_code == 200
        assert r.json()["initial_protocol"]["volume"] == 0.42

    def test_update_session(self, client: TestClient) -> None:
        start = client.post(
            "/api/v3/ai/session/start",
            json={"user_id": "alice", "goal": "focus"},
        )
        sid = start.json()["session_id"]
        r = client.post(
            "/api/v3/ai/session/update",
            json={"session_id": sid, "current_biometrics": _BIO_BASE},
        )
        assert r.status_code == 200
        body = r.json()
        assert "adjusted_protocol" in body
        assert body["adjustments"] == 1
        assert isinstance(body["changes"], list)

    def test_update_session_no_significant_change(self, client: TestClient) -> None:
        """High achievement biometrics → smaller shift → 'No significant changes'."""
        start = client.post(
            "/api/v3/ai/session/start",
            json={
                "user_id": "alice",
                "goal": "focus",
                "initial_biometrics": {
                    **_BIO_BASE,
                    "focus_score": 95.0,
                    "eeg_beta": 90.0,
                    "eeg_gamma": 90.0,
                },
                "initial_protocol": {
                    "beat_frequency": 15.0,
                    "volume": 0.75,
                    "visual_intensity": 0.6,
                    "haptic_intensity": 0.5,
                    "modulation_depth": 0.7,
                },
            },
        )
        sid = start.json()["session_id"]
        r = client.post(
            "/api/v3/ai/session/update",
            json={
                "session_id": sid,
                "current_biometrics": {
                    **_BIO_BASE,
                    "focus_score": 95.0,
                    "eeg_beta": 90.0,
                    "eeg_gamma": 90.0,
                },
            },
        )
        body = r.json()
        assert body["changes"] == ["No significant changes recommended"]

    def test_update_unknown_session(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai/session/update",
            json={"session_id": "nonexistent", "current_biometrics": _BIO_BASE},
        )
        assert r.status_code == 404

    def test_end_session_with_rating(self, client: TestClient) -> None:
        start = client.post(
            "/api/v3/ai/session/start",
            json={"user_id": "alice", "goal": "meditation"},
        )
        sid = start.json()["session_id"]
        r = client.post(
            "/api/v3/ai/session/end",
            json={
                "session_id": sid,
                "final_biometrics": _BIO_BASE,
                "user_rating": 4.5,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["user_rating"] == 4.5
        assert "final_achievement" in body

    def test_end_session_without_rating(self, client: TestClient) -> None:
        start = client.post(
            "/api/v3/ai/session/start",
            json={"user_id": "alice", "goal": "sleep"},
        )
        sid = start.json()["session_id"]
        r = client.post(
            "/api/v3/ai/session/end",
            json={"session_id": sid, "final_biometrics": _BIO_BASE},
        )
        assert r.status_code == 200
        assert r.json()["user_rating"] is None

    def test_end_unknown_session(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai/session/end",
            json={"session_id": "nonexistent", "final_biometrics": _BIO_BASE},
        )
        assert r.status_code == 404

    def test_session_status_active(self, client: TestClient) -> None:
        start = client.post(
            "/api/v3/ai/session/start",
            json={"user_id": "alice", "goal": "focus"},
        )
        sid = start.json()["session_id"]
        r = client.get(f"/api/v3/ai/session/{sid}/status")
        body = r.json()
        assert body["active"] is True
        assert body["goal"] == "focus"
        assert body["protocol_adjustments"] == 0

    def test_session_status_inactive(self, client: TestClient) -> None:
        r = client.get("/api/v3/ai/session/nonexistent/status")
        assert r.status_code == 200
        assert r.json()["active"] is False


class TestAIRecommendations:
    def test_recommendations_new_user(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai/recommendations",
            json={"user_id": "fresh", "goal": "focus"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["session_count_for_goal"] == 0
        assert body["mean_achievement_so_far"] is None
        assert body["method"] == "catalogue_default_blend"

    def test_recommendations_experienced_user(self, client: TestClient) -> None:
        # Run 2 full sessions to build history
        for _ in range(2):
            start = client.post(
                "/api/v3/ai/session/start",
                json={"user_id": "exp", "goal": "relaxation"},
            )
            sid = start.json()["session_id"]
            client.post(
                "/api/v3/ai/session/end",
                json={"session_id": sid, "final_biometrics": _BIO_BASE},
            )
        r = client.post(
            "/api/v3/ai/recommendations",
            json={"user_id": "exp", "goal": "relaxation"},
        )
        body = r.json()
        assert body["session_count_for_goal"] == 2
        assert body["mean_achievement_so_far"] > 0

    def test_recommendations_invalid_goal(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai/recommendations",
            json={"user_id": "u", "goal": "BOGUS"},
        )
        assert r.status_code == 400

    def test_list_goals(self, client: TestClient) -> None:
        r = client.get("/api/v3/ai/goals")
        assert r.status_code == 200
        goals = r.json()["goals"]
        values = {g["value"] for g in goals}
        assert {"focus", "relaxation", "meditation", "sleep", "custom"}.issubset(values)


class TestAIPrediction:
    def test_no_outcome_is_predicted(self, client: TestClient) -> None:
        """Nothing is fitted to a person's sessions, so nothing is predicted."""
        r = client.post(
            "/api/v3/ai/predict/outcome",
            json={"user_id": "u", "goal": "focus"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["predicted"] is None
        assert (
            "not fitted" in body["prediction_reason"]
            or "nothing here is fitted" in (body["prediction_reason"])
        )
        assert body["history"] == {
            "session_count": 0,
            "mean_achievement": None,
            "best_achievement": None,
        }

    def test_supplied_biometrics_are_scored_and_labelled(self, client: TestClient) -> None:
        """The score is of what the client sent, and the answer says so."""
        r = client.post(
            "/api/v3/ai/predict/outcome",
            json={
                "user_id": "u",
                "goal": "meditation",
                "current_biometrics": _BIO_BASE,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["achievement_now"] > 0
        assert "what the client sent" in body["achievement_basis"]

    def test_history_reports_the_accounts_own_scores(self, client: TestClient) -> None:
        """Past sessions are counted and summarised, and buy no predicted improvement."""
        for _ in range(3):
            start = client.post(
                "/api/v3/ai/session/start",
                json={"user_id": "pu", "goal": "focus"},
            )
            client.post(
                "/api/v3/ai/session/end",
                json={"session_id": start.json()["session_id"], "final_biometrics": _BIO_BASE},
            )
        body = client.post(
            "/api/v3/ai/predict/outcome",
            json={"user_id": "pu", "goal": "focus"},
        ).json()
        assert body["history"]["session_count"] == 3
        assert body["history"]["mean_achievement"] > 0
        assert body["predicted"] is None

    def test_predict_outcome_invalid_goal(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai/predict/outcome",
            json={"user_id": "u", "goal": "BOGUS"},
        )
        assert r.status_code == 400

    def test_suggested_hours_are_design_values(self, client: TestClient) -> None:
        """The hours are the catalogue's, the same for everyone, and say so."""
        r = client.get("/api/v3/ai/predict/timing/u/focus")
        assert r.status_code == 200
        body = r.json()
        assert 9 in body["suggested_hours"]
        assert body["personalised"] is False
        assert body["method"] == "design_values"
        assert "confidence" not in body

    def test_suggested_hours_without_hours_to_avoid(self, client: TestClient) -> None:
        """A goal with no hours to avoid reports an empty list."""
        body = client.get("/api/v3/ai/predict/timing/u/relaxation").json()
        assert 18 in body["suggested_hours"]
        assert body["hours_to_avoid"] == []

    def test_predict_timing_invalid_goal(self, client: TestClient) -> None:
        r = client.get("/api/v3/ai/predict/timing/u/BOGUS")
        assert r.status_code == 400


class TestAIProfile:
    def test_profile_new_user(self, client: TestClient) -> None:
        r = client.get("/api/v3/ai/profile/newbie")
        body = r.json()
        assert body["session_count"] == 0
        assert body["average_rating"] is None

    def test_profile_is_isolated_by_token(self, client: TestClient) -> None:
        # test_user records a rated session; another caller reading the same path
        # sees only their own (empty) profile, never test_user's history.
        start = client.post(
            "/api/v3/ai/session/start",
            json={"user_id": "alice", "goal": "focus"},
        )
        client.post(
            "/api/v3/ai/session/end",
            json={
                "session_id": start.json()["session_id"],
                "final_biometrics": _BIO_BASE,
                "user_rating": 5.0,
            },
        )
        intruder = _as("intruder").get("/api/v3/ai/profile/test_user").json()
        assert intruder["session_count"] == 0
        assert intruder["average_rating"] is None

    def test_profile_with_ratings(self, client: TestClient) -> None:
        start = client.post(
            "/api/v3/ai/session/start",
            json={"user_id": "rated", "goal": "focus"},
        )
        client.post(
            "/api/v3/ai/session/end",
            json={
                "session_id": start.json()["session_id"],
                "final_biometrics": _BIO_BASE,
                "user_rating": 5.0,
            },
        )
        r = client.get("/api/v3/ai/profile/rated")
        body = r.json()
        assert body["session_count"] == 1
        assert body["average_rating"] == 5.0

    def test_detailed_profile_new_reports_nothing_invented(self, client: TestClient) -> None:
        """A new account has no scores, and no preferences or peak hours it never set."""
        body = client.get("/api/v3/ai/profile/newbie/detailed").json()
        assert body["performance"]["mean_achievement"] is None
        assert body["performance"]["best_achievement"] is None
        assert body["mean_achievement_by_goal"] == {}
        assert not {"responsiveness", "preferences", "timing", "learning"} & set(body)

    def test_detailed_profile_with_history(self, client: TestClient) -> None:
        for goal in ("focus", "relaxation", "meditation", "energy"):
            start = client.post(
                "/api/v3/ai/session/start",
                json={"user_id": "varied", "goal": goal},
            )
            client.post(
                "/api/v3/ai/session/end",
                json={
                    "session_id": start.json()["session_id"],
                    "final_biometrics": _BIO_BASE,
                },
            )
        body = client.get("/api/v3/ai/profile/varied/detailed").json()
        assert set(body["mean_achievement_by_goal"]) == {
            "focus",
            "relaxation",
            "meditation",
            "energy",
        }
        assert body["performance"]["best_achievement"] > 0
        assert body["performance"]["worst_achievement"] > 0
        assert "what the client sent" in body["achievement_basis"]

    def test_detailed_profile_with_one_session(self, client: TestClient) -> None:
        """One session gives the same value as mean, best and worst."""
        start = client.post(
            "/api/v3/ai/session/start",
            json={"user_id": "one", "goal": "focus"},
        )
        client.post(
            "/api/v3/ai/session/end",
            json={"session_id": start.json()["session_id"], "final_biometrics": _BIO_BASE},
        )
        performance = client.get("/api/v3/ai/profile/one/detailed").json()["performance"]
        assert performance["session_count"] == 1
        assert performance["mean_achievement"] == performance["best_achievement"]
        assert performance["worst_achievement"] == performance["best_achievement"]


class TestAIProtocol:
    def test_default_protocol_every_goal(self, client: TestClient) -> None:
        goals = (
            "focus",
            "relaxation",
            "meditation",
            "sleep",
            "creativity",
            "energy",
            "coherence",
            "custom",
        )
        for goal in goals:
            r = client.get(f"/api/v3/ai/protocol/default/{goal}")
            assert r.status_code == 200
            assert r.json()["goal"] == goal
            assert "beat_frequency" in r.json()["protocol"]

    def test_default_protocol_invalid(self, client: TestClient) -> None:
        r = client.get("/api/v3/ai/protocol/default/BOGUS")
        assert r.status_code == 400

    def test_optimize_protocol(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai/protocol/optimize",
            json={
                "goal": "focus",
                "current_protocol": {
                    "beat_frequency": 5.0,  # far from 15.0 default
                    "volume": 0.4,
                    "visual_intensity": 0.3,
                    "haptic_intensity": 0.2,
                    "modulation_depth": 0.5,
                },
                "current_biometrics": _BIO_BASE,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["goal"] == "focus"
        assert body["optimized_protocol"]["beat_frequency"] > 5.0  # moved towards 15.0
        assert len(body["changes"]) > 0

    def test_optimize_invalid_goal(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai/protocol/optimize",
            json={
                "goal": "BOGUS",
                "current_protocol": {},
                "current_biometrics": _BIO_BASE,
            },
        )
        assert r.status_code == 400


class TestTuningStatistics:
    def test_statistics_are_operator_only(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Fleet-wide counts are operator state, and no model statistics exist."""
        assert client.get("/api/v3/ai/analytics/model-stats").status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "ai-operator")
        body = _as("ai-operator").get("/api/v3/ai/analytics/model-stats").json()
        assert body["total_users"] == 0
        assert body["total_sessions"] == 0
        assert body["method"] == "catalogue_default_blend"
        assert not {"per_goal", "q_table_size", "exploration_rate"} & set(body)

    def test_statistics_count_sessions_per_goal(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Ended sessions are counted per goal for the operator."""
        start = client.post(
            "/api/v3/ai/session/start",
            json={"user_id": "u", "goal": "focus"},
        )
        client.post(
            "/api/v3/ai/session/end",
            json={"session_id": start.json()["session_id"], "final_biometrics": _BIO_BASE},
        )
        monkeypatch.setenv(OPERATOR_ENV, "ai-operator")
        body = _as("ai-operator").get("/api/v3/ai/analytics/model-stats").json()
        assert body["total_sessions"] == 1
        assert body["sessions_per_goal"]["focus"] == 1


class TestAIAchievementScoring:
    """Exercise every branch of the _achievement_score helper."""

    def test_every_goal(self) -> None:
        bio = ai_module.BiometricInput(**_BIO_BASE)
        for goal in ai_module.OptimizationGoal:
            score = ai_module._achievement_score(bio, goal)
            assert 0.0 <= score <= 100.0


class TestBounds:
    """Open sessions and stored history are bounded."""

    def test_open_sessions_are_bounded(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Beyond the bound a further session start is refused with 409."""
        monkeypatch.setattr(ai_module, "MAX_ACTIVE_SESSIONS", 1)
        assert client.post("/api/v3/ai/session/start", json={"goal": "focus"}).status_code == 200
        assert client.post("/api/v3/ai/session/start", json={"goal": "focus"}).status_code == 409

    def test_goal_history_keeps_the_newest_scores(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Beyond the bound the oldest achievement scores are dropped."""
        monkeypatch.setattr(ai_module, "MAX_GOAL_HISTORY", 2)
        for _ in range(3):
            start = client.post("/api/v3/ai/session/start", json={"goal": "focus"})
            client.post(
                "/api/v3/ai/session/end",
                json={"session_id": start.json()["session_id"], "final_biometrics": _BIO_BASE},
            )
        profile = client.get("/api/v3/ai/profile/self").json()
        assert profile["session_count"] == 3
        assert len(profile["goal_history"]["focus"]) == 2
