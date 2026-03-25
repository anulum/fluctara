# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for wellnessai — ORM-backed."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.wellnessai.engine import WellnessAIEngine
from fluctara.wellnessai.orm_engine import ORMWellnessAIEngine

router = APIRouter(prefix="/api/v1/wellnessai", tags=["wellnessai"])

_inmem: WellnessAIEngine | None = None


def _get_inmem() -> WellnessAIEngine:
    global _inmem
    if _inmem is None:
        _inmem = WellnessAIEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMWellnessAIEngine:
    return ORMWellnessAIEngine(db=db)


# Import original route module and re-export its router endpoints
# by delegating to in-memory engine (preserving all endpoint shapes)
from fluctara.api.v1._wellnessai_routes import *  # noqa: F401,F403
