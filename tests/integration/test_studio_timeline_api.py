# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio timeline real API and SQL custody
"""Qualify v1/v2 history, encrypted persistence and conflicts through registered endpoints."""

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Table, create_engine, select
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.db.models import StudioProjectRecord, StudioRevisionRecord
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def test_actual_timeline_api_custody_restart_portability_and_conflict(
    studio_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both dialects retain revisions across actual lifespan restarts and SQL engine recreation."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-timeline-test-key")
    monkeypatch.setenv("FLUCTARA_STUDIO_WRITES_ENABLED", "true")
    url = studio_database_url
    engine = create_engine(
        url, connect_args={"check_same_thread": False} if url.startswith("sqlite:") else {}
    )
    for model in (StudioProjectRecord, StudioRevisionRecord):
        table = model.__table__
        assert isinstance(table, Table)
        table.create(engine)

    def database() -> Iterator[Session]:
        """Supply actual isolated SQL connections through the ordinary dependency boundary."""
        with Session(engine) as db:
            yield db

    content: object = json.loads(
        (Path(__file__).parents[1] / "fixtures/studio-timeline.json").read_text()
    )
    assert isinstance(content, dict)
    base = "/api/v1/studio/projects"
    app = create_app()
    app.dependency_overrides[get_db] = database
    with TestClient(app) as client:
        assert app.state.render_queue_lifespan is True
        assert (
            client.post(base, json={"content": content, "idempotency_key": "initial"}).status_code
            == 401
        )
        client.headers["Authorization"] = "Bearer " + create_token("timeline-owner", _AUTH_SECRET)
        created = client.post(base, json={"content": content, "idempotency_key": "initial"})
        assert created.status_code == 201, created.text
        first = created.json()
        project = base + "/" + first["project_id"]
        assert (
            client.post(base, json={"content": content, "idempotency_key": "initial"}).json()
            == first
        )
        changed = {**content, "title": "Changed timeline"}
        revision = client.put(
            project, json={"content": changed, "idempotency_key": "revise", "expected_revision": 1}
        )
        assert revision.status_code == 200, revision.text
        second = revision.json()
        assert second["revision"] == 2
        assert (
            client.put(
                project,
                json={"content": content, "idempotency_key": "stale", "expected_revision": 1},
            ).status_code
            == 409
        )
        portable = client.get(project + "/export", params={"revision": 1}).json()
        assert portable["schema_version"] == "fluctara.studio-export.v2"
        assert hashlib.sha256(portable["content_json"].encode()).hexdigest() == first["sha256"]
        imported = client.post(
            base + "/import", json={"portable": portable, "idempotency_key": "import"}
        )
        assert imported.status_code == 201 and imported.json()["sha256"] == first["sha256"]
        assert (
            client.post(
                base + "/import",
                json={
                    "portable": {**portable, "schema_version": "fluctara.studio-export.v1"},
                    "idempotency_key": "wrong-version",
                },
            ).status_code
            == 422
        )
        # The actual historical format relied on default v1 versions; preserve it unchanged.
        legacy = client.post(
            base,
            json={
                "idempotency_key": "legacy",
                "content": {
                    "title": "Legacy",
                    "settings": {"generator": "noise", "parameters": {"duration_s": 1}},
                },
            },
        )
        assert legacy.status_code == 201, legacy.text
        legacy_id = legacy.json()["project_id"]
        legacy_export = client.get(
            base + "/" + legacy_id + "/export", params={"revision": 1}
        ).json()
        assert legacy_export["schema_version"] == "fluctara.studio-export.v1"
        historical_envelope = dict(legacy_export)
        del historical_envelope["schema_version"]
        historical_import = client.post(
            base + "/import",
            json={"portable": historical_envelope, "idempotency_key": "historic"},
        )
        assert historical_import.status_code == 201, historical_import.text
        historical_revision = historical_import.json()
        historical_project = base + "/" + historical_revision["project_id"]
        assert historical_revision["project_id"] != legacy_id
        assert historical_revision["sha256"] == legacy.json()["sha256"]
        assert (
            client.get(historical_project + "/export", params={"revision": 1}).json()
            == legacy_export
        )
        client.headers["Authorization"] = "Bearer " + create_token("foreign", _AUTH_SECRET)
        assert client.get(project).status_code == 404
        assert client.get(base).json() == []
    assert app.state.render_queue_lifespan is False
    assert not hasattr(app.state, "resource_stores")
    with Session(engine) as db:
        ciphertext = db.scalar(select(StudioRevisionRecord.content_ciphertext).limit(1))
        assert ciphertext and "Carrier composition" not in ciphertext
    engine.dispose()
    engine = create_engine(
        url, connect_args={"check_same_thread": False} if url.startswith("sqlite:") else {}
    )
    with TestClient(app) as client:
        assert app.state.render_queue_lifespan is True
        client.headers["Authorization"] = "Bearer " + create_token("timeline-owner", _AUTH_SECRET)
        assert client.get(project).json() == second
        assert client.get(project, params={"revision": 1}).json() == first
        assert (
            client.get(base + "/" + legacy_id + "/export", params={"revision": 1}).json()
            == legacy_export
        )
        assert client.get(historical_project).json() == historical_revision
        assert (
            client.get(historical_project + "/export", params={"revision": 1}).json()
            == legacy_export
        )
        monkeypatch.setenv("FLUCTARA_STUDIO_WRITES_ENABLED", "false")
        assert (
            client.post(base, json={"content": content, "idempotency_key": "disabled"}).status_code
            == 503
        )
        assert client.get(project).json() == second
        assert len(client.get(base).json()) == 4
    assert app.state.render_queue_lifespan is False
    assert not hasattr(app.state, "resource_stores")
    engine.dispose()
