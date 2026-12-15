# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Deps
"""FastAPI dependency for database sessions."""

from __future__ import annotations

from collections.abc import Generator
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.orm import Session
else:
    Session = Any

__all__ = ["Session", "get_db"]


def get_db() -> Generator[Session]:
    """Yield one database session for a request and close it when the request ends.

    Yields
    ------
    Session
        A session from :func:`fluctara.db.engine.get_session`, closed on exit
        whether the request succeeded or raised.
    """
    from fluctara.db.engine import get_session

    db = get_session()
    try:
        yield db
    finally:
        db.close()
