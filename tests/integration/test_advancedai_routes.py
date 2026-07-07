# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced AI v1 Route Contract Tests
"""HTTP-contract tests for the ``/api/v1/advancedai`` route module.

The dedicated surface for the personalisation routes: biorhythm set/read/forecast,
predictive recommendation, adaptive protocol generation, session learning, and the
AI coach. It pins the birth-date 404 branches and, in particular, that a free-form
client ``biometrics`` / ``current_state`` reading which is not numeric is rejected
as a clean 400 (the engine compares it against a threshold) rather than surfacing
as an unhandled 500.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _client(subject: str) -> TestClient:
    # The backing engine is a process singleton keyed by the token subject, so a
    # unique subject per scenario isolates whether a birth date has been set.
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(subject, _AUTH_SECRET)}"
    return c


class TestBiorhythmRoutes:
    def test_set_birthdate_then_read(self) -> None:
        c = _client("adv_bio_set")
        r = c.post(
            "/api/v1/advancedai/biorhythm/set-birthdate",
            json={"birth_date": "1990-06-15"},
        )
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

        r2 = c.get("/api/v1/advancedai/biorhythm")
        assert r2.status_code == 200
        assert -1.0 <= r2.json()["physical"] <= 1.0

    def test_set_birthdate_malformed_is_422(self) -> None:
        r = _client("adv_bio_bad").post(
            "/api/v1/advancedai/biorhythm/set-birthdate",
            json={"birth_date": "not-a-date"},
        )
        assert r.status_code == 422

    def test_biorhythm_without_birthdate_is_404(self) -> None:
        r = _client("adv_bio_absent").get("/api/v1/advancedai/biorhythm")
        assert r.status_code == 404

    def test_forecast_with_birthdate(self) -> None:
        c = _client("adv_forecast_set")
        c.post(
            "/api/v1/advancedai/biorhythm/set-birthdate",
            json={"birth_date": "1990-06-15"},
        )
        r = c.get("/api/v1/advancedai/biorhythm/forecast", params={"days": 3})
        assert r.status_code == 200
        assert len(r.json()["forecast"]) == 3

    def test_forecast_without_birthdate_is_404(self) -> None:
        r = _client("adv_forecast_absent").get("/api/v1/advancedai/biorhythm/forecast")
        assert r.status_code == 404


class TestRecommendRoute:
    def test_recommend_default(self) -> None:
        r = _client("adv_rec_default").post("/api/v1/advancedai/recommend", json={})
        assert r.status_code == 200
        assert "recommended_goal" in r.json()

    def test_recommend_with_numeric_hrv(self) -> None:
        r = _client("adv_rec_num").post(
            "/api/v1/advancedai/recommend",
            json={"biometrics": {"hrv": 20}, "goals": ["relaxation", "focus"]},
        )
        assert r.status_code == 200
        assert "current biometrics" in r.json()["personalization_factors"]

    def test_recommend_numeric_string_hrv_ok(self) -> None:
        r = _client("adv_rec_str").post(
            "/api/v1/advancedai/recommend",
            json={"biometrics": {"hrv": "20"}, "goals": ["relaxation"]},
        )
        assert r.status_code == 200

    @pytest.mark.parametrize("bad", ["abc", None, [1, 2], {"x": 1}])
    def test_recommend_non_numeric_hrv_is_400(self, bad: object) -> None:
        r = _client("adv_rec_bad").post(
            "/api/v1/advancedai/recommend",
            json={"biometrics": {"hrv": bad}},
        )
        assert r.status_code == 400
        assert "hrv" in r.json()["detail"]


class TestProtocolGenerateRoute:
    def test_generate_default(self) -> None:
        r = _client("adv_gen_default").post(
            "/api/v1/advancedai/protocol/generate",
            json={"goal": "focus"},
        )
        assert r.status_code == 200
        assert r.json()["session_duration"] >= 1

    def test_generate_numeric_string_state_ok(self) -> None:
        r = _client("adv_gen_str").post(
            "/api/v1/advancedai/protocol/generate",
            json={"goal": "focus", "current_state": {"stress_level": "9", "fatigue_level": "8"}},
        )
        assert r.status_code == 200
        assert any("high-stress" in a for a in r.json()["adaptations"])

    @pytest.mark.parametrize(
        ("field", "bad"),
        [
            ("stress_level", "high"),
            ("stress_level", None),
            ("stress_level", [1]),
            ("fatigue_level", "tired"),
        ],
    )
    def test_generate_non_numeric_state_is_400(self, field: str, bad: object) -> None:
        r = _client("adv_gen_bad").post(
            "/api/v1/advancedai/protocol/generate",
            json={"goal": "focus", "current_state": {field: bad}},
        )
        assert r.status_code == 400
        assert field in r.json()["detail"]


class TestLearningAndCoachRoutes:
    def test_learn_session_then_patterns(self) -> None:
        c = _client("adv_learn")
        r = c.post(
            "/api/v1/advancedai/learn/session",
            json={
                "goal": "focus",
                "protocol": "alpha_boost",
                "effectiveness": 0.8,
                "duration": 30,
            },
        )
        assert r.status_code == 200
        assert r.json()["status"] == "recorded"

        r2 = c.get("/api/v1/advancedai/learn/patterns")
        assert r2.status_code == 200
        assert r2.json()["sessions"] >= 1

    def test_learn_session_effectiveness_out_of_range_is_422(self) -> None:
        r = _client("adv_learn_bad").post(
            "/api/v1/advancedai/learn/session",
            json={"goal": "focus", "protocol": "p", "effectiveness": 1.5, "duration": 30},
        )
        assert r.status_code == 422

    def test_patterns_empty(self) -> None:
        r = _client("adv_patterns_empty").get("/api/v1/advancedai/learn/patterns")
        assert r.status_code == 200
        assert r.json()["sessions"] == 0

    def test_coach_chat(self) -> None:
        r = _client("adv_coach").post(
            "/api/v1/advancedai/coach/chat",
            json={"message": "I feel stressed", "style": "analytical"},
        )
        assert r.status_code == 200
        assert "message" in r.json()

    def test_coach_styles(self) -> None:
        r = _client("adv_styles").get("/api/v1/advancedai/coach/styles")
        assert r.status_code == 200
