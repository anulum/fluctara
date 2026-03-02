# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for voice command processing."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter
from pydantic import BaseModel

from fluctara.voice.engine import VoiceEngine

router = APIRouter(prefix="/api/v1/voice", tags=["voice"])

_engine: VoiceEngine | None = None


def _lazy() -> VoiceEngine:
    global _engine
    if _engine is None:
        _engine = VoiceEngine()
    return _engine


class CommandRequest(BaseModel):
    text: str


@router.post("/command")
def process_command(req: CommandRequest):
    cmd = _lazy().process(req.text)
    return asdict(cmd)


@router.post("/detect-wake")
def detect_wake_word(req: CommandRequest):
    return {"detected": _lazy().detect_wake_word(req.text)}


@router.get("/history")
def command_history(limit: int = 50):
    return {"history": _lazy().get_history(limit)}


@router.delete("/history")
def clear_history():
    n = _lazy().clear_history()
    return {"cleared": n}


@router.get("/intents")
def list_intents():
    return {"intents": _lazy().list_intents()}


@router.get("/categories")
def list_categories():
    return {"categories": _lazy().list_categories()}


@router.get("/suggest")
def suggestions():
    return {"suggestions": _lazy().suggest()}
