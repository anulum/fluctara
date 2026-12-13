# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — AI Compat Routes Tests
"""Integration tests for the 13 /api/v3/ai/* standalone-compat routes."""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import fluctara.api.v1.aicompat as ai_module
from fluctara.api.v1.privacy import reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch, client: TestClient) -> Iterator[None]:
    """Use a private rights store with an explicit grant for the tuning account."""
    reset_rights_store()
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", ":memory:")
    try:
        reply = client.post(
            "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
        )
        assert reply.status_code == 200
        yield
    finally:
        reset_rights_store()


def _as(client: TestClient, user_id: str) -> TestClient:
    """Sign in another account against the same process stores."""
    c = TestClient(client.app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> Iterator[None]:
    """Isolate the operator totals and remove the accounts used by each case."""
    ai_module._sessions.clear()
    ai_module._profiles.clear()
    yield
    for user in ("test_user", "intruder", "ai-operator"):
        ai_module.erase_user_data(user)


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
    """Exercise the tuning lifecycle through the public session routes."""

    def test_start_session_basic(self, client: TestClient) -> None:
        """Starting without overrides selects the focus catalogue entry."""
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
        """Recognised overrides replace defaults alongside the initial score."""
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
        """An unknown goal cannot open a session."""
        r = client.post(
            "/api/v3/ai/session/start",
            json={"user_id": "alice", "goal": "BOGUS"},
        )
        assert r.status_code == 400

    @pytest.mark.parametrize("bad", ["abc", "", "not-a-number", None, [1, 2]])
    def test_start_non_numeric_protocol_override_is_400_not_500(
        self, client: TestClient, bad: object
    ) -> None:
        """Invalid numeric overrides identify the offending field."""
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
        """Unrecognised keys stay out of the initial protocol."""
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
        """A numeric string becomes a number in the returned protocol."""
        r = client.post(
            "/api/v3/ai/session/start",
            json={"user_id": "alice", "goal": "focus", "initial_protocol": {"volume": "0.42"}},
        )
        assert r.status_code == 200
        assert r.json()["initial_protocol"]["volume"] == 0.42

    def test_update_session(self, client: TestClient) -> None:
        """The first update reports its adjustment number and change list."""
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
        """Updating an absent session returns 404."""
        r = client.post(
            "/api/v3/ai/session/update",
            json={"session_id": "nonexistent", "current_biometrics": _BIO_BASE},
        )
        assert r.status_code == 404

    def test_end_session_with_rating(self, client: TestClient) -> None:
        """A rated close returns the final score alongside the rating."""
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
        """Closing without a rating leaves that field empty."""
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
        """Closing an absent session returns 404."""
        r = client.post(
            "/api/v3/ai/session/end",
            json={"session_id": "nonexistent", "final_biometrics": _BIO_BASE},
        )
        assert r.status_code == 404

    def test_session_status_active(self, client: TestClient) -> None:
        """A new session starts active with zero adjustments."""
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
        """An absent session has inactive status."""
        r = client.get("/api/v3/ai/session/nonexistent/status")
        assert r.status_code == 200
        assert r.json()["active"] is False


class TestAIRecommendations:
    """Compare catalogue defaults with the caller's score history."""

    def test_recommendations_new_user(self, client: TestClient) -> None:
        """A first recommendation has no prior mean."""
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
        """Completed sessions contribute to the goal count and mean."""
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
        """An unsupported goal cannot select a recommendation."""
        r = client.post(
            "/api/v3/ai/recommendations",
            json={"user_id": "u", "goal": "BOGUS"},
        )
        assert r.status_code == 400

    def test_list_goals(self, client: TestClient) -> None:
        """The catalogue exposes each goal once."""
        r = client.get("/api/v3/ai/goals")
        assert r.status_code == 200
        goals = r.json()["goals"]
        values = {g["value"] for g in goals}
        assert len(goals) == len(values) == len(ai_module.OptimizationGoal)
        assert {"focus", "relaxation", "meditation", "sleep", "custom"}.issubset(values)


class TestAIPrediction:
    """Distinguish current readings and catalogue hours from predictions."""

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
        """An unknown goal cannot be scored."""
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
        """Timing rejects an unknown goal."""
        r = client.get("/api/v3/ai/predict/timing/u/BOGUS")
        assert r.status_code == 400


class TestAIProfile:
    """Check account isolation and summaries of retained scores and ratings."""

    def test_profile_new_user(self, client: TestClient) -> None:
        """A new profile has no completed sessions."""
        r = client.get("/api/v3/ai/profile/newbie")
        body = r.json()
        assert body["session_count"] == 0
        assert body["average_rating"] is None

    def test_profile_is_isolated_by_token(self, client: TestClient) -> None:
        """Changing the path identifier cannot select another profile."""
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
        intruder = _as(client, "intruder").get("/api/v3/ai/profile/test_user").json()
        assert intruder["session_count"] == 0
        assert intruder["average_rating"] is None

    def test_profile_with_ratings(self, client: TestClient) -> None:
        """The profile reports the average of submitted ratings."""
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
        """Detailed results group the same observations by goal."""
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
    """Check catalogue lookup and the direction of protocol adjustments."""

    def test_default_protocol_every_goal(self, client: TestClient) -> None:
        """Every listed goal supplies a default protocol."""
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
        """No default exists for an unknown goal."""
        r = client.get("/api/v3/ai/protocol/default/BOGUS")
        assert r.status_code == 400

    def test_optimize_protocol(self, client: TestClient) -> None:
        """An initial beat below the target moves towards it."""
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
        """An unknown goal cannot select a blend target."""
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
    """Check operator access and aggregate tuning counts."""

    def test_statistics_are_operator_only(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Fleet-wide counts are operator state, and no model statistics exist."""
        assert client.get("/api/v3/ai/analytics/model-stats").status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "ai-operator")
        body = _as(client, "ai-operator").get("/api/v3/ai/analytics/model-stats").json()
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
        body = _as(client, "ai-operator").get("/api/v3/ai/analytics/model-stats").json()
        assert body["total_sessions"] == 1
        assert body["sessions_per_goal"]["focus"] == 1


class TestAIAchievementScoring:
    """Check each goal against the readings submitted to the scoring route."""

    def test_every_goal(self, client: TestClient) -> None:
        """Each goal selects its own inputs from the same sample."""
        expected = {
            "focus": 33.33,
            "relaxation": 58.33,
            "meditation": 35.0,
            "sleep": 37.5,
            "creativity": 30.0,
            "energy": 33.33,
            "coherence": 65.0,
            "custom": 65.0,
        }
        assert expected.keys() == set(ai_module.OptimizationGoal)
        for goal, score in expected.items():
            response = client.post(
                "/api/v3/ai/predict/outcome", json={"goal": goal, "current_biometrics": _BIO_BASE}
            )
            assert response.json()["achievement_now"] == score


class TestBounds:
    """Open sessions and stored history are bounded."""

    def test_open_sessions_are_bounded(self, client: TestClient) -> None:
        """Concurrent starts share one allowance and closing a session frees a slot."""

        def start(_: int) -> int:
            """Return the admission decision for one concurrent request."""
            return client.post("/api/v3/ai/session/start", json={"goal": "focus"}).status_code

        first = client.post("/api/v3/ai/session/start", json={"goal": "focus"})
        assert first.status_code == 200
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(start, range(25)))
        assert sorted(results) == [200] * 19 + [409] * 6
        assert (
            _as(client, "intruder")
            .post("/api/v3/ai/session/start", json={"goal": "focus"})
            .status_code
            == 200
        )
        assert (
            client.post(
                "/api/v3/ai/session/end",
                json={
                    "session_id": first.json()["session_id"],
                    "final_biometrics": _BIO_BASE,
                },
            ).status_code
            == 200
        )
        assert start(26) == 200

    def test_goal_history_keeps_the_newest_scores(self, client: TestClient) -> None:
        """Only the first of 501 scores and ratings should fall out of the profile."""
        request = ai_module.SessionStartRequest(goal="coherence")
        for index in range(501):
            started = ai_module.start_session(request, "test_user")
            ai_module.end_session(
                ai_module.SessionEndRequest(
                    session_id=started["session_id"],
                    final_biometrics=ai_module.BiometricInput(
                        **{**_BIO_BASE, "hrv_coherence": 0.0 if index == 0 else 65.0}
                    ),
                    user_rating=1 if index == 0 else 5,
                ),
                "test_user",
            )
        profile = client.get("/api/v3/ai/profile/self").json()
        assert profile["session_count"] == 501
        assert profile["goal_history"] == {"coherence": [65] * 500}
        assert profile["average_rating"] == 5
        snapshot = ai_module.get_profile("self", "test_user")
        snapshot["goal_history"]["coherence"].clear()
        assert client.get("/api/v3/ai/profile/self").json() == profile


def test_tuning_erasure(client: TestClient) -> None:
    """Withdrawal keeps the rating and count until account erasure removes both."""
    route = "/api/v3/ai/session/start"
    sid = client.post(route, json={"goal": "sleep"}).json()["session_id"]
    assert (
        client.post(
            "/api/v3/ai/session/end",
            json={
                "session_id": sid,
                "final_biometrics": _BIO_BASE,
                "user_rating": 3,
            },
        ).status_code
        == 200
    )
    active = client.post(route, json={"goal": "focus"}).json()["session_id"]
    other = _as(client, "intruder")
    foreign = other.post(route, json={"goal": "sleep"}).json()["session_id"]
    with Session() as db:
        assert ai_module.forget_tuning_biometrics("nobody", db) == 0
        assert ai_module.forget_tuning_biometrics("test_user", db) == 2
    assert not client.get(f"/api/v3/ai/session/{active}/status").json()["active"]
    profile = client.get("/api/v3/ai/profile/self").json()
    assert profile["goal_history"] == {}
    assert (profile["session_count"], profile["average_rating"]) == (1, 3)
    assert ai_module.erase_user_data("test_user") == 1
    assert ai_module.erase_user_data("test_user") == 0
    assert other.get(f"/api/v3/ai/session/{foreign}/status").json()["active"]
    assert ai_module.erase_user_data("intruder") == 2
    assert not other.get(f"/api/v3/ai/session/{foreign}/status").json()["active"]


@pytest.mark.parametrize("bad", [True, 10**400, "Infinity", "NaN"])
def test_unusable_parameters(client: TestClient, bad: object) -> None:
    """A protocol parameter must convert to a finite number on both write paths."""
    for route, payload in (
        ("session/start", {"initial_protocol": {"volume": bad}}),
        (
            "protocol/optimize",
            {"current_protocol": {"volume": bad}, "current_biometrics": _BIO_BASE},
        ),
    ):
        response = client.post(f"/api/v3/ai/{route}", json={"goal": "focus", **payload})
        assert response.status_code == 400
        assert "volume" in response.json()["detail"]


def test_successive_adjustments(client: TestClient) -> None:
    """Each step starts at the previous beat and advances the same session counter."""
    sid = client.post(
        "/api/v3/ai/session/start",
        json={
            "goal": "focus",
            "initial_protocol": {"beat_frequency": 5},
        },
    ).json()["session_id"]
    for count, beat in enumerate((13, 14.6, 14.92), start=1):
        body = client.post(
            "/api/v3/ai/session/update",
            json={
                "session_id": sid,
                "current_biometrics": {},
            },
        ).json()
        assert body["adjusted_protocol"]["beat_frequency"] == beat
        assert body["adjustments"] == count
    assert client.get(f"/api/v3/ai/session/{sid}/status").json()["protocol_adjustments"] == 3
    ended = client.post(
        "/api/v3/ai/session/end",
        json={
            "session_id": sid,
            "final_biometrics": _BIO_BASE,
        },
    )
    assert ended.json()["adjustments"] == 3
