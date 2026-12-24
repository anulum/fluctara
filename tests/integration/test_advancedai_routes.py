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

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from functools import cache
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.advancedai.orm_models import ORMModelStore
from fluctara.db.deps import get_db
from fluctara.platform.auth import create_token
from fluctara.platform.user_store_provider import get_user_store
from fluctara.server import _AUTH_SECRET, create_app
from tests.account_clock import create_clock_account, far_offset, server_zone


@cache
def _application() -> FastAPI:
    return create_app()


def _client(subject: str) -> TestClient:
    # The backing engine is a process singleton keyed by the token subject, so a
    # unique subject per scenario isolates whether a birth date has been set.
    c = TestClient(_application())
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
        for bad_days in (0, -1, 366, 3_000_000):
            bad_resp = c.get("/api/v1/advancedai/biorhythm/forecast", params={"days": bad_days})
            assert bad_resp.status_code == 422

    def test_cycles_start_on_the_day_of_the_account(self) -> None:
        """An account whose calendar shows another day than UTC gets its own day."""
        before = datetime.now(UTC)
        owner = create_clock_account()
        offset = far_offset(before)
        get_user_store().update_preferences(owner, {"time_zone": f"Etc/GMT{-offset:+d}"})
        day = (before + timedelta(hours=offset)).date()
        assert day != before.date()
        c = _client(owner)
        c.post(
            "/api/v1/advancedai/biorhythm/set-birthdate",
            json={"birth_date": "1990-06-15"},
        )
        with server_zone("UTC0"):
            forecast = c.get("/api/v1/advancedai/biorhythm/forecast", params={"days": 1})
            state = c.get("/api/v1/advancedai/biorhythm")
        first = forecast.json()["forecast"][0]
        assert first.pop("date") == day.isoformat()
        assert state.json() == first

    def test_forecast_without_birthdate_is_404(self) -> None:
        r = _client("adv_forecast_absent").get("/api/v1/advancedai/biorhythm/forecast")
        assert r.status_code == 404


class TestRecommendRoute:
    def test_recommend_default(self) -> None:
        r = _client("adv_rec_default").post("/api/v1/advancedai/recommend", json={})
        assert r.status_code == 200
        assert "recommended_goal" in r.json()

    def test_recommend_with_numeric_hrv(self, grant_biometrics: Callable[[str], None]) -> None:
        caller = _client("adv_rec_num")
        path = "/api/v1/advancedai/recommend"
        payload = {"biometrics": {"hrv": 20}, "goals": ["relaxation", "focus"]}
        refused = caller.post(path, json=payload)
        assert refused.status_code == 403
        assert refused.json()["detail"]["reason"] == "missing_grant"
        grant_biometrics("adv_rec_num")
        r = caller.post(path, json=payload)
        assert r.status_code == 200
        assert "current biometrics" in r.json()["personalization_factors"]

    def test_recommend_numeric_string_hrv_ok(self, grant_biometrics: Callable[[str], None]) -> None:
        grant_biometrics("adv_rec_str")
        r = _client("adv_rec_str").post(
            "/api/v1/advancedai/recommend",
            json={"biometrics": {"hrv": "20"}, "goals": ["relaxation"]},
        )
        assert r.status_code == 200

    @pytest.mark.parametrize("bad", ["abc", None, [1, 2], {"x": 1}])
    def test_recommend_non_numeric_hrv_is_400(
        self, bad: object, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("adv_rec_bad")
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

    def test_generate_numeric_string_state_ok(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        caller = _client("adv_gen_str")
        path = "/api/v1/advancedai/protocol/generate"
        payload = {"goal": "focus", "current_state": {"stress_level": "9", "fatigue_level": "8"}}
        refused = caller.post(path, json=payload)
        assert refused.status_code == 403
        assert refused.json()["detail"]["reason"] == "missing_grant"
        grant_biometrics("adv_gen_str")
        r = caller.post(path, json=payload)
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
    def test_generate_non_numeric_state_is_400(
        self, field: str, bad: object, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("adv_gen_bad")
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

    def test_a_rating_is_one_training_pass_and_keeps_its_duration(self) -> None:
        c = _client("adv_learn_stored")
        body = {"goal": "focus", "protocol": "p", "effectiveness": 0.8, "duration": 30}
        assert c.post("/api/v1/advancedai/learn/session", json=body).status_code == 200
        with contextmanager(get_db)() as db:
            stored = ORMModelStore(db=db).list_training_runs(user_id="adv_learn_stored")
        assert stored[0]["epochs"] == 1
        assert stored[0]["metrics"] == {"effectiveness": 0.8, "duration": 30}

    def test_learn_session_effectiveness_out_of_range_is_422(self) -> None:
        c = _client("adv_learn_bad")
        r = c.post(
            "/api/v1/advancedai/learn/session",
            json={"goal": "focus", "protocol": "p", "effectiveness": 1.5, "duration": 30},
        )
        assert r.status_code == 422
        nan_resp = c.post(
            "/api/v1/advancedai/learn/session",
            content=b'{"goal":"focus","protocol":"p","effectiveness":NaN,"duration":30}',
            headers={"content-type": "application/json"},
        )
        assert nan_resp.status_code == 422
        assert any(err["type"] == "finite_number" for err in nan_resp.json()["detail"])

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


@pytest.fixture
def numeric_hint_client(grant_biometrics: Callable[[str], None]) -> Iterator[TestClient]:
    """Use a real isolated token principal while retaining observable server-error bodies."""
    subject = "hint-" + uuid4().hex
    grant_biometrics(subject)
    caller = TestClient(
        _application(),
        headers={"Authorization": f"Bearer {create_token(subject, _AUTH_SECRET)}"},
        raise_server_exceptions=False,
    )
    try:
        yield caller
    finally:
        caller.close()


@pytest.mark.parametrize(
    "route,field",
    [
        ("recommend", "hrv"),
        ("protocol/generate", "stress_level"),
        ("protocol/generate", "fatigue_level"),
    ],
)
@pytest.mark.parametrize(
    "bad",
    [
        pytest.param(10**400, id="overflow"),
        pytest.param("NaN", id="nan"),
        pytest.param("Infinity", id="positive-infinity"),
        pytest.param("-Infinity", id="negative-infinity"),
    ],
)
def test_nonfinite_hint_is_refused_without_learning_state_change(
    numeric_hint_client: TestClient, route: str, field: str, bad: object
) -> None:
    """Reject overflow and nonfinite JSON hints through both public routes, then recover."""
    caller = numeric_hint_client
    prefix = "/api/v1/advancedai/"
    initial = caller.get(prefix + "learn/patterns")
    assert initial.status_code == 200, initial.text
    before = initial.json()
    assert before == {"sessions": 0, "patterns": []}
    body = (
        {"biometrics": {field: bad}}
        if route == "recommend"
        else {"goal": "focus", "current_state": {field: bad}}
    )
    response = caller.post(prefix + route, json=body)
    assert response.status_code == 400, response.text
    assert response.json() == {"detail": f"'{field}' must be finite"}
    assert caller.get(prefix + "learn/patterns").json() == before
    corrected = (
        {"biometrics": {field: "20"}}
        if route == "recommend"
        else {"goal": "focus", "current_state": {field: "8"}}
    )
    recovered = caller.post(prefix + route, json=corrected)
    assert recovered.status_code == 200, recovered.text
    assert caller.get(prefix + "learn/patterns").json() == before
