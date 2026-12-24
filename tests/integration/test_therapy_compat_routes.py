# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Phase 31 Therapy Compat Routes Tests
"""Integration tests for the 32 /api/v3/therapy/* compat routes.

These tests verify SHAPE only — they DO NOT validate clinical
correctness, framework fidelity, or assessment scoring accuracy.
The compat module is NOT a therapeutic tool.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.therapycompat as th_module
from fluctara.db.engine import get_session, init_db, sqlite_url_for_path
from fluctara.db.models import AuditEntry, GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.therapy.orm_compat_store import ORMTherapyCompatStore


@pytest.fixture(autouse=True)
def _biometric_choice_given(grant_biometrics: Callable[[str], None]) -> None:
    """Exercise the authenticated routes with a real choice for this module's subject."""
    grant_biometrics("test_user")


@pytest.fixture(scope="module", autouse=True)
def _therapy_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    # Sessions/profiles now persist in the sealed GenericStore; give this module
    # its own SQLite file so its rows never collide with other integration suites.
    db_path = tmp_path_factory.mktemp("therapy-compat") / "therapy.sqlite"
    db_url = sqlite_url_for_path(db_path)
    init_db(db_url)
    yield db_url


@pytest.fixture(scope="module")
def client(_therapy_db: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> TestClient:
    # A distinct authenticated caller; sessions/profiles share the module DB.
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state(_therapy_db: str) -> None:
    db = get_session()
    try:
        db.query(GenericStore).filter(GenericStore.engine == "therapy_compat").delete()
        db.query(AuditEntry).delete()
        db.commit()
    finally:
        db.close()


def _save_profile(profile: dict[str, Any]) -> None:
    """Persist a hand-built profile through the store (owned by its user_id)."""
    db = get_session()
    try:
        ORMTherapyCompatStore(db=db).save_profile(profile)
    finally:
        db.close()


def _delete_session_row(session_id: str) -> None:
    """Drop a session row while leaving its id in the profile's history."""
    db = get_session()
    try:
        db.query(GenericStore).filter(
            GenericStore.engine == "therapy_compat",
            GenericStore.entity_type == "session",
            GenericStore.entity_id == session_id,
        ).delete()
        db.commit()
    finally:
        db.close()


def _raw_session_data_json(session_id: str) -> str:
    """Return the raw ``data_json`` column for a session row (at-rest bytes)."""
    db = get_session()
    try:
        row = (
            db.query(GenericStore)
            .filter(
                GenericStore.engine == "therapy_compat",
                GenericStore.entity_type == "session",
                GenericStore.entity_id == session_id,
            )
            .first()
        )
        assert row is not None
        return row.data_json
    finally:
        db.close()


def _audit_actions() -> list[str]:
    db = get_session()
    try:
        return [r.action for r in db.query(AuditEntry).order_by(AuditEntry.id).all()]
    finally:
        db.close()


def _audit_details() -> list[str | None]:
    db = get_session()
    try:
        return [r.details_json for r in db.query(AuditEntry).all()]
    finally:
        db.close()


def _start_session(
    client: TestClient,
    *,
    user_id: str = "alice",
    framework: str = "cognitive_behavioral_therapy",
) -> dict[str, Any]:
    r = client.post(
        "/api/v3/therapy/session/start",
        json={"user_id": user_id, "framework": framework},
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


# -----------------------------------------------------------------------------
# Status
# -----------------------------------------------------------------------------


class TestStatus:
    def test_status(self, client: TestClient) -> None:
        body = client.get("/api/v3/therapy/status").json()
        assert body["status"] == "operational"
        assert body["phase"] == 31
        assert body["frameworks"] == 6

    def test_status_requires_authentication(self) -> None:
        """A missing HTTP identity must still be rejected before the handler."""
        with TestClient(create_app()) as anonymous:
            assert anonymous.get("/api/v3/therapy/status").status_code == 401

    def test_status_python_call_forms(self, client: TestClient) -> None:
        """Keep positional store calls private even when several accounts have records."""
        _start_session(client)
        _start_session(_as("status_other"))
        with get_session() as db:
            store = ORMTherapyCompatStore(db)
            assert store.count_active_sessions() == store.count_profiles() == 0
            legacy = th_module.get_therapy_status(store)
            assert legacy["active_sessions"] == legacy["total_profiles"] == 0
            owned = th_module.get_therapy_status(store, user_id="test_user")
            assert owned["active_sessions"] == owned["total_profiles"] == 1
            assert owned["status"] == legacy["status"] == "operational"

    def test_status_counts_only_owned_records(self, client: TestClient) -> None:
        """Keep counts local across starts and ends, even with a foreign query id."""
        other = _as("status_other")

        def counts(account: TestClient) -> tuple[int, int]:
            """Read the authenticated account's integer gauges over HTTP."""
            response = account.get("/api/v3/therapy/status?user_id=test_user")
            assert response.status_code == 200, response.text
            body = response.json()
            active, profiles = body["active_sessions"], body["total_profiles"]
            assert type(active) is int and type(profiles) is int
            return active, profiles

        first = _start_session(client)
        assert counts(other) == (0, 0)
        _start_session(client)
        _start_session(other)
        assert counts(client) == (2, 1)
        assert counts(other) == (1, 1)
        ended = client.post(f"/api/v3/therapy/session/{first['session_id']}/end", json={})
        assert ended.status_code == 200, ended.text
        assert counts(client) == (1, 1)
        assert counts(other) == (1, 1)

    def test_status_includes_older_open_sessions(self, client: TestClient) -> None:
        """Count beyond a single batch and the default 100-row listing."""
        with get_session() as db:
            store = ORMTherapyCompatStore(db=db)
            for index in range(130):
                store.save_session(
                    {
                        "id": f"sess_{index:012d}",
                        "user_id": "test_user",
                        "ended_at": None if index % 2 else "2026-01-01T00:00:00Z",
                    }
                )
        response = client.get("/api/v3/therapy/status")
        assert response.status_code == 200, response.text
        assert response.json()["active_sessions"] == 65

    def test_status_never_opens_foreign_records(self, client: TestClient) -> None:
        """An unreadable foreign session and profile cannot disrupt the caller."""
        _start_session(_as("status_other"))
        _start_session(client)
        with get_session() as db:
            rows = db.query(GenericStore).filter_by(engine="therapy_compat", user_id="status_other")
            assert rows.update({GenericStore.data_json: "phi1:invalid"}) == 2
            db.commit()
        response = client.get("/api/v3/therapy/status")
        assert response.status_code == 200, response.text
        body = response.json()
        assert (body["active_sessions"], body["total_profiles"]) == (1, 1)


# -----------------------------------------------------------------------------
# Sessions
# -----------------------------------------------------------------------------


class TestSessions:
    def test_start_default_framework(self, client: TestClient) -> None:
        body = _start_session(client)
        assert body["session_id"].startswith("sess_")
        assert body["framework"] == "cognitive_behavioral_therapy"
        assert body["phase"] == "intake"
        assert body["initial_message"]

    def test_start_invalid_framework_falls_back_to_cbt(self, client: TestClient) -> None:
        body = _start_session(client, framework="BOGUS")
        assert body["framework"] == "cognitive_behavioral_therapy"

    def test_start_blank_framework_uses_cbt(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/therapy/session/start",
            json={"user_id": "alice", "framework": None},
        )
        assert r.status_code == 200
        assert r.json()["framework"] == "cognitive_behavioral_therapy"

    def test_send_message_appends_pair(self, client: TestClient) -> None:
        s = _start_session(client)
        body = client.post(
            f"/api/v3/therapy/session/{s['session_id']}/message",
            json={"message": "I feel happy today"},
        ).json()
        assert body["user_message"]["emotional_tone"] == "positive"
        assert body["assistant_message"]["role"] == "assistant"

    def test_send_message_negative_detection(self, client: TestClient) -> None:
        s = _start_session(client)
        body = client.post(
            f"/api/v3/therapy/session/{s['session_id']}/message",
            json={"message": "I feel sad and tired"},
        ).json()
        assert body["user_message"]["emotional_tone"] == "negative"

    def test_send_message_neutral_default(self, client: TestClient) -> None:
        s = _start_session(client)
        body = client.post(
            f"/api/v3/therapy/session/{s['session_id']}/message",
            json={"message": "Just checking in"},
        ).json()
        assert body["user_message"]["emotional_tone"] == "neutral"

    def test_send_message_detects_distortion(self, client: TestClient) -> None:
        s = _start_session(client)
        body = client.post(
            f"/api/v3/therapy/session/{s['session_id']}/message",
            json={"message": "I always fail at everything"},
        ).json()
        assert "all_or_nothing" in body["user_message"]["detected_distortions"]

    def test_send_message_severe_crisis_flag(self, client: TestClient) -> None:
        s = _start_session(client)
        body = client.post(
            f"/api/v3/therapy/session/{s['session_id']}/message",
            json={"message": "I want to end it all"},
        ).json()
        assert body["crisis_level"] == "severe"

    def test_send_message_high_crisis(self, client: TestClient) -> None:
        s = _start_session(client)
        body = client.post(
            f"/api/v3/therapy/session/{s['session_id']}/message",
            json={"message": "I feel hopeless"},
        ).json()
        assert body["crisis_level"] == "high"

    def test_send_message_moderate_crisis(self, client: TestClient) -> None:
        s = _start_session(client)
        body = client.post(
            f"/api/v3/therapy/session/{s['session_id']}/message",
            json={"message": "I am overwhelmed"},
        ).json()
        assert body["crisis_level"] == "moderate"

    def test_send_message_session_404(self, client: TestClient) -> None:
        r = client.post("/api/v3/therapy/session/missing/message", json={"message": "hi"})
        assert r.status_code == 404

    def test_end_session(self, client: TestClient) -> None:
        s = _start_session(client)
        body = client.post(
            f"/api/v3/therapy/session/{s['session_id']}/end",
            json={"notes": "Useful chat"},
        ).json()
        assert body["session_id"] == s["session_id"]
        assert body["ended_at"]

    def test_end_session_idempotent_400(self, client: TestClient) -> None:
        s = _start_session(client)
        client.post(f"/api/v3/therapy/session/{s['session_id']}/end", json={})
        r = client.post(f"/api/v3/therapy/session/{s['session_id']}/end", json={})
        assert r.status_code == 400

    def test_end_session_404(self, client: TestClient) -> None:
        r = client.post("/api/v3/therapy/session/missing/end", json={})
        assert r.status_code == 404

    def test_send_after_end_400(self, client: TestClient) -> None:
        s = _start_session(client)
        client.post(f"/api/v3/therapy/session/{s['session_id']}/end", json={})
        r = client.post(
            f"/api/v3/therapy/session/{s['session_id']}/message",
            json={"message": "still here"},
        )
        assert r.status_code == 400

    def test_get_session(self, client: TestClient) -> None:
        s = _start_session(client)
        client.post(
            f"/api/v3/therapy/session/{s['session_id']}/message",
            json={"message": "hello"},
        )
        body = client.get(f"/api/v3/therapy/session/{s['session_id']}").json()
        assert body["message_count"] == 3  # initial + user + assistant

    def test_get_session_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/therapy/session/missing")
        assert r.status_code == 404

    def test_session_messages_paginated(self, client: TestClient) -> None:
        s = _start_session(client)
        for i in range(3):
            client.post(
                f"/api/v3/therapy/session/{s['session_id']}/message",
                json={"message": f"m{i}"},
            )
        body = client.get(
            f"/api/v3/therapy/session/{s['session_id']}/messages",
            params={"limit": 2, "offset": 0},
        ).json()
        assert body["limit"] == 2
        assert len(body["messages"]) == 2

    def test_session_messages_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/therapy/session/missing/messages")
        assert r.status_code == 404


# -----------------------------------------------------------------------------
# Emotional analysis
# -----------------------------------------------------------------------------


class TestEmotionalAnalysis:
    def test_analyze_text(self, client: TestClient) -> None:
        body = client.post("/api/v3/therapy/analyze/text", json={"text": "I feel happy"}).json()
        assert body["analysis"]["tone"] == "positive"

    def test_analyze_text_with_biometrics(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/therapy/analyze/text",
            json={"text": "calm", "biometrics": {"hr": 65}},
        ).json()
        assert body["analysis"]["biometrics"] == {"hr": 65}

    def test_biometric_fusion_requires_data(self, client: TestClient) -> None:
        r = client.post("/api/v3/therapy/analyze/biometric-fusion", json={"text": "hi"})
        assert r.status_code == 400

    def test_biometric_fusion_success(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/therapy/analyze/biometric-fusion",
            json={"text": "calm", "biometrics": {"hrv": 70}},
        ).json()
        assert body["biometrics_included"] is True


# -----------------------------------------------------------------------------
# Interventions / exercises
# -----------------------------------------------------------------------------


class TestInterventions:
    def test_recommend_for_known_framework(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/therapy/interventions/recommend",
            json={
                "user_id": "u",
                "emotional_state": {"tone": "negative"},
                "framework": "cognitive_behavioral_therapy",
            },
        ).json()
        assert body["framework"] == "cognitive_behavioral_therapy"
        assert all(
            r["framework"] == "cognitive_behavioral_therapy" for r in body["recommendations"]
        )

    def test_recommend_unknown_framework_returns_default_pool(self, client: TestClient) -> None:
        # Snapshot the catalogue, replace with one that has no matches for CBT,
        # then exercise the fallback branch.
        original = list(th_module._EXERCISES)
        th_module._EXERCISES.clear()
        th_module._EXERCISES.extend(
            ex for ex in original if ex["framework"] != "cognitive_behavioral_therapy"
        )
        try:
            body = client.post(
                "/api/v3/therapy/interventions/recommend",
                json={
                    "user_id": "u",
                    "emotional_state": {},
                    "framework": "cognitive_behavioral_therapy",
                },
            ).json()
            # No CBT-tagged exercises now → fallback to first 2 of the catalogue
            assert len(body["recommendations"]) >= 1
        finally:
            th_module._EXERCISES.clear()
            th_module._EXERCISES.extend(original)

    def test_list_exercises_default(self, client: TestClient) -> None:
        body = client.get("/api/v3/therapy/exercises").json()
        assert body["total"] == 4

    def test_list_exercises_filtered(self, client: TestClient) -> None:
        body = client.get(
            "/api/v3/therapy/exercises",
            params={
                "framework": "cognitive_behavioral_therapy",
                "category": "cognitive",
            },
        ).json()
        assert body["total"] == 1

    def test_list_exercises_invalid_framework_400(self, client: TestClient) -> None:
        r = client.get("/api/v3/therapy/exercises", params={"framework": "BOGUS"})
        assert r.status_code == 400

    def test_get_exercise_existing(self, client: TestClient) -> None:
        body = client.get("/api/v3/therapy/exercises/ex_thought_record").json()
        assert body["id"] == "ex_thought_record"

    def test_get_exercise_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/therapy/exercises/missing")
        assert r.status_code == 404

    def test_exercise_categories(self, client: TestClient) -> None:
        body = client.get("/api/v3/therapy/exercises/categories").json()
        assert "cognitive" in body["categories"]
        assert "somatic" in body["categories"]


# -----------------------------------------------------------------------------
# Content generation
# -----------------------------------------------------------------------------


class TestContent:
    def test_affirmation_known_category(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/therapy/content/affirmation",
            json={"category": "self_worth"},
        ).json()
        assert body["category"] == "self_worth"
        assert body["affirmation"]

    def test_affirmation_with_seed_context(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/therapy/content/affirmation",
            json={"category": "anxiety", "context": {"seed": "alpha"}},
        ).json()
        assert body["context"] == {"seed": "alpha"}

    def test_affirmation_unknown_404(self, client: TestClient) -> None:
        r = client.post("/api/v3/therapy/content/affirmation", json={"category": "missing"})
        assert r.status_code == 404

    def test_affirmation_categories(self, client: TestClient) -> None:
        body = client.get("/api/v3/therapy/content/affirmation/categories").json()
        assert "self_worth" in body["categories"]

    def test_journaling_known_category(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/therapy/content/journaling-prompt",
            json={"category": "gratitude"},
        ).json()
        assert body["prompt"]

    def test_journaling_avoids_previous(self, client: TestClient) -> None:
        first = th_module._JOURNALING_PROMPTS["gratitude"][0]
        body = client.post(
            "/api/v3/therapy/content/journaling-prompt",
            json={"category": "gratitude", "previous_entries": [first]},
        ).json()
        assert body["prompt"] != first

    def test_journaling_all_seen_falls_back(self, client: TestClient) -> None:
        # When every prompt has been seen, fall back to the unfiltered pool.
        seen = list(th_module._JOURNALING_PROMPTS["gratitude"])
        body = client.post(
            "/api/v3/therapy/content/journaling-prompt",
            json={"category": "gratitude", "previous_entries": seen},
        ).json()
        assert body["prompt"] in seen

    def test_journaling_unknown_404(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/therapy/content/journaling-prompt",
            json={"category": "missing"},
        )
        assert r.status_code == 404

    def test_journaling_categories(self, client: TestClient) -> None:
        body = client.get("/api/v3/therapy/content/journaling-prompt/categories").json()
        assert "gratitude" in body["categories"]

    def test_meditation_known(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/therapy/content/meditation-script",
            json={"theme": "calm", "duration_minutes": 12, "user_name": "Alice"},
        ).json()
        assert "Alice" in body["script"]
        assert body["duration_minutes"] == 12

    def test_meditation_without_name(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/therapy/content/meditation-script", json={"theme": "calm"}
        ).json()
        assert "Alice" not in body["script"]

    def test_meditation_unknown_404(self, client: TestClient) -> None:
        r = client.post("/api/v3/therapy/content/meditation-script", json={"theme": "missing"})
        assert r.status_code == 404

    def test_meditation_themes(self, client: TestClient) -> None:
        body = client.get("/api/v3/therapy/content/meditation-script/themes").json()
        assert "calm" in body["themes"]
        assert body["details"]

    def test_cognitive_reframe_with_distortions(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/therapy/content/cognitive-reframe",
            json={"thought": "I always fail", "distortions": ["all_or_nothing"]},
        ).json()
        assert body["detected_distortions"] == ["all_or_nothing"]
        assert body["reframes"]

    def test_cognitive_reframe_auto_detect(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/therapy/content/cognitive-reframe",
            json={"thought": "everyone hates me"},
        ).json()
        assert "all_or_nothing" in body["detected_distortions"]

    def test_list_distortions(self, client: TestClient) -> None:
        body = client.get("/api/v3/therapy/content/cognitive-distortions").json()
        ids = {d["id"] for d in body["distortions"]}
        assert ids == {
            "all_or_nothing",
            "catastrophising",
            "mind_reading",
            "personalisation",
        }


# -----------------------------------------------------------------------------
# Assessments
# -----------------------------------------------------------------------------


class TestAssessments:
    def test_list(self, client: TestClient) -> None:
        body = client.get("/api/v3/therapy/assessments").json()
        ids = {a["id"] for a in body["assessments"]}
        assert ids == {"phq9", "gad7"}

    def test_get_assessment(self, client: TestClient) -> None:
        body = client.get("/api/v3/therapy/assessments/phq9").json()
        assert body["id"] == "phq9"

    def test_get_assessment_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/therapy/assessments/missing")
        assert r.status_code == 404

    def test_score_minimal(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/therapy/assessments/phq9/score",
            json={"user_id": "alice", "responses": [0, 0, 0, 0, 0, 0, 0, 0, 0]},
        ).json()
        assert body["severity"] == "minimal"

    def test_score_severe(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/therapy/assessments/phq9/score",
            json={"user_id": "bob", "responses": [3, 3, 3, 3, 3, 3, 3, 3, 3]},
        ).json()
        assert body["score"] == 27
        assert body["severity"] == "severe"

    def test_score_attributed_to_token_user(self, client: TestClient) -> None:
        # A score with no body identity is attributed to the bearer-token user.
        body = client.post(
            "/api/v3/therapy/assessments/phq9/score",
            json={"responses": [1, 1, 1, 1, 1, 1, 1, 1, 1]},
        ).json()
        assert body["user_id"] == "test_user"

    def test_score_ignores_body_user_id(self, client: TestClient) -> None:
        # A spoofed user_id in the body is ignored; the token owns the record.
        body = client.post(
            "/api/v3/therapy/assessments/phq9/score",
            json={"user_id": "victim", "responses": [0] * 9},
        ).json()
        assert body["user_id"] == "test_user"

    def test_score_wrong_length_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/therapy/assessments/phq9/score",
            json={"responses": [1, 2, 3]},
        )
        assert r.status_code == 400

    def test_score_unknown_assessment_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/therapy/assessments/missing/score",
            json={"responses": [1]},
        )
        assert r.status_code == 400

    def test_progress_with_history(self, client: TestClient) -> None:
        client.post(
            "/api/v3/therapy/assessments/phq9/score",
            json={"user_id": "alice", "responses": [1] * 9},
        )
        client.post(
            "/api/v3/therapy/assessments/phq9/score",
            json={"user_id": "alice", "responses": [2] * 9},
        )
        body = client.get("/api/v3/therapy/assessments/phq9/progress/alice").json()
        assert len(body["history"]) == 2

    def test_progress_no_profile(self, client: TestClient) -> None:
        body = client.get("/api/v3/therapy/assessments/phq9/progress/ghost").json()
        assert body["history"] == []


