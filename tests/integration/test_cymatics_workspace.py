# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual cymatic workspace persistence lifecycle
"""Exercise authenticated preference custody through the registered application."""

from __future__ import annotations

from collections.abc import Iterator
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from fluctara.cymatics.store import CymaticsWorkspaceStore
from fluctara.cymatics.workspace import CymaticsWorkspacePreferences
from fluctara.db.deps import get_db
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")


def preferences() -> dict[str, object]:
    """Freeze a real rectangular modal image and its exact palette controls."""
    return {
        "schema_version": "fluctara.cymatics-workspace.v1",
        "image": {
            "schema_version": "fluctara.cymatics-image.v1",
            "study": {"kind": "chladni", "m": 2, "n": 3, "frequency": 440.0, "resolution": 9},
            "width": 33,
            "height": 17,
            "colour_scheme": "water",
        },
    }


@pytest.fixture
def database_engine(studio_database_url: str) -> Iterator[Engine]:
    """Bind isolated real SQLite/PostgreSQL tables without sharing account state."""
    engine = create_engine(studio_database_url)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def runtime(database_engine: Engine, application: FastAPI) -> Iterator[TestClient]:
    """Use actual SQL with a fresh request session and the real auth middleware."""
    app = application

    def database() -> Iterator[Session]:
        with Session(database_engine) as db:
            yield db

    app.dependency_overrides[get_db] = database
    with TestClient(app, raise_server_exceptions=False) as client:
        client.headers["Authorization"] = f"Bearer {create_token('alice', _AUTH_SECRET)}"
        yield client
    app.dependency_overrides.pop(get_db)


@pytest.fixture(scope="module")
def application() -> FastAPI:
    """Register the real application once; each case still uses isolated SQL and auth."""
    return create_app()


def test_owner_reloads_exact_pixels_and_only_deletes_own_settings(runtime: TestClient) -> None:
    """Save/reload reproduces the original image while a second account remains isolated."""
    route = "/api/v1/cymatics/workspace"
    empty = runtime.get(route)
    assert empty.status_code == 200
    assert empty.json()["preferences"] is None
    controls = preferences()
    first = runtime.post("/api/v1/cymatics/images", json=controls["image"])
    assert first.status_code == 200
    saved = runtime.put(route, json=controls)
    assert saved.status_code == 200
    assert saved.json()["preferences"] == controls
    assert saved.json()["qualified_visual_output"] is False
    assert runtime.get(route).json() == saved.json()
    replay = runtime.post("/api/v1/cymatics/images", json=saved.json()["preferences"]["image"])
    assert replay.json() == first.json()
    bob = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}
    assert runtime.get(route, headers=bob).json()["preferences"] is None
    assert runtime.delete(route, headers=bob).json() == {"deleted": False}
    assert runtime.get(route).json() == saved.json()
    assert runtime.delete(route).json() == {"deleted": True}
    assert runtime.delete(route).json() == {"deleted": False}
    assert runtime.get(route).json()["preferences"] is None


@pytest.mark.parametrize(
    "study",
    [
        {"kind": "chladni", "m": 1, "n": 2, "resolution": 8},
        {"kind": "faraday", "frequency": 80.0, "resolution": 8},
        {"kind": "lissajous", "freq_x": 1.0, "freq_y": 2.0, "n_points": 20},
        {"kind": "oscilloscope", "frequencies": [10.0], "sample_rate": 100},
        {"kind": "spectrum", "signal": [0.0] * 8, "sample_rate": 8},
        {"kind": "scpn", "layer": 16, "resolution": 8},
    ],
)
def test_every_admitted_study_replays_after_explicit_save(
    runtime: TestClient, study: dict[str, object]
) -> None:
    """All six real sources retain admitted defaults and reproduce exact frozen PNG bytes."""
    controls = preferences()
    image = cast(dict[str, object], controls["image"])
    image["study"] = study
    admitted = CymaticsWorkspacePreferences.model_validate(controls).model_dump(mode="json")
    first = runtime.post("/api/v1/cymatics/images", json=admitted["image"])
    assert first.status_code == 200
    saved = runtime.put("/api/v1/cymatics/workspace", json=controls)
    assert saved.status_code == 200 and saved.json()["preferences"] == admitted
    loaded = runtime.get("/api/v1/cymatics/workspace").json()["preferences"]
    replay = runtime.post("/api/v1/cymatics/images", json=loaded["image"])
    assert replay.json() == first.json()


