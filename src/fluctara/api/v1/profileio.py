# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Profileio
"""REST endpoints for profile export/import.

``POST /import`` merges a profile document into the caller's stored portable profile
(:mod:`fluctara.platform.profile_io_store`), an empty one included, stores it, and answers
with the import result and the stored profile. It needs an active ``PUR-PERSONALISE``
choice, and a document carrying ``biometric_baseline`` also needs ``PUR-BIOMETRIC``.
``GET /export`` exports the caller's stored profile, and ``DELETE`` (the bare prefix)
removes it; reading and deleting one's own profile need no choice. ``POST /export``
exports a client-supplied document and stores nothing. Before 2026-11-24 the import
merged into a client-supplied ``existing`` profile (an empty one never), stored nothing,
and ``GET /export`` answered a fixed empty envelope.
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
from fluctara.platform.profile_io import SECTIONS, ExportFormat, document_problem, export_profile
from fluctara.platform.profile_io_store import PortableProfileStore, import_document
from fluctara.privacy.registry import ProcessingAction
from fluctara.privacy.rights import RightsJobStore

router = APIRouter(prefix="/api/v1/profile", tags=["profile"])

UserId = Annotated[str, Depends(get_current_user_id)]
RightsStore = Annotated[RightsJobStore, Depends(get_rights_store)]


def _store(db: Session = Depends(get_db)) -> PortableProfileStore:
    return PortableProfileStore(db)


Store = Annotated[PortableProfileStore, Depends(_store)]


@router.post("/export")
def do_export(req: ExportRequest) -> Any:
    """Export a client-supplied profile document; nothing is read or stored.

    A document nested too deep or holding a non-finite number is a 422 with a fixed detail.
    """
    problem = document_problem(req.profile_data)
    if problem is not None:
        raise HTTPException(422, f"profile_data {problem}")
    result = export_profile(req.profile_data, ExportFormat(req.format), req.sections)
    return asdict(result)


@router.get("/export")
def export_default_profile(user_id: UserId, store: Store) -> Any:
    """Export every section of the caller's stored profile (``{}`` before an import)."""
    result = export_profile(store.load(user_id), ExportFormat.JSON)
    return asdict(result)


@router.post("/import")
def do_import(req: ImportRequest, user_id: UserId, store: Store, rights: RightsStore) -> Any:
    """Merge a profile document into the caller's stored profile; answer with both."""
    require_processing_allowed(user_id, "PUR-PERSONALISE", ProcessingAction.COLLECT, rights)
    return import_document(store, user_id, req.data, req.format, req.mode, require_biometric_choice)


@router.delete("")
def delete_profile(user_id: UserId, store: Store) -> dict[str, bool]:
    """Delete the caller's stored profile; ``deleted`` is ``False`` when there was none."""
    return {"deleted": store.clear(user_id)}


@router.get("/sections")
def available_sections() -> Any:
    """List the configuration sections that can be exported or imported."""
    return {"sections": SECTIONS}
