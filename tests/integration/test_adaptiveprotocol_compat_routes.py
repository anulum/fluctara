# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adaptive Protocol Compat Routes Tests
"""Integration tests for the /api/v2/phase14/adaptive/* standalone-compat routes.

Exercise the adaptive protocol family served by
``fluctara.api.v1.adaptiveprotocolcompat`` end to end: profile retrieval,
session recording with the modality EMA, insights, protocol optimisation,
modality recommendation, custom generation, and profile export/import. Identity
comes from the bearer token on every route including import, so a body/path
user_id cannot target another account — the whole flow stays scoped to the
token user.

The service state is durable (``intelligence_adaptive`` store), so the module
runs against its own in-memory database with the module singleton reset per
test — the fresh-profile assertions would otherwise read a previous run's rows.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import fluctara.intelligence.adaptive_compat as adaptive_compat
from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    """Yield a session on the module's in-memory database."""
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh() -> Iterator[None]:
    """Recreate the schema and reset the service singleton around each test."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    adaptive_compat._service = None
    yield
    adaptive_compat._service = None


@pytest.fixture
def client() -> TestClient:
    """Return a client authenticated as ``test_user``."""
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


def test_adaptive_profile_record_and_optimize_flow(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Profile, three recorded sessions, insights, optimisation and recommendations."""
    grant_biometrics("test_user")
    profile = client.get("/api/v2/phase14/adaptive/profile/adaptive_user")
    assert profile.status_code == 200
    assert profile.json()["profile"]["response_pattern"] == "multimodal"
    assert profile.json()["profile"]["sessions_analyzed"] == 0

    for index in range(3):
        recorded = client.post(
            "/api/v2/phase14/adaptive/record-session",
            json={
                "session_id": f"adaptive-session-{index}",
                "user_id": "adaptive_user",
                "protocol_name": "deep_relaxation",
                "duration_seconds": 900 + index * 60,
                "phases_completed": 4,
                "total_phases": 4,
                "peak_entrainment": 74 + index * 4,
                "average_entrainment": 62 + index * 5,
                "final_entrainment": 58 + index * 4,
                "peak_coherence": 0.71 + index * 0.05,
                "average_coherence": 0.58 + index * 0.04,
                "modality_scores": {
                    "audio_binaural": 0.82,
                    "haptic_apollo": 0.76,
                    "visual_geometric": 0.61,
                },
                "user_rating": 0.8,
                "user_comfort": 0.74,
                "parameters": {
                    "intensity": 0.58 + index * 0.05,
                    "ramp_duration": 34 + index * 4,
                    "frequency_offset": 0.05 * index,
                    "adaptation_rate": 0.12,
                    "phase_duration_multiplier": 1.05 + index * 0.08,
                    "alpha_peak": 10.2,
                },
            },
        )
        assert recorded.status_code == 200
        assert recorded.json()["success"] is True

    insights = client.get("/api/v2/phase14/adaptive/insights/adaptive_user")
    assert insights.status_code == 200
    insights_data = insights.json()
    assert insights_data["sessions_completed"] == 3
    assert insights_data["best_modality"] == "audio_binaural"

    optimize = client.post(
        "/api/v2/phase14/adaptive/optimize",
        json={
            "user_id": "adaptive_user",
            "protocol_name": "deep_relaxation",
            "goal": "deep_state",
        },
    )
    assert optimize.status_code == 200
    optimize_data = optimize.json()
    assert optimize_data["base_protocol"] == "deep_relaxation"
    assert "intensity" in optimize_data["optimized_parameters"]
    assert "ramp_duration" in optimize_data["optimized_parameters"]
    assert optimize_data["confidence"] >= 0.0
    assert optimize_data["rationale"]

    recommendations = client.get(
        "/api/v2/phase14/adaptive/recommend/adaptive_user",
        params={"target_state": "theta", "max_modalities": 3},
    )
    assert recommendations.status_code == 200
    recommendation_items = recommendations.json()["recommendations"]
    assert 1 <= len(recommendation_items) <= 3
    assert "modality" in recommendation_items[0]


