# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST routes for session persistence."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

if TYPE_CHECKING:
    from fluctara.db.sessions import SessionStore

router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])

_store: SessionStore | None = None


def get_store() -> SessionStore:
    global _store
    if _store is None:
        from fluctara.db.sessions import SessionStore

        _store = SessionStore()
    return _store


def set_store(store: SessionStore) -> None:
    global _store
    _store = store


class CreateSessionRequest(BaseModel):
    protocol_id: str | None = None
    state: dict[str, Any] | None = None


class UpdateSessionRequest(BaseModel):
    duration_s: float | None = None
    evs_grade: str | None = None
    evs_avg: float | None = None
    evs_peak: float | None = None
    state: dict[str, Any] | None = None


@router.post("")
async def create_session(body: CreateSessionRequest) -> Any:
    s = get_store()
    session = s.create(protocol_id=body.protocol_id, state=body.state)
    return s.to_dict(session)


@router.get("")
async def list_sessions(limit: int = 20) -> Any:
    s = get_store()
    return [s.to_dict(sess) for sess in s.list_recent(limit)]


@router.get("/{session_id}")
async def get_session(session_id: str) -> Any:
    s = get_store()
    session = s.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")
    return s.to_dict(session)


@router.patch("/{session_id}")
async def update_session(session_id: str, body: UpdateSessionRequest) -> Any:
    s = get_store()
    session = s.update(
        session_id,
        duration_s=body.duration_s,
        evs_grade=body.evs_grade,
        evs_avg=body.evs_avg,
        evs_peak=body.evs_peak,
        state=body.state,
    )
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")
    return s.to_dict(session)


@router.delete("/{session_id}")
async def delete_session(session_id: str) -> Any:
    s = get_store()
    deleted = s.delete(session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="session not found")
    return {"status": "deleted"}
