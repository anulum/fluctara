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

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from fluctara.db.deps import Session, get_db
from fluctara.platform.orm_identity import ensure_orm_user
from fluctara.platform.orm_presets import ORMPresetManager
from fluctara.platform.presets import PresetCategory

router = APIRouter(prefix="/api/v1/presets", tags=["presets"])


def _mgr(db: Session = Depends(get_db)) -> ORMPresetManager:
    return ORMPresetManager(db)


def _user_id(request: Request) -> str:
    uid: str | None = getattr(request.state, "user_id", None)
    if not uid:
        raise HTTPException(401, "Authentication required")
    return uid


class CreatePresetRequest(BaseModel):
    name: str
    beat_frequency: float = Field(gt=0)
    carrier_frequency: float = Field(gt=0)
    duration_min: int = Field(gt=0)
    category: str = "custom"
    description: str = ""
    modulation_depth: float = 0.8
    tags: list[str] = []


@router.get("/")
def list_presets(
    category: str | None = None,
    mgr: ORMPresetManager = Depends(_mgr),
    uid: str = Depends(_user_id),
) -> Any:
    cat = PresetCategory(category) if category else None
    return {"presets": [asdict(p) for p in mgr.list_all(cat, user_id=uid)]}


@router.get("/builtin")
def list_builtin(mgr: ORMPresetManager = Depends(_mgr)) -> Any:
    return {"presets": {k: asdict(v) for k, v in mgr.get_builtin().items()}}


@router.get("/{preset_id}")
def get_preset(
    preset_id: str,
    mgr: ORMPresetManager = Depends(_mgr),
    uid: str = Depends(_user_id),
) -> Any:
    p = mgr.get_preset(preset_id, user_id=uid)
    if p is None:
        raise HTTPException(404, "Preset not found")
    return asdict(p)


@router.post("/")
def create_preset(
    req: CreatePresetRequest,
    db: Session = Depends(get_db),
    mgr: ORMPresetManager = Depends(_mgr),
    uid: str = Depends(_user_id),
) -> Any:
    # Anchor the auth-store user in the ORM database so the preset's foreign
    # key resolves (credentials stay in the separate auth store).
    ensure_orm_user(db, uid)
    p = mgr.create_user_preset(
        name=req.name,
        beat_frequency=req.beat_frequency,
        carrier_frequency=req.carrier_frequency,
        duration_min=req.duration_min,
        category=req.category,
        user_id=uid,
        description=req.description,
        modulation_depth=req.modulation_depth,
        tags=req.tags,
    )
    return asdict(p)


@router.delete("/{preset_id}")
def delete_preset(
    preset_id: str,
    mgr: ORMPresetManager = Depends(_mgr),
    uid: str = Depends(_user_id),
) -> Any:
    if not mgr.delete_user_preset(preset_id, user_id=uid):
        raise HTTPException(404, "Preset not found or is built-in")
    return {"status": "deleted"}


@router.get("/search/{query}")
def search_presets(
    query: str, mgr: ORMPresetManager = Depends(_mgr), uid: str = Depends(_user_id)
) -> Any:
    return {"results": [asdict(p) for p in mgr.search(query, user_id=uid)]}
