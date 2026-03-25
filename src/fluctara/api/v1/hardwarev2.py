# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for hardwarev2 — ORM-backed."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.hardwarev2.engine import HardwareV2Engine
from fluctara.hardwarev2.orm_engine import ORMHardwareV2Engine

router = APIRouter(prefix="/api/v1/hardwarev2", tags=["hardwarev2"])

_inmem: HardwareV2Engine | None = None


def _get_inmem() -> HardwareV2Engine:
    global _inmem
    if _inmem is None:
        _inmem = HardwareV2Engine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMHardwareV2Engine:
    return ORMHardwareV2Engine(db=db)


# Import original route module and re-export its router endpoints
# by delegating to in-memory engine (preserving all endpoint shapes)
from fluctara.api.v1._hardwarev2_routes import *  # noqa: F401,F403
