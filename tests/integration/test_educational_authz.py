# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Educational progress authorisation tests
"""Two-token authorisation tests for ``/api/v1/education/*``.

Learner progress is a per-account record keyed by the learner's id. These
tests prove, with two real bearer tokens, that:

* a completion is always recorded under the bearer-token subject — a
  request-supplied ``?user_id=`` cannot forge a completion into another
  account (the R38/R65 client-asserted-identity vector);
* the ``/progress/{user_id}`` and ``/next/{user_id}`` path aliases are
  vestigial — the caller's own progress (and inferred next lesson) is served
  regardless of the id in the path, so one learner cannot read another's
  completion history (the R66 by-id-no-owner vector);
* the shared lesson catalogue stays readable (non-personal reference content).

Reproduced first on HEAD with ``repro_r67.py``: a fresh ``bob`` read
``alice``'s completion_pct/entries via ``GET /progress/{alice}`` and forged a
completion into her account via ``complete?user_id=alice`` (her pct jumped).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import educational
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_ALL_LESSON_IDS = (
    "intro_brainwaves",
    "intro_entrainment",
    "evs_explained",
    "safety_guide",
    "iaf_personal",
)


@pytest.fixture
def as_user() -> Iterator[Callable[[str], TestClient]]:
    """A factory of authenticated clients sharing one fresh app + engine.

    The educational engine is a module-global singleton; resetting it either
    side of the test keeps progress state from leaking between tests.
    """
    educational._edu = None
    app = create_app()

    def _make(uid: str) -> TestClient:
        client = TestClient(app)
        client.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
        return client

    try:
        yield _make
    finally:
        educational._edu = None


class TestCompletionRecordsUnderTheToken:
    def test_query_user_id_cannot_forge_into_another_account(
        self, as_user: Callable[[str], TestClient]
    ) -> None:
        alice, bob = as_user("alice"), as_user("bob")
        # Alice completes one lesson under her own token.
        alice.post("/api/v1/education/lessons/safety_guide/complete")
        before = alice.get("/api/v1/education/progress").json()["completion_pct"]

        # Bob tries to forge a completion into alice's account via ?user_id=.
        forged = bob.post(
            "/api/v1/education/lessons/iaf_personal/complete",
            params={"user_id": "alice"},
        )
        assert forged.status_code == 200
        # The completion is recorded under bob, not the query id.
        assert forged.json()["user_id"] == "bob"

        # Alice's own record is untouched — no forgery landed.
        after = alice.get("/api/v1/education/progress").json()["completion_pct"]
        assert after == before

    def test_completion_is_recorded_under_the_caller(
        self, as_user: Callable[[str], TestClient]
    ) -> None:
        bob = as_user("bob")
        done = bob.post("/api/v1/education/lessons/intro_brainwaves/complete")
        assert done.status_code == 200
        body = done.json()
        assert body["user_id"] == "bob"
        assert body["completed"] is True
        assert body["lesson_id"] == "intro_brainwaves"

    def test_quiz_score_is_persisted_for_the_caller(
        self, as_user: Callable[[str], TestClient]
    ) -> None:
        bob = as_user("bob")
        done = bob.post(
            "/api/v1/education/lessons/evs_explained/complete",
            params={"quiz_score": 0.75},
        )
        assert done.status_code == 200
        assert done.json()["quiz_score"] == 0.75


class TestProgressPathServesTheToken:
    def test_foreign_path_serves_callers_own_empty_progress(
        self, as_user: Callable[[str], TestClient]
    ) -> None:
        alice, bob = as_user("alice"), as_user("bob")
        alice.post("/api/v1/education/lessons/safety_guide/complete")
        alice.post("/api/v1/education/lessons/iaf_personal/complete")

        # Bob (no completions) reads alice's path — gets his OWN empty record.
        leaked = bob.get("/api/v1/education/progress/alice")
        assert leaked.status_code == 200
        body = leaked.json()
        assert body["completion_pct"] == 0.0
        assert body["progress"] == []

    def test_owner_reads_own_via_path_and_records_are_theirs(
        self, as_user: Callable[[str], TestClient]
    ) -> None:
        alice = as_user("alice")
        alice.post("/api/v1/education/lessons/safety_guide/complete")
        # The path id is ignored; alice reads her own record regardless.
        served = alice.get("/api/v1/education/progress/some_other_account")
        assert served.status_code == 200
        body = served.json()
        assert body["completion_pct"] > 0
        assert body["progress"]
        assert all(p["user_id"] == "alice" for p in body["progress"])

    def test_token_scoped_progress_matches_path_alias(
        self, as_user: Callable[[str], TestClient]
    ) -> None:
        alice = as_user("alice")
        alice.post("/api/v1/education/lessons/intro_brainwaves/complete")
        direct = alice.get("/api/v1/education/progress").json()
        via_path = alice.get("/api/v1/education/progress/whoever").json()
        assert direct == via_path


class TestNextPathServesTheToken:
    def test_foreign_path_next_is_callers_own(self, as_user: Callable[[str], TestClient]) -> None:
        alice, bob = as_user("alice"), as_user("bob")
        # Alice completes intro_brainwaves so her next lesson advances past it.
        alice.post("/api/v1/education/lessons/intro_brainwaves/complete")
        alice_next = alice.get("/api/v1/education/next").json()
        assert alice_next["lesson_id"] != "intro_brainwaves"

        # Bob (fresh) reading alice's path gets HIS own first lesson, not hers.
        bob_next = bob.get("/api/v1/education/next/alice").json()
        assert bob_next["lesson_id"] == "intro_brainwaves"

    def test_all_lessons_completed_yields_message_via_both_routes(
        self, as_user: Callable[[str], TestClient]
    ) -> None:
        bob = as_user("bob")
        for lesson_id in _ALL_LESSON_IDS:
            bob.post(f"/api/v1/education/lessons/{lesson_id}/complete")
        assert bob.get("/api/v1/education/next").json() == {"message": "All lessons completed"}
        assert bob.get("/api/v1/education/next/anyone").json() == {
            "message": "All lessons completed"
        }


class TestSharedCatalogueAndAuth:
    def test_lesson_catalogue_is_shared_reference_content(
        self, as_user: Callable[[str], TestClient]
    ) -> None:
        bob = as_user("bob")
        lessons = bob.get("/api/v1/education/lessons")
        assert lessons.status_code == 200
        assert isinstance(lessons.json(), list)
        assert len(lessons.json()) >= 3

        filtered = bob.get("/api/v1/education/lessons?category=safety&difficulty=beginner")
        assert filtered.status_code == 200

        detail = bob.get("/api/v1/education/lessons/intro_brainwaves")
        assert detail.status_code == 200
        assert detail.json()["lesson_id"] == "intro_brainwaves"

        missing = bob.get("/api/v1/education/lessons/no_such_lesson")
        assert missing.status_code == 200
        assert missing.json() == {"error": "Not found"}

    def test_all_scoped_routes_require_authentication(
        self, as_user: Callable[[str], TestClient]
    ) -> None:
        anon = TestClient(create_app())
        for method, path in (
            ("post", "/api/v1/education/lessons/safety_guide/complete"),
            ("get", "/api/v1/education/progress"),
            ("get", "/api/v1/education/progress/alice"),
            ("get", "/api/v1/education/next"),
            ("get", "/api/v1/education/next/alice"),
        ):
            resp = getattr(anon, method)(path)
            assert resp.status_code == 401, f"{method} {path} -> {resp.status_code}"
