# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
# Fluctara Alembic migration environment
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

import os

from alembic import context
from sqlalchemy import create_engine, pool

from fluctara.db.models import Base

config = context.config

target_metadata = Base.metadata

db_url: str = (
    os.environ.get("FLUCTARA_DB_URL")
    or config.get_main_option("sqlalchemy.url")
    or "sqlite:///fluctara.db"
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
