# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Env

"""Alembic configuration for online migrations and offline SQL generation."""

from __future__ import annotations

import os
from typing import Any

from alembic import context
from sqlalchemy import create_engine, event, pool

from fluctara.db._schema_lock import lock_schema
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base

config = context.config

target_metadata = Base.metadata

# An operator helper may bind one explicit URL through the Alembic Config. For
# ordinary commands, mirror the runtime resolution in fluctara.db.engine: a full
# URL override, then the path-only variable, alembic.ini and the dev default.
_explicit_db_url = config.attributes.get("fluctara_explicit_database_url")
_orm_path = os.environ.get("FLUCTARA_ORM_DB_PATH")
db_url: str = (
    _explicit_db_url
    if isinstance(_explicit_db_url, str)
    else (
        os.environ.get("FLUCTARA_DB_URL")
        or (sqlite_url_for_path(_orm_path) if _orm_path else None)
        or config.get_main_option("sqlalchemy.url")
        or "sqlite:///fluctara.db"
    )
)


def run_migrations_offline() -> None:
    """Emit migration SQL with literal values without connecting to the database."""
    context.configure(url=db_url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run revisions on the selected database with SQLite FK checks enabled.

    The pragma is connection-local and must be set before Alembic begins its
    migration transaction. Other SQLAlchemy dialects retain their native
    constraint behaviour.
    """
    connectable = create_engine(db_url, poolclass=pool.NullPool)
    if connectable.dialect.name == "sqlite":

        @event.listens_for(connectable, "connect")
        def enable_sqlite_foreign_keys(dbapi_connection: Any, _record: Any) -> None:
            """Apply the runtime's foreign-key enforcement before migrations run."""
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
            finally:
                cursor.close()

    with connectable.connect() as connection:
        # A dedicated connection holds the migration lock across commits,
        # including concurrent index builds. NullPool closes it on every exit.
        lock_schema(connection, session=True)
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            transaction_per_migration=connection.dialect.name == "postgresql",
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
