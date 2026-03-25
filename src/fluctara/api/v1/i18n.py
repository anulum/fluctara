# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for i18n — ORM-backed."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.i18n.engine import I18nEngine
from fluctara.i18n.orm_engine import ORMI18nEngine

router = APIRouter(prefix="/api/v1/i18n", tags=["i18n"])

_inmem: I18nEngine | None = None


def _get_inmem() -> I18nEngine:
    global _inmem
    if _inmem is None:
        _inmem = I18nEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMI18nEngine:
    return ORMI18nEngine(db=db)


# Import original route module and re-export its router endpoints
# by delegating to in-memory engine (preserving all endpoint shapes)
from fluctara.api.v1._i18n_routes import *  # noqa: F401,F403
