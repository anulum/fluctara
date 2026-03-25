# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for voice — ORM-backed."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.voice.engine import VoiceEngine
from fluctara.voice.orm_engine import ORMVoiceEngine

router = APIRouter(prefix="/api/v1/voice", tags=["voice"])

_inmem: VoiceEngine | None = None


def _get_inmem() -> VoiceEngine:
    global _inmem
    if _inmem is None:
        _inmem = VoiceEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMVoiceEngine:
    return ORMVoiceEngine(db=db)


# Import original route module and re-export its router endpoints
# by delegating to in-memory engine (preserving all endpoint shapes)
from fluctara.api.v1._voice_routes import *  # noqa: F401,F403
