# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Integration database fixtures
"""Provide isolated databases for Studio custody and ORM tenant-policy integration tests."""

import os
import subprocess
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from fluctara.db.engine import sqlite_url_for_path
from tests.orm_tenant_support import OrmTenantStorage


@pytest.fixture(scope="session")
def postgresql_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str | None]:
    """Name the configured server, or run a private one where PostgreSQL is installed.

    The private server answers this account alone on an abstract socket and ends with the
    session. PostgreSQL does not start as root; without a server there is no URL.
    """
    configured = os.environ.get("FLUCTARA_TEST_PG_URL")
    # A computer with the client alone has the same folder without the two server programs.
    servers = [
        path.parent
        for path in Path("/usr/lib/postgresql").glob("[0-9]*/bin/initdb")
        if path.with_name("pg_ctl").is_file()
    ]
    if configured or not servers or os.geteuid() == 0:
        yield configured
        return
    newest = max(servers, key=lambda folder: int(folder.parent.name))
    initdb, pg_ctl = newest / "initdb", newest / "pg_ctl"
    data = tmp_path_factory.mktemp("postgresql") / "data"
    socket = "@fluctara-test-" + uuid.uuid4().hex

    def run(*command: str | Path) -> None:
        # The server would keep a captured pipe open, so its output goes to its log.
        subprocess.run(command, check=True, stdout=subprocess.DEVNULL, timeout=300)

    access = ("--auth-local=peer", "--auth-host=reject")
    run(initdb, "-D", data, "--encoding=UTF8", "--locale=C", "--no-sync", *access)
    options = f"-h '' -k {socket} -c fsync=off"
    run(pg_ctl, "-D", data, "-l", data.parent / "server.log", "-o", options, "-w", "start")
    try:
        yield f"postgresql+psycopg:///postgres?host=%40{socket[1:]}"
    finally:
        run(pg_ctl, "-D", data, "-m", "fast", "-w", "stop")


@pytest.fixture(params=["sqlite", "postgresql"])
def studio_database_url(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[str]:
    """Provide isolated storage in a file or in a schema of the disposable server."""
    if request.param == "sqlite":
        yield sqlite_url_for_path(tmp_path / "processes.db")
        return
    server: str | None = request.getfixturevalue("postgresql_server")
    if not server:
        pytest.skip("FLUCTARA_TEST_PG_URL required for live PostgreSQL process qualification")
    base = make_url(server)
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
