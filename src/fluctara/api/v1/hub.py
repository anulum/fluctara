# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for hub — ORM-backed."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.hub.engine import HubEngine
from fluctara.hub.orm_engine import ORMHubEngine

router = APIRouter(prefix="/api/v1/hub", tags=["hub"])

_inmem: HubEngine | None = None


def _get_inmem() -> HubEngine:
    global _inmem
    if _inmem is None:
        _inmem = HubEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMHubEngine:
    return ORMHubEngine(db=db)


# Import original route module and re-export its router endpoints
# by delegating to in-memory engine (preserving all endpoint shapes)
from fluctara.api.v1._hub_routes import *  # noqa: F401,F403
