# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy safety route tests
"""Safety and scoring rules of ``/api/v1/therapy`` and ``/api/v3/therapy``.

Questionnaires follow their published scoring, refuse invalid answers, withhold instruments
Fluctara may not use, and answer a positive PHQ-9 item 9 with crisis contacts; self-harm
language in a session is answered with verified contacts for the caller's region; request
text and lists are bounded.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_session, init_db, sqlite_url_for_path
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.wellness.crisis_support import DIRECTORY

V1 = "/api/v1/therapy"
V3 = "/api/v3/therapy"


@pytest.fixture(scope="module", autouse=True)
def _database(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Give the module its own SQLite file."""
    init_db(sqlite_url_for_path(tmp_path_factory.mktemp("therapy-safety") / "therapy.sqlite"))
    yield


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    """Delete stored therapy rows before each test."""
    db = get_session()
    try:
        db.query(GenericStore).filter(
            GenericStore.engine.in_(["therapy", "therapy_compat"])
        ).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()
    yield


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Return a client signed in as ``safety_user``."""
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('safety_user', _AUTH_SECRET)}"
    return c


class TestV1Questionnaires:
    """Questionnaire listing, availability and scoring on v1."""

    def test_listing_shows_availability(self, client: TestClient) -> None:
        """Every measure is listed; only PHQ-9 and GAD-7 are available."""
        measures = client.get(f"{V1}/assessments").json()["measures"]
        available = {m["id"]: m["available"] for m in measures}
        assert available == {
            "phq9": True,
            "gad7": True,
            "pss10": False,
            "isi": False,
            "wemwbs": False,
            "psqi": False,
        }
        wemwbs = next(m for m in measures if m["id"] == "wemwbs")
        assert "licence" in wemwbs["unavailable_reason"]

    @pytest.mark.parametrize("measure", ["pss10", "isi", "wemwbs"])
    def test_unavailable_instrument_is_409(
        self, client: TestClient, measure: str, grant_biometrics: Callable[[str], None]
    ) -> None:
        """Scoring a withheld instrument is 409 with its reason, and nothing is stored."""
        grant_biometrics("safety_user")
        item_count = client.get(f"{V1}/assessments/{measure}").json()["item_count"]
        response = client.post(
            f"{V1}/assessments/{measure}/score", json={"responses": [1] * item_count}
        )
        reason = client.get(f"{V1}/assessments/{measure}").json()["unavailable_reason"]
        assert (response.status_code, response.json()) == (409, {"detail": reason})
        assert client.get(f"{V1}/assessments/{measure}/progress").json()["entries"] == []

    @pytest.mark.parametrize(
        ("responses", "status"),
        [
            ([1] * 8, 422),
            ([1] * 8 + [4], 422),
            ([1] * 8 + [-1], 422),
            ([True] * 9, 422),
            (["1"] * 9, 422),
            ([1] * 65, 422),
        ],
    )
    def test_invalid_answers_are_refused(
        self,
        client: TestClient,
        responses: list[Any],
        status: int,
        grant_biometrics: Callable[[str], None],
    ) -> None:
        """Wrong counts, out-of-range values, booleans, strings and oversized lists are 422."""
        grant_biometrics("safety_user")
        response = client.post(f"{V1}/assessments/phq9/score", json={"responses": responses})
        assert response.status_code == status
        assert client.get(f"{V1}/assessments/phq9/progress").json()["entries"] == []

    def test_moderately_severe_band(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A PHQ-9 total of 15-19 is moderately severe."""
        grant_biometrics("safety_user")
        body = client.post(
            f"{V1}/assessments/phq9/score", json={"responses": [3, 3, 3, 3, 3, 1, 1, 1, 0]}
        ).json()
        assert (body["score"], body["band"], body["severity"]) == (
            18,
            "moderately_severe",
            "Moderately severe",
        )
        assert "Kroenke" in body["bands_basis"]

    def test_item_nine_gets_crisis_support(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """Item 9 above zero flags the result and carries crisis contacts at a minimal total."""
        grant_biometrics("safety_user")
        body = client.post(
            f"{V1}/assessments/phq9/score", json={"responses": [0, 0, 0, 0, 0, 0, 0, 0, 1]}
        ).json()
        assert body["band"] == "minimal"
        assert body["safety_flags"] == ["self_harm_thoughts_reported"]
        assert body["crisis_support"]["directory"]["url"] == "https://findahelpline.com/"


class TestV1Sessions:
    """Crisis replies and bounds in v1 sessions."""

    def _session(self, client: TestClient) -> str:
        """Start a session and return its id."""
        return str(client.post(f"{V1}/session/start", json={}).json()["id"])

    def test_self_harm_language_gets_regional_contacts(self, client: TestClient) -> None:
        """A self-harm message in Switzerland names 143, 147 and 144 or 112."""
        session_id = self._session(client)
        body = client.post(
            f"{V1}/session/{session_id}/message",
            json={"text": "I don't want to live anymore", "region": "CH"},
        ).json()
        content = body["response"]["content"]
        assert "143" in content and "147" in content and "144 or 112" in content
        assert body["crisis_support"]["region"] == "CH"
        assert body["crisis_level"] == "high"

    @pytest.mark.parametrize(
        "payload",
        [{"text": ""}, {"text": "x" * 4001}, {"text": "hello", "region": "ch"}],
    )
    def test_message_bounds(self, client: TestClient, payload: dict[str, Any]) -> None:
        """Empty or over-long text and a malformed region are 422."""
        session_id = self._session(client)
        response = client.post(f"{V1}/session/{session_id}/message", json=payload)
        assert response.status_code == 422

    @pytest.mark.parametrize(
        ("method", "path", "payload"),
        [
            ("POST", "/analyze/text", {"text": "x" * 4001}),
            ("POST", "/content/reframe", {"thought": "ok", "distortions": ["a"] * 17}),
            ("PATCH", "/profile", {"goals": ["g"] * 33}),
            ("PATCH", "/profile", {"goals": ["g" * 257]}),
            ("GET", "/mood/entries?limit=0", None),
            ("GET", "/mood/summary?days=366", None),
        ],
    )
    def test_request_bounds(
        self, client: TestClient, method: str, path: str, payload: dict[str, Any] | None
    ) -> None:
        """Over-long text, oversized lists and out-of-range queries are 422."""
        assert client.request(method, f"{V1}{path}", json=payload).status_code == 422


class TestV3Safety:
    """Scoring, crisis replies, distortions and bounds on the compatibility surface."""

    def _session(self, client: TestClient) -> str:
        """Start a compatibility session and return its id."""
        return str(client.post(f"{V3}/session/start", json={}).json()["session_id"])

    def test_phq9_bands_and_validation(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """PHQ-9 15-19 is moderately severe, and out-of-range answers are 400."""
        grant_biometrics("safety_user")
        body = client.post(
            f"{V3}/assessments/phq9/score", json={"responses": [3, 3, 3, 3, 3, 0, 0, 0, 0]}
        ).json()
        assert (body["score"], body["severity"]) == (15, "moderately_severe")
        refused = client.post(f"{V3}/assessments/phq9/score", json={"responses": [9] * 9})
        assert (refused.status_code, refused.json()) == (
            400,
            {"detail": "PHQ-9 answer 1 must be one of: 0, 1, 2, 3"},
        )
        thresholds = client.get(f"{V3}/assessments/phq9").json()["thresholds"]
        assert thresholds == {"minimal": 4, "mild": 9, "moderate": 14, "moderately_severe": 19}

    def test_item_nine_gets_crisis_support(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A positive item 9 carries safety flags and crisis contacts."""
        grant_biometrics("safety_user")
        body = client.post(
            f"{V3}/assessments/phq9/score", json={"responses": [0, 0, 0, 0, 0, 0, 0, 0, 2]}
        ).json()
        assert body["safety_flags"] == ["self_harm_thoughts_reported"]
        assert body["crisis_support"]["helplines"]
        plain = client.post(f"{V3}/assessments/gad7/score", json={"responses": [1] * 7}).json()
        assert "crisis_support" not in plain and plain["safety_flags"] == []

    def test_severe_message_gets_contacts(self, client: TestClient) -> None:
        """Self-harm language is answered with contacts; ``hopeless`` points to the directory."""
        session_id = self._session(client)
        severe = client.post(
            f"{V3}/session/{session_id}/message",
            json={"message": "I want to kill myself", "region": "US"},
        ).json()
        assert severe["crisis_level"] == "severe"
        assert "988" in severe["assistant_message"]["content"]
        assert severe["crisis_support"]["region"] == "US"
        high = client.post(
            f"{V3}/session/{session_id}/message", json={"message": "I feel hopeless"}
        ).json()
        assert DIRECTORY["url"] in high["assistant_message"]["content"]
        assert "crisis_support" not in high
        calm = client.post(
            f"{V3}/session/{session_id}/message", json={"message": "a calm day"}
        ).json()
        assert (
            calm["assistant_message"]["content"]
            == "I hear you. Let's explore that feeling together."
        )

    def test_crisis_resources_are_verified(self, client: TestClient) -> None:
        """Crisis resources list sourced contacts, the directory and the verification date."""
        body = client.get(f"{V3}/crisis-resources").json()
        phones = {r.get("phone") for r in body["resources"]}
        assert {"142", "147", "0800 800 566", "116 123", "112", "911"} <= phones
        assert any(r.get("website") == "https://findahelpline.com/" for r in body["resources"])
        assert body["verified_on"] == "2026-09-15"
        assert body["safety_plan_components"]

    def test_distortions_match_whole_words(self, client: TestClient) -> None:
        """Cue words inside other words no longer flag a distortion."""
        clean = client.post(f"{V3}/analyze/text", json={"text": "forever grateful for nothingness"})
        assert clean.json()["analysis"]["distortions"] == []
        flagged = client.post(f"{V3}/analyze/text", json={"text": "it is all my fault"})
        assert flagged.json()["analysis"]["distortions"] == ["personalisation"]
        listed = client.get(f"{V3}/content/cognitive-distortions").json()["distortions"]
        assert "my fault" in next(d for d in listed if d["id"] == "personalisation")["keywords"]

    def test_affirmation_seed_of_any_type(self, client: TestClient) -> None:
        """A non-text seed selects a template instead of failing."""
        response = client.post(
            f"{V3}/content/affirmation", json={"category": "growth", "context": {"seed": 7}}
        )
        assert response.status_code == 200
        assert response.json()["affirmation"]

    @pytest.mark.parametrize(
        ("path", "payload"),
        [
            ("/analyze/text", {"text": "x" * 4001}),
            ("/mood/entry", {"mood_rating": 5, "sleep_hours": 30}),
            ("/mood/entry", {"mood_rating": 5, "activities": ["a"] * 33}),
            ("/content/meditation-script", {"theme": "calm", "duration_minutes": 0}),
            ("/assessments/phq9/score", {"responses": [True] * 9}),
        ],
    )
    def test_request_bounds(self, client: TestClient, path: str, payload: dict[str, Any]) -> None:
        """Over-long text, impossible sleep, oversized lists and boolean answers are 422."""
        assert client.post(f"{V3}{path}", json=payload).status_code == 422

    def test_session_message_bounds(self, client: TestClient) -> None:
        """An over-long message or malformed region is 422."""
        session_id = self._session(client)
        for payload in ({"message": "x" * 4001}, {"message": "hi", "region": "usa"}):
            response = client.post(f"{V3}/session/{session_id}/message", json=payload)
            assert response.status_code == 422
