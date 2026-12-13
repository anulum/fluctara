# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Marketplace database isolation
"""Bind marketplace requests to an isolated SQLite database for one test."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi import FastAPI
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base


@contextmanager
def marketplace_database(app: FastAPI, directory: Path) -> Iterator[sessionmaker[Session]]:
    """Keep the full schema on disk and restore the application's dependencies on exit."""
    engine = create_engine(
        sqlite_url_for_path(directory / "marketplace.db"), connect_args={"check_same_thread": False}
    )
    previous = app.dependency_overrides
    try:
        # SQLite's legacy transaction mode otherwise commits each table and index separately.
        with engine.begin() as connection:
            connection.exec_driver_sql("BEGIN")
            Base.metadata.create_all(connection)
        sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

        def request_session() -> Iterator[Session]:
            """Give each HTTP request its own session on this database."""
            with sessions() as session:
                yield session

        app.dependency_overrides = {**previous, get_db: request_session}
        yield sessions
    finally:
        app.dependency_overrides = previous
        engine.dispose()
