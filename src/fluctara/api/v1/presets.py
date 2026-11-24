# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Presets
"""REST endpoints for preset management."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.platform.orm_identity import ensure_orm_user
from fluctara.platform.orm_presets import ORMPresetLibrary
from fluctara.platform.presets import PresetCategory

router = APIRouter(prefix="/api/v1/presets", tags=["presets"])


def _mgr(db: Session = Depends(get_db)) -> ORMPresetLibrary:
    return ORMPresetLibrary(db)


class CreatePresetRequest(BaseModel):
    """Payload for saving a user-owned entrainment preset."""

    model_config = ConfigDict(allow_inf_nan=False)
    name: str
    beat_frequency: float = Field(gt=0)
    carrier_frequency: float = Field(gt=0)
    duration_min: int = Field(gt=0)
    category: PresetCategory = PresetCategory.CUSTOM
    description: str = ""
    modulation_depth: float = Field(0.8, ge=0.0, le=1.0)
    tags: list[str] = Field(default_factory=list)


@router.get("/", summary="List the caller's presets")
def list_presets(
    category: PresetCategory | None = None,
    mgr: ORMPresetLibrary = Depends(_mgr),
    uid: str = Depends(get_current_user_id),
) -> Any:
    """Return every preset owned by the caller."""
    return {"presets": [asdict(p) for p in mgr.list_all(category, user_id=uid)]}


@router.get("/builtin", summary="List built-in presets")
def list_builtin(mgr: ORMPresetLibrary = Depends(_mgr)) -> Any:
    """Return the curated built-in presets shipped with Fluctara."""
    return {"presets": {k: asdict(v) for k, v in mgr.get_builtin().items()}}


@router.get("/{preset_id}", summary="Get a preset")
def get_preset(
    preset_id: str,
    mgr: ORMPresetLibrary = Depends(_mgr),
    uid: str = Depends(get_current_user_id),
) -> Any:
    """Fetch one preset by id (404 if missing or not owned)."""
    p = mgr.get_preset(preset_id, user_id=uid)
    if p is None:
        raise HTTPException(404, "Preset not found")
    return asdict(p)


@router.post("/", summary="Create a preset")
def create_preset(
    req: CreatePresetRequest,
    db: Session = Depends(get_db),
    mgr: ORMPresetLibrary = Depends(_mgr),
    uid: str = Depends(get_current_user_id),
) -> Any:
    """Save a new preset for the caller."""
    # Anchor the auth-store user in the ORM database so the preset's foreign
    # key resolves (credentials stay in the separate auth store).
    ensure_orm_user(db, uid)
    p = mgr.create_user_preset(
        name=req.name,
        beat_frequency=req.beat_frequency,
        carrier_frequency=req.carrier_frequency,
        duration_min=req.duration_min,
        category=req.category.value,
        user_id=uid,
        description=req.description,
        modulation_depth=req.modulation_depth,
        tags=req.tags,
    )
    return asdict(p)


@router.delete("/{preset_id}", summary="Delete a preset")
def delete_preset(
    preset_id: str,
    mgr: ORMPresetLibrary = Depends(_mgr),
    uid: str = Depends(get_current_user_id),
) -> Any:
    """Delete one of the caller's presets."""
    if not mgr.delete_user_preset(preset_id, user_id=uid):
        raise HTTPException(404, "Preset not found or is built-in")
    return {"status": "deleted"}


@router.get("/search/{query}", summary="Search presets")
def search_presets(
    query: str,
    mgr: ORMPresetLibrary = Depends(_mgr),
    uid: str = Depends(get_current_user_id),
) -> Any:
    """Full-text search across the caller's presets."""
    return {"results": [asdict(p) for p in mgr.search(query, user_id=uid)]}
