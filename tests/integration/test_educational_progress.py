# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account-scoped educational progress
"""Verify catalogue membership, quiz validation and replay through signed HTTP requests."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app

_ROOT = "/api/v1/education"
_LESSONS = f"{_ROOT}/lessons"
_PROGRESS = f"{_ROOT}/progress"


@pytest.fixture(scope="module")
def education_app() -> FastAPI:
    """Serve the registered lesson routes through the full application."""
    return create_app()


@pytest.fixture
def learner(education_app: FastAPI) -> TestClient:
    """Keep a separate signed learner for each history."""
    token = create_token(uuid4().hex, get_auth_secret())
    return TestClient(
        education_app, headers={"Authorization": f"Bearer {token}"}, raise_server_exceptions=False
    )


@pytest.mark.parametrize("score", ["NaN", "inf", "-inf", "1e999", "-0.01", "1.01"])
def test_invalid_quiz_preserves_result(learner: TestClient, score: str) -> None:
    """A rejected score must leave both progress routes readable and unchanged."""
    url = f"{_LESSONS}/safety_guide/complete"
    assert learner.post(url, params={"quiz_score": 0.5}).status_code == 200
    before = learner.get(_PROGRESS).json()
    response = learner.post(url, params={"quiz_score": score})
    current = learner.get(_PROGRESS)
    assert (response.status_code, current.status_code) == (422, 200)
    assert current.json() == before == learner.get(f"{_PROGRESS}/other").json()


def test_unknown_lesson_cannot_inflate_progress(learner: TestClient) -> None:
    """Complete the catalogue and refuse additional IDs without inflating the percentage."""
    lessons = learner.get(_LESSONS).json()
    for lesson in lessons:
        assert learner.post(f"{_LESSONS}/{lesson['lesson_id']}/complete").status_code == 200
    rejected = learner.post(f"{_LESSONS}/unknown/complete")
    final = learner.get(_PROGRESS).json()
    assert (rejected.status_code, final["completion_pct"]) == (404, 100.0)
    assert len(final["progress"]) == len(lessons)
    assert learner.get(f"{_ROOT}/next").json() == {"message": "All lessons completed"}


def test_intro_alias_and_retries_share_one_result(learner: TestClient) -> None:
    """An old client and a current client update one canonical lesson record."""
    intro = f"{_LESSONS}/intro"
    canonical = f"{_LESSONS}/intro_brainwaves"
    assert learner.get(intro).json() == learner.get(canonical).json()
    first = learner.post(f"{intro}/complete", params={"quiz_score": 0}).json()
    assert first["lesson_id"] == "intro_brainwaves" and first["quiz_score"] == 0
    assert learner.post(f"{canonical}/complete").json() == first
    changed = learner.post(f"{canonical}/complete", params={"quiz_score": 1}).json()
    assert changed["quiz_score"] == 1 and changed["completed_at"] == first["completed_at"]
    assert learner.get(_PROGRESS).json() == {"progress": [changed], "completion_pct": 20.0}
    assert learner.get(f"{_ROOT}/next").json()["lesson_id"] == "intro_entrainment"


def test_parallel_replays_keep_one_completion(learner: TestClient) -> None:
    """Concurrent duplicates must return the same time and never add extra rows."""

    def submit(_: int) -> str:
        """Read the server timestamp for the same completion."""
        return str(learner.post(f"{_LESSONS}/safety_guide/complete").json()["completed_at"])

    with ThreadPoolExecutor(max_workers=4) as pool:
        times = set(pool.map(submit, range(12)))
    snapshot = learner.get(_PROGRESS).json()
    assert len(snapshot["progress"]) == 1
    assert times == {snapshot["progress"][0]["completed_at"]}
