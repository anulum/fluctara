# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Integration database fixtures
"""Provide isolated databases for Studio custody and ORM tenant-policy integration tests."""

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from fluctara.db.engine import sqlite_url_for_path
from tests.orm_tenant_support import OrmTenantStorage


@pytest.fixture(params=["sqlite", "postgresql"])
def studio_database_url(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[str]:
    """Provide isolated storage; PostgreSQL requires the explicit disposable test URL."""
    if request.param == "sqlite":
        yield sqlite_url_for_path(tmp_path / "processes.db")
        return
    configured = os.environ.get("FLUCTARA_TEST_PG_URL")
    if not configured:
        pytest.skip("FLUCTARA_TEST_PG_URL required for live PostgreSQL process qualification")
    base = make_url(configured)
    assert base.get_backend_name() == "postgresql"
    schema = "studio_process_" + uuid.uuid4().hex
    admin = create_engine(base)
    try:
        with admin.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        isolated = base.update_query_dict({"options": f"-csearch_path={schema}"})
        yield isolated.render_as_string(hide_password=False)
    finally:
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture
def orm_tenant_storage(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[OrmTenantStorage]:
    """Bind a fresh file-backed ORM database for one test, then restore the process engine."""
    import fluctara.db.engine as db_engine

    monkeypatch.setattr(db_engine, "_engine", db_engine._engine)
    monkeypatch.setattr(db_engine, "_SessionLocal", db_engine._SessionLocal)
    path = tmp_path / "orm.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(path))
    db_engine.init_db(sqlite_url_for_path(path))
    yield OrmTenantStorage(path)
    db_engine.get_engine().dispose()
