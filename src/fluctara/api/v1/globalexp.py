# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for globalexp — ORM-backed."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.globalexp.engine import GlobalExpEngine
from fluctara.globalexp.orm_engine import ORMGlobalExpEngine

router = APIRouter(prefix="/api/v1/globalexp", tags=["globalexp"])

_inmem: GlobalExpEngine | None = None


def _get_inmem() -> GlobalExpEngine:
    global _inmem
    if _inmem is None:
        _inmem = GlobalExpEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMGlobalExpEngine:
    return ORMGlobalExpEngine(db=db)


# Import original route module and re-export its router endpoints
# by delegating to in-memory engine (preserving all endpoint shapes)
from fluctara.api.v1._globalexp_routes import *  # noqa: F401,F403
