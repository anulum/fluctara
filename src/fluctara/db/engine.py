# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""SQLAlchemy engine and session factory."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

_engine = None
_SessionLocal: sessionmaker[Session] | None = None


def init_db(db_url: str = "sqlite:///fluctara.db") -> None:
    global _engine, _SessionLocal
    connect_args = {}
    if db_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    _engine = create_engine(db_url, connect_args=connect_args, echo=False)
    if db_url.startswith("sqlite"):

        @event.listens_for(_engine, "connect")  # type: ignore[untyped-decorator]
        def _enable_fk(dbapi_conn: Any, _connection_record: Any) -> None:
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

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
