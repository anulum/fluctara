# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced AI Compat Routes Tests
"""Integration tests for the /api/v3/advanced-ai/* standalone-compat routes.

Every per-user route acts on the signed-in account; a path or body naming another account is
refused with 403 (see ``TestAccountBinding``).
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import fluctara.api.v1.advancedaicompat as adv_module
from fluctara.api.v1.advancedaicompat import state as adv_state
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET

USER = "test_user"


@pytest.fixture(autouse=True)
def reset_state() -> None:
    """Clear every in-memory store between tests."""
    adv_module._birth_dates.clear()
    adv_module._session_outcomes.clear()
    adv_module._user_patterns.clear()
    adv_module._chat_history.clear()
    adv_module._config["provider"] = "openai"


class TestBiorhythm:
    """Birth date storage and biorhythm cycles."""

    def test_set_birth_date(self, client: TestClient) -> None:
        """A valid birth date is stored."""
        r = client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": USER, "birth_date": "1990-05-15"},
        )
        assert r.status_code == 200
        assert r.json()["status"] == "success"

    def test_set_birth_date_invalid(self, client: TestClient) -> None:
        """A malformed birth date is a 400."""
        r = client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": USER, "birth_date": "not-a-date"},
        )
        assert (r.status_code, r.json()) == (
            400,
            {"detail": "Invalid date format: birth_date must be an ISO date (YYYY-MM-DD)"},
        )

    def test_get_biorhythm_names_a_malformed_target_date(self, client: TestClient) -> None:
        """A malformed target date names the query field, not Python's parser."""
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": USER, "birth_date": "1990-05-15"},
        )
        r = client.get(f"/api/v3/advanced-ai/biorhythm/{USER}", params={"target_date": "soon"})
        assert (r.status_code, r.json()) == (
            400,
            {"detail": "Invalid date format: target_date must be an ISO date (YYYY-MM-DD)"},
        )
        assert "isoformat" not in r.text

    def test_get_biorhythm_without_birth(self, client: TestClient) -> None:
        """Cycles without a stored birth date are a 404."""
        r = client.get(f"/api/v3/advanced-ai/biorhythm/{USER}")
        assert r.status_code == 404

    def test_get_biorhythm_with_birth(self, client: TestClient) -> None:
        """Cycles include physical and emotional values and activities."""
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": USER, "birth_date": "1990-05-15"},
        )
        r = client.get(f"/api/v3/advanced-ai/biorhythm/{USER}")
        assert r.status_code == 200
        body = r.json()
        assert "physical" in body["cycles"]
        assert "emotional" in body["cycles"]
        assert isinstance(body["optimal_activities"], list)

    def test_get_biorhythm_with_target_date(self, client: TestClient) -> None:
        """A target date is echoed."""
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": USER, "birth_date": "1990-05-15"},
        )
        r = client.get(f"/api/v3/advanced-ai/biorhythm/{USER}?target_date=2026-01-01")
        body = r.json()
        assert body["date"] == "2026-01-01"

    def test_birth_date_is_a_rest_and_critical_cycle_day(self, client: TestClient) -> None:
        """On the birth date every cycle is zero: all critical, rest."""
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": USER, "birth_date": "2000-01-01"},
        )

        response = client.get(
            f"/api/v3/advanced-ai/biorhythm/{USER}",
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
        """A high intuitive cycle suggests meditation."""
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": USER, "birth_date": "2000-01-01"},
        )

        response = client.get(
            f"/api/v3/advanced-ai/biorhythm/{USER}",
            params={"target_date": "2000-01-11"},
        )

        assert response.status_code == 200
        assert {"meditation", "spiritual_practice"} <= set(response.json()["optimal_activities"])

    def test_high_physical_cycle_recommends_exercise(self, client: TestClient) -> None:
        """A high physical cycle suggests exercise."""
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": USER, "birth_date": "2000-01-01"},
        )

        response = client.get(
            f"/api/v3/advanced-ai/biorhythm/{USER}",
            params={"target_date": "2000-01-06"},
        )

        assert response.status_code == 200
        assert "exercise" in response.json()["optimal_activities"]

    def test_get_biorhythm_invalid_target(self, client: TestClient) -> None:
        """A malformed target date is a 400."""
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": USER, "birth_date": "1990-05-15"},
        )
        r = client.get(f"/api/v3/advanced-ai/biorhythm/{USER}?target_date=garbage")
        assert r.status_code == 400

    def test_forecast_default(self, client: TestClient) -> None:
        """The forecast covers seven days by default."""
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": USER, "birth_date": "1990-05-15"},
        )
        r = client.get(f"/api/v3/advanced-ai/biorhythm/{USER}/forecast")
        assert r.status_code == 200
        body = r.json()
        assert body["forecast_days"] == 7
        assert len(body["forecast"]) == 7

    def test_forecast_custom_days(self, client: TestClient) -> None:
        """The forecast covers the requested days."""
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": USER, "birth_date": "1990-05-15"},
        )
        r = client.get(f"/api/v3/advanced-ai/biorhythm/{USER}/forecast?days=14")
        assert len(r.json()["forecast"]) == 14

    def test_forecast_invalid_days(self, client: TestClient) -> None:
        """More than 30 forecast days is a 400."""
        r = client.get(f"/api/v3/advanced-ai/biorhythm/{USER}/forecast?days=99")
        assert r.status_code == 400

    def test_forecast_without_birth(self, client: TestClient) -> None:
        """A forecast without a birth date is a 404."""
        r = client.get(f"/api/v3/advanced-ai/biorhythm/{USER}/forecast")
        assert r.status_code == 404


