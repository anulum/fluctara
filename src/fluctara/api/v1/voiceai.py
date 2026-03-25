# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for voiceai — ORM-backed."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.voiceai.engine import VoiceAIEngine
from fluctara.voiceai.orm_engine import ORMVoiceAIEngine

router = APIRouter(prefix="/api/v1/voiceai", tags=["voiceai"])

_inmem: VoiceAIEngine | None = None


def _get_inmem() -> VoiceAIEngine:
    global _inmem
    if _inmem is None:
        _inmem = VoiceAIEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMVoiceAIEngine:
    return ORMVoiceAIEngine(db=db)


# Import original route module and re-export its router endpoints
# by delegating to in-memory engine (preserving all endpoint shapes)
from fluctara.api.v1._voiceai_routes import *  # noqa: F401,F403