@pytest.mark.parametrize(
    "changes",
    [
        {"schema_version": "obsolete"},
        {"schema_version": None},
        {"image": {}},
        {"image": {"schema_version": "wrong", "study": {"kind": "chladni"}}},
        {"image": {"schema_version": "fluctara.cymatics-image.v1", "study": {"kind": "sand"}}},
        {
            "image": {
                "schema_version": "fluctara.cymatics-image.v1",
                "study": {"kind": "chladni"},
                "width": True,
            }
        },
        {"user_id": "bob"},
        {"follow_audio": True},
        {"live_motion_consent": True},
        {"audio_file": "file:///private/recording.wav"},
    ],
)
def test_invalid_or_private_extra_fields_cannot_replace_controls(
    runtime: TestClient, changes: dict[str, object]
) -> None:
    """Invalid controls and owner/file/consent injection are refused before any write."""
    route = "/api/v1/cymatics/workspace"
    original = runtime.put(route, json=preferences())
    assert original.status_code == 200
    assert runtime.put(route, json={**preferences(), **changes}).status_code == 422
    assert runtime.get(route).json() == original.json()


@pytest.mark.parametrize(
    "raw", ["{", "[]", "null", "{}", '"text"', '{"schema_version":"obsolete"}', "phi1:invalid"]
)
def test_corrupt_controls_have_fixed_refusal_and_explicit_recovery(
    runtime: TestClient, database_engine: Engine, raw: str
) -> None:
    """Stored faults are unavailable rather than unsaved; delete/save can recover the row."""
    with Session(database_engine) as db:
        db.add(
            GenericStore(
                engine="cymatics_workspace",
                entity_type="preferences",
                entity_id="alice",
                user_id="alice",
                data_json=raw,
            )
        )
        db.commit()
    response = runtime.get("/api/v1/cymatics/workspace")
    assert response.status_code == 503
    assert response.json() == {"detail": "Saved cymatic settings are unavailable"}
    bob = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}
    assert runtime.get("/api/v1/cymatics/workspace", headers=bob).json()["preferences"] is None
    assert runtime.delete("/api/v1/cymatics/workspace").json() == {"deleted": True}
    assert runtime.put("/api/v1/cymatics/workspace", json=preferences()).status_code == 200


def test_connection_restart_sealed_controls_and_existing_privacy(
    studio_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real SQL reconnect retains sealed snapshots; export/delete isolate distinct owners."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "cymatics-disposable-test-key")
    engine = create_engine(studio_database_url)
    Base.metadata.create_all(engine)
    controls = CymaticsWorkspacePreferences.model_validate(preferences())
    with Session(engine) as db:
        store = CymaticsWorkspaceStore(db)
        store.save("alice", controls)
        store.save("bob", controls)
        assert all(row.data_json.startswith("phi1:") for row in db.scalars(select(GenericStore)))
    engine.dispose()
    restarted = create_engine(studio_database_url)
    with Session(restarted) as db:
        store = CymaticsWorkspaceStore(db)
        assert store.get("alice") == controls and store.get("bob") == controls
        rights = GenericStoreRightsAdapter(db)
        exported = rights.process(RightsOperation.PORTABILITY, "alice", "export-cymatics")
        artifact = cast(list[dict[str, object]], exported.artifact)
        assert exported.record_count == 1
        assert artifact[0]["data"] == controls.model_dump(mode="json")
        assert rights.process(RightsOperation.ERASURE, "alice", "erase-cymatics").record_count == 1
        assert store.get("alice") is None and store.get("bob") == controls
        assert store.delete("bob")
    restarted.dispose()


def test_database_faults_are_fixed_refusals(runtime: TestClient, database_engine: Engine) -> None:
    """Actual missing-table failures never reveal SQL/interpreter text or claim success."""
    Base.metadata.tables[GenericStore.__tablename__].drop(database_engine)
    for method in ["GET", "PUT", "DELETE"]:
        response = runtime.request(
            method, "/api/v1/cymatics/workspace", json=preferences() if method == "PUT" else None
        )
        assert response.status_code == 503
        assert response.json() == {"detail": "Saved cymatic settings are unavailable"}


def test_workspace_requires_actual_auth(runtime: TestClient) -> None:
    """Anonymous requests cannot read, save or delete the preference document."""
    runtime.headers.pop("Authorization")
    for method in ["GET", "PUT", "DELETE"]:
        response = runtime.request(
            method, "/api/v1/cymatics/workspace", json=preferences() if method == "PUT" else None
        )
        assert response.status_code == 401
