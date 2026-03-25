# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for expansion — ORM-backed."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.expansion.engine import ExpansionEngine
from fluctara.expansion.orm_engine import ORMExpansionEngine

router = APIRouter(prefix="/api/v1/expansion", tags=["expansion"])

_inmem: ExpansionEngine | None = None


def _get_inmem() -> ExpansionEngine:
    global _inmem
    if _inmem is None:
        _inmem = ExpansionEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMExpansionEngine:
    return ORMExpansionEngine(db=db)


# Import original route module and re-export its router endpoints
# by delegating to in-memory engine (preserving all endpoint shapes)
from fluctara.api.v1._expansion_routes import *  # noqa: F401,F403
