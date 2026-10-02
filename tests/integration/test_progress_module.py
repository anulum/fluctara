# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Progress Module Tests
"""End-to-end contract for the progress router at ``/api/v1/progress``.

Real e2e (no mocks); the routes assemble their payload from the real rewards and analytics
stores. Covered: the summary / achievements / level reads (all token-bound — a query
``user_id`` is ignored), and the level curve at a level boundary and at the top level.
"""

import json
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_session
from fluctara.db.orm.shared import GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def test_progress_summary_route(client: Any) -> None:
    """The summary belongs to the token's account and carries every section."""
    resp = client.get("/api/v1/progress/summary?user_id=progress_user")
    assert resp.status_code == 200
    body = resp.json()
    assert body["user_id"] == "test_user"
    assert "progress" in body
    assert "metrics" in body
    assert "goals" in body
    assert "achievements_count" in body


def test_progress_achievements_route(client: Any) -> None:
    """Earned achievements and the visible catalogue belong to the token's account."""
    resp = client.get("/api/v1/progress/achievements?user_id=progress_user")
    assert resp.status_code == 200
    body = resp.json()
    assert body["user_id"] == "test_user"
    assert body["earned"] == []
    assert "first_session" in {a["id"] for a in body["available"]}


def test_progress_level_route(client: Any) -> None:
    """The level read belongs to the token's account."""
    resp = client.get("/api/v1/progress/level?user_id=progress_user")
    assert resp.status_code == 200
    body = resp.json()
    assert body["user_id"] == "test_user"
    assert "level" in body
    assert "xp" in body
    assert "xp_to_next_level" in body


@pytest.mark.parametrize(
    ("xp", "level", "to_next"),
    [(250, 3, 250), (249, 2, 1), (80_000, 20, 0), (95_000, 20, 0)],
)
def test_progress_level_follows_the_curve(xp: int, level: int, to_next: int) -> None:
    """At a boundary the next level is a full span away; the top level has nothing to go."""
    account = uuid4().hex[:16]
    db = get_session()
    try:
        db.add(
            GenericStore(
                engine="gamification",
                entity_type="progress",
                entity_id=account,
                user_id=account,
                data_json=json.dumps(
                    {
                        "user_id": account,
                        "xp": xp,
                        "coins": 0,
                        "achievements": [],
                        "skill_nodes_unlocked": [],
                    }
                ),
            )
        )
        db.commit()
    finally:
        db.close()
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(account, _AUTH_SECRET)}"
    body = c.get("/api/v1/progress/level").json()
    assert (body["xp"], body["level"], body["xp_to_next_level"]) == (xp, level, to_next)
