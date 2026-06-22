# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Preset routes tests
"""Integration tests for per-user preset CRUD over the ORM identity bridge."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.db import engine as engine_mod
from fluctara.platform import user_store_provider as provider
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture
def client(tmp_path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Authed client against an isolated ORM database and user store."""
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    provider.reset_user_store()
    engine_mod.init_db(f"sqlite:///{tmp_path / 'fluctara.db'}")
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    try:
        yield c
    finally:
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory
        provider.reset_user_store()


PRESET = {
    "name": "Deep Work",
    "beat_frequency": 14.0,
    "carrier_frequency": 440.0,
    "duration_min": 20,
    "category": "focus",
    "description": "Beta focus block",
    "modulation_depth": 0.8,
    "tags": ["work"],
}


def _user_presets(client: TestClient) -> list[dict]:
    resp = client.get("/api/v1/presets/")
    assert resp.status_code == 200, resp.text
    return [p for p in resp.json()["presets"] if p["created_by"] != "system"]


class TestPresetCrud:
    def test_create_persists_a_user_preset(self, client: TestClient) -> None:
        resp = client.post("/api/v1/presets/", json=PRESET)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["name"] == "Deep Work"
        assert body["beat_frequency"] == 14.0
        assert body["created_by"] == "test_user"

    def test_created_preset_appears_in_the_listing(self, client: TestClient) -> None:
        client.post("/api/v1/presets/", json=PRESET)
        mine = _user_presets(client)
        assert [p["name"] for p in mine] == ["Deep Work"]

    def test_builtin_presets_are_always_present(self, client: TestClient) -> None:
        resp = client.get("/api/v1/presets/")
        names = [p["name"] for p in resp.json()["presets"] if p["created_by"] == "system"]
        assert names  # the catalogue ships built-in presets

    def test_delete_removes_a_user_preset(self, client: TestClient) -> None:
        created = client.post("/api/v1/presets/", json=PRESET).json()
        resp = client.delete(f"/api/v1/presets/{created['preset_id']}")
        assert resp.status_code == 200
        assert resp.json() == {"status": "deleted"}
        assert _user_presets(client) == []

    def test_deleting_a_builtin_preset_is_rejected(self, client: TestClient) -> None:
        builtin = next(
            p
            for p in client.get("/api/v1/presets/").json()["presets"]
            if p["created_by"] == "system"
        )
        resp = client.delete(f"/api/v1/presets/{builtin['preset_id']}")
        assert resp.status_code == 404

    def test_get_unknown_preset_is_404(self, client: TestClient) -> None:
        assert client.get("/api/v1/presets/does-not-exist").status_code == 404

    def test_second_preset_reuses_the_shadow_user_row(self, client: TestClient) -> None:
        # The identity bridge must be idempotent across requests: a second
        # create for the same user does not fail on the shadow-row insert.
        client.post("/api/v1/presets/", json=PRESET)
        resp = client.post("/api/v1/presets/", json={**PRESET, "name": "Sleep"})
        assert resp.status_code == 200, resp.text
        assert {p["name"] for p in _user_presets(client)} == {"Deep Work", "Sleep"}

    def test_other_user_cannot_read_or_delete_a_preset(self, client: TestClient) -> None:
        # The owner (test_user) creates a preset.
        pid = client.post("/api/v1/presets/", json=PRESET).json()["preset_id"]

        # A second authenticated user must not be able to read or delete it.
        client.headers["Authorization"] = f"Bearer {create_token('intruder', _AUTH_SECRET)}"
        assert client.get(f"/api/v1/presets/{pid}").status_code == 404
        assert client.delete(f"/api/v1/presets/{pid}").status_code == 404
        # Built-ins stay public for any user.
        assert client.get("/api/v1/presets/deep_relaxation").status_code == 200

        # The owner still has it intact.
        client.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
        assert client.get(f"/api/v1/presets/{pid}").status_code == 200
        assert client.delete(f"/api/v1/presets/{pid}").status_code == 200
