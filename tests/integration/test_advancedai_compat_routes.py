# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced AI Compat Routes Tests
"""Integration tests for the 14 /api/v3/advanced-ai/* standalone-compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.advancedaicompat as adv_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    adv_module._birth_dates.clear()
    adv_module._session_outcomes.clear()
    adv_module._user_patterns.clear()
    adv_module._chat_history.clear()
    adv_module._config["provider"] = "openai"
    adv_module._config["api_key_set"] = False


class TestBiorhythm:
    def test_set_birth_date(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": "alice", "birth_date": "1990-05-15"},
        )
        assert r.status_code == 200
        assert r.json()["status"] == "success"

    def test_set_birth_date_invalid(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": "alice", "birth_date": "not-a-date"},
        )
        assert r.status_code == 400

    def test_get_biorhythm_without_birth(self, client: TestClient) -> None:
        r = client.get("/api/v3/advanced-ai/biorhythm/ghost")
        assert r.status_code == 404

    def test_get_biorhythm_with_birth(self, client: TestClient) -> None:
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": "alice", "birth_date": "1990-05-15"},
        )
        r = client.get("/api/v3/advanced-ai/biorhythm/alice")
        assert r.status_code == 200
        body = r.json()
        assert "physical" in body["cycles"]
        assert "emotional" in body["cycles"]
        assert isinstance(body["optimal_activities"], list)

    def test_get_biorhythm_with_target_date(self, client: TestClient) -> None:
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": "alice", "birth_date": "1990-05-15"},
        )
        r = client.get("/api/v3/advanced-ai/biorhythm/alice?target_date=2026-01-01")
        body = r.json()
        assert body["date"] == "2026-01-01"

    def test_birth_date_is_a_rest_and_critical_cycle_day(self, client: TestClient) -> None:
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": "cycle-origin", "birth_date": "2000-01-01"},
        )

        response = client.get(
            "/api/v3/advanced-ai/biorhythm/cycle-origin",
            params={"target_date": "2000-01-01"},
        )

        assert response.status_code == 200
        assert response.json()["optimal_activities"] == ["rest"]
        assert set(response.json()["critical_days"]) == {
            "physical",
            "emotional",
            "intellectual",
            "intuitive",
        }

    def test_high_intuitive_cycle_recommends_meditative_activities(
        self,
        client: TestClient,
    ) -> None:
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": "intuitive-cycle", "birth_date": "2000-01-01"},
        )

        response = client.get(
            "/api/v3/advanced-ai/biorhythm/intuitive-cycle",
            params={"target_date": "2000-01-11"},
        )

        assert response.status_code == 200
        assert {"meditation", "spiritual_practice"} <= set(response.json()["optimal_activities"])

    def test_high_physical_cycle_recommends_exercise(self, client: TestClient) -> None:
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": "physical-cycle", "birth_date": "2000-01-01"},
        )

        response = client.get(
            "/api/v3/advanced-ai/biorhythm/physical-cycle",
            params={"target_date": "2000-01-06"},
        )

        assert response.status_code == 200
        assert "exercise" in response.json()["optimal_activities"]

    def test_get_biorhythm_invalid_target(self, client: TestClient) -> None:
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": "alice", "birth_date": "1990-05-15"},
        )
        r = client.get("/api/v3/advanced-ai/biorhythm/alice?target_date=garbage")
        assert r.status_code == 400

    def test_forecast_default(self, client: TestClient) -> None:
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": "alice", "birth_date": "1990-05-15"},
        )
        r = client.get("/api/v3/advanced-ai/biorhythm/alice/forecast")
        assert r.status_code == 200
        body = r.json()
        assert body["forecast_days"] == 7
        assert len(body["forecast"]) == 7

    def test_forecast_custom_days(self, client: TestClient) -> None:
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": "alice", "birth_date": "1990-05-15"},
        )
        r = client.get("/api/v3/advanced-ai/biorhythm/alice/forecast?days=14")
        assert len(r.json()["forecast"]) == 14

    def test_forecast_invalid_days(self, client: TestClient) -> None:
        r = client.get("/api/v3/advanced-ai/biorhythm/alice/forecast?days=99")
        assert r.status_code == 400

    def test_forecast_without_birth(self, client: TestClient) -> None:
        r = client.get("/api/v3/advanced-ai/biorhythm/ghost/forecast")
        assert r.status_code == 404


class TestRecommendations:
    def test_recommend_no_context(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/recommend",
            json={"user_id": "u"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["recommendation"]["goal"] == "relaxation"

    def test_recommend_high_stress(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/recommend",
            json={
                "user_id": "u",
                "current_biometrics": {"stress_index": 80.0},
            },
        )
        assert r.json()["recommendation"]["goal"] == "stress_relief"

    def test_recommend_high_focus(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/recommend",
            json={
                "user_id": "u",
                "current_biometrics": {"stress_index": 30.0, "focus_score": 80.0},
            },
        )
        assert r.json()["recommendation"]["goal"] == "focus"

    def test_recommend_preferred_goals(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/recommend",
            json={
                "user_id": "u",
                "preferred_goals": ["meditation", "sleep"],
            },
        )
        assert r.json()["recommendation"]["goal"] == "meditation"

    def test_schedule_without_birth(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/recommend/schedule",
            json={"user_id": "u", "days_ahead": 3},
        )
        assert r.status_code == 200
        body = r.json()
        assert len(body["schedule"]) == 3

    def test_schedule_with_birth(self, client: TestClient) -> None:
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": "alice", "birth_date": "1990-05-15"},
        )
        r = client.post(
            "/api/v3/advanced-ai/recommend/schedule",
            json={"user_id": "alice", "days_ahead": 5},
        )
        body = r.json()
        assert len(body["schedule"]) == 5
        # Each entry has a recommended goal from biorhythm-based activities
        for day in body["schedule"]:
            assert day["recommended_goal"] in (
                "focus",
                "relaxation",
                "meditation",
                "balance",
            )

    def test_schedule_default_goal_fallback(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/recommend/schedule",
            json={"user_id": "u", "days_ahead": 2, "goals": []},
        )
        assert r.status_code == 200
        # goals empty + no birth → no activities → "balance"
        assert all(s["recommended_goal"] == "balance" for s in r.json()["schedule"])


class TestProtocolGeneration:
    def test_generate_focus(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/protocol/generate",
            json={"goal": "focus"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["protocol"]["beat_frequency"] == 15.0

    def test_generate_unknown_goal_uses_defaults(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/protocol/generate",
            json={"goal": "quantum_bliss"},
        )
        assert r.json()["protocol"]["beat_frequency"] == 10.0

    def test_generate_with_high_stress(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/protocol/generate",
            json={
                "goal": "focus",
                "current_state": {"stress_index": 90.0, "hrv_rmssd": 50.0},
            },
        )
        body = r.json()
        assert body["protocol"]["beat_frequency"] == 13.0  # 15 - 2
        assert "Reduced beat frequency for high stress" in body["adaptations"]

    def test_generate_with_low_hrv(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/protocol/generate",
            json={
                "goal": "relaxation",
                "current_state": {"stress_index": 30.0, "hrv_rmssd": 20.0},
            },
        )
        body = r.json()
        assert "Low HRV — gentler modulation" in body["adaptations"]


class TestRealTimeAdjust:
    def test_adjust_high_stress(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/protocol/real-time-adjust",
            json={
                "session_id": "s1",
                "current_protocol": {
                    "beat_frequency": 12.0,
                    "visual_intensity": 0.5,
                    "modulation_depth": 0.5,
                    "session_duration": 1000,
                },
                "current_biometrics": {"stress_index": 85.0, "hrv_rmssd": 40.0},
                "elapsed_seconds": 100,
            },
        )
        body = r.json()
        assert body["adjusted_protocol"]["beat_frequency"] == 10.0
        assert body["adjustment_count"] >= 2

    def test_adjust_low_hrv(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/protocol/real-time-adjust",
            json={
                "session_id": "s1",
                "current_protocol": {"modulation_depth": 0.5},
                "current_biometrics": {"hrv_rmssd": 20.0, "stress_index": 40.0},
                "elapsed_seconds": 100,
            },
        )
        body = r.json()
        assert any(a["parameter"] == "modulation_depth" for a in body["adjustments"])

    def test_adjust_ramp_down(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/protocol/real-time-adjust",
            json={
                "session_id": "s1",
                "current_protocol": {
                    "beat_frequency": 10.0,
                    "visual_intensity": 0.5,
                    "session_duration": 1000,
                },
                "current_biometrics": {"stress_index": 40.0, "hrv_rmssd": 50.0},
                "elapsed_seconds": 900,
            },
        )
        body = r.json()
        assert any(a["change"] == "ramping down" for a in body["adjustments"])

    def test_adjust_no_changes(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/protocol/real-time-adjust",
            json={
                "session_id": "s1",
                "current_protocol": {"beat_frequency": 8.0, "visual_intensity": 0.2},
                "current_biometrics": {"stress_index": 40.0, "hrv_rmssd": 50.0},
                "elapsed_seconds": 100,
            },
        )
        body = r.json()
        assert body["adjustment_count"] == 0

    def test_adjust_zero_duration(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/protocol/real-time-adjust",
            json={
                "session_id": "s1",
                "current_protocol": {"session_duration": 0},
                "current_biometrics": {"stress_index": 40.0, "hrv_rmssd": 50.0},
                "elapsed_seconds": 100,
            },
        )
        assert r.json()["progress_percent"] == 0.0

    def test_adjust_stress_only_visual(self, client: TestClient) -> None:
        """High stress but beat_frequency <= 8 → visual adjusts, beat doesn't."""
        r = client.post(
            "/api/v3/advanced-ai/protocol/real-time-adjust",
            json={
                "session_id": "s1",
                "current_protocol": {
                    "beat_frequency": 7.0,
                    "visual_intensity": 0.6,
                    "session_duration": 1000,
                },
                "current_biometrics": {"stress_index": 80.0, "hrv_rmssd": 50.0},
                "elapsed_seconds": 100,
            },
        )
        body = r.json()
        # beat_frequency unchanged, visual_intensity decreased
        assert body["adjusted_protocol"]["beat_frequency"] == 7.0
        assert body["adjusted_protocol"]["visual_intensity"] == 0.5
        params = [a["parameter"] for a in body["adjustments"]]
        assert "visual_intensity" in params
        assert "beat_frequency" not in params

    def test_adjust_stress_only_beat(self, client: TestClient) -> None:
        """High stress but visual_intensity <= 0.3 → beat adjusts, visual doesn't."""
        r = client.post(
            "/api/v3/advanced-ai/protocol/real-time-adjust",
            json={
                "session_id": "s1",
                "current_protocol": {
                    "beat_frequency": 12.0,
                    "visual_intensity": 0.2,
                    "session_duration": 1000,
                },
                "current_biometrics": {"stress_index": 80.0, "hrv_rmssd": 50.0},
                "elapsed_seconds": 100,
            },
        )
        body = r.json()
        assert body["adjusted_protocol"]["beat_frequency"] == 10.0
        assert body["adjusted_protocol"]["visual_intensity"] == 0.2
        params = [a["parameter"] for a in body["adjustments"]]
        assert "beat_frequency" in params
        assert "visual_intensity" not in params


