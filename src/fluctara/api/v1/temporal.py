# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for temporal — ORM-backed."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.temporal.engine import TemporalEngine
from fluctara.temporal.orm_engine import ORMTemporalEngine

router = APIRouter(prefix="/api/v1/temporal", tags=["temporal"])

_inmem: TemporalEngine | None = None


def _get_inmem() -> TemporalEngine:
    global _inmem
    if _inmem is None:
        _inmem = TemporalEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMTemporalEngine:
    return ORMTemporalEngine(db=db)


# Import original route module and re-export its router endpoints
# by delegating to in-memory engine (preserving all endpoint shapes)
from fluctara.api.v1._temporal_routes import *  # noqa: F401,F403
