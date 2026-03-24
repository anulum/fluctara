# Fluctara Alembic migration environment
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

import os

from alembic import context
from sqlalchemy import create_engine, pool

from fluctara.db.models import Base

config = context.config

target_metadata = Base.metadata

db_url = os.environ.get("FLUCTARA_DB_URL", config.get_main_option("sqlalchemy.url"))


def run_migrations_offline():
    context.configure(url=db_url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    connectable = create_engine(db_url, poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
