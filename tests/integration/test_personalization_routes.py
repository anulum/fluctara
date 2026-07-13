# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Personalization Routes

from __future__ import annotations

import time
from dataclasses import dataclass

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from fluctara.api.v1 import personalization as personalization_mod
from fluctara.personalization.profile_builder import UserProfile
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_test_token = create_token("test", _AUTH_SECRET)

_app: FastAPI | None = None


def _fresh_client() -> TestClient:
    global _app
    if _app is None:
        _app = create_app()
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_test_token}"
    return c


@dataclass
class _QuestionnaireResponse:
    id: str
    template_id: str
    session_id: str | None
    timing: object
    responses: dict[str, object]
    submitted_at: str
    user_id: str | None


class _QuestionnaireManagerStub:
    def __init__(self, _db: object | None = None) -> None:
        self.responses: list[_QuestionnaireResponse] = []

    def submit(
        self,
        template_id: str,
        responses: dict[str, object],
        session_id: str | None = None,
        user_id: str | None = None,
        timing: object | None = None,
    ) -> _QuestionnaireResponse:
        row = _QuestionnaireResponse(
            id=f"qr_{len(self.responses) + 1}",
            template_id=template_id,
            session_id=session_id,
            timing=timing or "pre",
            responses=responses,
            submitted_at=f"2026-04-21T03:33:{len(self.responses):02d}Z",
            user_id=user_id,
        )
        self.responses.append(row)
        return row

    def list_responses(
        self,
        session_id: str | None = None,
        user_id: str | None = None,
        template_id: str | None = None,
        limit: int = 100,
    ) -> list[_QuestionnaireResponse]:
        rows = [
            row
            for row in self.responses
            if (session_id is None or row.session_id == session_id)
            and (user_id is None or row.user_id == user_id)
            and (template_id is None or row.template_id == template_id)
        ]
        return rows[:limit]

    def recommend_battery(
        self, user_id: str | None = None, session_id: str | None = None
    ) -> dict[str, object]:
        rows = self.list_responses(session_id=session_id, user_id=user_id)
        template_ids = {row.template_id for row in rows}
        if not rows:
            battery = ["pre_session_v1", "post_session_v1"]
            reason = "default pre/post battery"
        elif template_ids == {"pre_session_v1"}:
            battery = ["post_session_v1"]
            reason = "post-session follow-up missing"
        elif template_ids == {"post_session_v1"}:
            battery = ["pre_session_v1"]
            reason = "pre-session baseline missing"
        else:
            battery = ["pre_session_v1", "post_session_v1"]
            reason = "standard pre/post battery"
        return {
            "user_id": user_id,
            "session_id": session_id,
            "response_count": len(rows),
            "battery": [
                {"id": template_id, "name": template_id, "timing": "pre", "question_count": 0}
                for template_id in battery
            ],
            "reason": reason,
        }


