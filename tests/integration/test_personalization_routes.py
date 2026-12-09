# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Personalization Routes
"""Wire contract of the personalization routes over the persistent store.

Profile and preference routes run against an isolated per-test StaticPool
database (the ``get_db`` dependency is overridden), so the persistence pins —
PATCH-then-GET round-trips, preference merges, validation over stored flags
and recommendations derived from the stored profile — read committed truth,
never module state.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pytest import MonkeyPatch
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.unit._perf_budget import perf_budget

_test_token = create_token("test", _AUTH_SECRET)

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    """Isolated empty database per test."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _fresh_client() -> TestClient:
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
        json={"intent": "focus", "has_pacemaker": True, "has_epilepsy": True},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["has_contraindications"] is True
    assert data["max_intensity"] == 0.0
    assert data["intensity"] == 0.0
    assert data["phases"]
    assert all(phase["intensity"] == 0.0 for phase in data["phases"])
    assert any("pacemaker" in n for n in data["safety_notes"])
    assert any("Epilepsy" in n for n in data["safety_notes"])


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


def test_get_profile_default_contract() -> None:
    # Before any save the route serves its documented default profile bound to
    # the token subject ("test") — the wire shape of the old default unchanged.
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/profile")
    assert resp.status_code == 200
    assert resp.json() == {
        "user_id": "test",
        "intent": "relaxation",
        "experience_sessions": 0,
        "sound_sensitivity": 0.0,
        "preferences": {},
    }


