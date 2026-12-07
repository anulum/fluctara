# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Atlas
"""REST endpoints for body atlas: chakras, meridians, acupuncture points."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from fluctara.atlas.body_atlas import BodyAtlas

router = APIRouter(prefix="/api/v1/atlas", tags=["atlas"])

_engine: BodyAtlas | None = None


def _get_engine() -> BodyAtlas:
    global _engine
    if _engine is None:
        _engine = BodyAtlas()
    return _engine


@router.get("/chakras")
def list_chakras() -> Any:
    """List all seven chakras with frequencies, locations, and SCPN layer mappings."""
    return {"chakras": _get_engine().get_chakras()}


@router.get("/chakras/{chakra_id}")
def get_chakra(chakra_id: str) -> Any:
    """Return one chakra descriptor by identifier, or raise HTTP 404 when unknown."""
    result = _get_engine().get_chakra(chakra_id)
    if not result:
        raise HTTPException(404, f"Chakra not found: {chakra_id}")
    return result


@router.get("/meridians")
def list_meridians() -> Any:
    """List all twelve standard meridians with element, polarity, and peak hours."""
    return {"meridians": _get_engine().get_meridians()}


@router.get("/meridians/{meridian_id}")
def get_meridian(meridian_id: str) -> Any:
    """Return one meridian descriptor by identifier, or raise HTTP 404 when unknown."""
    result = _get_engine().get_meridian(meridian_id)
    if not result:
        raise HTTPException(404, f"Meridian not found: {meridian_id}")
    return result


@router.get("/acupoints")
def list_acupoints(meridian: str | None = None) -> Any:
    """List standardised acupuncture points, optionally filtered by meridian code."""
    return {"acupoints": _get_engine().get_acupoints(meridian)}


@router.get("/active-meridian")
def active_meridian(hour: int = 12) -> Any:
    """Return the active meridian for the supplied 24-hour clock hour."""
    return _get_engine().active_meridian_for_hour(hour)


@router.get("/scpn-mapping/{layer}")
def scpn_to_chakra(layer: int) -> Any:
    """Resolve an SCPN layer index to its corresponding chakra, or raise HTTP 404."""
    result = _get_engine().scpn_layer_to_chakra(layer)
    if not result:
        raise HTTPException(404, f"No chakra mapping for layer {layer}")
    return result
