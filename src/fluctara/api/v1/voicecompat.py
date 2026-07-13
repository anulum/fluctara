# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice Commands Compatibility
"""Standalone-compatible Phase 47-50 voice command routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from fluctara.voice.commands import VoiceCommandParser

router = APIRouter(prefix="/api/v3/voice", tags=["voice"])

_engine: VoiceCommandParser | None = None


def _get_engine() -> VoiceCommandParser:
    global _engine
    if _engine is None:
        _engine = VoiceCommandParser()
    return _engine


class VoiceCommandRequest(BaseModel):
    text: str = Field(..., min_length=1)


@router.get("/status")
def voice_status() -> dict[str, Any]:
    engine = _get_engine()
    return {
        "available": True,
        "name": "Voice Commands",
        "intents": len(engine.list_intents()),
        "categories": len(engine.list_categories()),
        "history_size": len(engine.get_history()),
    }


@router.post("/parse")
def parse_voice_command(request: VoiceCommandRequest) -> dict[str, Any]:
    cmd = _get_engine().process(request.text)
    return {
        "command_id": cmd.command_id,
        "raw_text": cmd.raw_text,
        "intent": str(cmd.intent),
        "category": str(cmd.category),
        "parameters": cmd.params,
        "confidence": round(cmd.confidence, 2),
    }


@router.post("/execute")
def execute_voice_command(request: VoiceCommandRequest) -> dict[str, Any]:
    cmd = _get_engine().process(request.text)
    return {
        "command_id": cmd.command_id,
        "intent": str(cmd.intent),
        "executed": True,
        "result": {
            "raw_text": cmd.raw_text,
            "parameters": cmd.params,
            "response": cmd.response,
            "confidence": round(cmd.confidence, 2),
        },
    }


@router.get("/suggestions")
def get_command_suggestions() -> dict[str, Any]:
    return {"suggestions": _get_engine().suggest()}


@router.get("/history")
def get_command_history(limit: int = Query(10, ge=1, le=200)) -> dict[str, Any]:
    return {"history": _get_engine().get_history(limit=limit)}
