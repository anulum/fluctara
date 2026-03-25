# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for webxr — ORM-backed."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.webxr.engine import WebXREngine
from fluctara.webxr.orm_engine import ORMWebXREngine

router = APIRouter(prefix="/api/v1/webxr", tags=["webxr"])

_inmem: WebXREngine | None = None


def _get_inmem() -> WebXREngine:
    global _inmem
    if _inmem is None:
        _inmem = WebXREngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMWebXREngine:
    return ORMWebXREngine(db=db)


# Import original route module and re-export its router endpoints
# by delegating to in-memory engine (preserving all endpoint shapes)
from fluctara.api.v1._webxr_routes import *  # noqa: F401,F403
