# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Env

from __future__ import annotations

import os

from alembic import context
from sqlalchemy import create_engine, pool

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
        or (f"sqlite:///{_orm_path}" if _orm_path else None)
        or config.get_main_option("sqlalchemy.url")
        or "sqlite:///fluctara.db"
    )
)


def run_migrations_offline() -> None:
    context.configure(url=db_url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(db_url, poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
