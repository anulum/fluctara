# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Profiles Export
"""REST endpoints for the legacy plural profiles export path."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/api/v1/profiles", tags=["profiles"])

_profile_io = None


def _get_profile_io() -> Any:
    global _profile_io
    if _profile_io is None:
        from fluctara.platform import profile_io

        _profile_io = profile_io
    return _profile_io


class ExportRequest(BaseModel):
    profile_data: dict[str, Any]
    format: str = "json"
    sections: list[str] | None = None


class ImportRequest(BaseModel):
    data: str
    format: str = "json"
    mode: str = "merge"
    existing: dict[str, Any] | None = None


@router.post("/export", summary="Export selected profile sections")
def do_export(req: ExportRequest) -> Any:
    """Export the chosen configuration sections as a portable profile document."""
    mod = _get_profile_io()
    fmt = mod.ExportFormat(req.format)
    result = mod.export_profile(req.profile_data, fmt, req.sections)
    return asdict(result)


@router.get("/export", summary="Export the default profile")
def export_default_profile() -> Any:
    """Export all sections of the caller's profile with default options."""
    mod = _get_profile_io()
    result = mod.export_profile({"preferences": {}}, mod.ExportFormat.JSON, ["preferences"])
    return asdict(result)


@router.post("/import", summary="Import a profile")
def do_import(req: ImportRequest) -> Any:
    """Merge a previously exported profile document back into the caller's settings."""
    mod = _get_profile_io()
    fmt = mod.ExportFormat(req.format)
    mode = mod.ImportMode(req.mode)
    result = mod.import_profile(req.data, fmt, mode, req.existing)
    return asdict(result)


@router.get("/sections", summary="List exportable sections")
def available_sections() -> Any:
    """List the configuration sections that can be exported or imported."""
    return {"sections": _get_profile_io().SECTIONS}