class TestRecommendations:
    """Goal recommendations and daily schedules."""

    def test_recommend_no_context(self, client: TestClient) -> None:
        """Without context the goal is relaxation."""
        r = client.post(
            "/api/v3/advanced-ai/recommend",
            json={"user_id": USER},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["recommendation"]["goal"] == "relaxation"
        # No recorded outcome: no effectiveness figure and no invented confidence.
        assert body["recommendation"]["predicted_effectiveness"] is None
        assert body["recommendation"]["confidence"] is None
        assert body["personalization_factors"]["avg_effectiveness"] is None

    def test_recommend_reports_the_mean_of_recorded_outcomes(self, client: TestClient) -> None:
        """The v3 recommendation reports the mean of recorded outcomes."""
        for value in (70.0, 80.0):
            client.post(
                "/api/v3/advanced-ai/learn/session",
                json={
                    "user_id": USER,
                    "goal": "focus",
                    "protocol": "focus_default",
                    "effectiveness": value,
                    "duration": 20,
                },
            )
        body = client.post("/api/v3/advanced-ai/recommend", json={"user_id": USER}).json()
        assert body["recommendation"]["predicted_effectiveness"] == 75.0
        assert body["recommendation"]["confidence"] is None

    def test_recommend_high_stress(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """High stress recommends stress relief."""
        path = "/api/v3/advanced-ai/recommend"
        payload = {
            "user_id": USER,
            "current_biometrics": {"stress_index": 80.0},
        }
        refused = client.post(path, json=payload)
        assert refused.status_code == 403
        assert refused.json()["detail"]["reason"] == "missing_grant"
        grant_biometrics(USER)
        r = client.post(path, json=payload)
        assert r.status_code == 200
        assert r.json()["recommendation"]["goal"] == "stress_relief"

    def test_recommend_high_focus(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """High focus with low stress recommends focus."""
        grant_biometrics(USER)
        r = client.post(
            "/api/v3/advanced-ai/recommend",
            json={
                "user_id": USER,
                "current_biometrics": {"stress_index": 30.0, "focus_score": 80.0},
            },
        )
        assert r.json()["recommendation"]["goal"] == "focus"

    def test_recommend_preferred_goals(self, client: TestClient) -> None:
        """The first preferred goal wins."""
        r = client.post(
            "/api/v3/advanced-ai/recommend",
            json={
                "user_id": USER,
                "preferred_goals": ["meditation", "sleep"],
            },
        )
        assert r.json()["recommendation"]["goal"] == "meditation"

    def test_schedule_without_birth(self, client: TestClient) -> None:
        """A schedule has one entry per requested day."""
        r = client.post(
            "/api/v3/advanced-ai/recommend/schedule",
            json={"user_id": USER, "days_ahead": 3},
        )
        assert r.status_code == 200
        body = r.json()
        assert len(body["schedule"]) == 3

    def test_schedule_with_birth(self, client: TestClient) -> None:
        """Biorhythm-based entries use a known goal."""
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": USER, "birth_date": "1990-05-15"},
        )
        r = client.post(
            "/api/v3/advanced-ai/recommend/schedule",
            json={"user_id": USER, "days_ahead": 5},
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
        """No birth date and no goals fall back to balance."""
        r = client.post(
            "/api/v3/advanced-ai/recommend/schedule",
            json={"user_id": USER, "days_ahead": 2, "goals": []},
        )
        assert r.status_code == 200
        # goals empty + no birth → no activities → "balance"
        assert all(s["recommended_goal"] == "balance" for s in r.json()["schedule"])


class TestProtocolGeneration:
    """Template protocols per goal and state."""

    def test_generate_focus(self, client: TestClient) -> None:
        """Focus uses a 15 Hz beat."""
        r = client.post(
            "/api/v3/advanced-ai/protocol/generate",
            json={"goal": "focus"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["protocol"]["beat_frequency"] == 15.0

    def test_generate_unknown_goal_uses_defaults(self, client: TestClient) -> None:
        """An unknown goal uses a 10 Hz beat."""
        r = client.post(
            "/api/v3/advanced-ai/protocol/generate",
            json={"goal": "quantum_bliss"},
        )
        assert r.json()["protocol"]["beat_frequency"] == 10.0

    def test_generate_with_high_stress(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """High stress lowers the beat by 2 Hz."""
        path = "/api/v3/advanced-ai/protocol/generate"
        payload = {
            "goal": "focus",
            "current_state": {"stress_index": 90.0, "hrv_rmssd": 50.0},
        }
        refused = client.post(path, json=payload)
        assert refused.status_code == 403
        assert refused.json()["detail"]["reason"] == "missing_grant"
        grant_biometrics(USER)
        r = client.post(path, json=payload)
        assert r.status_code == 200
        body = r.json()
        assert body["protocol"]["beat_frequency"] == 13.0  # 15 - 2
        assert "Reduced beat frequency for high stress" in body["adaptations"]

    def test_generate_with_low_hrv(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """Low HRV notes gentler modulation."""
        grant_biometrics(USER)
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
    """Adjustments of a running protocol."""

    @pytest.fixture(autouse=True)
    def _allow_current_readings(self, grant_biometrics: Callable[[str], None]) -> None:
        """Every real-time adjustment uses the caller's current readings."""
        grant_biometrics(USER)

    def test_adjust_high_stress(self, client: TestClient) -> None:
        """High stress lowers beat and visual intensity."""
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
        """Low HRV lowers modulation depth."""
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
        """Past 80 % of the session the protocol ramps down."""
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
        """Calm readings early in a session change nothing."""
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
        """A zero duration reports zero progress."""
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
        """Focus activities schedule focus."""

        def fake_activities(cycles: dict[str, float]) -> list[str]:
            """Return fixed activities."""
            return ["focus_work", "learning"]

        monkeypatch.setattr(adv_state, "_optimal_activities", fake_activities)
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": USER, "birth_date": "1990-01-01"},
        )
        r = client.post(
            "/api/v3/advanced-ai/recommend/schedule",
            json={"user_id": USER, "days_ahead": 1},
        )
        assert r.json()["schedule"][0]["recommended_goal"] == "focus"

    def test_schedule_relaxation_branch(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Calm activities schedule relaxation."""

        def fake_activities(cycles: dict[str, float]) -> list[str]:
            """Return fixed activities."""
            return ["calm_activities"]

        monkeypatch.setattr(adv_state, "_optimal_activities", fake_activities)
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": USER, "birth_date": "1990-01-01"},
        )
        r = client.post(
            "/api/v3/advanced-ai/recommend/schedule",
            json={"user_id": USER, "days_ahead": 1},
        )
        assert r.json()["schedule"][0]["recommended_goal"] == "relaxation"

    def test_schedule_meditation_branch(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Spiritual practice schedules meditation."""

        def fake_activities(cycles: dict[str, float]) -> list[str]:
            """Return fixed activities."""
            return ["spiritual_practice"]

        monkeypatch.setattr(adv_state, "_optimal_activities", fake_activities)
        client.post(
            "/api/v3/advanced-ai/biorhythm/set-birthdate",
            json={"user_id": USER, "birth_date": "1990-01-01"},
        )
        r = client.post(
            "/api/v3/advanced-ai/recommend/schedule",
            json={"user_id": USER, "days_ahead": 1},
        )
        assert r.json()["schedule"][0]["recommended_goal"] == "meditation"


class TestLearning:
    """Recorded session outcomes and learned patterns."""

    def test_record_session_outcome(self, client: TestClient) -> None:
        """An outcome is recorded."""
        r = client.post(
            "/api/v3/advanced-ai/learn/session",
            json={
                "user_id": USER,
                "goal": "focus",
                "protocol": "focus_default",
                "effectiveness": 75.0,
                "duration": 20,
            },
        )
        assert r.status_code == 200
        assert r.json()["status"] == "recorded"

    def test_get_patterns_empty(self, client: TestClient) -> None:
        """Without outcomes more data is needed."""
        r = client.get(f"/api/v3/advanced-ai/learn/patterns/{USER}")
        body = r.json()
        assert body["learning_status"] == "needs_more_data"
        assert body["sessions_recorded"] == 0

    def test_get_patterns_sufficient(self, client: TestClient) -> None:
        """Five outcomes are sufficient and grouped by goal."""
        for i in range(5):
            client.post(
                "/api/v3/advanced-ai/learn/session",
                json={
                    "user_id": USER,
                    "goal": "focus",
                    "protocol": "p",
                    "effectiveness": 70.0 + i,
                    "duration": 20,
                },
            )
        r = client.get(f"/api/v3/advanced-ai/learn/patterns/{USER}")
        body = r.json()
        assert body["learning_status"] == "sufficient"
        assert body["sessions_recorded"] == 5
        assert "focus" in body["patterns"]["goal_effectiveness"]


class TestCoachChat:
    """Template coach replies, styles and history."""

    def test_chat_encouraging(self, client: TestClient) -> None:
        """Stress words are detected and relaxation suggested."""
        r = client.post(
            "/api/v3/advanced-ai/coach/chat",
            json={"user_id": USER, "message": "I am feeling stressed and anxious"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["mood_detected"] == "stressed"
        assert body["coaching_style"] == "encouraging"
        assert "relaxation" in body["response"]["suggestions"]

    def test_chat_tired(self, client: TestClient) -> None:
        """Tiredness is detected with the meditative style."""
        r = client.post(
            "/api/v3/advanced-ai/coach/chat",
            json={"user_id": USER, "message": "I am exhausted today", "style": "meditative"},
        )
        assert r.json()["mood_detected"] == "tired"
        assert r.json()["coaching_style"] == "meditative"

    def test_chat_positive(self, client: TestClient) -> None:
        """Positive words are detected."""
        r = client.post(
            "/api/v3/advanced-ai/coach/chat",
            json={"user_id": USER, "message": "I feel great and excited", "style": "analytical"},
        )
        assert r.json()["mood_detected"] == "positive"

    def test_chat_low(self, client: TestClient) -> None:
        """Low mood is detected."""
        r = client.post(
            "/api/v3/advanced-ai/coach/chat",
            json={"user_id": USER, "message": "I feel sad and down", "style": "scientific"},
        )
        assert r.json()["mood_detected"] == "low"

    def test_chat_neutral(self, client: TestClient) -> None:
        """Other messages are neutral."""
        r = client.post(
            "/api/v3/advanced-ai/coach/chat",
            json={"user_id": USER, "message": "Hello there", "style": "holistic"},
        )
        assert r.json()["mood_detected"] == "neutral"

    def test_chat_invalid_style_defaults_to_encouraging(self, client: TestClient) -> None:
        """An unknown style becomes encouraging."""
        r = client.post(
            "/api/v3/advanced-ai/coach/chat",
            json={"user_id": USER, "message": "Hi", "style": "BOGUS"},
        )
        assert r.json()["coaching_style"] == "encouraging"

    def test_coach_styles_catalogue(self, client: TestClient) -> None:
        """All five styles are listed."""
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
        """An account without chat has no history."""
        r = client.get(f"/api/v3/advanced-ai/coach/history/{USER}")
        assert r.json()["message_count"] == 0

    def test_coach_history_with_messages(self, client: TestClient) -> None:
        """A message stores the user entry and the reply."""
        client.post(
            "/api/v3/advanced-ai/coach/chat",
            json={"user_id": USER, "message": "Hello"},
        )
        r = client.get(f"/api/v3/advanced-ai/coach/history/{USER}?limit=5")
        body = r.json()
        assert body["message_count"] == 2  # user + coach

    def test_coach_history_limit_is_bounded(self, client: TestClient) -> None:
        """The history limit is 1–200; the count reports every kept entry."""
        for msg in ("hi", "there", "friend"):
            client.post(
                "/api/v3/advanced-ai/coach/chat",
                json={"user_id": USER, "message": msg},
            )
        assert client.get(f"/api/v3/advanced-ai/coach/history/{USER}?limit=0").status_code == 422
        r = client.get(f"/api/v3/advanced-ai/coach/history/{USER}?limit=200")
        assert r.json()["message_count"] == 6
        assert len(r.json()["history"]) == 6

    def test_chat_history_keeps_the_most_recent_entries(self, client: TestClient) -> None:
        """Beyond the cap the oldest entries are dropped."""
        for i in range(adv_module.routes.MAX_CHAT_HISTORY // 2 + 1):
            client.post(
                "/api/v3/advanced-ai/coach/chat",
                json={"user_id": USER, "message": f"message {i}"},
            )
        history = client.get(f"/api/v3/advanced-ai/coach/history/{USER}?limit=200").json()
        assert history["message_count"] == adv_module.routes.MAX_CHAT_HISTORY
        assert history["history"][0]["message"] == "message 1"

    def test_chat_message_is_bounded(self, client: TestClient) -> None:
        """A message longer than 4 000 characters is refused."""
        r = client.post(
            "/api/v3/advanced-ai/coach/chat",
            json={"user_id": USER, "message": "x" * 4001},
        )
        assert r.status_code == 422


class TestConfiguration:
    """Provider selection and service status."""

    @pytest.fixture
    def operator(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Make ``USER`` an operator."""
        monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", USER)

    def test_set_api_key_requires_operator(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A signed-in account that is not an operator cannot change the provider."""
        monkeypatch.delenv("FLUCTARA_OPERATOR_USERS", raising=False)
        r = client.post(
            "/api/v3/advanced-ai/config/api-key",
            json={"provider": "anthropic", "api_key": "test-key-12345"},
        )
        assert r.status_code == 403
        assert adv_module._config["provider"] == "openai"

    @pytest.mark.usefixtures("operator")
    def test_set_api_key_openai(self, client: TestClient) -> None:
        """An operator can select a provider, and the answer says that the key is not kept."""
        r = client.post(
            "/api/v3/advanced-ai/config/api-key",
            json={"provider": "openai", "api_key": "test-key-12345"},
        )
        assert r.status_code == 200
        assert r.json() == {
            "status": "configured",
            "provider": "openai",
            "message": "Provider openai selected; the API key was not stored",
        }
        assert "test-key-12345" not in str(adv_module._config)

    @pytest.mark.usefixtures("operator")
    def test_set_api_key_anthropic(self, client: TestClient) -> None:
        """An operator can select Anthropic."""
        r = client.post(
            "/api/v3/advanced-ai/config/api-key",
            json={"provider": "anthropic", "api_key": "test-key-67890"},
        )
        assert r.json()["provider"] == "anthropic"
        assert client.get("/api/v3/advanced-ai/status").json()["ai_provider"] == "anthropic"

    @pytest.mark.usefixtures("operator")
    def test_set_api_key_invalid_provider(self, client: TestClient) -> None:
        """An unknown provider is a 400."""
        r = client.post(
            "/api/v3/advanced-ai/config/api-key",
            json={"provider": "bogus", "api_key": "test-key-12345"},
        )
        assert r.status_code == 400

    def test_status(self, client: TestClient) -> None:
        """Status lists the features."""
        r = client.get("/api/v3/advanced-ai/status")
        assert r.status_code == 200
        body = r.json()
        assert body["phase"] == 21
        assert body["status"] == "active"
        assert "biorhythm_calculation" in body["features"]


class TestAccountBinding:
    """No route reads or writes another account's data."""

    @pytest.mark.parametrize(
        "path",
        [
            "/api/v3/advanced-ai/biorhythm/alice",
            "/api/v3/advanced-ai/biorhythm/alice/forecast",
            "/api/v3/advanced-ai/learn/patterns/alice",
            "/api/v3/advanced-ai/coach/history/alice",
        ],
    )
    def test_reading_another_account_is_forbidden(self, client: TestClient, path: str) -> None:
        """A path naming another account is refused before any lookup."""
        assert client.get(path).status_code == 403

    @pytest.mark.parametrize(
        ("path", "body"),
        [
            ("/api/v3/advanced-ai/biorhythm/set-birthdate", {"birth_date": "1990-05-15"}),
            ("/api/v3/advanced-ai/recommend", {}),
            ("/api/v3/advanced-ai/recommend/schedule", {"days_ahead": 1}),
            ("/api/v3/advanced-ai/protocol/generate", {"goal": "focus"}),
            (
                "/api/v3/advanced-ai/learn/session",
                {"goal": "focus", "protocol": "p", "effectiveness": 50.0, "duration": 5},
            ),
            ("/api/v3/advanced-ai/coach/chat", {"message": "hello"}),
        ],
    )
    def test_writing_as_another_account_is_forbidden(
        self, client: TestClient, path: str, body: dict[str, object]
    ) -> None:
        """A body naming another account is refused and stores nothing."""
        r = client.post(path, json={"user_id": "alice", **body})
        assert r.status_code == 403
        assert not adv_module._birth_dates
        assert not adv_module._session_outcomes
        assert not adv_module._chat_history

    def test_chat_stays_with_its_account(self, app: FastAPI) -> None:
        """One account's chat is invisible to another account."""
        app_client = TestClient(app)
        alice = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
        mallory = {"Authorization": f"Bearer {create_token('mallory', _AUTH_SECRET)}"}
        posted = app_client.post(
            "/api/v3/advanced-ai/coach/chat",
            headers=alice,
            json={"user_id": "alice", "message": "private"},
        )
        assert posted.status_code == 200
        assert (
            app_client.get("/api/v3/advanced-ai/coach/history/alice", headers=mallory).status_code
            == 403
        )
        own = app_client.get("/api/v3/advanced-ai/coach/history/mallory", headers=mallory).json()
        assert own["message_count"] == 0

    def test_protocol_generation_without_account_uses_the_caller(self, client: TestClient) -> None:
        """A generation request that names no account is allowed."""
        assert client.post(
            "/api/v3/advanced-ai/protocol/generate", json={"goal": "sleep"}
        ).is_success
