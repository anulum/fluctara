# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical core test storage
"""Exercise clinical endpoints and independent readers on the same isolated database."""

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base


@pytest.fixture(scope="module")
def clinical_db(
    app: FastAPI, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[sessionmaker[Session]]:
    """Give each module its own SQLite file and each request a separate session."""
    tmp_path = tmp_path_factory.mktemp("clinical-core")
    engine = create_engine(sqlite_url_for_path(tmp_path / "clinical.sqlite"))
    previous = app.dependency_overrides
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.exec_driver_sql("PRAGMA journal_mode=WAL")
            # Start a physical transaction before SQLite issues any schema DDL.
            connection.exec_driver_sql("BEGIN")
            Base.metadata.create_all(connection)
        sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

        def request_session() -> Iterator[Session]:
            """Release the database session at the end of each HTTP request."""
            with sessions() as session:
                yield session

        app.dependency_overrides = {**previous, get_db: request_session}
        yield sessions
    finally:
        app.dependency_overrides = previous
        engine.dispose()
