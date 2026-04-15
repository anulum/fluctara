# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice
"""REST endpoints for voice command processing."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from fluctara.db.deps import Session, get_db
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
def process_command(req: CommandRequest) -> Any:
    cmd = _get_inmem().process(req.text)
    return asdict(cmd)


@router.post("/detect-wake")
def detect_wake_word(req: CommandRequest) -> Any:
    return {"detected": _get_inmem().detect_wake_word(req.text)}


@router.get("/history")
def command_history(limit: int = 50) -> Any:
    return {"history": _get_inmem().get_history(limit)}


@router.delete("/history")
def clear_history() -> Any:
    n = _get_inmem().clear_history()
    return {"cleared": n}


@router.get("/intents")
def list_intents() -> Any:
    return {"intents": _get_inmem().list_intents()}


@router.get("/categories")
def list_categories() -> Any:
    return {"categories": _get_inmem().list_categories()}


@router.get("/suggest")
def suggestions() -> Any:
    return {"suggestions": _get_inmem().suggest()}


@router.post("/suggest")
def suggestions_for_frontend(_payload: dict[str, Any] | None = None) -> Any:
    """Frontend method alias; payload is currently ignored by the in-memory engine."""
    return suggestions()