class TestScheduleBiorhythmBranches:
    """Force each schedule branch by crafting biorhythm outputs via fake birth."""

    def test_schedule_focus_branch(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Patch _optimal_activities to return focus_work
        def fake_activities(cycles: dict[str, float]) -> list[str]:
            return ["focus_work", "learning"]

        monkeypatch.setattr(adv_module, "_optimal_activities", fake_activities)
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": "u", "birth_date": "1990-01-01"},
        )
        r = client.post(
            "/api/v3/advanced-ai/recommend/schedule",
            json={"user_id": "u", "days_ahead": 1},
        )
        assert r.json()["schedule"][0]["recommended_goal"] == "focus"

    def test_schedule_relaxation_branch(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fake_activities(cycles: dict[str, float]) -> list[str]:
            return ["calm_activities"]

        monkeypatch.setattr(adv_module, "_optimal_activities", fake_activities)
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": "u", "birth_date": "1990-01-01"},
        )
        r = client.post(
            "/api/v3/advanced-ai/recommend/schedule",
            json={"user_id": "u", "days_ahead": 1},
        )
        assert r.json()["schedule"][0]["recommended_goal"] == "relaxation"

    def test_schedule_meditation_branch(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fake_activities(cycles: dict[str, float]) -> list[str]:
            return ["spiritual_practice"]

        monkeypatch.setattr(adv_module, "_optimal_activities", fake_activities)
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": "u", "birth_date": "1990-01-01"},
        )
        r = client.post(
            "/api/v3/advanced-ai/recommend/schedule",
            json={"user_id": "u", "days_ahead": 1},
        )
        assert r.json()["schedule"][0]["recommended_goal"] == "meditation"


