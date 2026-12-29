# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sync
"""REST endpoints for cloud sync (session backup, protocol sharing)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StrictFloat, StrictInt

from fluctara.api.v1.deps import get_current_user_id
from fluctara.first_use import made_once
from fluctara.platform.cloud_sync import CloudSynchronizer, PrivacyLevel, protocol_listing

router = APIRouter(prefix="/api/v1/sync", tags=["sync"])

_engine: CloudSynchronizer | None = None


@made_once
def _lazy() -> CloudSynchronizer:
    """Return the process's synchronizer, made on first use."""
    global _engine
    if _engine is None:
        _engine = CloudSynchronizer()
    return _engine


def erase_user_data(user_id: str) -> int:
    """Forget the account's sync data held in this process; how many records went.

    The entry point for account erasure of in-memory data: the engine is made on first
    use, so before it nothing is held and the answer is 0.
    """
    return 0 if _engine is None else _engine.forget_account(user_id)


class BackupRequest(BaseModel):
    """A session's data to keep as the caller's backup of it."""

    session_id: str
    data: dict[str, Any]


class ShareRequest(BaseModel):
    """A protocol to share: ``private``, ``anonymous`` (listed without its author) or ``public``.

    An unknown ``privacy`` is 422; until 2026-11-24 it reached the engine and was a 500.
    """

    name: str
    description: str = ""
    parameters: dict[str, Any] = {}
    privacy: PrivacyLevel = PrivacyLevel.ANONYMOUS
    tags: list[str] = []


class RateRequest(BaseModel):
    """A 1–5 rating of a shared protocol; a JSON boolean is refused, not read as 1 or 0."""

    protocol_id: str
    rating: StrictFloat | StrictInt = Field(ge=1.0, le=5.0)


@router.post("/backup")
def backup_session(
    req: BackupRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Keep the session's data as the caller's backup and return the record."""
    result = _lazy().backup_session(user_id, req.session_id, req.data)
    return asdict(result)


@router.get("/backups")
def get_backups(
    user_id: str = Depends(get_current_user_id), limit: int = Query(50, ge=1, le=200)
) -> Any:
    """Return the caller's backups, newest first; ``limit`` 1–200 (default 50)."""
    return {"backups": [asdict(b) for b in _lazy().get_backups(user_id, limit)]}


@router.get("/restore/{backup_id}")
def restore_backup(
    backup_id: str,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Return the data of one of the caller's backups; another account's backup is 404."""
    # Scope the restore to the caller: a backup id alone must not disclose
    # another user's session data.
    data = _lazy().restore_backup(backup_id, user_id)
    if data is None:
        raise HTTPException(404, "Backup not found")
    return {"data": data}


@router.post("/share")
def share_protocol(
    req: ShareRequest,
    author_id: str = Depends(get_current_user_id),
) -> Any:
    """Share a protocol as the caller and return the whole record, the caller's own."""
    result = _lazy().share_protocol(
        author_id=author_id,
        name=req.name,
        description=req.description,
        parameters=req.parameters,
        privacy=req.privacy,
        tags=req.tags,
    )
    return asdict(result)


@router.get("/browse")
def browse_protocols(tag: str | None = None, limit: int = Query(20, ge=1, le=100)) -> Any:
    """Return listed protocols (with ``tag``), best rated first; ``limit`` 1–100 (default 20).

    An anonymous share is listed with ``author_id`` ``None``; a private one is not listed.
    """
    items = _lazy().browse_protocols(tag, limit)
    return {"protocols": [protocol_listing(p) for p in items]}


@router.get("/download/{protocol_id}")
def download_protocol(protocol_id: str) -> Any:
    """Return a listed protocol's name, description, parameters and tags; a private one is 404."""
    result = _lazy().download_protocol(protocol_id)
    if result is None:
        raise HTTPException(404, "Protocol not found or private")
    return result


@router.post("/rate")
def rate_protocol(req: RateRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Keep the caller's rating of a protocol they may see; a repeat replaces it.

    A missing protocol, and a private one the caller did not author, is 404.
    """
    if not _lazy().rate_protocol(req.protocol_id, float(req.rating), user_id):
        raise HTTPException(404, "Protocol not found")
    return {"status": "ok"}
