# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio store integration tests
"""Exercise registered Studio endpoints with real authentication and SQL persistence."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.field_seal import seal
from fluctara.db.models import StudioProjectRecord, StudioRevisionRecord
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def studio_server() -> Iterator[TestClient]:
    """Run the mounted application's real lifespan once for this HTTP behavior matrix."""
    with TestClient(create_app()) as client:
        yield client


@contextmanager
def _isolated_client(
    server: TestClient, database: Callable[[], Iterator[Session]]
) -> Iterator[TestClient]:
    """Bind the running server to this case's SQL sessions and restore request isolation."""
    application = cast(FastAPI, server.app)
    previous = application.dependency_overrides.copy()
    application.dependency_overrides[get_db] = database
    server.headers.pop("Authorization", None)
    try:
        yield server
    finally:
        application.dependency_overrides.clear()
        application.dependency_overrides.update(previous)
        server.headers.pop("Authorization", None)


@pytest.mark.parametrize(
    "source_refs",
    [
        [],
        [
            {
                "schema_version": "fluctara.workspace-reference.v1",
                "kind": "source",
                "authority": "soundscape",
                "id": "source-test",
                "version": "1",
                "sha256": "a" * 64,
            }
        ],
    ],
)
def test_owner_revision_export_import_delete_and_write_rollback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    source_refs: list[dict[str, str]],
    studio_server: TestClient,
) -> None:
    """Real public routes retain revision identity and reject owner spoofing and stale writes."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-api-key")
    monkeypatch.setenv("FLUCTARA_STUDIO_WRITES_ENABLED", "true")
    engine = create_engine(
        sqlite_url_for_path(tmp_path / "api.db"), connect_args={"check_same_thread": False}
    )
    StudioProjectRecord.metadata.tables[StudioProjectRecord.__tablename__].create(engine)
    StudioRevisionRecord.metadata.tables[StudioRevisionRecord.__tablename__].create(engine)

    def database() -> Iterator[Session]:
        """Bind each API request to the isolated test database session."""
        with Session(engine) as db:
            yield db

    base = "/api/v1/studio/projects"
    content: dict[str, object] = {
        "title": "Original",
        "source_refs": source_refs,
        "settings": {"generator": "noise", "parameters": {"duration_s": 1}},
    }
    request: dict[str, object] = {"idempotency_key": "one", "content": content}
    with _isolated_client(studio_server, database) as client:
        assert client.get(base).status_code == 401
        client.headers["Authorization"] = f"Bearer {create_token('studio-api-owner', _AUTH_SECRET)}"
        assert client.post(base, json={**request, "owner_id": "foreign"}).status_code == 422
        created = client.post(base, json=request)
        assert created.status_code == 201, created.text
        first = created.json()
        assert first["content"]["source_refs"] == source_refs
        project = base + "/" + first["project_id"]
        assert client.post(base, json=request).json() == first
        invalid = {
            "idempotency_key": "bad",
            "content": {
                **content,
                "settings": {"generator": "noise", "parameters": {"duration_s": 0}},
            },
        }
        assert client.post(base, json=invalid).status_code == 422
        # Float spelling must not evade the browser-safe integer bound.
        nonportable = {
            "idempotency_key": "large-float",
            "content": {
                **content,
                "settings": {"generator": "binaural", "parameters": {"phase_offset": 1e20}},
            },
        }
        assert client.post(base, json=nonportable).status_code == 422
        assert len(client.get(base).json()) == 1
        revised = {
            **request,
            "idempotency_key": "two",
            "expected_revision": 1,
            "content": {**content, "title": "Renamed"},
        }
        assert client.put(project, json=revised).json()["revision"] == 2
        assert client.put(project, json={**revised, "idempotency_key": "stale"}).status_code == 409
        assert client.get(project, params={"revision": 1}).json() == first
        assert client.get(project + "/export").status_code == 422
        exported = client.get(project + "/export", params={"revision": 1}).json()
        duplicate = client.post(
            base + "/import", json={"idempotency_key": "import", "portable": exported}
        )
        assert duplicate.status_code == 201, duplicate.text
        assert duplicate.json()["sha256"] == first["sha256"]
        assert duplicate.json()["project_id"] != first["project_id"]
        assert len(client.get(base).json()) == 2
        with Session(engine) as db:
            db.execute(
                update(StudioRevisionRecord)
                .where(StudioRevisionRecord.project_id == duplicate.json()["project_id"])
                .values(content_ciphertext=seal("{}"))
            )
            db.commit()
        corrupt = client.get(base + "/" + duplicate.json()["project_id"])
        assert corrupt.status_code == 503
        assert corrupt.json()["detail"] == "Studio storage is unavailable"

        client.headers["Authorization"] = f"Bearer {create_token('foreign', _AUTH_SECRET)}"
        assert client.get(project).status_code == 404
        assert client.get(project + "/export", params={"revision": 1}).status_code == 404
        assert client.get(base).json() == []
        client.headers["Authorization"] = f"Bearer {create_token('studio-api-owner', _AUTH_SECRET)}"
        monkeypatch.setenv("FLUCTARA_STUDIO_WRITES_ENABLED", "false")
        assert client.post(base, json={**request, "idempotency_key": "disabled"}).status_code == 503
        assert client.get(project).status_code == 200
        monkeypatch.setenv("FLUCTARA_STUDIO_WRITES_ENABLED", "true")
        deletion = {"idempotency_key": "delete", "expected_revision": 2}
        assert client.request("DELETE", project, json=deletion).status_code == 200
        assert client.request("DELETE", project, json=deletion).status_code == 200
        assert client.get(project).status_code == 404
        assert client.post(base, json=request).status_code == 404
    engine.dispose()


def test_library_cursor_traverses_large_library_after_anchor_deletion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, studio_server: TestClient
) -> None:
    """Paging stays owner-scoped and stable across deletion and revision updates."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-pagination")
    monkeypatch.setenv("FLUCTARA_STUDIO_WRITES_ENABLED", "true")
    engine = create_engine(
        sqlite_url_for_path(tmp_path / "pages.db"), connect_args={"check_same_thread": False}
    )
    StudioProjectRecord.metadata.tables[StudioProjectRecord.__tablename__].create(engine)
    StudioRevisionRecord.metadata.tables[StudioRevisionRecord.__tablename__].create(engine)

    def database() -> Iterator[Session]:
        """Bind each API request to the isolated test database session."""
        with Session(engine) as db:
            yield db

    base = "/api/v1/studio/projects"
    content = {
        "title": "Paged",
        "source_refs": [],
        "settings": {"generator": "noise", "parameters": {"duration_s": 1}},
    }
    with _isolated_client(studio_server, database) as client:
        client.headers["Authorization"] = f"Bearer {create_token('page-owner', _AUTH_SECRET)}"
        created = []
        for index in range(105):
            response = client.post(
                base, json={"idempotency_key": f"page-{index}", "content": content}
            )
            assert response.status_code == 201, response.text
            created.append(response.json())
        first = client.get(base).json()
        assert len(first) == 50
        assert [row["project_id"] for row in first] == [
            row["project_id"] for row in reversed(created[55:])
        ]
        anchor = first[-1]["project_id"]
        assert (
            client.request(
                "DELETE",
                base + "/" + anchor,
                json={"idempotency_key": "delete-anchor", "expected_revision": 1},
            ).status_code
            == 200
        )
        earliest = created[0]["project_id"]
        assert (
            client.put(
                base + "/" + earliest,
                json={
                    "idempotency_key": "edit-earliest",
                    "expected_revision": 1,
                    "content": {**content, "title": "Edited old project"},
                },
            ).status_code
            == 200
        )
        second = client.get(base, params={"before": anchor}).json()
        assert len(second) == 50
        third = client.get(base, params={"before": second[-1]["project_id"]}).json()
        assert len(third) == 5
        assert third[-1]["project_id"] == earliest
        assert third[-1]["revision"] == 2
        traversed = [row["project_id"] for row in first + second + third]
        assert len(set(traversed)) == 105
        assert set(traversed) == {row["project_id"] for row in created}
        assert client.get(base, params={"before": earliest}).json() == []
        assert client.get(base, params={"limit": 101}).status_code == 422
        assert client.get(base, params={"before": "bad-cursor"}).status_code == 422
        assert client.get(base, params={"before": "studio-" + "0" * 32}).status_code == 404
        client.headers["Authorization"] = f"Bearer {create_token('other-page-owner', _AUTH_SECRET)}"
        assert client.get(base, params={"before": anchor}).status_code == 404
        assert client.get(base).json() == []
        with Session(engine) as db:
            db.execute(
                update(StudioProjectRecord).values(created_at=datetime(2026, 1, 1, tzinfo=UTC))
            )
            db.commit()
        client.headers["Authorization"] = f"Bearer {create_token('page-owner', _AUTH_SECRET)}"
        tied_first = client.get(base, params={"limit": 100}).json()
        tied_last = client.get(base, params={"before": tied_first[-1]["project_id"]}).json()
        expected = sorted(
            (row["project_id"] for row in created if row["project_id"] != anchor), reverse=True
        )
        assert [row["project_id"] for row in tied_first + tied_last] == expected
    engine.dispose()
