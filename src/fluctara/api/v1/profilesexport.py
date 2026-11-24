# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Profiles Export
"""REST endpoints for the legacy plural profiles export path.

The same contract as :mod:`fluctara.api.v1.profileio` under ``/api/v1/profiles``: the
import merges into the caller's stored portable profile and answers with it (needs
``PUR-PERSONALISE``, and ``PUR-BIOMETRIC`` for a ``biometric_baseline`` section),
``GET /export`` exports that profile and ``DELETE`` removes it. The profile modules load on
the first request, not at import.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import (
    get_rights_store,
    require_biometric_choice,
    require_processing_allowed,
)
from fluctara.api.v1.profile_io_schema import ExportRequest, ImportRequest
from fluctara.db.deps import Session, get_db
from fluctara.privacy.registry import ProcessingAction
from fluctara.privacy.rights import RightsJobStore

router = APIRouter(prefix="/api/v1/profiles", tags=["profiles"])

UserId = Annotated[str, Depends(get_current_user_id)]
RightsStore = Annotated[RightsJobStore, Depends(get_rights_store)]


def _get_profile_io() -> Any:
    from fluctara.platform import profile_io

    return profile_io


def _store(db: Session = Depends(get_db)) -> Any:
    from fluctara.platform.profile_io_store import PortableProfileStore

    return PortableProfileStore(db)


Store = Annotated[Any, Depends(_store)]


@router.post("/export", summary="Export selected profile sections")
def do_export(req: ExportRequest) -> Any:
    """Export a client-supplied profile document; nothing is read or stored.

    A document nested too deep or holding a non-finite number is a 422 with a fixed detail.
    """
    mod = _get_profile_io()
    problem = mod.document_problem(req.profile_data)
    if problem is not None:
        raise HTTPException(422, f"profile_data {problem}")
    result = mod.export_profile(req.profile_data, mod.ExportFormat(req.format), req.sections)
    return asdict(result)


@router.get("/export", summary="Export the caller's stored profile")
def export_default_profile(user_id: UserId, store: Store) -> Any:
    """Export every section of the caller's stored profile (``{}`` before an import)."""
    mod = _get_profile_io()
    result = mod.export_profile(store.load(user_id), mod.ExportFormat.JSON)
    return asdict(result)


@router.post("/import", summary="Import a profile into the caller's stored profile")
def do_import(req: ImportRequest, user_id: UserId, store: Store, rights: RightsStore) -> Any:
    """Merge a profile document into the caller's stored profile; answer with both."""
    from fluctara.platform.profile_io_store import import_document

    require_processing_allowed(user_id, "PUR-PERSONALISE", ProcessingAction.COLLECT, rights)
    return import_document(store, user_id, req.data, req.format, req.mode, require_biometric_choice)


@router.delete("", summary="Delete the caller's stored profile")
def delete_profile(user_id: UserId, store: Store) -> dict[str, bool]:
    """Delete the caller's stored profile; ``deleted`` is ``False`` when there was none."""
    return {"deleted": store.clear(user_id)}


@router.get("/sections", summary="List exportable sections")
def available_sections() -> Any:
    """List the configuration sections that can be exported or imported."""
    return {"sections": _get_profile_io().SECTIONS}
