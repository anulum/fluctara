# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for protocolgen — ORM-backed."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.protocolgen.engine import ProtocolGenEngine
from fluctara.protocolgen.orm_engine import ORMProtocolGenEngine

router = APIRouter(prefix="/api/v1/protocolgen", tags=["protocolgen"])

_inmem: ProtocolGenEngine | None = None


def _get_inmem() -> ProtocolGenEngine:
    global _inmem
    if _inmem is None:
        _inmem = ProtocolGenEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMProtocolGenEngine:
    return ORMProtocolGenEngine(db=db)


# Import original route module and re-export its router endpoints
# by delegating to in-memory engine (preserving all endpoint shapes)
from fluctara.api.v1._protocolgen_routes import *  # noqa: F401,F403
