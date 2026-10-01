# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Authenticated cymatic still-image operations
"""Canonical image generation inherits shared account authentication middleware."""

from __future__ import annotations

import base64
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from fluctara.cymatics.catalogue import CymaticsCatalogue, cymatics_catalogue
from fluctara.cymatics.images import Implementation, render_study
from fluctara.cymatics.studies import ColourScheme, ImageRequest, Study

router = APIRouter()


@router.get("/catalogue", response_model=CymaticsCatalogue)
def catalogue() -> CymaticsCatalogue:
    """Return retained choices without storing data or qualifying a stimulus.

    Returns
    -------
    CymaticsCatalogue
        Actual image kinds, exact palette stops, labelled frequency presets
        and truthful legacy-medium availability under the versioned contract.
    """
    return cymatics_catalogue()


class ImageResult(BaseModel):
    """Exact PNG custody, model provenance and frozen accepted replay controls."""

    schema_version: Literal["fluctara.cymatics-image.v1"]
    model_version: Literal["fluctara.cymatics.v2"] = "fluctara.cymatics.v2"
    basis: Literal["mathematical_study"] = "mathematical_study"
    qualified_visual_output: Literal[False] = False
    implementation: Implementation
    study: Study
    width: int
    height: int
    colour_scheme: ColourScheme
    image_format: Literal["png"] = "png"
    image_base64: str


@router.post("/images", response_model=ImageResult)
def generate_image(request: ImageRequest) -> ImageResult:
    """Return a real opaque still PNG; this operation stores no account data.

    Parameters
    ----------
    request : ImageRequest
        Exact version, finite study controls, palette and 8–1024 pixel dimensions.

    Returns
    -------
    ImageResult
        Lossless RGB PNG as base64, with matching frozen accepted controls and
        actual implementation. Mathematical output does not qualify visual dose.

    Raises
    ------
    fastapi.exceptions.RequestValidationError
        Framework 422 for malformed or unsupported-version request controls.
    """
    image = render_study(request)
    return ImageResult(
        schema_version=request.schema_version,
        implementation=image.implementation,
        study=request.study,
        width=request.width,
        height=request.height,
        colour_scheme=request.colour_scheme,
        image_base64=base64.b64encode(image.png).decode("ascii"),
    )
