# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""FastAPI dependency for database sessions."""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy.orm import Session

from fluctara.db.engine import get_session


def get_db() -> Generator[Session, None, None]:
    db = get_session()
    try:
        yield db
    finally:
        db.close()
