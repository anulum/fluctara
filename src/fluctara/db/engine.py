# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Engine
"""SQLAlchemy engine and session factory."""

from __future__ import annotations

import os
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

_engine = None
_SessionLocal: sessionmaker[Session] | None = None


def _default_db_url() -> str:
    """Resolve the ORM database URL for implicit engine initialisation.

    A hardened production service cannot write next to its working directory
    (``ProtectSystem=strict``), so the relative dev default must be
    overridable from the environment: ``FLUCTARA_DB_URL`` carries a full
    SQLAlchemy URL (the same override the alembic migrations honour) and
    ``FLUCTARA_ORM_DB_PATH`` a plain file path, consistent with the sibling
    ``FLUCTARA_*_DB_PATH`` variables.
    """
    url = os.environ.get("FLUCTARA_DB_URL")
    if url:
        return url
    path = os.environ.get("FLUCTARA_ORM_DB_PATH")
    if path:
        return f"sqlite:///{path}"
    return "sqlite:///fluctara.db"


def default_database_url() -> str:
    """The ORM database URL the service uses when none is given.

    Operator commands that work on the service's database resolve it the same way,
    from ``FLUCTARA_DB_URL`` or ``FLUCTARA_ORM_DB_PATH``.

    Returns
    -------
    str
        A SQLAlchemy URL.
    """
    return _default_db_url()


def init_db(db_url: str | None = None) -> None:
    global _engine, _SessionLocal
    if db_url is None:
        db_url = _default_db_url()
    connect_args = {}
    if db_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    _engine = create_engine(db_url, connect_args=connect_args, echo=False)
    if db_url.startswith("sqlite"):
        # WAL keeps readers from blocking the single writer; busy_timeout makes a
        # writer wait rather than fail with SQLITE_BUSY when another connection
        # holds the write lock — concurrent mutations on different entities run on
        # separate connections, so without it they would error under load. WAL is
        # a no-op for an in-memory database, so it is only requested for files.
        use_wal = ":memory:" not in db_url

        @event.listens_for(_engine, "connect")
        def _sqlite_pragmas(dbapi_conn: Any, _connection_record: Any) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            if use_wal:
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    _SessionLocal = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)

    from fluctara.db.models import Base

    Base.metadata.create_all(bind=_engine)


def get_session() -> Session:
    if _SessionLocal is None:
        init_db()
    assert _SessionLocal is not None
    return _SessionLocal()


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        init_db()
    assert _engine is not None
    return _engine
