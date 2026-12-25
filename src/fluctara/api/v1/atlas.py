# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Atlas
"""REST endpoints for body atlas: chakras, meridians, acupuncture points."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from typing_extensions import TypedDict

catalogue = APIRouter()


class AtlasChakra(TypedDict):
    """Traditional chakra descriptor with the platform's SCPN layer links."""

    id: str
    name: str
    sanskrit: str
    location: str
    frequency_hz: float
    colour: str
    element: str
    scpn_layers: list[int]
    evidence_class: Literal["esoteric_tradition"]


class AtlasMeridian(TypedDict):
    """Meridian metadata with a half-open two-hour window that can cross midnight."""

    id: str
    name: str
    abbreviation: str
    n_points: int
    element: str
    yin_yang: str
    peak_hour_start: int
    peak_hour_end: int
    evidence_class: Literal["cultural_tradition"]


class AtlasPoint(TypedDict):
    """Reference point with traditional labels for catalogue browsing only."""

    meridian: str
    point_id: str
    name: str
    location: str
    indication: str


class ChakraList(TypedDict):
    """Chakra catalogue in display order."""

    chakras: list[AtlasChakra]


class MeridianList(TypedDict):
    """Meridians with identifiers and matching filter codes."""

    meridians: list[AtlasMeridian]


class AcupointList(TypedDict):
    """Reference points matching the selected meridian."""

    acupoints: list[AtlasPoint]


@catalogue.get("/chakras", response_model=ChakraList)
def list_chakras() -> dict[str, Any]:
    """List all seven chakras with frequencies, locations, and SCPN layer mappings."""
    from fluctara.atlas.body_atlas import BodyAtlas

    return {"chakras": BodyAtlas().get_chakras()}


@catalogue.get("/chakras/{chakra_id}", response_model=AtlasChakra)
def get_chakra(chakra_id: str) -> dict[str, Any]:
    """Return one chakra descriptor by identifier, or raise HTTP 404 when unknown."""
    from fluctara.atlas.body_atlas import BodyAtlas

    result = BodyAtlas().get_chakra(chakra_id)
    if not result:
        raise HTTPException(404, f"Chakra not found: {chakra_id}")
    return result


@catalogue.get("/meridians", response_model=MeridianList)
def list_meridians() -> dict[str, Any]:
    """List all twelve standard meridians with element, polarity, and peak hours."""
    from fluctara.atlas.body_atlas import BodyAtlas

    return {"meridians": BodyAtlas().get_meridians()}


@catalogue.get("/meridians/{meridian_id}", response_model=AtlasMeridian)
def get_meridian(meridian_id: str) -> dict[str, Any]:
    """Return one meridian descriptor by identifier, or raise HTTP 404 when unknown."""
    from fluctara.atlas.body_atlas import BodyAtlas

    result = BodyAtlas().get_meridian(meridian_id)
    if not result:
        raise HTTPException(404, f"Meridian not found: {meridian_id}")
    return result


@catalogue.get("/acupoints", response_model=AcupointList)
def list_acupoints(meridian: str | None = None) -> dict[str, Any]:
    """Filter reference points by meridian ID or abbreviation, ignoring case."""
    from fluctara.atlas.body_atlas import BodyAtlas

    atlas = BodyAtlas()
    if meridian:
        record = atlas.get_meridian(meridian.lower())
        if record is not None:
            meridian = record["abbreviation"]
    return {"acupoints": atlas.get_acupoints(meridian)}


@catalogue.get("/active-meridian", response_model=AtlasMeridian)
def active_meridian(hour: int = 12) -> dict[str, Any] | None:
    """Read the traditional clock at the requested hour modulo 24, defaulting to noon."""
    from fluctara.atlas.body_atlas import BodyAtlas

    return BodyAtlas().active_meridian_for_hour(hour)


@catalogue.get("/scpn-mapping/{layer}", response_model=AtlasChakra)
def scpn_to_chakra(layer: int) -> dict[str, Any]:
    """Resolve an SCPN layer index to its corresponding chakra, or raise HTTP 404."""
    from fluctara.atlas.body_atlas import BodyAtlas

    result = BodyAtlas().scpn_layer_to_chakra(layer)
    if not result:
        raise HTTPException(404, f"No chakra mapping for layer {layer}")
    return result


router = APIRouter(prefix="/api/v1/atlas", tags=["atlas"])
router.include_router(catalogue)
