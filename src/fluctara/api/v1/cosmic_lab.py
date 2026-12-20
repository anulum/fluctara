# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Experimental Lab API
"""Owner-only Experimental Lab CRUD, audition and reproducibility export."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from fluctara.api.v1.audio import ENGINE_UNAVAILABLE
from fluctara.api.v1.deps import get_current_user_id
from fluctara.cosmic.lab_bundle import build_lab_bundle
from fluctara.cosmic.lab_contracts import (
    LabDeletionRequest,
    LabDeletionResult,
    LabExploration,
    LabExplorationCreate,
    LabExplorationPage,
    LabExplorationRevise,
)
from fluctara.cosmic.lab_store import (
    CosmicLabStore,
    LabConflictError,
    LabNotFoundError,
    LabPolicyError,
)
from fluctara.cosmic.sonification import SonificationRenderError, compile_sonification
from fluctara.db.deps import get_db
from fluctara.db.field_seal import EncryptionKeyUnavailable
from fluctara.refusals import refusal_detail

router = APIRouter(prefix="/api/v1/cosmic/lab", tags=["cosmic experimental lab"])
logger = logging.getLogger(__name__)
UserId = Annotated[str, Depends(get_current_user_id)]
Database = Annotated[Session, Depends(get_db)]

LAB_UNAVAILABLE = "The Experimental Lab is temporarily unavailable. Please try again later."
"""Caller text when the lab store cannot run because the server lacks its encryption key."""


def _run[Result](action: Callable[[], Result]) -> Result:
    """Translate store policy, ownership and conflict failures at one boundary."""
    try:
        return action()
    except LabNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except LabConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except EncryptionKeyUnavailable as exc:
        # Server setup, not caller input: log it and answer a fixed sentence.
        logger.warning("Experimental Lab unavailable: %s", exc)
        raise HTTPException(status_code=503, detail=LAB_UNAVAILABLE) from None
    except LabPolicyError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None


@router.post("/explorations", response_model=LabExploration, status_code=201)
def create_exploration(
    request: LabExplorationCreate,
    user_id: UserId,
    db: Database,
) -> LabExploration:
    """Create an encrypted private exploration labelled as unvalidated."""
    return _run(lambda: CosmicLabStore(db).create(user_id, request))


@router.get("/explorations", response_model=LabExplorationPage)
def list_explorations(
    user_id: UserId,
    db: Database,
    limit: Annotated[int, Query(ge=1, le=50)] = 50,
) -> LabExplorationPage:
    """List only the authenticated owner's current Lab revisions."""
    return _run(lambda: CosmicLabStore(db).list(user_id, limit=limit))


@router.get("/explorations/{exploration_id}", response_model=LabExploration)
def get_exploration(
    exploration_id: str,
    user_id: UserId,
    db: Database,
) -> LabExploration:
    """Read one owner-scoped exploration without foreign-existence leakage."""
    return _run(lambda: CosmicLabStore(db).get(user_id, exploration_id))


@router.put("/explorations/{exploration_id}", response_model=LabExploration)
def revise_exploration(
    exploration_id: str,
    request: LabExplorationRevise,
    user_id: UserId,
    db: Database,
    expected_revision: Annotated[int, Query(ge=1)],
) -> LabExploration:
    """Append an immutable revision with optimistic conflict protection."""
    return _run(
        lambda: CosmicLabStore(db).revise(user_id, exploration_id, expected_revision, request)
    )


@router.delete("/explorations/{exploration_id}", response_model=LabDeletionResult)
def delete_exploration(
    exploration_id: str,
    request: LabDeletionRequest,
    user_id: UserId,
    db: Database,
) -> LabDeletionResult:
    """Erase all private values and retain only value-free deletion evidence."""
    return _run(lambda: CosmicLabStore(db).delete(user_id, exploration_id, request))


@router.get("/explorations/{exploration_id}/audition")
def audition_exploration(
    exploration_id: str,
    user_id: UserId,
    db: Database,
) -> Response:
    """Compile the exact current revision into a no-autoplay audition ZIP."""
    exploration = _run(lambda: CosmicLabStore(db).get(user_id, exploration_id))
    try:
        package = compile_sonification(exploration.snapshot.content.sonification_request)
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail=refusal_detail(exc, "Invalid exploration data")
        ) from None
    except SonificationRenderError as exc:
        # Renderer diagnostics name native internals; the caller reads a fixed sentence.
        logger.warning("Experimental Lab render unavailable: %s", exc)
        raise HTTPException(status_code=503, detail=ENGINE_UNAVAILABLE) from None
    return Response(
        content=package.archive,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{exploration_id}-audition.zip"',
            "X-Fluctara-Lab-Evidence": "exploratory_not_validated",
            "X-Fluctara-Lab-Package-SHA256": package.archive_sha256,
            "X-Fluctara-Lab-Public-Sharing": "forbidden",
        },
    )


@router.get("/explorations/{exploration_id}/bundle")
def export_exploration(
    exploration_id: str,
    user_id: UserId,
    db: Database,
) -> Response:
    """Export all retained versions plus the current deterministic audition."""
    revisions = _run(lambda: CosmicLabStore(db).revisions(user_id, exploration_id))
    try:
        archive, digest = build_lab_bundle(revisions)
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail=refusal_detail(exc, "Invalid exploration data")
        ) from None
    except SonificationRenderError as exc:
        # Renderer diagnostics name native internals; the caller reads a fixed sentence.
        logger.warning("Experimental Lab render unavailable: %s", exc)
        raise HTTPException(status_code=503, detail=ENGINE_UNAVAILABLE) from None
    return Response(
        content=archive,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{exploration_id}-lab-bundle.zip"',
            "X-Fluctara-Lab-Evidence": "exploratory_not_validated",
            "X-Fluctara-Lab-Bundle-SHA256": digest,
            "X-Fluctara-Lab-Public-Sharing": "forbidden",
        },
    )


__all__ = ["router"]
