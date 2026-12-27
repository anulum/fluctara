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

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.request_cost_support import request_cost
from tests.unit._perf_budget import perf_budget

_test_token = create_token("test", _AUTH_SECRET)

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    """Open a real transaction against the isolated SQLite schema for each request."""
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
    """Sign requests as the account whose committed profile is under test."""
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_test_token}"
    return c


@pytest.fixture
def questionnaire_client(grant_biometrics: Callable[[str], None]) -> TestClient:
    """Use the isolated ORM with the same signed-in subject as the consent record."""
    grant_biometrics("test")
    return _fresh_client()


def test_personalize_default() -> None:
    """Check the default beat and phase count for relaxation."""
    client = _fresh_client()
    resp = client.post("/api/v1/personalization/personalize", json={"intent": "relaxation"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["beat_hz"] == 10.0
    assert len(data["phases"]) == 3


def test_personalize_with_profile(grant_biometrics: Callable[[str], None]) -> None:
    """Verify that sleep parameters reflect both the supplied IAF and dosha."""
    grant_biometrics("test")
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
    """Propagate the zero intensity cap to every phase when both flags are present."""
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
    """Include the sleep preset in the complete research catalogue."""
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/research-presets")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 10
    assert "sleep_induction" in data


def test_research_preset_by_id_found_matches_catalogue() -> None:
    """Return the same sleep preset through both catalogue routes."""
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
    """Reject missing and incorrectly cased preset IDs with a structured error."""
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
    """Read the starter profile before the first write."""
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
    """Compare the patch result with the subsequent committed profile."""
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
    """Keep account ownership bound to the signed bearer token."""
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
    """Expose preferences supplied by a profile patch through the preferences route."""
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
    """Reject profile values outside the builder's supported ranges."""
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
    """Offer the starter protocol only before a profile exists."""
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


def test_recommend_derives_from_stored_profile(grant_biometrics: Callable[[str], None]) -> None:
    """Check sleep timing, IAF scaling and the source of each recommendation."""
    grant_biometrics("test")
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
    """Retain an unrecognised intent without attributing it to a research preset."""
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
    """Check that the stored pacemaker flag caps intensity and explains why."""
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
    """Derive recommendations when optional profile fields were explicitly cleared."""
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
    """Read the empty preferences of a new account."""
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/preferences")
    assert resp.status_code == 200
    assert resp.json() == {"user_id": "test", "preferences": {}}


def test_set_preferences_round_trip_and_merge() -> None:
    """Keep unrelated preferences across successive writes."""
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
    """Pin the public condition identifiers and critical severity."""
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
    """Return no stored warnings before any flags have been supplied."""
    # With no stored profile the validation is vacuously safe.
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/validate")
    assert resp.status_code == 200
    assert resp.json() == {"valid": True, "warnings": [], "user_id": "test"}


def test_validate_reflects_stored_contraindication_flags() -> None:
    """Show both saved warnings in order and remove them after an explicit reset."""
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
    """Report the epilepsy flag independently of the pacemaker flag."""
    # Each flag contributes its own warning independently.
    client = _fresh_client()
    client.patch("/api/v1/personalization/profile", json={"has_epilepsy": True})
    val = client.get("/api/v1/personalization/validate").json()
    assert val["valid"] is False
    assert val["warnings"] == ["Photosensitive epilepsy — avoid visual entrainment"]


def test_validate_params() -> None:
    """Accept the supported carrier and beat pair without errors."""
    client = _fresh_client()
    resp = client.post(
        "/api/v1/personalization/validate", json={"carrier_hz": 300.0, "beat_hz": 10.0}
    )
    assert resp.status_code == 200
    assert resp.json()["valid"] is True


def test_validate_invalid_params() -> None:
    """Return validation warnings for an unsupported carrier and beat pair."""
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
    """Preserve the research identifier for an active seizure disorder."""
    client = _fresh_client()
    resp = client.post(
        "/api/v1/personalization/contraindications",
        json={"conditions": {"active_seizure_disorder": True}},
    )
    assert resp.status_code == 200
    assert resp.json()["safe"] is False


def test_questionnaire_templates() -> None:
    """List both questionnaire templates before any responses exist."""
    client = _fresh_client()
    resp = client.get("/api/v1/personalization/questionnaires")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2


def test_questionnaire_by_id_found() -> None:
    """Resolve a listed template and compare its questions with the summary count."""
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
    """Return a structured missing-template error for unknown and mis-cased IDs."""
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


def test_session_responses_unknown_session_is_empty_not_404(
    questionnaire_client: TestClient,
) -> None:
    """An unknown session returns an empty list without disclosing its existence."""
    client = questionnaire_client
    resp = client.get("/api/v1/personalization/questionnaires/responses/no-such-session")
    assert resp.status_code == 200
    assert resp.json() == []


def test_questionnaire_submit_and_retrieve(questionnaire_client: TestClient) -> None:
    """A consenting caller can persist a baseline through the submit alias."""
    client = questionnaire_client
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


def test_questionnaire_responses_roundtrip_and_filtering(questionnaire_client: TestClient) -> None:
    """A committed response is returned under the account that sent it."""
    client = questionnaire_client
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
    questionnaire_client: TestClient,
) -> None:
    """Recommendations adapt to the last committed questionnaire."""
    client = questionnaire_client
    empty = client.get("/api/v1/personalization/questionnaires/responses")
    assert empty.status_code == 200
    assert empty.json()["count"] == 0

    battery = client.get("/api/v1/personalization/questionnaires/recommended-battery")
    assert battery.status_code == 200
    body = battery.json()
    assert body["response_count"] == 0
    assert [item["id"] for item in body["battery"]] == ["pre_session_v1", "post_session_v1"]

    posted = client.post(
        "/api/v1/personalization/questionnaires/responses",
        json={
            "template_id": "pre_session_v1",
            "responses": {"mood_baseline": 8},
        },
    )

    assert posted.status_code == 200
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
    """Refuse a zero page size before reading questionnaire history."""
    client = _fresh_client()
    resp = client.get(
        "/api/v1/personalization/questionnaires/responses",
        params={"limit": 0},
    )
    assert resp.status_code == 422


def test_questionnaire_responses_finish_within_budget(questionnaire_client: TestClient) -> None:
    """Both authorised reads must succeed within the combined budget."""
    client = questionnaire_client
    with request_cost() as cost:
        history = client.get("/api/v1/personalization/questionnaires/responses")
        battery = client.get("/api/v1/personalization/questionnaires/recommended-battery")
    assert history.status_code == battery.status_code == 200
    assert history.json() == {"count": 0, "responses": []}
    assert battery.json()["response_count"] == 0
    assert cost.waited_for == []
    assert cost.processor_seconds < perf_budget(3.0), (
        f"questionnaire routes used {cost.processor_seconds:.2f}s"
    )


_BASE = "/api/v1/personalization"


@pytest.mark.parametrize(
    ("condition", "field", "keyword", "safe"),
    [
        ("epilepsy", "has_epilepsy", "epilepsy", False),
        ("pacemaker", "has_pacemaker", "pacemaker", False),
        ("heart_condition", "has_heart_condition", "heart", False),
        ("pregnancy", "is_pregnant", "pregnancy", True),
        ("psychiatric", "has_psychiatric_condition", "psychiatric", True),
    ],
)
def test_catalogue_screen_and_saved_review(
    condition: str, field: str, keyword: str, safe: bool
) -> None:
    """Follow each published flag through screening, storage, review and clearing."""
    client = _fresh_client()
    endpoint = f"{_BASE}/contraindications"
    catalogue = client.get(endpoint).json()
    item = next(entry for entry in catalogue if entry["id"] == condition)
    result = client.post(endpoint, json={"conditions": {item["id"]: True}})
    assert result.status_code == 200
    screen = result.json()
    assert screen["safe"] is safe
    assert len(screen["warnings"]) == 1
    assert keyword in screen["warnings"][0].lower()
    assert client.post(endpoint, json={"conditions": {condition: False}}).json() == {
        "safe": True,
        "warnings": [],
    }
    assert client.patch(f"{_BASE}/profile", json={field: True}).status_code == 200
    reader = _fresh_client()
    validation = reader.get(f"{_BASE}/validate").json()
    assert validation["valid"] is False
    assert keyword in validation["warnings"][0].lower()
    items = reader.get(f"{_BASE}/recommend").json()["recommendations"]
    review = next(item for item in items if item["type"] == "safety")
    assert keyword in review["reason"].lower()
    assert reader.patch(f"{_BASE}/profile", json={field: False}).status_code == 200
    assert client.get(f"{_BASE}/validate").json()["warnings"] == []
    assert all(
        r["type"] != "safety" for r in client.get(f"{_BASE}/recommend").json()["recommendations"]
    )


@pytest.mark.parametrize(
    "alias,canonical", [("pacemaker", "cardiac_pacemaker"), ("psychiatric", "psychiatric_disorder")]
)
def test_aliases_cannot_clear_a_positive_flag(alias: str, canonical: str) -> None:
    """Merge both spellings independently of order without duplicate warnings."""
    client = _fresh_client()
    endpoint = f"{_BASE}/contraindications"
    expected = client.post(endpoint, json={"conditions": {canonical: True}}).json()
    assert len(expected["warnings"]) == 1
    for flags in (
        {alias: True, canonical: False},
        {canonical: True, alias: False},
        {canonical: True, alias: True},
    ):
        assert client.post(endpoint, json={"conditions": flags}).json() == expected


@pytest.mark.parametrize(
    "flags",
    [
        {"pace_maker": True},
        {"pacemaker": False, "other": True},
        {"epilepsy": "false"},
        {"pregnancy": 1},
        {"heart_condition": None},
    ],
)
def test_reject_unrecognised_screening_input(flags: dict[str, object]) -> None:
    """Never report a clean screen for unsupported keys or coerced booleans."""
    response = _fresh_client().post(f"{_BASE}/contraindications", json={"conditions": flags})
    assert response.status_code == 422
    assert "safe" not in response.json()


@pytest.mark.parametrize("value", [0, "off"])
def test_invalid_flag_cannot_clear_profile(value: object) -> None:
    """Reject ambiguous switches on both routes and retain the committed flag."""
    client = _fresh_client()
    profile = f"{_BASE}/profile"
    assert client.patch(profile, json={"has_pacemaker": True}).status_code == 200
    bad = {"has_pacemaker": value}
    assert client.patch(profile, json=bad).status_code == 422
    assert client.post(f"{_BASE}/personalize", json=bad).status_code == 422
    assert _fresh_client().get(profile).json()["has_pacemaker"] is True


def test_combined_flags_retain_screen_order_and_review() -> None:
    """Distinguish simultaneous warnings and keep the first absolute rule."""
    client = _fresh_client()
    endpoint = f"{_BASE}/contraindications"
    flags = {"pregnancy": True, "psychiatric": True, "heart_condition": True}
    result = client.post(endpoint, json={"conditions": flags}).json()
    assert result["safe"] is False
    first, second, third = result["warnings"]
    assert first.endswith("(psychiatric_disorder)")
    assert second.endswith("(pregnancy)")
    assert "Heart condition" in third
    flags.update(pacemaker=True, active_seizure_disorder=True)
    blocked = client.post(endpoint, json={"conditions": flags}).json()
    assert blocked["safe"] is False
    absolute, review = blocked["warnings"]
    assert absolute.startswith("ABSOLUTE") and absolute.endswith("(active_seizure_disorder)")
    assert review == third
    extra = client.post(endpoint, json={"conditions": {}, "pacemaker": True})
    assert extra.status_code == 422
