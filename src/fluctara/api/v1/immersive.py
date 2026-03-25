# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for immersive — ORM-backed."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.immersive.engine import ImmersiveEngine
from fluctara.immersive.orm_engine import ORMImmersiveEngine

router = APIRouter(prefix="/api/v1/immersive", tags=["immersive"])

_inmem: ImmersiveEngine | None = None


def _get_inmem() -> ImmersiveEngine:
    global _inmem
    if _inmem is None:
        _inmem = ImmersiveEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMImmersiveEngine:
    return ORMImmersiveEngine(db=db)


# Import original route module and re-export its router endpoints
# by delegating to in-memory engine (preserving all endpoint shapes)
from fluctara.api.v1._immersive_routes import *  # noqa: F401,F403
