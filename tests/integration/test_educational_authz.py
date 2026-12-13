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
from uuid import uuid4

import pytest
from fastapi import FastAPI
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


_ALICE = f"alice-{uuid4().hex}"
_BOB = f"bob-{uuid4().hex}"


@pytest.fixture(scope="module")
def application() -> FastAPI:
    """Keep the same registered application across account boundaries."""
    return create_app()


@pytest.fixture
def as_user(application: FastAPI) -> Iterator[Callable[[str], TestClient]]:
    """Sign each account independently and erase only this fixture's progress."""

    def _make(uid: str) -> TestClient:
        """Build a client with the caller's real signed token."""
        client = TestClient(application)
        client.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
        return client

    try:
        yield _make
    finally:
        educational.erase_user_data(_ALICE)
        educational.erase_user_data(_BOB)


class TestCompletionRecordsUnderTheToken:
    """Bind all completions to the authenticated subject."""

    def test_query_user_id_cannot_forge_into_another_account(
        self, as_user: Callable[[str], TestClient]
    ) -> None:
        """Ignore an attempted completion on behalf of another learner."""
        alice, bob = as_user(_ALICE), as_user(_BOB)
        # Alice completes one lesson under her own token.
        alice.post("/api/v1/education/lessons/safety_guide/complete")
        before = alice.get("/api/v1/education/progress").json()["completion_pct"]

        # Bob tries to forge a completion into alice's account via ?user_id=.
        forged = bob.post(
            "/api/v1/education/lessons/iaf_personal/complete",
            params={"user_id": _ALICE},
        )
        assert forged.status_code == 200
        # The completion is recorded under bob, not the query id.
        assert forged.json()["user_id"] == _BOB

        # Alice's own record is untouched — no forgery landed.
        after = alice.get("/api/v1/education/progress").json()["completion_pct"]
        assert after == before

    def test_completion_is_recorded_under_the_caller(
        self, as_user: Callable[[str], TestClient]
    ) -> None:
        """Return the subject and canonical lesson in the completion record."""
        bob = as_user(_BOB)
        done = bob.post("/api/v1/education/lessons/intro_brainwaves/complete")
        assert done.status_code == 200
        body = done.json()
        assert body["user_id"] == _BOB
        assert body["completed"] is True
        assert body["lesson_id"] == "intro_brainwaves"

    def test_quiz_score_is_persisted_for_the_caller(
        self, as_user: Callable[[str], TestClient]
    ) -> None:
        """Associate a submitted score with its learner."""
        bob = as_user(_BOB)
        done = bob.post(
            "/api/v1/education/lessons/evs_explained/complete",
            params={"quiz_score": 0.75},
        )
        assert done.status_code == 200
        assert done.json()["quiz_score"] == 0.75


class TestProgressPathServesTheToken:
    """Keep path aliases scoped to the token."""

    def test_foreign_path_serves_callers_own_empty_progress(
        self, as_user: Callable[[str], TestClient]
    ) -> None:
        """A different learner cannot read the named account's records."""
        alice, bob = as_user(_ALICE), as_user(_BOB)
        alice.post("/api/v1/education/lessons/safety_guide/complete")
        alice.post("/api/v1/education/lessons/iaf_personal/complete")

        # Bob (no completions) reads alice's path — gets his OWN empty record.
        leaked = bob.get(f"/api/v1/education/progress/{_ALICE}")
        assert leaked.status_code == 200
        body = leaked.json()
        assert body["completion_pct"] == 0.0
        assert body["progress"] == []

    def test_owner_reads_own_via_path_and_records_are_theirs(
        self, as_user: Callable[[str], TestClient]
    ) -> None:
        """Even an unrelated path name returns only the caller's history."""
        alice = as_user(_ALICE)
        alice.post("/api/v1/education/lessons/safety_guide/complete")
        # The path id is ignored; alice reads her own record regardless.
        served = alice.get("/api/v1/education/progress/some_other_account")
        assert served.status_code == 200
        body = served.json()
        assert body["completion_pct"] > 0
        assert body["progress"]
        assert all(p["user_id"] == _ALICE for p in body["progress"])

    def test_token_scoped_progress_matches_path_alias(
        self, as_user: Callable[[str], TestClient]
    ) -> None:
        """Compare the legacy and direct responses for one account."""
        alice = as_user(_ALICE)
        alice.post("/api/v1/education/lessons/intro_brainwaves/complete")
        direct = alice.get("/api/v1/education/progress").json()
        via_path = alice.get("/api/v1/education/progress/whoever").json()
        assert direct == via_path


class TestNextPathServesTheToken:
    """Select the next lesson from the caller's own completed set."""

    def test_foreign_path_next_is_callers_own(self, as_user: Callable[[str], TestClient]) -> None:
        """A foreign path cannot disclose which lesson the named learner reached."""
        alice, bob = as_user(_ALICE), as_user(_BOB)
        # Alice completes intro_brainwaves so her next lesson advances past it.
        alice.post("/api/v1/education/lessons/intro_brainwaves/complete")
        alice_next = alice.get("/api/v1/education/next").json()
        assert alice_next["lesson_id"] != "intro_brainwaves"

        # Bob (fresh) reading alice's path gets HIS own first lesson, not hers.
        bob_next = bob.get(f"/api/v1/education/next/{_ALICE}").json()
        assert bob_next["lesson_id"] == "intro_brainwaves"

    def test_all_lessons_completed_yields_message_via_both_routes(
        self, as_user: Callable[[str], TestClient]
    ) -> None:
        """Both next routes recognise a completed curriculum."""
        bob = as_user(_BOB)
        for lesson_id in _ALL_LESSON_IDS:
            bob.post(f"/api/v1/education/lessons/{lesson_id}/complete")
        assert bob.get("/api/v1/education/next").json() == {"message": "All lessons completed"}
        assert bob.get("/api/v1/education/next/anyone").json() == {
            "message": "All lessons completed"
        }


class TestSharedCatalogueAndAuth:
    """Exercise the shared catalogue and protected learner operations."""

    def test_lesson_catalogue_is_shared_reference_content(
        self, as_user: Callable[[str], TestClient]
    ) -> None:
        """Resolve filters, lesson details and the legacy missing detail response."""
        bob = as_user(_BOB)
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

    def test_all_scoped_routes_require_authentication(self, application: FastAPI) -> None:
        """Require credentials for both direct and legacy progress routes."""
        anon = TestClient(application)
        for method, path in (
            ("post", "/api/v1/education/lessons/safety_guide/complete"),
            ("get", "/api/v1/education/progress"),
            ("get", f"/api/v1/education/progress/{_ALICE}"),
            ("get", "/api/v1/education/next"),
            ("get", f"/api/v1/education/next/{_ALICE}"),
        ):
            resp = getattr(anon, method)(path)
            assert resp.status_code == 401, f"{method} {path} -> {resp.status_code}"
