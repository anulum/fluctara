# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice
"""REST endpoints for voice command processing.

Each account's command history is its own log, owned by that account and
persisted through the ORM ``GenericStore`` behind a request-scoped
:class:`VoiceCommandParser`, so it survives a restart and is served, cleared and
exported only to the account that spoke it. Pattern matching, wake-word
detection and the intent / category / suggestion catalogues are stateless and
served from a module-level db-less parser (the POST ``/suggest`` alias calls the
GET handler directly, so that handler must not carry a request-scoped
dependency).
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import get_db
from fluctara.voice.commands import VoiceCommandParser

router = APIRouter(prefix="/api/v1/voice", tags=["voice"])


# Stateless surfaces (matching, wake-word, catalogues, suggestions) hold no
# history, so they share one process-wide db-less parser. This keeps the GET
# ``/suggest`` handler free of a request-scoped dependency, so the POST alias
# can call it directly.
_STATELESS = VoiceCommandParser()


def _suite(db: Session = Depends(get_db)) -> VoiceCommandParser:
    """Resolve a request-scoped parser bound to the DB session (history routes)."""
    return VoiceCommandParser(db=db)


MAX_COMMAND_CHARACTERS = 1000
"""Longest command text accepted, so a history entry stays bounded."""


class CommandRequest(BaseModel):
    """One spoken or typed command."""

    text: str = Field(min_length=1, max_length=MAX_COMMAND_CHARACTERS)


@router.post("/command")
def process_command(
    req: CommandRequest,
    user_id: str = Depends(get_current_user_id),
    suite: VoiceCommandParser = Depends(_suite),
) -> Any:
    """Parse one command and record it in the caller's own history."""
    return asdict(suite.process(req.text, user_id))


@router.post("/detect-wake")
def detect_wake_word(req: CommandRequest) -> Any:
    """Check the command text for the configured wake word."""
    return {"detected": _STATELESS.detect_wake_word(req.text)}


@router.get("/history")
def command_history(
    limit: int = Query(50, ge=1, le=200),
    user_id: str = Depends(get_current_user_id),
    suite: VoiceCommandParser = Depends(_suite),
) -> Any:
    """Return the caller's own most recent commands."""
    return {"history": suite.get_history(user_id, limit)}


@router.delete("/history")
def clear_history(
    user_id: str = Depends(get_current_user_id),
    suite: VoiceCommandParser = Depends(_suite),
) -> Any:
    """Delete the caller's own command history."""
    return {"cleared": suite.clear_history(user_id)}


@router.get("/intents")
def list_intents() -> Any:
    """List the intents recognised by the command parser."""
    return {"intents": _STATELESS.list_intents()}


@router.get("/categories")
def list_categories() -> Any:
    """List the available voice command categories."""
    return {"categories": _STATELESS.list_categories()}


@router.get("/suggest")
def suggestions() -> Any:
    """Return sample commands for the voice interface."""
    return {"suggestions": _STATELESS.suggest()}


@router.post("/suggest")
def suggestions_for_frontend(_payload: dict[str, Any] | None = None) -> Any:
    """Frontend method alias; payload is currently ignored by the in-memory engine."""
    return suggestions()
