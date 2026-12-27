# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — GENUS session completion
"""Exercise terminal GENUS sessions with authenticated clients."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.genuscompat import erase_user_data
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app

_ROOT = "/api/v5/genus"


@pytest.fixture
def owner() -> Iterator[TestClient]:
    """Create an enrolled account and remove its process-local records afterwards."""
    uid = uuid4().hex[:16]
    token = create_token(uid, get_auth_secret())
    client = TestClient(create_app(), headers={"Authorization": f"Bearer {token}"})
    try:
        assert client.post(f"{_ROOT}/enroll", json={"age": 42}).status_code == 200
        yield client
    finally:
        erase_user_data(uid)


def _start(owner: TestClient) -> str:
    """Use the completion link supplied by the server."""
    result = owner.post(f"{_ROOT}/session/start")
    assert result.status_code == 200
    return str(result.json()["real_time_endpoints"]["complete"])


def test_duplicate_completion(owner: TestClient) -> None:
    """Neither a retry nor an attempted correction may count a short session twice."""
    url = _start(owner)
    response = owner.post(url, params={"duration_minutes": 30, "frequency_lock_percent": 35})
    assert response.json()["session_quality"] == 0.35
    progress = f"{_ROOT}/progress/me"
    before = owner.get(progress).json()
    for minutes in (30, 60):
        assert (
            owner.post(
                url, params={"duration_minutes": minutes, "frequency_lock_percent": 35}
            ).status_code
            == 409
        )
    assert owner.get(progress).json() == before


def test_racing_completions(owner: TestClient) -> None:
    """Two competing reports commit exactly one coherent result."""
    url = _start(owner)
    barrier = Barrier(2)

    def submit(minutes: int) -> tuple[int, int]:
        """Race a short report against a qualifying report."""
        barrier.wait(timeout=120)
        response = owner.post(
            url, params={"duration_minutes": minutes, "frequency_lock_percent": minutes}
        )
        return response.status_code, minutes

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(submit, [15, 70]))
    assert [status for status, _ in results] == [200, 409]
    minutes = results[0][1]
    data = owner.get(f"{_ROOT}/compliance/me").json()
    assert data["total_sessions"] == 1
    assert data["completed_sessions"] == int(minutes >= 45)
    assert data["total_minutes"] == minutes
    assert data["avg_session_quality"] == minutes / 100


def test_days_and_session_totals(owner: TestClient) -> None:
    """Qualifying sessions count individually but contribute at most one day per UTC date."""
    dates = set()
    for duration, quality in [(45, 0.25), (10, 0.0), (60, 0.5)]:
        result = owner.post(
            _start(owner), params={"duration_minutes": duration, "entrainment_quality": quality}
        )
        assert result.status_code == 200
        if duration >= 45:
            last = owner.get(f"{_ROOT}/compliance/me").json()["last_session_date"]
            dates.add(datetime.fromisoformat(last).date())
    progress = owner.get(f"{_ROOT}/progress/me").json()
    data = progress["compliance"]
    assert data["total_sessions"] == progress["session_count"] == 3
    assert data["completed_sessions"] == 2
    assert data["avg_session_quality"] == pytest.approx(0.25)
    assert data["current_streak_days"] == data["longest_streak_days"] == len(dates)


def test_reenrollment_retires_old_sessions(owner: TestClient) -> None:
    """Starting over invalidates previous links and clears session counts."""
    old = _start(owner)
    assert owner.post(f"{_ROOT}/enroll", json={"age": 42}).status_code == 200
    assert owner.post(old, params={"duration_minutes": 60}).status_code == 404
    assert owner.get(f"{_ROOT}/progress/me").json()["session_count"] == 0
    user = owner.get(f"{_ROOT}/progress/me").json()["user_id"]
    assert erase_user_data(user) == 3
    assert erase_user_data(user) == 0
    assert owner.post(f"{_ROOT}/session/start").status_code == 404
