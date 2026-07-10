# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Progress Module Tests
"""End-to-end contract for the progress compatibility router at ``/api/v1/progress``.

Real e2e (no mocks); the routes assemble their payload from the real ORM
gamification + analytics engines. Covered: the summary / achievements / level
reads (all token-bound — a query ``user_id`` is ignored), and the exact
level-boundary case where a whole level of XP leaves zero remaining to the next.
"""

from typing import Any

from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def test_progress_summary_route(client: Any) -> None:
    # A query user_id is ignored; progress always belongs to the token user.
    resp = client.get("/api/v1/progress/summary?user_id=progress_user")
    assert resp.status_code == 200
    body = resp.json()
    assert body["user_id"] == "test_user"
    assert "progress" in body
    assert "metrics" in body
    assert "goals" in body
    assert "achievements_count" in body


def test_progress_achievements_route(client: Any) -> None:
    resp = client.get("/api/v1/progress/achievements?user_id=progress_user")
    assert resp.status_code == 200
    body = resp.json()
    assert body["user_id"] == "test_user"
    assert "earned" in body
    assert "available" in body


def test_progress_level_route(client: Any) -> None:
    resp = client.get("/api/v1/progress/level?user_id=progress_user")
    assert resp.status_code == 200
    body = resp.json()
    assert body["user_id"] == "test_user"
    assert "level" in body
    assert "xp" in body
    assert "xp_to_next_level" in body


def test_progress_level_at_exact_boundary_is_zero_to_next() -> None:
    # Landing on a full 1000-XP level boundary makes xp_to_next_level collapse from
    # a full 1000 to 0 (progress.py:84). The ORM gamification store is PERSISTENT, so
    # this must be idempotent: read the current XP and top it up to the next boundary
    # rather than assuming a fresh account (a fixed 1000 award accumulates across
    # runs and breaks the exact-value assertions).
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('progress_boundary', _AUTH_SECRET)}"
    before = int(c.get("/api/v1/progress/level").json()["xp"])
    delta = (1000 - before % 1000) % 1000 or 1000  # always lands on the next boundary
    c.post("/api/v1/gamification/xp/add", json={"amount": delta})
    body = c.get("/api/v1/progress/level").json()
    assert body["xp"] > 0
    assert body["xp"] % 1000 == 0
    assert body["xp_to_next_level"] == 0
    assert body["level"] == 1 + body["xp"] // 1000
