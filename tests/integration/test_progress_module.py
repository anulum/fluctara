# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Progress Module Tests
"""Integration tests for the progress compatibility router."""

from typing import Any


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