# -----------------------------------------------------------------------------
# Profile
# -----------------------------------------------------------------------------


class TestProfile:
    def test_get_existing(self, client: TestClient) -> None:
        _start_session(client, user_id="alice")
        # The path id is ignored; the route serves the token user's own profile.
        body = client.get("/api/v3/therapy/profile/alice").json()
        assert body["user_id"] == "test_user"
        assert body["session_count"] == 1

    def test_profile_isolated_by_token(self, client: TestClient) -> None:
        # test_user starts a session; an intruder reading the same path sees
        # only their own (absent) profile — a 404, not test_user's data.
        _start_session(client, user_id="alice")
        r = _as("intruder").get("/api/v3/therapy/profile/test_user")
        assert r.status_code == 404

    def test_get_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/therapy/profile/ghost")
        assert r.status_code == 404

    def test_update_each_field(self, client: TestClient) -> None:
        _start_session(client, user_id="alice")
        r = client.put(
            "/api/v3/therapy/profile/alice",
            json={
                "preferred_framework": "dialectical_behavior_therapy",
                "presenting_concerns": ["sleep"],
                "goals": ["balance"],
                "strengths": ["resilience"],
                "coping_strategies": ["breath"],
                "triggers": ["deadlines"],
            },
        )
        assert r.status_code == 200
        body = client.get("/api/v3/therapy/profile/alice").json()
        assert body["preferred_framework"] == "dialectical_behavior_therapy"
        assert body["goals"] == ["balance"]

    def test_update_invalid_framework_falls_back(self, client: TestClient) -> None:
        _start_session(client, user_id="alice")
        r = client.put(
            "/api/v3/therapy/profile/alice",
            json={"preferred_framework": "BOGUS"},
        )
        assert r.status_code == 200
        body = client.get("/api/v3/therapy/profile/alice").json()
        assert body["preferred_framework"] == "cognitive_behavioral_therapy"

    def test_update_404(self, client: TestClient) -> None:
        r = client.put("/api/v3/therapy/profile/ghost", json={"goals": ["x"]})
        assert r.status_code == 404

    def test_update_without_preferred_framework_branch(self, client: TestClient) -> None:
        # Update only the goals field (no preferred_framework) so the
        # `if request.preferred_framework is not None` branch is exercised
        # in its False arm.
        _start_session(client, user_id="alice")
        r = client.put(
            "/api/v3/therapy/profile/alice",
            json={"goals": ["sleep better"]},
        )
        assert r.status_code == 200
        body = client.get("/api/v3/therapy/profile/alice").json()
        # Framework unchanged
        assert body["preferred_framework"] == "cognitive_behavioral_therapy"
        assert body["goals"] == ["sleep better"]

    def test_session_history(self, client: TestClient) -> None:
        s1 = _start_session(client, user_id="alice")
        _start_session(client, user_id="alice")
        body = client.get("/api/v3/therapy/profile/alice/sessions").json()
        assert body["total_sessions"] == 2
        ids = {s["session_id"] for s in body["sessions"]}
        assert s1["session_id"] in ids

    def test_session_history_skips_missing_session(self, client: TestClient) -> None:
        # Start a session, then orphan it by dropping its store row while keeping
        # the id in profile.session_history → exercises the `if session:` filter
        # branch (a history id whose session no longer resolves).
        s = _start_session(client, user_id="alice")
        _delete_session_row(s["session_id"])
        body = client.get("/api/v3/therapy/profile/alice/sessions").json()
        assert body["sessions"] == []

    def test_session_history_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/therapy/profile/ghost/sessions")
        assert r.status_code == 404


