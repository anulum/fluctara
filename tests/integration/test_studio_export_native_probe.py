# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Fresh-interpreter native absence at the real Studio API
"""Mount genuine Studio routes and authentication without unrelated application boot."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path

import coverage
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Table, create_engine
from sqlalchemy.orm import Session

from fluctara.api.v1.studio_exports import router as exports
from fluctara.api.v1.studio_projects import router as projects
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import StudioProjectRecord, StudioRevisionRecord
from fluctara.middleware.auth import AuthMiddleware
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.studio.export_identity import studio_renderer_identity
from fluctara.studio.export_lifecycle import resume_studio_exports, stop_studio_exports


def probe_native_absence(root: Path) -> None:
    """Save a real owned timeline, require renderer refusal and prove no quota was reserved.

    Parameters
    ----------
    root : Path
        Explicit disposable runtime directory supplied by the parent test.

    Raises
    ------
    AssertionError
        Native absence, authentication, saved custody or pre-admission refusal differs.
    Exception
        Actual authentication, SQL storage or route execution cannot initialize.
    """
    root.mkdir(mode=0o700)
    os.environ["FLUCTARA_BILLING_DB_PATH"] = str(root / "billing.db")
    os.environ["FLUCTARA_STUDIO_EXPORT_ROOT"] = str(root / "exports")
    os.environ["FLUCTARA_STUDIO_EXPORTS_ENABLED"] = "true"
    os.environ["FLUCTARA_STUDIO_WRITES_ENABLED"] = "true"
    os.environ["FLUCTARA_PHI_ENCRYPTION_KEY"] = "synthetic-studio-export-key"
    engine = create_engine(
        sqlite_url_for_path(root / "projects.db"), connect_args={"check_same_thread": False}
    )
    for model in (StudioProjectRecord, StudioRevisionRecord):
        table = model.__table__
        assert isinstance(table, Table)
        table.create(engine)

    def database() -> Iterator[Session]:
        """Use genuine private SQL sessions through the supported request dependency."""
        with Session(engine) as session:
            yield session

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Exercise the production Studio resume and shutdown lifecycle."""
        resume_studio_exports(app)
        try:
            yield
        finally:
            stop_studio_exports(app)

    app = FastAPI(lifespan=lifespan)
    app.add_middleware(AuthMiddleware, secret=get_auth_secret())
    app.include_router(projects)
    app.include_router(exports)
    app.dependency_overrides[get_db] = database
    measured = coverage.process_startup()
    try:
        assert studio_renderer_identity().toolchain["native"] == "absent"
        with TestClient(app) as client:
            base = "/api/v1/studio/exports"
            assert client.get(base).status_code == 401
            client.headers["Authorization"] = "Bearer " + create_token(
                "studio-export-owner", get_auth_secret()
            )
            content = json.loads(
                (Path(__file__).parents[1] / "fixtures/studio-timeline.json").read_text()
            )
            saved = client.post(
                "/api/v1/studio/projects",
                json={"idempotency_key": "saved-original", "content": content},
            )
            assert saved.status_code == 201, saved.text
            revision = saved.json()
            response = client.post(
                base,
                json={
                    "idempotency_key": "saved-original-export",
                    "project_id": revision["project_id"],
                    "revision": revision["revision"],
                    "content_sha256": revision["sha256"],
                },
            )
            assert response.status_code == 503, response.text
            assert response.json() == {"detail": "Studio export renderer or codec is unavailable"}
            assert client.get(base).json() == {"jobs": [], "next_cursor": None}
        assert not hasattr(app.state, "studio_export_stores")
    finally:
        engine.dispose()
        if measured is not None:
            measured.stop()
            measured.save()


if __name__ == "__main__":
    probe_native_absence(Path(sys.argv[1]))