def test_personalize_default() -> None:
    client = _fresh_client()
    resp = client.post("/api/v1/personalization/personalize", json={"intent": "relaxation"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["beat_hz"] == 10.0
    assert len(data["phases"]) == 3


def test_personalize_with_profile() -> None:
    client = _fresh_client()
    resp = client.post(
        "/api/v1/personalization/personalize",
        json={
            "intent": "sleep",
            "duration_min": 20.0,
            "dosha": "vata",
            "iaf_hz": 9.5,
            "has_epilepsy": False,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["iaf_hz"] == 9.5
    assert data["carrier_hz"] == 396.0


def test_personalize_safety() -> None:
    client = _fresh_client()
    resp = client.post(
        "/api/v1/personalization/personalize",
        json={"intent": "focus", "has_pacemaker": True},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["has_contraindications"] is True
    assert data["max_intensity"] == 0.0


def test_research_presets_list() -> None:
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/research-presets")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 10
    assert "sleep_induction" in data


def test_research_preset_by_id_found_matches_catalogue() -> None:
    # The by-id view must return the same object the list view carries for that
    # key — a genuine serialised preset (dict of evidence parameters), never a
    # (dict, status) tuple serialised as a two-element JSON array.
    client = _fresh_client()
    catalogue = client.get("/api/v1/personalization/research-presets").json()
    resp = client.get("/api/v1/personalization/research-presets/sleep_induction")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, dict)
    assert {"name", "beat_hz", "carrier_hz", "band", "evidence"} <= data.keys()
    assert data == catalogue["sleep_induction"]


def test_research_preset_by_id_missing_returns_404() -> None:
    # Regression: a missing preset must be a real 404 carrying the standard
    # {"detail": ...} object — NOT an HTTP 200 whose body is the (dict, 404)
    # tuple serialised as a two-element JSON array (the pre-fix behaviour).
    client = _fresh_client()
    for bad_id in ("does-not-exist", "SLEEP_INDUCTION", "nonexistent_preset_xyz"):
        resp = client.get(f"/api/v1/personalization/research-presets/{bad_id}")
        assert resp.status_code == 404, bad_id
        body = resp.json()
        assert isinstance(body, dict) and not isinstance(body, list)
        assert body == {"detail": "Not found"}


def test_get_profile_default_stub() -> None:
    # The in-memory engine exposes no get_profile, so the route serves its
    # documented default profile bound to the token subject ("test").
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/profile")
    assert resp.status_code == 200
    data = resp.json()
    assert data["user_id"] == "test"
    assert data["intent"] == "relaxation"
    assert {"experience_sessions", "sound_sensitivity", "preferences"} <= data.keys()


def test_update_profile_is_noop() -> None:
    # No engine update_profile — the PATCH is accepted and silently ignored.
    client = _fresh_client()
    resp = client.patch(
        "/api/v1/personalization/profile", json={"intent": "focus", "experience_sessions": 3}
    )
    assert resp.status_code == 200


def test_recommend_default_stub() -> None:
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/recommend")
    assert resp.status_code == 200
    data = resp.json()
    assert data["user_id"] == "test"
    recommendations = data["recommendations"]
    assert isinstance(recommendations, list) and recommendations
    assert {"type", "value", "reason"} <= recommendations[0].keys()


def test_get_preferences_default_stub() -> None:
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/preferences")
    assert resp.status_code == 200
    assert resp.json() == {"user_id": "test", "preferences": {}}


def test_set_preferences_is_noop() -> None:
    client = _fresh_client()
    resp = client.post("/api/v1/personalization/preferences", json={"soundscape": "forest"})
    assert resp.status_code == 200


def test_get_contraindications_catalogue() -> None:
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/contraindications")
    assert resp.status_code == 200
    items = resp.json()
    assert isinstance(items, list)
    assert {i["id"] for i in items} == {
        "epilepsy",
        "pacemaker",
        "heart_condition",
        "pregnancy",
        "psychiatric",
    }
    epilepsy = next(i for i in items if i["id"] == "epilepsy")
    assert epilepsy["severity"] == "critical"


def test_validate_user_default_without_profile() -> None:
    # With no stored profile the validation is vacuously safe.
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/validate")
    assert resp.status_code == 200
    assert resp.json() == {"valid": True, "warnings": [], "user_id": "test"}


class _EngineWithProfile:
    """Minimal stand-in exposing get_profile so the engine-present branches of
    get_profile and validate_user are exercised (the default ResonanceProfileBuilder
    has no get_profile, so those branches are otherwise unreachable)."""

    def __init__(self, profile: UserProfile) -> None:
        self._profile = profile

    def get_profile(self, user_id: str) -> UserProfile:
        return self._profile


def test_profile_and_validate_with_engine_profile(monkeypatch: MonkeyPatch) -> None:
    profile = UserProfile(user_id="test", has_epilepsy=True, has_pacemaker=True)
    monkeypatch.setattr(personalization_mod, "_inmem", _EngineWithProfile(profile))
    client = _fresh_client()

    # get_profile returns the dataclass profile serialised via asdict (not the stub).
    prof_resp = client.get("/api/v1/personalization/profile")
    assert prof_resp.status_code == 200
    prof = prof_resp.json()
    assert prof["user_id"] == "test"
    assert prof["has_epilepsy"] is True and prof["has_pacemaker"] is True

    # validate_user reads the profile's contraindication flags into warnings.
    val_resp = client.get("/api/v1/personalization/validate")
    assert val_resp.status_code == 200
    val = val_resp.json()
    assert val["valid"] is False
    assert len(val["warnings"]) == 2
    assert val["user_id"] == "test"


def test_validate_with_profile_without_contraindications(monkeypatch: MonkeyPatch) -> None:
    # A profile present but free of contraindications takes the skip arcs of both
    # flag checks and validates clean.
    profile = UserProfile(user_id="test", has_epilepsy=False, has_pacemaker=False)
    monkeypatch.setattr(personalization_mod, "_inmem", _EngineWithProfile(profile))
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/validate")
    assert resp.status_code == 200
    assert resp.json() == {"valid": True, "warnings": [], "user_id": "test"}


class _FullStubEngine:
    """Engine stub implementing every optional hook, so the `hasattr(...)` True
    arms of get_profile / update_profile / recommend / get_preferences /
    set_preferences are exercised (get_profile returns a plain mapping, hitting
    the non-dataclass arm of the profile serialisation)."""

    def __init__(self) -> None:
        self.updated: tuple[str, dict[str, object]] | None = None
        self.saved_prefs: tuple[str, dict[str, object]] | None = None

    def get_profile(self, user_id: str) -> dict[str, object]:
        return {"user_id": user_id, "source": "engine"}

    def update_profile(self, user_id: str, data: dict[str, object]) -> None:
        self.updated = (user_id, data)

    def recommend(self, user_id: str) -> dict[str, object]:
        return {"user_id": user_id, "recommendations": [], "source": "engine"}

    def get_preferences(self, user_id: str) -> dict[str, object]:
        return {"user_id": user_id, "preferences": {"source": "engine"}}

    def set_preferences(self, user_id: str, data: dict[str, object]) -> None:
        self.saved_prefs = (user_id, data)


def test_engine_backed_profile_recommend_preferences(monkeypatch: MonkeyPatch) -> None:
    engine = _FullStubEngine()
    monkeypatch.setattr(personalization_mod, "_inmem", engine)
    client = _fresh_client()

    # get_profile serves the engine's (non-dataclass) mapping verbatim.
    assert client.get("/api/v1/personalization/profile").json() == {
        "user_id": "test",
        "source": "engine",
    }
    # PATCH is delegated to the engine.
    assert (
        client.patch("/api/v1/personalization/profile", json={"intent": "focus"}).status_code == 200
    )
    assert engine.updated == ("test", {"intent": "focus"})
    # recommend / get_preferences serve the engine's values.
    assert client.get("/api/v1/personalization/recommend").json()["source"] == "engine"
    assert client.get("/api/v1/personalization/preferences").json() == {
        "user_id": "test",
        "preferences": {"source": "engine"},
    }
    # POST preferences is delegated to the engine.
    assert (
        client.post("/api/v1/personalization/preferences", json={"soundscape": "rain"}).status_code
        == 200
    )
    assert engine.saved_prefs == ("test", {"soundscape": "rain"})


def test_validate_params() -> None:
    client = _fresh_client()
    resp = client.post(
        "/api/v1/personalization/validate", json={"carrier_hz": 300.0, "beat_hz": 10.0}
    )
    assert resp.status_code == 200
    assert resp.json()["valid"] is True


def test_validate_invalid_params() -> None:
    client = _fresh_client()
    resp = client.post(
        "/api/v1/personalization/validate", json={"carrier_hz": 50.0, "beat_hz": 50.0}
    )
    assert resp.status_code == 200
    assert resp.json()["valid"] is False


def test_contraindications_check() -> None:
    client = _fresh_client()
    resp = client.post(
        "/api/v1/personalization/contraindications",
        json={"conditions": {"active_seizure_disorder": True}},
    )
    assert resp.status_code == 200
    assert resp.json()["safe"] is False


def test_questionnaire_templates() -> None:
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/questionnaires")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2


def test_questionnaire_by_id_found() -> None:
    client = _fresh_client()
    listing = client.get("/api/v1/personalization/questionnaires")
    assert listing.status_code == 200
    summary = listing.json()[0]
    template_id = summary["id"]
    resp = client.get(f"/api/v1/personalization/questionnaires/{template_id}")
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, dict)
    # The by-id detail view expands the summary with the full question set.
    assert body["id"] == template_id
    assert body["name"] == summary["name"]
    assert body["timing"] == summary["timing"]
    assert isinstance(body["questions"], list)
    assert len(body["questions"]) == summary["question_count"]
    assert "version" in body


def test_questionnaire_by_id_missing_returns_404() -> None:
    # Regression: a missing questionnaire template must be a real 404 carrying
    # the standard {"detail": ...} object — NOT an HTTP 200 whose body is the
    # (dict, 404) tuple serialised as a two-element JSON array (the pre-fix bug).
    client = _fresh_client()
    for bad_id in ("does-not-exist", "PRE_SESSION_V1"):
        resp = client.get(f"/api/v1/personalization/questionnaires/{bad_id}")
        assert resp.status_code == 404, bad_id
        body = resp.json()
        assert isinstance(body, dict) and not isinstance(body, list)
        assert body == {"detail": "Not found"}


def test_session_responses_unknown_session_is_empty_not_404() -> None:
    # An unknown session_id yields an empty list scoped to the caller — never a
    # 404 that would confirm/deny another user's session (no existence oracle).
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/questionnaires/responses/no-such-session")
    assert resp.status_code == 200
    assert resp.json() == []


def test_questionnaire_submit_and_retrieve() -> None:
    client = _fresh_client()
    submit_resp = client.post(
        "/api/v1/personalization/questionnaires/submit",
        json={
            "template_id": "pre_session_v1",
            "responses": {"mood_baseline": 7},
        },
    )
    assert submit_resp.status_code == 200
    qr_id = submit_resp.json()["id"]
    assert qr_id is not None


def test_questionnaire_responses_roundtrip_and_filtering(monkeypatch: MonkeyPatch) -> None:
    import fluctara.api.v1.personalization as personalization_module

    stub = _QuestionnaireManagerStub()
    monkeypatch.setattr(personalization_module, "ORMQuestionnaireManager", lambda _db=None: stub)
    client = _fresh_client()
    submit_resp = client.post(
        "/api/v1/personalization/questionnaires/responses",
        json={
            "template_id": "pre_session_v1",
            "responses": {"mood_baseline": 6},
        },
    )
    assert submit_resp.status_code == 200
    # The response is attributed to the bearer-token user, not a body user_id.
    assert submit_resp.json()["user_id"] == "test"

    listed = client.get(
        "/api/v1/personalization/questionnaires/responses",
        params={"template_id": "pre_session_v1"},
    )
    assert listed.status_code == 200
    data = listed.json()
    assert data["count"] == 1
    assert data["responses"][0]["template_id"] == "pre_session_v1"


def test_questionnaire_responses_filters_and_recommended_battery(
    monkeypatch: MonkeyPatch,
) -> None:
    import fluctara.api.v1.personalization as personalization_module

    stub = _QuestionnaireManagerStub()
    monkeypatch.setattr(personalization_module, "ORMQuestionnaireManager", lambda _db=None: stub)
    client = _fresh_client()
    empty = client.get("/api/v1/personalization/questionnaires/responses")
    assert empty.status_code == 200
    assert empty.json()["count"] == 0

    battery = client.get("/api/v1/personalization/questionnaires/recommended-battery")
    assert battery.status_code == 200
    body = battery.json()
    assert body["response_count"] == 0
    assert [item["id"] for item in body["battery"]] == ["pre_session_v1", "post_session_v1"]

    client.post(
        "/api/v1/personalization/questionnaires/responses",
        json={
            "template_id": "pre_session_v1",
            "responses": {"mood_baseline": 8},
        },
    )

    filtered = client.get(
        "/api/v1/personalization/questionnaires/responses",
        params={"template_id": "pre_session_v1"},
    )
    assert filtered.status_code == 200
    assert filtered.json()["count"] == 1

    adapted = client.get("/api/v1/personalization/questionnaires/recommended-battery")
    assert adapted.status_code == 200
    assert [item["id"] for item in adapted.json()["battery"]] == ["post_session_v1"]


def test_questionnaire_responses_rejects_invalid_limit() -> None:
    client = _fresh_client()
    resp = client.get(
        "/api/v1/personalization/questionnaires/responses",
        params={"limit": 0},
    )
    assert resp.status_code == 422


def test_questionnaire_responses_finish_within_budget() -> None:
    client = _fresh_client()
    start = time.perf_counter()
    client.get("/api/v1/personalization/questionnaires/responses")
    client.get("/api/v1/personalization/questionnaires/recommended-battery")
    elapsed = time.perf_counter() - start
    assert elapsed < 3.0, f"questionnaire routes took {elapsed:.2f}s"