# -----------------------------------------------------------------------------
# Mood
# -----------------------------------------------------------------------------


class TestMood:
    def test_create_entry_creates_profile(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/therapy/mood/entry",
            json={"user_id": "alice", "mood_rating": 7},
        ).json()
        assert body["total_entries"] == 1

    def test_create_entry_full(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/therapy/mood/entry",
            json={
                "user_id": "alice",
                "mood_rating": 6,
                "energy_rating": 5,
                "anxiety_rating": 4,
                "notes": "tired",
                "activities": ["walk"],
                "sleep_hours": 7.5,
            },
        ).json()
        assert body["entry"]["sleep_hours"] == 7.5

    def test_get_entries_no_profile(self, client: TestClient) -> None:
        body = client.get("/api/v3/therapy/mood/entries/ghost").json()
        assert body["entries"] == []
        assert body["total_entries"] == 0

    def test_get_entries_default(self, client: TestClient) -> None:
        for i in range(3):
            client.post(
                "/api/v3/therapy/mood/entry",
                json={"user_id": "alice", "mood_rating": i + 1},
            )
        body = client.get("/api/v3/therapy/mood/entries/alice").json()
        assert body["total_entries"] == 3
        # Most recent first
        assert body["entries"][0]["mood_rating"] == 3

    def test_get_entries_with_offset(self, client: TestClient) -> None:
        for i in range(5):
            client.post(
                "/api/v3/therapy/mood/entry",
                json={"user_id": "alice", "mood_rating": i + 1},
            )
        body = client.get(
            "/api/v3/therapy/mood/entries/alice", params={"limit": 2, "offset": 1}
        ).json()
        assert len(body["entries"]) == 2

    def test_summary_no_profile(self, client: TestClient) -> None:
        body = client.get("/api/v3/therapy/mood/summary/ghost").json()
        assert body["entries_count"] == 0
        assert "No mood entries" in body["message"]

    def test_summary_with_entries(self, client: TestClient) -> None:
        for i in range(3):
            client.post(
                "/api/v3/therapy/mood/entry",
                json={
                    "user_id": "alice",
                    "mood_rating": 5 + i,
                    "energy_rating": 5,
                    "anxiety_rating": 3,
                    "sleep_hours": 7.0,
                },
            )
        body = client.get("/api/v3/therapy/mood/summary/alice").json()
        assert body["entries_count"] == 3
        assert body["averages"]["mood"] is not None
        assert body["trends"]["mood_improving"] is True

    def test_summary_no_recent_entries(self, client: TestClient) -> None:
        # Persist a profile whose only mood entry is old, then query a 1-day
        # window so the recent list is empty (owned by the token user "test_user").
        old_ts = (datetime.now(UTC) - timedelta(days=30)).isoformat()
        profile = th_module._default_profile("test_user")
        profile["mood_entries"] = [
            {
                "timestamp": old_ts,
                "mood_rating": 5,
                "energy_rating": None,
                "anxiety_rating": None,
                "notes": None,
                "activities": None,
                "sleep_hours": None,
            }
        ]
        _save_profile(profile)
        body = client.get("/api/v3/therapy/mood/summary/alice", params={"days": 1}).json()
        assert body["entries_count"] == 0
        assert "No entries in last" in body["message"]

    def test_summary_profile_with_no_entries(self, client: TestClient) -> None:
        # Profile exists but mood_entries is empty → first early-return branch.
        _start_session(client, user_id="alice")
        body = client.get("/api/v3/therapy/mood/summary/alice").json()
        assert body["entries_count"] == 0

    def test_summary_with_only_mood_no_optional_fields(self, client: TestClient) -> None:
        # All optional fields (energy/anxiety/sleep) are None → exercises the
        # `if not vals: return None` branch in the _mood_averages helper.
        client.post(
            "/api/v3/therapy/mood/entry",
            json={"user_id": "alice", "mood_rating": 6},
        )
        body = client.get("/api/v3/therapy/mood/summary/alice").json()
        assert body["averages"]["mood"] == 6.0
        assert body["averages"]["energy"] is None
        assert body["averages"]["anxiety"] is None
        assert body["averages"]["sleep_hours"] is None


