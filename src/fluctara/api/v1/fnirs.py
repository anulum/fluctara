# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for fnirs — ORM-backed."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.fnirs.engine import FNIRSEngine
from fluctara.fnirs.orm_engine import ORMFNIRSEngine

router = APIRouter(prefix="/api/v1/fnirs", tags=["fnirs"])

_inmem: FNIRSEngine | None = None


def _get_inmem() -> FNIRSEngine:
    global _inmem
    if _inmem is None:
        _inmem = FNIRSEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMFNIRSEngine:
    return ORMFNIRSEngine(db=db)


# Import original route module and re-export its router endpoints
# by delegating to in-memory engine (preserving all endpoint shapes)
from fluctara.api.v1._fnirs_routes import *  # noqa: F401,F403
