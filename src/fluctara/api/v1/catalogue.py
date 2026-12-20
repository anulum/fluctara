# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public Catalogue API
"""Anonymous read-only catalogue projections with no provider mutation."""

from __future__ import annotations

import os
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from fluctara.catalogue.projection import CatalogueProjector
from fluctara.contracts.catalogue_projection import (
    CatalogueProjection,
    CollectionProjection,
    ProductProjection,
)
from fluctara.db.deps import Session, get_db
from fluctara.programmes.store import ProgrammeStore
from fluctara.sensory_atlas import Pack, ReferencePackUnavailable, reference_pack

router = APIRouter(prefix="/api/v1/catalogue", tags=["catalogue"])


def _projector(db: Session = Depends(get_db)) -> CatalogueProjector:
    return CatalogueProjector(ProgrammeStore(db))


Projector = Annotated[CatalogueProjector, Depends(_projector)]
Locale = Annotated[str, Query(pattern=r"^[a-z]{2,3}(?:-[A-Z][a-z]{3})?(?:-[A-Z]{2})?$")]
Currency = Annotated[str, Query(pattern=r"^[A-Z]{3}$")]


def _projection(projector: CatalogueProjector, locale: str, currency: str) -> CatalogueProjection:
    owner = os.environ.get("FLUCTARA_CATALOGUE_OWNER_ID", "").strip()
    return projector.project(owner, locale, currency)


def _etag(projection: CatalogueProjection) -> str:
    return f'"{projection.projection_sha256}"'


def _headers(response: Response, projection: CatalogueProjection) -> None:
    response.headers["ETag"] = _etag(projection)
    response.headers["Cache-Control"] = "public, no-cache"


def _not_modified(request: Request, projection: CatalogueProjection) -> Response | None:
    if request.headers.get("if-none-match") != _etag(projection):
        return None
    return Response(
        status_code=304,
        headers={"ETag": _etag(projection), "Cache-Control": "public, no-cache"},
    )


@router.get("", response_model=CatalogueProjection)
def get_catalogue(
    request: Request,
    response: Response,
    projector: Projector,
    locale: Locale = "en-US",
    currency: Currency = "CHF",
) -> CatalogueProjection | Response:
    """Return the configured owner's deterministic non-fielding projection."""
    projection = _projection(projector, locale, currency)
    cached = _not_modified(request, projection)
    if cached is not None:
        return cached
    _headers(response, projection)
    return projection


@router.get("/products/{programme_id}/{version}", response_model=ProductProjection)
def get_product(
    programme_id: str,
    version: str,
    request: Request,
    response: Response,
    projector: Projector,
    locale: Locale = "en-US",
    currency: Currency = "CHF",
) -> ProductProjection | Response:
    """Return one exact product projection without leaking another owner."""
    projection = _projection(projector, locale, currency)
    for product in projection.products:
        if product.programme_id == programme_id and product.version == version:
            cached = _not_modified(request, projection)
            if cached is not None:
                return cached
            _headers(response, projection)
            return product
    raise HTTPException(404, "Catalogue product not found")


@router.get("/collections/{collection_id}", response_model=CollectionProjection)
def get_collection(
    collection_id: str,
    request: Request,
    response: Response,
    projector: Projector,
    locale: Locale = "en-US",
    currency: Currency = "CHF",
) -> CollectionProjection | Response:
    """Return one latest collection projection."""
    projection = _projection(projector, locale, currency)
    for collection in projection.collections:
        if collection.collection_id == collection_id:
            cached = _not_modified(request, projection)
            if cached is not None:
                return cached
            _headers(response, projection)
            return collection
    raise HTTPException(404, "Catalogue collection not found")


@router.get(
    "/anatomy/{pack}",
    response_class=Response,
    responses={
        503: {"description": "Reference anatomy unavailable or damaged"},
        200: {
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            }
        },
    },
)
def get_reference_anatomy(pack: Pack) -> Response:
    """Return a public 3D reference as one JSON metadata line followed by gzip geometry."""
    try:
        content = reference_pack(pack)
    except ReferencePackUnavailable as error:
        raise HTTPException(
            503, "Reference anatomy unavailable", headers={"Cache-Control": "no-store"}
        ) from error
    return Response(
        content=content,
        media_type="application/octet-stream",
        headers={"Cache-Control": "public, max-age=86400"},
    )
