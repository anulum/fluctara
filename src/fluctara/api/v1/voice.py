# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for voice command processing."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends
from pydantic import BaseModel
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

    return _engine


class CommandRequest(BaseModel):
    text: str


@router.post("/command")
def process_command(req: CommandRequest):
    cmd = _get_inmem().process(req.text)
    return asdict(cmd)


@router.post("/detect-wake")
def detect_wake_word(req: CommandRequest):
    return {"detected": _get_inmem().detect_wake_word(req.text)}


@router.get("/history")
def command_history(limit: int = 50):
    return {"history": _get_inmem().get_history(limit)}


@router.delete("/history")
def clear_history():
    n = _get_inmem().clear_history()
    return {"cleared": n}


@router.get("/intents")
def list_intents():
    return {"intents": _get_inmem().list_intents()}


@router.get("/categories")
def list_categories():
    return {"categories": _get_inmem().list_categories()}


@router.get("/suggest")
def suggestions():
    return {"suggestions": _get_inmem().suggest()}