class TestLearning:
    def test_record_session_outcome(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/learn/session",
            json={
                "user_id": "u",
                "goal": "focus",
                "protocol": "focus_default",
                "effectiveness": 75.0,
                "duration": 20,
            },
        )
        assert r.status_code == 200
        assert r.json()["status"] == "recorded"

    def test_get_patterns_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/advanced-ai/learn/patterns/ghost")
        body = r.json()
        assert body["learning_status"] == "needs_more_data"
        assert body["sessions_recorded"] == 0

    def test_get_patterns_sufficient(self, client: TestClient) -> None:
        for i in range(5):
            client.post(
                "/api/v3/advanced-ai/learn/session",
                json={
                    "user_id": "u",
                    "goal": "focus",
                    "protocol": "p",
                    "effectiveness": 70.0 + i,
                    "duration": 20,
                },
            )
        r = client.get("/api/v3/advanced-ai/learn/patterns/u")
        body = r.json()
        assert body["learning_status"] == "sufficient"
        assert body["sessions_recorded"] == 5
        assert "focus" in body["patterns"]["goal_effectiveness"]


class TestCoachChat:
    def test_chat_encouraging(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/coach/chat",
            json={"user_id": "u", "message": "I am feeling stressed and anxious"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["mood_detected"] == "stressed"
        assert body["coaching_style"] == "encouraging"
        assert "relaxation" in body["response"]["suggestions"]

    def test_chat_tired(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/coach/chat",
            json={"user_id": "u", "message": "I am exhausted today", "style": "meditative"},
        )
        assert r.json()["mood_detected"] == "tired"
        assert r.json()["coaching_style"] == "meditative"

    def test_chat_positive(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/coach/chat",
            json={"user_id": "u", "message": "I feel great and excited", "style": "analytical"},
        )
        assert r.json()["mood_detected"] == "positive"

    def test_chat_low(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/coach/chat",
            json={"user_id": "u", "message": "I feel sad and down", "style": "scientific"},
        )
        assert r.json()["mood_detected"] == "low"

    def test_chat_neutral(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/coach/chat",
            json={"user_id": "u", "message": "Hello there", "style": "holistic"},
        )
        assert r.json()["mood_detected"] == "neutral"

    def test_chat_invalid_style_defaults_to_encouraging(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/coach/chat",
            json={"user_id": "u", "message": "Hi", "style": "BOGUS"},
        )
        assert r.json()["coaching_style"] == "encouraging"

    def test_coach_styles_catalogue(self, client: TestClient) -> None:
        r = client.get("/api/v3/advanced-ai/coach/styles")
        assert r.status_code == 200
        values = {s["value"] for s in r.json()["styles"]}
        assert {
            "encouraging",
            "analytical",
            "meditative",
            "scientific",
            "holistic",
        } == values

    def test_coach_history_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/advanced-ai/coach/history/ghost")
        assert r.json()["message_count"] == 0

    def test_coach_history_with_messages(self, client: TestClient) -> None:
        client.post(
            "/api/v3/advanced-ai/coach/chat",
            json={"user_id": "alice", "message": "Hello"},
        )
        r = client.get("/api/v3/advanced-ai/coach/history/alice?limit=5")
        body = r.json()
        assert body["message_count"] == 2  # user + coach

    def test_coach_history_no_limit(self, client: TestClient) -> None:
        for msg in ("hi", "there", "friend"):
            client.post(
                "/api/v3/advanced-ai/coach/chat",
                json={"user_id": "alice", "message": msg},
            )
        r = client.get("/api/v3/advanced-ai/coach/history/alice?limit=0")
        assert r.json()["message_count"] == 6


class TestConfiguration:
    def test_set_api_key_openai(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/config/api-key",
            json={"provider": "openai", "api_key": "test-key-12345"},
        )
        assert r.status_code == 200
        assert r.json()["provider"] == "openai"

    def test_set_api_key_anthropic(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/config/api-key",
            json={"provider": "anthropic", "api_key": "test-key-67890"},
        )
        assert r.json()["provider"] == "anthropic"

    def test_set_api_key_invalid_provider(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/advanced-ai/config/api-key",
            json={"provider": "bogus", "api_key": "test-key-12345"},
        )
        assert r.status_code == 400

    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/advanced-ai/status")
        assert r.status_code == 200
        body = r.json()
        assert body["phase"] == 21
        assert body["status"] == "active"
        assert "biorhythm_calculation" in body["features"]