def test_adaptive_generate_export_and_import_flow(client: TestClient) -> None:
    """Generation, export, edited import and the imported profile."""
    # Identity comes from the bearer token; a body/path user_id cannot target
    # another account, so the whole flow stays scoped to the token user.
    generated = client.post(
        "/api/v2/phase14/adaptive/generate",
        json={
            "user_id": "adaptive_user",
            "target_state": "theta",
            "duration_minutes": 20,
            "goal": "deep_state",
        },
    )
    assert generated.status_code == 200
    generated_data = generated.json()
    assert generated_data["user_id"] == "test_user"
    assert generated_data["phases"]
    assert generated_data["adaptation_strategy"] == "pid"

    exported = client.get("/api/v2/phase14/adaptive/export/ignored")
    assert exported.status_code == 200
    export_data = exported.json()
    assert export_data["profile"]["user_id"] == "test_user"
    assert export_data["session_count"] >= 0

    edited = export_data
    edited["profile"] = dict(export_data["profile"])
    edited["profile"]["intensity_preference"] = 0.77

    imported = client.post("/api/v2/phase14/adaptive/import", json=edited)
    assert imported.status_code == 200
    assert imported.json()["success"] is True

    profile = client.get("/api/v2/phase14/adaptive/profile/ignored")
    assert profile.status_code == 200
    assert profile.json()["profile"]["intensity_preference"] == 0.77


_SESSION: dict[str, Any] = {
    "session_id": "s1",
    "protocol_name": "alpha_reset",
    "duration_seconds": 900,
    "phases_completed": 3,
    "total_phases": 3,
    "peak_entrainment": 0.9,
    "average_entrainment": 0.7,
    "final_entrainment": 0.8,
    "peak_coherence": 0.6,
    "average_coherence": 0.5,
    "modality_scores": {"audio_binaural": 0.8},
}


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("optimize", {"protocol_name": "alpha_reset", "goal": "maximize_everything"}),
        ("generate", {"target_state": "alpha", "duration_minutes": 20, "goal": "fastest"}),
        ("generate", {"target_state": "alpha", "duration_minutes": 1441}),
        ("record-session", {**_SESSION, "peak_entrainment": 150}),
        ("record-session", {**_SESSION, "average_coherence": -0.1}),
        ("record-session", {**_SESSION, "modality_scores": {"audio_binaural": 101}}),
        ("record-session", {**_SESSION, "user_comfort": 120}),
        ("record-session", {**_SESSION, "parameters": {"intensity": 5}}),
        ("record-session", {**_SESSION, "parameters": {"ramp_duration": "slow"}}),
        ("record-session", {**_SESSION, "parameters": {"alpha_peak": 30}}),
        ("import", {"profile": {"response_pattern": "telepathic"}}),
        ("import", {"profile": {"created_at": "yesterday"}}),
        ("import", {"profile": {"modality_effectiveness": {"audio_binaural": 2}}}),
        ("import", {"profile": {"individual_alpha_freq": 40}}),
        ("import", {"profile": "not a profile"}),
    ],
)
def test_invalid_values_are_refused_before_the_service(
    client: TestClient, path: str, body: dict[str, Any]
) -> None:
    """Unknown goals, out-of-range scores and parameters, and malformed imports are 422."""
    response = client.post(f"/api/v2/phase14/adaptive/{path}", json=body)
    assert response.status_code == 422, (path, body, response.text)


def test_recommendation_count_is_bounded_by_the_modality_catalogue(client: TestClient) -> None:
    """Between one and all eleven modalities can be requested."""
    base = "/api/v2/phase14/adaptive/recommend/ignored"
    assert client.get(base, params={"max_modalities": 0}).status_code == 422
    assert client.get(base, params={"max_modalities": 12}).status_code == 422
    assert len(client.get(base, params={"max_modalities": 11}).json()["recommendations"]) == 11


def test_session_parameters_keep_unknown_keys_and_insights_report_percentages(
    client: TestClient,
) -> None:
    """Unknown parameter keys are stored as sent; ratio sessions give percentage insights."""
    body = {**_SESSION, "parameters": {"intensity": 0.6, "theme_index": 6}}
    assert client.post("/api/v2/phase14/adaptive/record-session", json=body).status_code == 200
    service = adaptive_compat.get_adaptive_service()
    assert service.last_replay_entry("test_user")[0].parameters == {
        "intensity": 0.6,
        "theme_index": 6,
    }
    insights = client.get("/api/v2/phase14/adaptive/insights/ignored").json()
    assert insights["average_entrainment"] == 70.0
    assert insights["best_session"]["score"] == 70.0


def test_import_without_a_profile_changes_nothing(client: TestClient) -> None:
    """An empty document or empty profile is not an import."""
    bodies: list[dict[str, Any]] = [{}, {"profile": None}, {"profile": {}}]
    for body in bodies:
        response = client.post("/api/v2/phase14/adaptive/import", json=body)
        assert response.status_code == 200 and response.json() == {"success": False}
