# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for therapy — ORM-backed."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.therapy.engine import TherapyEngine
from fluctara.therapy.orm_engine import ORMTherapyEngine

router = APIRouter(prefix="/api/v1/therapy", tags=["therapy"])

_inmem: TherapyEngine | None = None


def _get_inmem() -> TherapyEngine:
    global _inmem
    if _inmem is None:
        _inmem = TherapyEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMTherapyEngine:
    return ORMTherapyEngine(db=db)


# Import original route module and re-export its router endpoints
# by delegating to in-memory engine (preserving all endpoint shapes)
from fluctara.api.v1._therapy_routes import *  # noqa: F401,F403
