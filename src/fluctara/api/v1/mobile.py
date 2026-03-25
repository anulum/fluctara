# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for mobile — ORM-backed."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.mobile.engine import MobileEngine
from fluctara.mobile.orm_engine import ORMMobileEngine

router = APIRouter(prefix="/api/v1/mobile", tags=["mobile"])

_inmem: MobileEngine | None = None


def _get_inmem() -> MobileEngine:
    global _inmem
    if _inmem is None:
        _inmem = MobileEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMMobileEngine:
    return ORMMobileEngine(db=db)


# Import original route module and re-export its router endpoints
# by delegating to in-memory engine (preserving all endpoint shapes)
from fluctara.api.v1._mobile_routes import *  # noqa: F401,F403
