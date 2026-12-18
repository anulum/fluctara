# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol session routes
"""Generic protocol sessions owned by the caller: start, stop and list.

A foreign session id reads as not found.
"""

from __future__ import annotations

from typing import Any

from fastapi import Depends, HTTPException
from pydantic import (
    BaseModel,
    ConfigDict,
    JsonValue,
)

from fluctara.api.v1.deps import ListLimit, get_current_user_id
from fluctara.api.v1.protocols.catalogue import ProtocolType
from fluctara.api.v1.protocols.routing import ProtocolSessionStore, family_router, protocol_engine

router = family_router()


class SessionStartRequest(BaseModel):
    """Select a built-in protocol type and optional JSON settings for a session."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    protocol_type: ProtocolType
    config: dict[str, JsonValue] | None = None


@router.post("/sessions/start", summary="Start a protocol session")
def start_session(
    req: SessionStartRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ProtocolSessionStore = Depends(protocol_engine),
) -> Any:
    """Start a generic protocol session owned by the caller."""
    return eng.start_session(req.protocol_type, req.config, owner=user_id)


@router.post("/sessions/{session_id}/stop", summary="Stop a protocol session")
def stop_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ProtocolSessionStore = Depends(protocol_engine),
) -> Any:
    """Stop the caller's own protocol session (a foreign id reads as not found)."""
    s = eng.stop_session(session_id, owner=user_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return s


@router.get("/sessions", summary="List protocol sessions")
def list_sessions(
    limit: ListLimit = 20,
    user_id: str = Depends(get_current_user_id),
    eng: ProtocolSessionStore = Depends(protocol_engine),
) -> Any:
    """List the caller's protocol sessions."""
    return {"sessions": eng.list_sessions(limit, owner=user_id)}