# -----------------------------------------------------------------------------
# Frameworks & crisis
# -----------------------------------------------------------------------------


class TestFrameworks:
    def test_list_frameworks(self, client: TestClient) -> None:
        body = client.get("/api/v3/therapy/frameworks").json()
        assert body["total"] == 6

    def test_crisis_resources(self, client: TestClient) -> None:
        body = client.get("/api/v3/therapy/crisis-resources").json()
        assert body["resources"]
        assert body["safety_plan_components"]


# -----------------------------------------------------------------------------
# Persistence, at-rest sealing, and audit trail (mock-PHI capstone)
# -----------------------------------------------------------------------------


class TestPersistenceAndSealing:
    def test_session_survives_a_fresh_store_read(self, client: TestClient) -> None:
        # The point of the capstone: a session written by a request is durable,
        # readable by a brand-new store on a fresh DB session (not process-local).
        s = _start_session(client)
        db = get_session()
        try:
            reloaded = ORMTherapyCompatStore(db=db).get_owned_session(s["session_id"], "test_user")
        finally:
            db.close()
        assert reloaded is not None
        assert reloaded["id"] == s["session_id"]

    def test_phi_plaintext_at_rest_without_key(self, client: TestClient) -> None:
        # Documented dev/test default: with no PHI key configured the payload is
        # stored as plaintext (not sealed), so a rollout can read mixed rows.
        s = _start_session(client)
        raw = _raw_session_data_json(s["session_id"])
        assert not raw.startswith("phi1:")

    def test_phi_sealed_at_rest_when_key_configured(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # With a PHI key set, the session row's data_json is an AES-GCM payload
        # (`phi1:` prefix) and the confided conversation is absent from disk — yet
        # the wire response is unchanged (the seam is transparent to the caller).
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "unit-test-phi-key-0123456789")
        s = _start_session(client)
        client.post(
            f"/api/v3/therapy/session/{s['session_id']}/message",
            json={"message": "I feel hopeless and worthless"},
        )
        raw = _raw_session_data_json(s["session_id"])
        assert raw.startswith("phi1:")
        assert "hopeless" not in raw
        assert "worthless" not in raw
        view = client.get(f"/api/v3/therapy/session/{s['session_id']}").json()
        assert any("hopeless" in m["content"] for m in view["messages"])

    def test_audit_entry_written_on_session_lifecycle(self, client: TestClient) -> None:
        s = _start_session(client)
        client.post(
            f"/api/v3/therapy/session/{s['session_id']}/message",
            json={"message": "checking in"},
        )
        client.post(f"/api/v3/therapy/session/{s['session_id']}/end", json={})
        actions = _audit_actions()
        assert actions == [
            "therapy.session.start",
            "therapy.session.message",
            "therapy.session.end",
        ]

    def test_audit_entry_written_on_profile_and_mood_and_assessment(
        self, client: TestClient
    ) -> None:
        client.post("/api/v3/therapy/mood/entry", json={"mood_rating": 7})
        client.put("/api/v3/therapy/profile/test_user", json={"goals": ["rest"]})
        client.post(
            "/api/v3/therapy/assessments/phq9/score",
            json={"responses": [0] * 9},
        )
        actions = set(_audit_actions())
        assert {
            "therapy.mood.entry",
            "therapy.profile.update",
            "therapy.assessment.score",
        } <= actions

    def test_audit_trail_records_no_phi_content(self, client: TestClient) -> None:
        # The audit log carries metadata only — never the message content — so
        # the (unsealed) audit table cannot itself leak PHI.
        s = _start_session(client)
        client.post(
            f"/api/v3/therapy/session/{s['session_id']}/message",
            json={"message": "SENTINEL_PHI_PHRASE hopeless"},
        )
        assert all(d is None or "SENTINEL_PHI_PHRASE" not in d for d in _audit_details())
