# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""FastAPI dependency for database sessions."""

from __future__ import annotations

from collections.abc import Generator
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.orm import Session
else:
    Session = Any

__all__ = ["Session", "get_db"]


def get_db() -> Generator[Session, None, None]:
    from fluctara.db.engine import get_session

    db = get_session()
    try:
        yield db
    finally:
        db.close()
