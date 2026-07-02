# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Sync Authz
"""Ownership enforcement on the /api/v1/sync/restore route.

Regression cover for the IDOR where restore took a backup id with no owner
scoping, so any signed-in user could read back another user's session backup by
presenting its id.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _client(app: FastAPI, user_id: str) -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture
def app_clients(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, TestClient]]:
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    app = create_app()
    yield {
        "owner": _client(app, "sync-owner"),
        "attacker": _client(app, "sync-attacker"),
    }


def _backup(client: TestClient) -> str:
    r = client.post(
        "/api/v1/sync/backup",
        json={"session_id": "s1", "data": {"secret": "biometrics"}},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["backup_id"])


class TestRestoreOwnership:
    def test_owner_can_restore_their_backup(self, app_clients: dict[str, TestClient]) -> None:
        bid = _backup(app_clients["owner"])
        r = app_clients["owner"].get(f"/api/v1/sync/restore/{bid}")
        assert r.status_code == 200
        assert r.json()["data"] == {"secret": "biometrics"}

    def test_another_user_cannot_restore_it(self, app_clients: dict[str, TestClient]) -> None:
        bid = _backup(app_clients["owner"])
        r = app_clients["attacker"].get(f"/api/v1/sync/restore/{bid}")
        assert r.status_code == 404
