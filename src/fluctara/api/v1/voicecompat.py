# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice Commands Compatibility
"""Compatibility routes for voice commands under ``/api/v3/voice``.

The parser is the one behind ``/api/v1/voice`` (:mod:`fluctara.voice.commands`),
so a command parsed here lands in the caller's own persisted history and is
served, cleared and exported only to that account. Earlier versions of these
routes held one process-wide parser whose history every caller could read.

Parsing is regex matching against a command catalogue: nothing here runs a
session, changes audio or reaches a device, so ``/execute`` reports what the
text was understood to mean and that it performed nothing.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.voice import CommandRequest
from fluctara.db.deps import get_db
from fluctara.voice.commands import MAX_HISTORY_COMMANDS, VoiceCommandParser

router = APIRouter(prefix="/api/v3/voice", tags=["voice"])

_STATELESS = VoiceCommandParser()
"""Db-less parser for the stateless catalogues (intents, categories, suggestions)."""


def _parser(db: Session = Depends(get_db)) -> VoiceCommandParser:
    """Return a parser bound to the request's database session."""
    return VoiceCommandParser(db=db)


@router.get("/status")
def voice_status(
    user_id: str = Depends(get_current_user_id),
    parser: VoiceCommandParser = Depends(_parser),
) -> dict[str, Any]:
    """Report the catalogue sizes and how many commands the caller's history holds."""
    return {
        "available": True,
        "name": "Voice Commands",
        "intents": len(_STATELESS.list_intents()),
        "categories": len(_STATELESS.list_categories()),
        "history_size": len(parser.get_history(user_id, limit=MAX_HISTORY_COMMANDS)),
    }


@router.post("/parse")
def parse_voice_command(
    request: CommandRequest,
    user_id: str = Depends(get_current_user_id),
    parser: VoiceCommandParser = Depends(_parser),
) -> dict[str, Any]:
    """Parse one command into intent and parameters and record it for the caller.

    ``confidence`` is 1.0 when a catalogue pattern matched and 0.0 when none did;
    the parser scores nothing in between.
    """
    cmd = parser.process(request.text, user_id)
    return {
        "command_id": cmd.command_id,
        "raw_text": cmd.raw_text,
        "intent": str(cmd.intent),
        "category": str(cmd.category),
        "parameters": cmd.params,
        "confidence": round(cmd.confidence, 2),
    }


@router.post("/execute")
def execute_voice_command(
    request: CommandRequest,
    user_id: str = Depends(get_current_user_id),
    parser: VoiceCommandParser = Depends(_parser),
) -> dict[str, Any]:
    """Parse one command and report that nothing was carried out.

    No route here starts a session, changes audio or reaches a device, so
    ``executed`` is false and ``reason`` says why; the app performs the intent.
    """
    cmd = parser.process(request.text, user_id)
    return {
        "command_id": cmd.command_id,
        "intent": str(cmd.intent),
        "executed": False,
        "reason": "parsed_only_no_action_performed",
        "result": {
            "raw_text": cmd.raw_text,
            "parameters": cmd.params,
            "response": cmd.response,
            "confidence": round(cmd.confidence, 2),
        },
    }


@router.get("/suggestions")
def get_command_suggestions() -> dict[str, Any]:
    """Return example commands the catalogue understands."""
    return {"suggestions": _STATELESS.suggest()}


@router.get("/history")
def get_command_history(
    limit: int = Query(10, ge=1, le=200),
    user_id: str = Depends(get_current_user_id),
    parser: VoiceCommandParser = Depends(_parser),
) -> dict[str, Any]:
    """Return the caller's own most recent commands."""
    return {"history": parser.get_history(user_id, limit=limit)}
