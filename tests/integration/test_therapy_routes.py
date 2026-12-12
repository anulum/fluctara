# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy Route Contract Tests
"""Route-level contract for the AI therapy suite at ``/api/v1/therapy``.

Real end-to-end tests against ``create_app()`` — no mocks, no fakes; every
value is pinned from the real in-memory :class:`TherapySuite`. This surface
covers the stateless and per-user functional routes: emotional text analysis,
intervention recommendation, the exercise catalogue (list / categories /
by-id), generated content (affirmation, journaling, meditation, cognitive
reframe), the outcome-assessment catalogue (list / by-id / score / progress),
the therapy profile (read + patch), mood logging (entry / entries / summary),
the framework listing and the crisis-resource directory.

The session-ownership boundary (``/session/*`` two-token BOLA) is pinned in
``test_therapy_session_authz.py``; the by-id catalogue success reads are also
pinned in ``test_therapy_catalogue_reads.py`` — this file completes the module
to full branch coverage.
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


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Return an unauthenticated client on the module database."""
    return TestClient(_app)


@pytest.fixture(autouse=True)
def _reset_engine() -> Iterator[None]:
    # A fresh schema per test so profiles/scores/moods do not leak.
    """Recreate the schema so profiles, results and moods do not leak between tests."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _auth(uid: str) -> dict[str, str]:
    """Return the Authorization header of ``uid``."""
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


class TestTextAnalysis:
    """Word-list text analysis."""

    def test_stressed_text_is_classified_without_crisis(self, client: TestClient) -> None:
        """Stressed text is not a crisis."""
        r = client.post(
            "/api/v1/therapy/analyze/text", json={"text": "I feel anxious"}, headers=_auth("alice")
        )
        assert r.status_code == 200
        body = r.json()
        assert set(body) == {
            "valence",
            "arousal",
            "dominant_emotion",
            "distortions",
            "crisis_indicated",
        }
        assert body["dominant_emotion"] == "stressed"
        assert body["crisis_indicated"] is False

    def test_crisis_language_sets_crisis_flag(self, client: TestClient) -> None:
        """Self-harm language sets the crisis flag."""
        r = client.post(
            "/api/v1/therapy/analyze/text",
            json={"text": "I want to end my life"},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        assert r.json()["crisis_indicated"] is True
        assert r.json()["dominant_emotion"] == "crisis"


class TestInterventionRecommendation:
    """Exercise recommendations."""

    def test_neutral_state_returns_all_framework_exercises(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A neutral state returns the framework's exercises."""
        grant_biometrics("alice")
        r = client.post(
            "/api/v1/therapy/interventions/recommend",
            json={"emotional_state": "neutral", "framework": "cbt"},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        exercises = r.json()["exercises"]
        assert len(exercises) == 3
        assert {e["framework"] for e in exercises} == {"cbt"}

    def test_low_state_narrows_to_regulation_categories(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A low state keeps only regulation exercises."""
        grant_biometrics("alice")
        r = client.post(
            "/api/v1/therapy/interventions/recommend",
            json={"emotional_state": "low", "framework": "cbt"},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        exercises = r.json()["exercises"]
        assert [e["category"] for e in exercises] == ["behavioral"]


class TestExerciseCatalogue:
    """Exercise library."""

    def test_full_catalogue_and_framework_filter(self, client: TestClient) -> None:
        """The library lists every exercise and filters by framework."""
        full = client.get("/api/v1/therapy/exercises", headers=_auth("alice"))
        assert full.status_code == 200
        assert len(full.json()["exercises"]) == 10

        dbt = client.get("/api/v1/therapy/exercises?framework=dbt", headers=_auth("alice"))
        assert dbt.status_code == 200
        assert {e["framework"] for e in dbt.json()["exercises"]} == {"dbt"}
        assert len(dbt.json()["exercises"]) == 2

    def test_categories_are_sorted_and_deduplicated(self, client: TestClient) -> None:
        """Categories are sorted and unique."""
        r = client.get("/api/v1/therapy/exercises/categories", headers=_auth("alice"))
        assert r.status_code == 200
        cats = r.json()["categories"]
        assert cats == sorted(cats)
        assert len(cats) == len(set(cats))
        assert "mindfulness" in cats

    def test_unknown_exercise_id_is_404(self, client: TestClient) -> None:
        """An unknown exercise is 404."""
        r = client.get("/api/v1/therapy/exercises/nope999", headers=_auth("alice"))
        assert r.status_code == 404


class TestContentGeneration:
    """Template content."""

    def test_affirmation_uses_requested_category(self, client: TestClient) -> None:
        """The affirmation comes from the requested category."""
        r = client.post(
            "/api/v1/therapy/content/affirmation",
            json={"category": "resilience"},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        body = r.json()
        assert body["category"] == "resilience"
        assert body["affirmation"]

    def test_journaling_prompt(self, client: TestClient) -> None:
        """A journaling prompt is returned."""
        r = client.post(
            "/api/v1/therapy/content/journaling",
            json={"category": "gratitude"},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        assert r.json()["category"] == "gratitude"
        assert r.json()["prompt"]

    def test_meditation_script_embeds_duration(self, client: TestClient) -> None:
        """The meditation script embeds the duration."""
        r = client.post(
            "/api/v1/therapy/content/meditation",
            json={"theme": "breath", "duration_minutes": 12},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        body = r.json()
        assert body["theme"] == "breath"
        assert body["duration_minutes"] == 12
        assert "12 minutes" in body["script"]

    def test_cognitive_reframe_maps_known_distortions(self, client: TestClient) -> None:
        """Known distortions get their reframe prompts."""
        r = client.post(
            "/api/v1/therapy/content/reframe",
            json={"thought": "One mistake ruins everything", "distortions": ["catastrophizing"]},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        body = r.json()
        assert body["original_thought"] == "One mistake ruins everything"
        assert body["distortions"] == ["catastrophizing"]
        assert any("realistic" in prompt for prompt in body["reframe_prompts"])

    def test_reframe_without_known_distortions_uses_fallback(self, client: TestClient) -> None:
        """Unknown distortions get the general prompt."""
        r = client.post(
            "/api/v1/therapy/content/reframe",
            json={"thought": "vague worry", "distortions": []},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        assert r.json()["reframe_prompts"] == [
            "What is an alternative, more balanced way to view this?"
        ]


class TestAssessmentCatalogue:
    """Questionnaire catalogue, scoring and progress."""

    def test_measure_listing(self, client: TestClient) -> None:
        """Every questionnaire is listed with its availability."""
        r = client.get("/api/v1/therapy/assessments", headers=_auth("alice"))
        assert r.status_code == 200
        ids = {m["id"] for m in r.json()["measures"]}
        assert {"phq9", "gad7", "pss10", "isi", "wemwbs"} <= ids

    def test_get_single_measure_success_and_missing(self, client: TestClient) -> None:
        """A definition is returned; an unknown id is 404."""
        ok = client.get("/api/v1/therapy/assessments/phq9", headers=_auth("alice"))
        assert ok.status_code == 200
        assert ok.json()["name"] == "PHQ-9"

        missing = client.get("/api/v1/therapy/assessments/nope", headers=_auth("alice"))
        assert missing.status_code == 404

    def test_score_assessment_success_and_missing(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A valid PHQ-9 is scored and stored; an unknown id is 404."""
        grant_biometrics("alice")
        ok = client.post(
            "/api/v1/therapy/assessments/phq9/score",
            json={"responses": [1, 1, 1, 1, 1, 1, 1, 1, 1]},
            headers=_auth("alice"),
        )
        assert ok.status_code == 200
        assert ok.json()["score"] == 9
        assert ok.json()["severity"] == "Mild"

        missing = client.post(
            "/api/v1/therapy/assessments/nope/score",
            json={"responses": [1]},
            headers=_auth("alice"),
        )
        assert missing.status_code == 404

    def test_progress_reports_trend_and_missing_measure_is_404(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """Progress reports a trend; an unknown id is 404."""
        grant_biometrics("alice")
        for _ in range(2):
            client.post(
                "/api/v1/therapy/assessments/phq9/score",
                json={"responses": [2, 2, 2, 2, 2, 2, 2, 2, 2]},
                headers=_auth("alice"),
            )
        progress = client.get("/api/v1/therapy/assessments/phq9/progress", headers=_auth("alice"))
        assert progress.status_code == 200
        assert progress.json()["trend"] == "stable"

        missing = client.get("/api/v1/therapy/assessments/nope/progress", headers=_auth("alice"))
        assert missing.status_code == 404


class TestProfile:
    """Therapy profile."""

    def test_read_default_profile(self, client: TestClient) -> None:
        """A new profile is empty."""
        r = client.get("/api/v1/therapy/profile", headers=_auth("carol"))
        assert r.status_code == 200
        assert r.json()["user_id"] == "carol"
        assert r.json()["preferred_framework"] == "cbt"

    def test_patch_updates_only_supplied_fields(self, client: TestClient) -> None:
        """Only supplied fields are replaced."""
        r = client.patch(
            "/api/v1/therapy/profile",
            json={"goals": ["reduce_anxiety"]},
            headers=_auth("carol"),
        )
        assert r.status_code == 200
        body = r.json()
        assert body["goals"] == ["reduce_anxiety"]
        # Unsupplied fields stay at their defaults — None values are filtered out.
        assert body["strengths"] == []


class TestMood:
    """Mood entries."""

    def test_log_and_read_back(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A logged entry is read back."""
        grant_biometrics("dave")
        entry = client.post(
            "/api/v1/therapy/mood/entry",
            json={"score": 6, "energy": 7, "anxiety": 3, "sleep_hours": 7.5},
            headers=_auth("dave"),
        )
        assert entry.status_code == 200
        assert entry.json()["score"] == 6
        assert "id" in entry.json()

        entries = client.get("/api/v1/therapy/mood/entries", headers=_auth("dave"))
        assert entries.status_code == 200
        assert len(entries.json()["entries"]) == 1

    def test_summary_aggregates_recent_entries(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """The summary averages recent entries."""
        grant_biometrics("erin")
        client.post(
            "/api/v1/therapy/mood/entry",
            json={"score": 4, "energy": 5, "anxiety": 6, "sleep_hours": 6.0},
            headers=_auth("erin"),
        )
        client.post(
            "/api/v1/therapy/mood/entry",
            json={"score": 8, "energy": 7, "anxiety": 2, "sleep_hours": 8.0},
            headers=_auth("erin"),
        )
        summary = client.get("/api/v1/therapy/mood/summary", headers=_auth("erin"))
        assert summary.status_code == 200
        body = summary.json()
        assert body["entries"] == 2
        assert body["avg_score"] == 6.0


class TestFrameworksAndCrisis:
    """Frameworks and crisis resources."""

    def test_framework_catalogue(self, client: TestClient) -> None:
        """Every framework is listed."""
        r = client.get("/api/v1/therapy/frameworks", headers=_auth("alice"))
        assert r.status_code == 200
        ids = {f["id"] for f in r.json()["frameworks"]}
        assert {"cbt", "act", "dbt", "mi", "mbct", "solution_focused"} == ids

    def test_crisis_resources_directory(self, client: TestClient) -> None:
        """Verified helplines, emergency numbers and the directory are listed."""
        r = client.get("/api/v1/therapy/crisis-resources", headers=_auth("alice"))
        assert r.status_code == 200
        body = r.json()
        assert {h["region"] for h in body["helplines"]} == {
            "AT",
            "CH",
            "DE",
            "GB",
            "IE",
            "SK",
            "US",
        }
        assert body["directory"]["url"] == "https://findahelpline.com/"
        assert all(h["source"].startswith("https://") for h in body["helplines"])
        slovakia = client.get(
            "/api/v1/therapy/crisis-resources", params={"region": "SK"}, headers=_auth("alice")
        ).json()
        assert [h["contact"] for h in slovakia["helplines"]] == ["0800 800 566"]
        assert [e["contact"] for e in slovakia["emergency"]] == ["112"]
        invalid = client.get(
            "/api/v1/therapy/crisis-resources", params={"region": "sk"}, headers=_auth("alice")
        )
        assert invalid.status_code == 422


class TestUnauthenticated:
    """Authentication."""

    def test_stateless_routes_require_a_token(self, client: TestClient) -> None:
        """Catalogue routes need a token too."""
        assert client.get("/api/v1/therapy/frameworks").status_code == 401
        assert client.post("/api/v1/therapy/analyze/text", json={"text": "hi"}).status_code == 401