def test_update_profile_persists_and_returns_post_state() -> None:
    client = _fresh_client()
    resp = client.patch(
        "/api/v1/personalization/profile", json={"intent": "focus", "experience_sessions": 3}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["intent"] == "focus"
    assert body["experience_sessions"] == 3
    # The PATCH response is the persisted truth: a follow-up GET (a new request,
    # a new session) serves the identical profile.
    assert client.get("/api/v1/personalization/profile").json() == body


def test_update_profile_ignores_user_id_in_body() -> None:
    # The identity binding is the token subject; a body user_id cannot re-point
    # the row at another account.
    client = _fresh_client()
    resp = client.patch(
        "/api/v1/personalization/profile", json={"user_id": "mallory", "intent": "calm"}
    )
    assert resp.status_code == 200
    assert resp.json()["user_id"] == "test"
    assert client.get("/api/v1/personalization/profile").json()["user_id"] == "test"


def test_update_profile_routes_preferences_into_preference_store() -> None:
    # A preferences mapping inside the profile PATCH lands in the preference
    # entity — one source of truth, composed back into the profile on read.
    client = _fresh_client()
    resp = client.patch(
        "/api/v1/personalization/profile",
        json={"intent": "sleep", "preferences": {"soundscape": "forest"}},
    )
    assert resp.status_code == 200
    assert resp.json()["preferences"] == {"soundscape": "forest"}
    prefs = client.get("/api/v1/personalization/preferences").json()
    assert prefs == {"user_id": "test", "preferences": {"soundscape": "forest"}}


def test_update_profile_rejects_out_of_range_fields() -> None:
    client = _fresh_client()
    for bad in (
        {"sound_sensitivity": 2.0},
        {"age": 3},
        {"iaf_hz": 25.0},
        {"experience_sessions": -1},
        {"preferences": "not-a-mapping"},
    ):
        resp = client.patch("/api/v1/personalization/profile", json=bad)
        assert resp.status_code == 422, bad


def test_recommend_starter_defaults_without_profile() -> None:
    # No stored profile → the documented starter defaults, verbatim.
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/recommend")
    assert resp.status_code == 200
    assert resp.json() == {
        "user_id": "test",
        "recommendations": [
            {"type": "protocol", "value": "hrv_coherence", "reason": "default"},
            {"type": "duration", "value": 30, "reason": "starter"},
        ],
    }


def test_recommend_derives_from_stored_profile() -> None:
    client = _fresh_client()
    saved = client.patch(
        "/api/v1/personalization/profile",
        json={"intent": "sleep", "iaf_hz": 9.5, "experience_sessions": 60},
    )
    assert saved.status_code == 200

    resp = client.get("/api/v1/personalization/recommend")
    assert resp.status_code == 200
    data = resp.json()
    by_type = {r["type"]: r for r in data["recommendations"]}

    # Intent "sleep" maps onto the sleep_induction evidence preset.
    assert by_type["protocol"]["value"] == "sleep_induction"
    assert "evidence: moderate" in by_type["protocol"]["reason"]
    assert by_type["duration"]["value"] == 20.0
    assert by_type["duration"]["reason"] == "evidence preset 'sleep_induction'"
    # The stored IAF drives the beat (9.5 × 0.25 sleep factor, Klimesch 1999).
    assert by_type["beat_hz"]["value"] == round(9.5 * 0.25, 2)
    assert "Klimesch" in by_type["beat_hz"]["reason"]
    assert by_type["carrier_hz"]["value"] > 0
    assert 0.0 < by_type["intensity"]["value"] <= 1.0
    assert by_type["noise"]["value"] == "brown"
    # The derivation trail is served; no fabricated confidence anywhere.
    assert data["notes"]
    assert "confidence" not in {r["type"] for r in data["recommendations"]}
    assert "safety" not in by_type


def test_recommend_unknown_intent_uses_catalogue_defaults() -> None:
    # An intent without an evidence preset falls back to the population
    # catalogue defaults and says so — it is not mapped onto a false preset.
    client = _fresh_client()
    client.patch("/api/v1/personalization/profile", json={"intent": "spa"})
    data = _fresh_client().get("/api/v1/personalization/recommend").json()
    by_type = {r["type"]: r for r in data["recommendations"]}
    assert by_type["protocol"]["value"] == "spa"
    assert by_type["protocol"]["reason"] == "derived from stored intent 'spa'"
    assert by_type["duration"]["value"] == 30.0
    assert by_type["duration"]["reason"] == "standard session length"
    assert by_type["beat_hz"]["reason"] == "population default for intent 'spa'"


def test_recommend_flags_contraindications() -> None:
    # A stored pacemaker flag zeroes the recommended intensity and surfaces a
    # safety entry — the recommendation honours the same screening personalize
    # applies.
    client = _fresh_client()
    client.patch("/api/v1/personalization/profile", json={"intent": "focus", "has_pacemaker": True})
    data = client.get("/api/v1/personalization/recommend").json()
    by_type = {r["type"]: r for r in data["recommendations"]}
    assert by_type["intensity"]["value"] == 0.0
    assert "pacemaker" in by_type["safety"]["reason"]


def test_recommend_null_stored_fields_fall_back_to_defaults() -> None:
    # Explicit nulls saved on the profile degrade to the relaxation defaults
    # instead of breaking the derivation.
    client = _fresh_client()
    client.patch(
        "/api/v1/personalization/profile",
        json={"intent": None, "experience_sessions": None, "sound_sensitivity": None},
    )
    data = client.get("/api/v1/personalization/recommend").json()
    by_type = {r["type"]: r for r in data["recommendations"]}
    assert by_type["protocol"]["value"] == "perioperative_anxiety"
    assert by_type["duration"]["value"] == 30.0


def test_get_preferences_default_contract() -> None:
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/preferences")
    assert resp.status_code == 200
    assert resp.json() == {"user_id": "test", "preferences": {}}


def test_set_preferences_round_trip_and_merge() -> None:
    client = _fresh_client()
    first = client.post("/api/v1/personalization/preferences", json={"soundscape": "forest"})
    assert first.status_code == 200
    assert first.json() == {"user_id": "test", "preferences": {"soundscape": "forest"}}

    # A second POST merges: existing keys survive, new ones land.
    second = client.post("/api/v1/personalization/preferences", json={"volume": 0.5})
    assert second.status_code == 200
    assert second.json()["preferences"] == {"soundscape": "forest", "volume": 0.5}
    assert client.get("/api/v1/personalization/preferences").json()["preferences"] == {
        "soundscape": "forest",
        "volume": 0.5,
    }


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


def test_validate_reflects_stored_contraindication_flags() -> None:
    # The stored flags drive the validation: both contraindications saved →
    # both warnings; flags cleared → clean again.
    client = _fresh_client()
    client.patch(
        "/api/v1/personalization/profile",
        json={"has_epilepsy": True, "has_pacemaker": True},
    )
    resp = client.get("/api/v1/personalization/validate")
    assert resp.status_code == 200
    val = resp.json()
    assert val["valid"] is False
    assert val["user_id"] == "test"
    assert val["warnings"] == [
        "Photosensitive epilepsy — avoid visual entrainment",
        "Pacemaker — avoid low-frequency protocols",
    ]

    client.patch(
        "/api/v1/personalization/profile",
        json={"has_epilepsy": False, "has_pacemaker": False},
    )
    assert client.get("/api/v1/personalization/validate").json() == {
        "valid": True,
        "warnings": [],
        "user_id": "test",
    }


def test_validate_single_flag_yields_single_warning() -> None:
    # Each flag contributes its own warning independently.
    client = _fresh_client()
    client.patch("/api/v1/personalization/profile", json={"has_epilepsy": True})
    val = client.get("/api/v1/personalization/validate").json()
    assert val["valid"] is False
    assert val["warnings"] == ["Photosensitive epilepsy — avoid visual entrainment"]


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


@pytest.mark.parametrize(
    "body",
    [
        '{"carrier_hz": 300, "beat_hz": -5}',
        '{"carrier_hz": -300, "beat_hz": 10}',
        '{"carrier_hz": 300, "beat_hz": NaN}',
        '{"carrier_hz": Infinity, "beat_hz": 10}',
    ],
)
def test_validate_refuses_negative_and_non_finite_frequencies(body: str) -> None:
    """A negative or non-finite frequency is a 422, never a ``valid`` verdict."""
    resp = _fresh_client().post(
        "/api/v1/personalization/validate",
        content=body,
        headers={"content-type": "application/json"},
    )
    assert resp.status_code == 422


def test_validate_reports_a_zero_beat_as_a_pure_carrier() -> None:
    """A 0 Hz beat is accepted as input but is not a valid beat setting."""
    resp = _fresh_client().post(
        "/api/v1/personalization/validate", json={"carrier_hz": 300.0, "beat_hz": 0.0}
    )
    assert resp.status_code == 200
    assert resp.json() == {
        "valid": False,
        "warnings": ["Beat 0.0 Hz below the 0.1 Hz minimum: a pure carrier with no beat"],
    }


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
    assert elapsed < perf_budget(3.0), f"questionnaire routes took {elapsed:.2f}s"
