# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Profileio
"""REST endpoints for profile export/import."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from fluctara.platform.profile_io import (
    SECTIONS,
    ExportFormat,
    ImportMode,
    export_profile,
    import_profile,
)

router = APIRouter(prefix="/api/v1/profile", tags=["profile"])


class ExportRequest(BaseModel):
    profile_data: dict[str, Any]
    format: str = "json"
    sections: list[str] | None = None


class ImportRequest(BaseModel):
    data: str
    format: str = "json"
    mode: str = "merge"
    existing: dict[str, Any] | None = None


@router.post("/export")
def do_export(req: ExportRequest) -> Any:
    fmt = ExportFormat(req.format)
    result = export_profile(req.profile_data, fmt, req.sections)
    return asdict(result)


@router.get("/export")
def export_default_profile() -> Any:
    """Frontend read alias that returns an empty JSON export envelope."""
    result = export_profile({"preferences": {}}, ExportFormat.JSON, ["preferences"])
    return asdict(result)


@router.post("/import")
def do_import(req: ImportRequest) -> Any:
    fmt = ExportFormat(req.format)
    mode = ImportMode(req.mode)
    result = import_profile(req.data, fmt, mode, req.existing)
    return asdict(result)


@router.get("/sections")
def available_sections() -> Any:
    return {"sections": SECTIONS}
